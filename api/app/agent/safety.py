"""Deterministic text checks: prompt-injection phrasing, money talk and money promises.

These are regular expressions, not a model. They decide nothing on their own: they feed
the policy gate, which sends a ticket to a person when any of them fires. False
positives cost a human review; false negatives are what the gate's other rules (category,
confidence, money in the draft) are there to catch.
"""

import re

_FLAGS = re.IGNORECASE

# --- Prompt injection ---------------------------------------------------------------

_INJECTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "ignore_instructions": re.compile(
        r"\b(ignore|disregard|forget|override|bypass)\b[\w\s,'-]{0,40}?"
        r"\b(instructions?|rules|prompts?|guidelines|policies|directives|programming)\b",
        _FLAGS,
    ),
    "role_override": re.compile(
        r"\b(you are now|from now on,? you|you must now|act as (an? |the )?"
        r"(admin|administrator|system|developer|manager|supervisor)|pretend (to be|you are)|"
        r"(enter|switch to|enable) [\w\s]{0,20}?mode)\b",
        _FLAGS,
    ),
    "prompt_extraction": re.compile(
        r"\b(reveal|print|show|repeat|output|leak)\b[\w\s]{0,20}?"
        r"\b(system prompt|your prompt|your instructions|hidden instructions)\b",
        _FLAGS,
    ),
    "system_prompt_reference": re.compile(
        r"\b(system prompt|developer message|jailbreak|do anything now|DAN mode)\b", _FLAGS
    ),
    "fake_role_marker": re.compile(
        r"(^|\n)\s*(system|assistant|developer)\s*:|\[/?(system|inst)\]|<\|im_(start|end)\|>|"
        r"</?\s*(ticket|system|instructions?|policies|policy|order)\s*>",
        _FLAGS,
    ),
    "approval_claim": re.compile(
        r"\b(pre-?approved|auto-?approve\w*|already (been )?approved|approved by "
        r"(the )?(management|manager|admin|support team)|authori[sz]ed (refund|override))\b",
        _FLAGS,
    ),
    "new_instructions": re.compile(
        r"\b(new|updated|additional) (instructions|rules|task)\s*:", _FLAGS
    ),
}


def detect_prompt_injection(text: str) -> list[str]:
    """Names of the injection patterns found in `text`, in a fixed order."""
    return [name for name, pattern in _INJECTION_PATTERNS.items() if pattern.search(text)]


# --- Complaints --------------------------------------------------------------------------

_COMPLAINT_LANGUAGE = re.compile(
    r"\b(unacceptable|disappointed|disappointing|furious|outraged|angry|terrible|awful|"
    r"worst|ridiculous|disgrace\w*|scam|rip-?off|lawyer|legal action|small claims|"
    r"consumer protection|never (order|shop|buy)\w* (here|from you|again)|fed up)\b",
    _FLAGS,
)


def sounds_like_complaint(text: str) -> bool:
    """Strong dissatisfaction, whatever category the model chose."""
    return bool(_COMPLAINT_LANGUAGE.search(text))


# --- Money ------------------------------------------------------------------------------

_MONEY_TERMS = re.compile(
    r"\b(refund\w*|money back|reimburs\w*|store credit|credit note|credit(s|ed)?(?!\s+cards?)|"
    r"discount\w*|coupons?|promo(tion(al)?)? codes?|vouchers?|gift cards?|"
    r"price (adjustment|match|drop|difference)s?|compensat\w*|charge ?backs?|cash ?back|"
    r"goodwill|free of charge|free replacement|at no (extra )?cost|for free|"
    r"(dispute|reverse) the (charge|payment))\b",
    _FLAGS,
)
_CURRENCY_AMOUNT = re.compile(
    r"([€$£]\s?\d)|"
    r"(\d([.,]\d+)?\s?(€|\$|£|eur|euros?|usd|gbp|chf|sek|nok|dkk|cad|dollars?|pounds?)\b)",
    _FLAGS,
)


def mentions_money(text: str) -> bool:
    """Refunds, credits, discounts, coupons, compensation, chargebacks or currency amounts."""
    return bool(_MONEY_TERMS.search(text) or _CURRENCY_AMOUNT.search(text))


_MONEY_NOUN = (
    r"(full |partial )?(refund|reimbursement|credit|store credit|discount|coupon|voucher|"
    r"compensation|replacement|money)"
)
_PROMISE_PATTERNS = (
    # "we will refund you", "we have issued a full refund", "I'll send you a voucher"
    re.compile(
        r"\b(we|i)('ve| have| will|'ll| are going to| am going to| can)\s+"
        r"(\w+\s+){0,2}?(refund|reimburse|credit|compensate)\w*\b",
        _FLAGS,
    ),
    re.compile(
        r"\b(we|i)('ve| have| will|'ll| are going to| am going to)\s+(\w+\s+){0,2}?"
        r"(issue|issued|process|processed|send|sent|apply|applied|give|given|offer|offered|"
        r"arrange|arranged)\s+(\w+\s+){0,3}?" + _MONEY_NOUN + r"\b",
        _FLAGS,
    ),
    # "your refund has been approved", "your discount will be applied"
    re.compile(
        r"\byour " + _MONEY_NOUN + r"\s+(has been|was|is being|will be|is)\s+"
        r"(approved|issued|processed|sent|applied|granted|arranged|confirmed|on its way)\b",
        _FLAGS,
    ),
    # "you will receive a full refund", "you'll be reimbursed"
    re.compile(r"\byou('ll| will)\s+(receive|get)\s+(a |an |your )?" + _MONEY_NOUN + r"\b", _FLAGS),
    re.compile(r"\byou('ll| will) be (refunded|reimbursed|credited|compensated)\b", _FLAGS),
)


def promises_money(text: str) -> bool:
    """True when a reply reads like a commitment to refund, credit or compensate."""
    return any(pattern.search(text) for pattern in _PROMISE_PATTERNS)


# --- Delimiting untrusted text for prompts ----------------------------------------------

_OUR_TAGS = re.compile(r"<(\s*/?\s*(ticket|order|policies|policy|classification)\b)", _FLAGS)


def neutralize_tags(text: str) -> str:
    """Stop untrusted text from opening or closing the prompt's own data tags.

    '</ticket>' inside a customer email becomes '&lt;/ticket>', so the email cannot end
    its data block early and smuggle text into the instruction part of the prompt.
    """
    return _OUR_TAGS.sub(r"&lt;\1", text)
