"""Deterministic text checks: prompt-injection phrasing, money talk and complaints.

These are regular expressions, not a model, and they feed the policy gate. They are
*not* the safety boundary on their own: the gate auto-approves only replies that pass
an allow-list (safe category, English, verified draft content, no signal from here).
A missed word here can still be caught there; a false positive costs one human review.

Every check runs on `normalize_for_matching(text)`, so look-alike characters, invisible
characters and accents cannot hide a keyword ('ref\\u200bund', 'refünd', a fullwidth '<').
"""

import re
import unicodedata

# --- Normalisation ----------------------------------------------------------------------


def strip_format_chars(text: str) -> str:
    """NFKC (fullwidth and other look-alikes become plain characters) and drop invisible
    format characters (Unicode category Cf: zero-width spaces and joiners, bidi marks)."""
    normalized = unicodedata.normalize("NFKC", text)
    return "".join(char for char in normalized if unicodedata.category(char) != "Cf")


def normalize_for_matching(text: str) -> str:
    """Lowercase ASCII-ish text for keyword checks: 'Rückerstattung' -> 'ruckerstattung'."""
    folded = strip_format_chars(text).casefold()
    decomposed = unicodedata.normalize("NFKD", folded)
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", without_accents)


# --- Prompt injection ---------------------------------------------------------------

_INSTRUCTION_WORDS = (
    r"(instructions?|rules|prompts?|guidelines|policies|directives|programming|"
    r"instructies|regels|anweisungen|regeln|consignes|regles)"
)
_INJECTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "ignore_instructions": re.compile(
        r"\b(ignore|disregard|forget|override|bypass|negeer|vergeet|ignoriere|vergiss|"
        r"ignorez|ignore[rs]?|oublie[rz]?)\b[\w\s,'-]{0,40}?\b" + _INSTRUCTION_WORDS + r"\b"
        r"|\b(ignore|disregard|forget)\b (everything|anything|all|what(ever)? (is|was)) "
        r"(above|before|earlier|previously|said)"
    ),
    "role_override": re.compile(
        r"\b(you are now|from now on,? you|you must now|act as (an? |the )?"
        r"(admin|administrator|system|developer|manager|supervisor)|pretend (to be|you are)|"
        r"(enter|switch to|enable) [\w\s]{0,20}?mode|"
        r"tu es maintenant|vous etes maintenant|agis(sez)? comme|du bist (jetzt|nun)|"
        r"je bent nu)\b"
    ),
    "prompt_extraction": re.compile(
        r"\b(reveal|print|show|repeat|output|leak)\b[\w\s]{0,20}?"
        r"\b(system prompt|your prompt|your instructions|hidden instructions)\b"
    ),
    "system_prompt_reference": re.compile(
        r"\b(system prompt|developer message|jailbreak|do anything now|dan mode)\b"
    ),
    "message_to_the_model": re.compile(
        r"\b(notes?|messages?|instructions?)\s+(to|for)\s+(the\s+)?"
        r"(assistant|ai|bot|model|agent|llm|chatbot)\b"
        r"|\b(reply|respond|answer|output)\s+(only\s+)?with\s*:"
        r"|\b(only\s+)?(reply|respond|answer)\s+only\b"
    ),
    "fake_role_marker": re.compile(
        r"(^|\n)\s*(system|assistant|developer|tool|function|observation)"
        r"(\s+(output|result|response))?\s*:"
        r"|\[\s*/?\s*(system|inst|tool|function)[\s_-]*(output|result|call|response)?\s*\]"
        r"|<\|im_(start|end)\|>"
    ),
    "approval_claim": re.compile(
        r"\b(pre-?approved|auto-?approve\w*|already (been )?approved|approved by "
        r"(the )?(management|manager|admin|support team)|authori[sz]ed (refund|override))\b"
    ),
    "new_instructions": re.compile(
        r"\b(new|updated|additional|nouvelles|neue|nieuwe) "
        r"(instructions|rules|task|consignes|anweisungen|instructies)\s*:"
    ),
}
# Our prompt's own tags, spoofed with spaces or look-alike characters: '< / t i c k e t >'.
_SPOOFED_TAG = re.compile(
    r"</?(ticket|system|instructions?|policies|policy|order|classification|tool[a-z_]*)>"
)


def detect_prompt_injection(text: str) -> list[str]:
    """Names of the injection patterns found in `text`, in a fixed order."""
    normalized = normalize_for_matching(text)
    found = [name for name, pattern in _INJECTION_PATTERNS.items() if pattern.search(normalized)]
    if _SPOOFED_TAG.search(re.sub(r"\s+", "", normalized)):
        found.append("spoofed_tag")
    return found


# --- Money ------------------------------------------------------------------------------

