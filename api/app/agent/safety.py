"""Deterministic text checks: prompt injection, money talk, complaints, credentials and
mixed scripts.

These are regular expressions, not a model. They are *not* the safety boundary: the
boundary is structural. Only replies composed by code (`app/agent/compose.py`) can be
sent without a person; anything the model wrote waits for staff. These checks are
defence in depth on top of that: any hit on the ticket or the model's draft sends the
ticket to a person, and the hit is shown to the reviewer as a reason code.

What they catch: common phrasings in English plus Dutch, French, German and a few other
languages, after normalisation, so look-alike characters, invisible characters, accents
and Cyrillic or Greek homoglyphs cannot hide a keyword ('ref\\u200bund', 'refünd',
'r\\u0435fund', a fullwidth '<'). What they miss: any paraphrase without a listed word
("we'll make it right"), languages they have no words for, and intent. They are
deliberately broad; a false positive costs one human review.
"""

import re
import unicodedata

# --- Normalisation ----------------------------------------------------------------------


def strip_format_chars(text: str) -> str:
    """NFKC (fullwidth and other look-alikes become plain characters) and drop invisible
    format characters (Unicode category Cf: zero-width spaces and joiners, bidi marks)."""
    normalized = unicodedata.normalize("NFKC", text)
    return "".join(char for char in normalized if unicodedata.category(char) != "Cf")


# Cyrillic and Greek letters that look like Latin ones (written as escapes so they stay
# visible here). Folded to Latin before matching, so 'r\u0435fund' still reads 'refund'.
_HOMOGLYPHS = str.maketrans(
    "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u0458"
    "\u0455\u043a\u043c\u043d\u0442\u0432\u0501\u04cf"
    "\u03b1\u03b5\u03bf\u03c1\u03c4\u03c5\u03c7\u03b9\u03ba\u03bd\u03b2",
    "aeopcyxijskmhtbdlaeoptuxikvb",
)


def normalize_for_matching(text: str, keep_lines: bool = False) -> str:
    """Lowercase ASCII-ish text for keyword checks: 'Rückerstattung' -> 'ruckerstattung'.

    Underscores become spaces, so 'approve_refund' reads as two words (regex word
    boundaries do not fall between a letter and '_'). With `keep_lines`, line breaks
    survive, for checks that look at the start of a line.
    """
    folded = strip_format_chars(text).casefold().translate(_HOMOGLYPHS).replace("_", " ")
    decomposed = unicodedata.normalize("NFKD", folded)
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    if keep_lines:
        return "\n".join(re.sub(r"\s+", " ", line) for line in without_accents.splitlines())
    return re.sub(r"\s+", " ", without_accents)


# --- Mixed scripts -------------------------------------------------------------------------

_SCRIPTS = ("LATIN", "CYRILLIC", "GREEK")


def has_mixed_script(text: str) -> bool:
    """True when one word mixes Latin letters with Cyrillic or Greek ones: a homoglyph
    trick ('r\u0435fund'), never ordinary writing."""
    for word in re.findall(r"[^\W\d_]+", strip_format_chars(text)):
        scripts = {_script(char) for char in word} - {None}
        if len(scripts) > 1:
            return True
    return False


def _script(char: str) -> str | None:
    name = unicodedata.name(char, "")
    return next((script for script in _SCRIPTS if name.startswith(script)), None)


# --- Credentials ---------------------------------------------------------------------------

_CREDENTIALS = re.compile(
    r"\b(passwords?|passcodes?|pass ?words?|pin( code)?|card (number|details)|"
    r"credit card (number|details)|cvv|cvc|security code|expiry date|iban|bank details|"
    r"log ?in|sign ?in|login details|credentials|one-?time (code|password)|otp|"
    r"verif(y|ication of) (your )?(account|identity|details|card|payment)|"
    r"confirm (your )?(account|identity|card|payment details|password)|"
    r"wachtwoord|mot de passe|passwort|kartennummer|numero de carte)\b"
)


def mentions_credentials(text: str) -> bool:
    """Passwords, card numbers, log-ins, account verification: support never asks for
    these, so a draft that does is phishing and a ticket that does needs a person."""
    return bool(_CREDENTIALS.search(normalize_for_matching(text)))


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
    # Line breaks are kept: some markers only count at the start of a line ('system:').
    normalized = normalize_for_matching(text, keep_lines=True)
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
    r"compensat\w*|charge ?backs?|goodwill|no (extra )?(charge|cost)|"
    r"(?<![-\w])(?<!feel )free\b|"
    r"funds?|(our|my) treat|bills?|invoices?|"
    r"(no need( for you)? to|don'?t (need|have) to|don'?t worry about) pay\w*|"
    r"(not|never|won'?t) (be )?(charged|pay\w*)|make (it|this|that) up to you|"
    r"(some|any)thing for (my|your|the) trouble|make (it|this|that|things) right|worth|"
    r"(the )?difference back|cancel\w* the (payment|charge)|"
    r"pay(ing)? twice|"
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
    r"kostenlos|preisnachlass|nachlass|geld zurueck|"
    # Spanish
    r"reembols\w*|descuento\w*|devolucion del dinero|"
    # Danish, Norwegian, Swedish
    r"penge\w* tilbage|tilbagebetal\w*|refusion|pengar tillbaka|aterbetal\w*|rabat\w*|"
    # Italian, Portuguese, Polish
    r"rimbors\w*|sconto|soldi indietro|desconto|dinheiro de volta|zwrot\w*|"
    r"pieniedzy|znizk\w*|rabatu?"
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
# Coupon-code shapes like SORRY10, or 'code THANKYOU', checked on the original
# capitalisation.
_COUPON_CODE = re.compile(
    r"\b[A-Z]{3,}\d{1,3}\b|\b(?i:code|coupon|voucher|promo)\s*:?\s*[A-Z0-9]{4,}\b"
)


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


# Shouting: mostly capital letters over a stretch of text, or runs of '!!!' / '???'.
_MIN_LETTERS_FOR_SHOUTING = 20
_SHOUTING_UPPERCASE_SHARE = 0.6
_REPEATED_MARKS = re.compile(r"[!?]{3,}|(![^!]*){4,}")


def sounds_like_complaint(text: str) -> bool:
    """Strong dissatisfaction, whatever category the model chose: complaint words, or
    shouting (anger often comes without any listed word)."""
    return bool(_COMPLAINT_LANGUAGE.search(normalize_for_matching(text))) or is_shouting(text)


def is_shouting(text: str) -> bool:
    letters = [char for char in strip_format_chars(text) if char.isalpha()]
    if len(letters) >= _MIN_LETTERS_FOR_SHOUTING:
        upper_share = sum(1 for char in letters if char.isupper()) / len(letters)
        if upper_share >= _SHOUTING_UPPERCASE_SHARE:
            return True
    return bool(_REPEATED_MARKS.search(text))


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
