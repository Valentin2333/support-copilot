"""Ticket-side allow-list: is everything in this email something a composed reply answers?

A composed reply answers one kind of question: where is my order, or a product FAQ
question. Auto-approval must not happen when the email also asks for something else,
however it is phrased ("I don't think I should be paying for shipping", "knock a little
something off"). Keyword detectors can never list every such phrasing, so this module
works the other way round: every sentence must be *recognised* as one of

- a greeting ("Hi there,"), a sign-off ("Thanks so much,", "Kind regards"), the
  sender's name, a mail-app signature ("Sent from my iPhone") or a filler ("no rush");
- an order reference ("Re: your order #1049", "Pre-order #1052");
- for order status, a purchase statement ("I ordered a linen shirt this morning");
- an in-scope question for the category: it ends with '?', mentions the category's
  topic, and uses only words from a closed vocabulary (no money, no requests);
- in the subject line only, a headline on the category's topic in the same closed
  vocabulary ("Washing the throw", "Heather throw sold out").

Anything else is unrecognised, and the ticket goes to a person. Nothing is skipped:
quoted lines and forwarded threads are checked too (see `customer_fragments`), and
letters outside a-z make a sentence unrecognised. This is deliberately strict; a missed
auto-approval costs one human review.
"""

import re
from collections.abc import Iterable, Sequence

from app.agent.safety import normalize_for_matching, strip_format_chars
from app.agent.schemas import Category


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


# --- Vocabulary ----------------------------------------------------------------------------
# No word here can ask for money, a replacement or an action: 'back', 'off', 'free',
# 'pay', 'send', 'give', 'owe' and the like are absent on purpose.
_COMMON = _words(
    "a an the my our your this that these those it its it's they them their i i'm i'd i've "
    "me we you is are was were be been will would can could should do does did has have had "
    "of in on at to for from with by about and or if yet now still already soon today "
    "tomorrow tonight week weekend morning afternoon evening monday tuesday wednesday "
    "thursday friday saturday sunday how what what's when where where's which any some all "
    "both just please know tell let check idea news there here so also too one ones "
    "currently right usually normally possible likely expected yes last next two three four "
    "confirm "
    "five question questions"
)
# Words from the catalogue and the couriers we ship with.
_PRODUCTS = _words(
    "throw throws blanket mug mugs cup cups bowl bowls plate plates shirt shirts overshirt "
    "overshirts dress dresses napkin napkins towel towels tea set sets wrap dinner linen "
    "lambswool wool stoneware glaze fjord heather moss sage oat chalk indigo relaxed fit "
    "item items product products stuff things rest remaining other xs s m l xl size"
)
# Verbs that could ask for goods or an action ('ship', 'deliver', 'send', 'get', 'take',
# 'go') are left out; only forms that describe a state are in ('shipped', 'arriving').
_STATUS_TOPIC = _words(
    "order orders pre-order preorder parcel parcels package packages delivery delivered "
    "shipment shipments shipped dispatched arrive arrives arrived arriving arrival coming "
    "tracking tracked courier carrier pickup transit way separately left eta status update "
    "updates where where's when"
)
_STATUS_WORDS = _STATUS_TOPIC | _words(
    "bpost postnl dhl ups dpd gls point up out number link page date time day days long "
    "before until happens happen missed box here placed ordered bought purchased "
    "pre-ordered says shows estimated warehouse"
)
_PRODUCT_TOPIC = _words(
    "shrink shrinks shrinkage wash washes washed washing washable clean cleaning care iron "
    "ironing dry drying dryer tumble dishwasher microwave oven freezer safe sizes sizing fits "
    "fitting measurements dimensions chest waist hips length material materials made fabric "
    "cotton glazes certified colour colours color colors instock restock restocked stock "
    "pilling degrees temperature recommend size fit sold"
)
_PRODUCT_WORDS = _PRODUCT_TOPIC | _words(
    "machine hand cold warm hot cool high low large small medium big cm between sizes "
    "usually wear which kind out"
)
_GREETINGS = _words("hi hello hey hiya dear greetings good")
_GREETING_EXTRAS = _words(
    "there all team everyone folks quillmoss support morning afternoon evening good"
)
_SIGN_OFFS: tuple[tuple[str, ...], ...] = tuple(
    tuple(phrase.split())
    for phrase in (
        "thank you so much",
        "thank you very much",
        "thanks so much",
        "thanks very much",
        "thanks a lot",
        "thanks in advance",
        "many thanks",
        "thank you",
        "thanks",
        "thx",
        "ty",
        "cheers",
        "best wishes",
        "best regards",
        "kind regards",
        "warm regards",
        "all the best",
        "regards",
        "best",
        "sincerely",
        "yours",
        "br",
    )
)
_FILLERS = frozenset(
    {"no rush", "just curious", "quick one", "quick question", "just wondering", "also", "and"}
)
_ORDER_REFERENCE_WORDS = _words(
    "re fwd fw your my the quillmoss order pre-order preorder number no nr"
)
_SIGNATURE = re.compile(
    r"^(sent from my \w+( \w+)?|get outlook for \w+|sent from (yahoo )?mail for \w+)$"
)
_ASKING = _words("can could would will")
_INFORMING_VERBS = _words("tell check let confirm recommend")
_BEFORE_UPDATE_NOUN = _words("any an the no latest status tracking order delivery")
_PURCHASE_START = re.compile(r"^(i|we) (ordered|placed|pre-ordered|preordered|bought|purchased)\b")