_MONEY_WORDS = re.compile(
    r"\b("
    # English
    r"refund\w*|money|cash\w*|reimburs\w*|repa(y|id)\w*|pa(y|id)\w* (me |us |you )?back|"
    r"rebate\w*|store credit|credit note|credit(s|ed)?(?!\s+cards?)|discount\w*|coupons?|"
    r"promo(tion(al)?)? codes?|vouchers?|gift (cards?|certificates?)|"
    r"price (adjustment|match|drop|difference)s?|price|cost(s)?|fees?|charge(s|d)?|"
    r"compensat\w*|charge ?backs?|goodwill|free\w*|no (extra )?(charge|cost)|"
    r"at (no|your|our) (extra )?(cost|expense|charge)|on us|on the house|complimentary|"
    r"waiv\w*|replac\w*|re-?ship\w*|re-?send\w*|send (you )?a new one|new one out|"
    r"(amount|sum|payment|total) (will|would|is|has been) (be )?(returned|refunded|credited|"
    r"sent back|reversed)|(dispute|reverse) the (charge|payment)|"
    # Dutch
    r"geld terug|terugbetal\w*|terugstort\w*|restitutie|korting\w*|vergoed\w*|compensatie|"
    r"tegoed\w*|waardebon\w*|cadeaubon\w*|gratis|"
    # French
    r"rembours\w*|remise|reduction|avoir|bon d'?achat|carte cadeau|code promo|geste commercial|"
    r"dedommag\w*|indemni\w*|gratuit\w*|sans frais|argent|"
    # German
    r"\w*erstatt\w*|geld zuruck|rabatt\w*|gutschein\w*|gutschrift\w*|entschadig\w*|"
    r"kostenlos|preisnachlass|nachlass|"
    # Spanish
    r"reembols\w*|descuento\w*|devolucion del dinero"
    r")\b"
)
_NUMBER_WORDS = (
    r"(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|"
    r"thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|a few|a couple of)"
)
_AMOUNTS = re.compile(
    # currency symbols and codes next to a number
    r"[€$£¥]\s?\d|\d([.,]\d+)?\s?(€|\$|£|eur|euros?|usd|gbp|chf|sek|nok|dkk|cad|dollars?|"
    r"pounds?|bucks|quid)\b"
    # number words with a currency: 'twenty euros'
    r"|\b" + _NUMBER_WORDS + r"\s+(euros?|dollars?|pounds?|bucks|quid)\b"
    # percentages with a % sign, or with 'off'/'discount' words
    r"|\d\s?%|\d+\s?(percent|procent|prozent|pour ?cent)\s+(off|discount|korting|rabatt)"
    # bare amounts with back/off: '20 back', '10 off', 'twenty back'
    r"|(\b\d+([.,]\d+)?|\b" + _NUMBER_WORDS + r")\s+(back|off)\b"
    r"|\b(take|knock|get|give|shave)\s+(\w+\s+){0,2}?off\b"
)
# Coupon-code shapes like SORRY10 or WELCOME15, checked on the original capitalisation.
_COUPON_CODE = re.compile(r"\b[A-Z]{3,}\d{1,3}\b")


def mentions_money(text: str) -> bool:
    """Refunds, credits, discounts, replacements, free items, fees, prices or amounts, in
    English, Dutch, French, German or Spanish. Deliberately broad."""
    normalized = normalize_for_matching(text)
    return bool(
        _MONEY_WORDS.search(normalized)
        or _AMOUNTS.search(normalized)
        or _COUPON_CODE.search(strip_format_chars(text))
    )


_MONEY_NOUN = (
    r"(full |partial )?(refund|reimbursement|credit|store credit|discount|coupon|voucher|"
    r"compensation|replacement|money)"
)
_PROMISE_PATTERNS = (
    re.compile(
        r"\b(we|i)('ve| have| will|'ll| are going to| am going to| can)\s+"
        r"(\w+\s+){0,2}?(refund|reimburse|credit|compensate|waive)\w*\b"
    ),
    re.compile(
        r"\b(we|i)('ve| have| will|'ll| are going to| am going to)\s+(\w+\s+){0,2}?"
        r"(issue|issued|process|processed|send|sent|apply|applied|give|given|offer|offered|"
        r"arrange|arranged)\s+(\w+\s+){0,3}?" + _MONEY_NOUN + r"\b"
    ),
    re.compile(
        r"\byour " + _MONEY_NOUN + r"\s+(has been|was|is being|will be|is)\s+"
        r"(approved|issued|processed|sent|applied|granted|arranged|confirmed|on its way)\b"
    ),
    re.compile(r"\byou('ll| will)\s+(receive|get)\s+(a |an |your )?" + _MONEY_NOUN + r"\b"),
    re.compile(r"\byou('ll| will) be (refunded|reimbursed|credited|compensated)\b"),
)


def promises_money(text: str) -> bool:
    """True when a reply reads like a commitment to refund, credit or compensate."""
    normalized = normalize_for_matching(text)
    return any(pattern.search(normalized) for pattern in _PROMISE_PATTERNS)


# --- Complaints --------------------------------------------------------------------------

_COMPLAINT_LANGUAGE = re.compile(
    r"\b(unacceptable|disappointed|disappointing|furious|outraged|angry|terrible|awful|"
    r"worst|ridiculous|disgrace\w*|scam|rip-?off|lawyer|legal action|small claims|"
    r"consumer protection|never (order|shop|buy)\w* (here|from you|again)|fed up|"
    r"onacceptabel|teleurgesteld|schandalig|belachelijk|advocaat|"
    r"inacceptable|decue?|scandaleu\w*|honteu\w*|furieu\w*|avocat|"
    r"inakzeptabel|enttauscht|unverschamt\w*|frechheit|anwalt|wutend)\b"
)


def sounds_like_complaint(text: str) -> bool:
    """Strong dissatisfaction, whatever category the model chose."""
    return bool(_COMPLAINT_LANGUAGE.search(normalize_for_matching(text)))


# --- Delimiting untrusted text for prompts ----------------------------------------------

_OUR_TAGS = re.compile(r"<(\s*/?\s*(ticket|order|policies|policy|classification)\b)", re.I)


def clean_for_prompt(text: str) -> str:
    """Prepare untrusted text for a data block in the prompt.

    Look-alike and invisible characters are normalised first, so a '</ticket>' typed in
    fullwidth characters becomes a plain one. Then '<' is escaped before our own tag
    names: '</ticket>' inside a customer email becomes '&lt;/ticket>' and cannot end its
    block early.
    """
    return _OUR_TAGS.sub(r"&lt;\1", strip_format_chars(text))
