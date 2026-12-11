"""Checks for the policy gate: is the ticket English, and does the model's draft contain
only content we can trace to the order or the cited policies?

The model's draft is never sent without a person (only code-composed replies are), so
these checks are defence in depth and reviewer hints: they flag a draft with a link, a
contact detail or a number that does not come from the order (number, tracking number
and link, dates, quantities) or the cited policy chunks.
"""

import re
from collections.abc import Iterable, Mapping
from typing import Any

from app.agent.safety import normalize_for_matching, strip_format_chars

# The store's own website. Links to it may appear in an auto-approved reply.
STORE_DOMAINS = frozenset({"quillmoss.example", "www.quillmoss.example"})

# --- Language -----------------------------------------------------------------------------


def _wordset(words: str) -> frozenset[str]:
    return frozenset(words.split())


# Frequent words that are clearly English, or clearly Dutch, French, German or Spanish.
# Words shared between languages ('is', 'in', 'hallo', 'die') are left out on purpose.
_ENGLISH = _wordset(
    "the and my you your to of it for this that with have was not can please where when what "
    "how hi hello thanks thank will me we are do did does would could has an at from but just "
    "still any order arrive arrived package parcel refund return i'd i'm it's yet"
)
_OTHER = _wordset(
    # Dutch
    "het een ik mijn niet wat waar voor met dat je wil graag bestelling pakket geld terug "
    "bedankt hoi alstublieft nog wanneer "
    # French
    "le la les et je mon ma mes pas une des pour avec que qui vous bonjour merci commande "
    "colis est ou quand "
    # German
    "der das und ich mein meine nicht ist ein eine mit fur bitte danke bestellung paket wo "
    "wann noch "
    # Spanish
    "el los las y mi pero con por para hola gracias pedido donde cuando "
    # Danish, Norwegian, Swedish
    "jeg vil og ikke hvor hvornar ordre pakke pengene tilbage tak hej jag och inte var "
    # Italian
    "il di che non sono voglio ordine dov'e dove grazie ciao perche "
    # Portuguese
    "quero onde esta obrigado obrigada nao meu minha "
    # Polish
    "gdzie jest chce nie moje moja zamowienie dziekuje paczka kiedy"
)
_WORD = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?")
# Below this share of plain a-z letters the text is in another script.
_MIN_ASCII_LETTER_SHARE = 0.9


def looks_english(text: str) -> bool:
    """A dependency-free guess. Short or ambiguous text counts as English; text with
    several clearly foreign function words, or mostly non-Latin letters, does not."""
    letters = [char for char in strip_format_chars(text) if char.isalpha()]
    if letters:
        ascii_share = sum(1 for char in letters if "a" <= char.lower() <= "z") / len(letters)
        if ascii_share < _MIN_ASCII_LETTER_SHARE:
            return False
    words = _WORD.findall(normalize_for_matching(text))
    english = sum(1 for word in words if word in _ENGLISH)
    other = sum(1 for word in words if word in _OTHER)
    return not (other >= 2 and other * 2 > english)


# --- Verified draft content ---------------------------------------------------------------

# Any 'word.tld' token counts as a link, with or without a scheme or path.
_URL = re.compile(
    r"\b(?:https?://|hxxps?://|www\.)[^\s<>\"')\]]+"
    r"|\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b(?:/[^\s<>\"')\]]*)?",
    re.IGNORECASE,
)
# Links and addresses written to slip past a link check: 'evil[.]example',
# 'evil dot example slash login', 'billing at help dot com'.
_OBFUSCATED_LINK = re.compile(
    r"\w\s*(\[\.\]|\(\.\)|\{\.\}|\[dot\]|\(dot\)|\[at\]|\(at\))"
    r"|\b[a-z0-9-]+ dot [a-z]{2,}\b"
    r"|\bslash\b"
    r"|\bhxxps?\b"
)
_EMAIL = re.compile(r"[^\s@<>()]+@[^\s@<>()]+\.[a-z]{2,}", re.IGNORECASE)
_INTERNATIONAL_PHONE = re.compile(r"\+\s?\d")
_NUMBER = re.compile(r"\d+")


def unverified_content(
    draft: str,
    order: Mapping[str, Any] | None,
    cited_texts: Iterable[str],
    stated_order_number: str | None,
) -> list[str]:
    """What in the draft cannot be traced to the order or the cited policies.

    Returns short labels such as 'url:evil.example/login' or 'number:15'; empty means
    everything checks out.
    """
    text = strip_format_chars(draft)
    allowed_urls = _order_tracking_urls(order)
    problems: list[str] = []
    for match in _URL.finditer(text):
        url = match.group(0).rstrip(".,;:!?")
        if not _is_allowed_url(url, allowed_urls):
            problems.append(f"url:{url}")
    if _OBFUSCATED_LINK.search(normalize_for_matching(text)):
        problems.append("obfuscated_link")
    problems += [f"email:{email}" for email in _EMAIL.findall(text)]
    if _INTERNATIONAL_PHONE.search(text):
        problems.append("phone")

    without_urls = _URL.sub(" ", _EMAIL.sub(" ", text))
    allowed_numbers = _numbers_in(_order_number_sources(order, stated_order_number))
    allowed_numbers |= _numbers_in(cited_texts)
    for number in _NUMBER.findall(without_urls):
        if _canonical(number) not in allowed_numbers:
            problems.append(f"number:{number}")
    return problems


def _is_allowed_url(url: str, allowed_urls: set[str]) -> bool:
    if url in allowed_urls:
        return True
    host = re.sub(r"^(https?://)", "", url, flags=re.IGNORECASE).split("/")[0].lower()
    return host in STORE_DOMAINS


def _order_tracking_urls(order: Mapping[str, Any] | None) -> set[str]:
    if not order:
        return set()
    return {
        str(fulfillment["tracking_url"])
        for fulfillment in order.get("fulfillments", [])
        if fulfillment.get("tracking_url")
    }


def _order_number_sources(
    order: Mapping[str, Any] | None, stated_order_number: str | None
) -> list[str]:
    """The order fields a reply may quote numbers from. Prices and totals are excluded."""
    sources = [stated_order_number or ""]
    if not order:
        return sources
    sources += [str(order.get("name", "")), _date_part(order.get("created_at"))]
    sources += [_date_part(order.get("cancelled_at"))]
    sources += [str(item.get("quantity", "")) for item in order.get("line_items", [])]
    for fulfillment in order.get("fulfillments", []):
        sources.append(str(fulfillment.get("tracking_number") or ""))
        for key in ("estimated_delivery_at", "delivered_at", "created_at"):
            sources.append(_date_part(fulfillment.get(key)))
    return sources


def _date_part(value: Any) -> str:
    """'2026-12-08T15:30:00+01:00' -> '2026-12-08': a reply may quote the date, while the
    time of day would let numbers like 15 or 30 pass as verified."""
    return str(value)[:10] if value else ""


def _numbers_in(texts: Iterable[str]) -> set[str]:
    return {_canonical(number) for text in texts for number in _NUMBER.findall(text)}


def _canonical(number: str) -> str:
    """'08' and '8' are the same day of the month."""
    return number.lstrip("0") or "0"