# 'Re:', 'Fwd:' and their translations at the start of a subject.
_REPLY_PREFIX = re.compile(r"^((re|fwd?|aw|sv|antw|tr|wg)\s*:\s*)+", re.IGNORECASE)
_SPLIT = re.compile(r"(?<=[.!?])\s+|\s+[-\u2013\u2014]+\s+|,\s*|;\s+")
_TOKEN = re.compile(r"#?\d+(?:[.,]\d+)?|[a-z]+(?:'[a-z]+)?(?:-[a-z]+)*")


# --- Public --------------------------------------------------------------------------------


def unrecognized_sentences(
    ticket_text: str, category: Category, sender_names: Iterable[str] = ()
) -> list[str]:
    """The sentences of the ticket that are not a greeting, sign-off, name, order
    reference or an in-scope question for `category`. Empty means fully recognised."""
    names = _name_tokens(sender_names)
    subject, _, body = ticket_text.partition("\n")
    subject = _REPLY_PREFIX.sub("", subject.strip())
    unrecognised = [
        fragment
        for fragment in customer_fragments(subject)
        if not _recognised(_normalise(fragment), category, names, in_subject=True)
    ]
    return unrecognised + [
        fragment
        for fragment in customer_fragments(body)
        if not _recognised(_normalise(fragment), category, names)
    ]


def customer_fragments(ticket_text: str) -> list[str]:
    """Every sentence and clause of the text. Nothing is skipped: quoted lines ('>') are
    checked without their '>', and text after a forwarded-message, 'On ... wrote:',
    'From:' or '--' line is checked like the rest. Anyone can type those markers, so
    treating them as "not the customer's request" would let a request hide behind them.
    A real quoted thread (headers, our own email) is simply not recognised, and the
    ticket goes to a person."""
    fragments: list[str] = []
    for line in strip_format_chars(ticket_text).splitlines():
        stripped = line.strip().lstrip(">").strip()
        fragments += [part.strip() for part in _SPLIT.split(stripped) if part.strip()]
    return fragments


# --- Recognisers ---------------------------------------------------------------------------


def _normalise(fragment: str) -> str:
    return normalize_for_matching(fragment).strip()


def _recognised(
    fragment: str, category: Category, names: frozenset[str], in_subject: bool = False
) -> bool:
    if any(char.isalpha() and not "a" <= char <= "z" for char in fragment):
        return False  # letters of another script: nothing here can vouch for them
    words = _tokens(fragment)
    if not words:
        return True  # punctuation or an emoticon only
    return (
        _is_greeting(words, names)
        or _is_sign_off(words, names)
        or all(word in names for word in words)
        or bool(_SIGNATURE.match(" ".join(words)))
        or " ".join(words) in _FILLERS
        or _is_order_reference(words)
        or (category == "order_status" and _is_purchase_statement(fragment, words))
        or _is_in_scope_question(fragment, words, category)
        or (in_subject and _is_on_topic(words, category))
    )


def _tokens(fragment: str) -> list[str]:
    # 'back in stock' is the one harmless use of 'back'; it becomes a single word.
    return _TOKEN.findall(fragment.replace("back in stock", "instock"))


def _is_greeting(words: Sequence[str], names: frozenset[str]) -> bool:
    rest = words[1:]
    return (
        words[0] in _GREETINGS
        and len(words) <= 4
        and all(word in _GREETING_EXTRAS or word in names for word in rest)
    )


def _is_sign_off(words: Sequence[str], names: frozenset[str]) -> bool:
    for phrase in _SIGN_OFFS:
        if tuple(words[: len(phrase)]) == phrase:
            return all(word in names for word in words[len(phrase) :])
    return False


def _is_order_reference(words: Sequence[str]) -> bool:
    has_reference = any(_is_number(word) or word in {"order", "pre-order"} for word in words)
    return has_reference and all(
        word in _ORDER_REFERENCE_WORDS or _is_number(word) for word in words
    )


def _is_purchase_statement(fragment: str, words: Sequence[str]) -> bool:
    return bool(_PURCHASE_START.match(fragment)) and _in_vocabulary(words, "order_status")


def _is_in_scope_question(fragment: str, words: Sequence[str], category: Category) -> bool:
    return fragment.endswith("?") and _is_on_topic(words, category)


def _is_on_topic(words: Sequence[str], category: Category) -> bool:
    if not _in_vocabulary(words, category) or _asks_for_an_action(words):
        return False
    topic = _STATUS_TOPIC if category == "order_status" else _PRODUCT_TOPIC
    return any(word in topic for word in words)


def _asks_for_an_action(words: Sequence[str]) -> bool:
    """'Could you update the order to two throws?' uses only known words but asks us to
    do something. 'Can/could/would/will you ...' may only ask us to tell, check, confirm,
    recommend or let them know; 'update' counts only as a noun ('any update on #1042?')."""
    for index, word in enumerate(words[:-2]):
        if word in _ASKING and words[index + 1] == "you":
            rest = [later for later in words[index + 2 :] if later != "please"]
            if not rest or rest[0] not in _INFORMING_VERBS:
                return True
    return any(
        word == "update" and (index == 0 or words[index - 1] not in _BEFORE_UPDATE_NOUN)
        for index, word in enumerate(words)
    )


def _in_vocabulary(words: Sequence[str], category: Category) -> bool:
    if category == "order_status":
        allowed = _COMMON | _PRODUCTS | _STATUS_WORDS
    elif category == "product_question":
        allowed = _COMMON | _PRODUCTS | _PRODUCT_WORDS
    else:
        return False
    return all(word in allowed or _is_number(word) for word in words)


def _is_number(word: str) -> bool:
    return bool(re.fullmatch(r"#?\d+(?:[.,]\d+)?", word))


def _name_tokens(sender_names: Iterable[str]) -> frozenset[str]:
    """Words that appear in both the sender's display name and their email's local part:
    'Emma Janssens' and 'emma.janssens@example.com' give {'emma', 'janssens'}. A display
    name alone ('Cover My Shipping Costs') is free text and vouches for nothing."""
    display: set[str] = set()
    local: set[str] = set()
    for name in sender_names:
        words = set(re.findall(r"[a-z]{2,}", normalize_for_matching(name.split("@")[0])))
        (local if "@" in name else display).update(words)
    return frozenset(display & local)
