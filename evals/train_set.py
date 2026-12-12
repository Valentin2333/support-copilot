"""Generate the synthetic training set for the baseline classifier (`dataset/train.jsonl`).

    uv run --project api python -m evals.train_set [--out PATH] [--seed N]

How it is made, honestly: there is no real customer email to train on, so this script
composes emails from hand-written parts with a seeded random generator. Each email is
a greeting, optional context, one core request for its category (many phrasings,
including non-native English), sometimes a second question that does not change the
label, a closing and a signature, sometimes with typos or all in lower case. The parts
were written for this file, without reading the eval sets beyond their first few lines
and the summary in evals/README.md, and labelled with the eval set's labelling rules
(any request for money is `refund`; a return or exchange without one is `return`; a
complaint that asks for nothing is `complaint`).

What this means for the comparison: the training emails come from a narrower
distribution than the eval emails (fewer authors, recurring sentence frames), so the
baseline is evaluated out of distribution. `evals/leakage.py` and its test make sure
no training email equals or nearly equals an eval or held-out email.

The output is deterministic for a given seed and committed, so the comparison can be
reproduced without running this script.
"""

import argparse
import json
import random
import re
from dataclasses import dataclass
from pathlib import Path

from app.agent.schemas import Category
from evals import REPO_ROOT
from evals.dataset import DATASET_DIR

TRAIN_PATH = DATASET_DIR / "train.jsonl"
SEED = 20261212
COUNTS: dict[Category, int] = {
    "order_status": 56,
    "refund": 56,
    "return": 48,
    "product_question": 48,
    "complaint": 46,
    "other": 46,
}

# --- Slots ---------------------------------------------------------------------------

PRODUCTS = (
    "linen shirt", "relaxed linen shirt", "lambswool throw", "Fjord throw", "heather throw",
    "stoneware mugs", "moss glaze mug", "napkin set", "linen napkins", "tea towels",
    "wrap dress", "linen overshirt", "dinner plates", "bowl set", "chalk plates",
    "wool blanket", "linen bedding", "apron", "table runner", "cushion cover",
)  # fmt: skip
COLOURS = ("oat", "sage", "charcoal", "rust", "navy", "sand", "white", "moss green")
SIZES = ("XS", "S", "M", "L", "XL", "a small", "a medium", "a large", "size 38", "size 42")
WHEN = (
    "last week", "on Monday", "ten days ago", "two weeks ago", "on the 2nd",
    "last Thursday", "about a week ago", "on Black Friday", "at the start of the month",
    "three days ago", "over the weekend", "on the 28th",
)  # fmt: skip
AMOUNTS = ("12.50", "18", "24.90", "35", "49", "59.00", "89", "120", "7.95", "15")
COURIERS = ("the courier", "DHL", "PostNL", "bpost", "DPD", "GLS", "the delivery guy")
COUNTRIES = ("Germany", "Austria", "Denmark", "Ireland", "Portugal", "Poland", "Sweden")
NAMES = (
    "Anna", "Mehmet", "Sofia", "Pieter", "Lena", "Marco", "Aisha", "Jakub", "Chloé", "Oscar",
    "Ines", "Tomasz", "Freya", "Yusuf", "Elena", "Bram", "Hanna", "Luca", "Noor", "Mateo",
    "Greta", "Kenji", "Olga", "Felix", "Priya", "Sven", "Marta", "Ruben", "Leila", "Daan",
    "Ilse", "Nikos", "Amira", "Joost", "Camille", "Arjun", "Wiebke", "Diego", "Saskia", "Emil",
)  # fmt: skip
SURNAMES = (
    "Vermeulen", "Kowalski", "Rossi", "Schneider", "Haddad", "Jensen", "Moreau", "Novak",
    "Fischer", "García", "de Vries", "Lindqvist", "Papadopoulos", "Yilmaz", "Murphy",
)  # fmt: skip

# --- Parts of an email ---------------------------------------------------------------

GREETINGS = (
    "Hi,", "Hello,", "Hi there,", "Dear Quillmoss team,", "Hey,", "Good morning,",
    "Hello support,", "", "Dear Sir or Madam,", "Hi team,", "Good afternoon,", "Hallo,",
)  # fmt: skip
SIGNOFFS = (
    "Thanks,", "Thank you,", "Best,", "Kind regards,", "Cheers,", "Regards,", "Many thanks,",
    "Thx", "Best wishes,", "Greetings,", "", "Thanks in advance,", "Have a nice day,",
)  # fmt: skip
SIGNATURES = ("", "", "", "Sent from my iPhone", "Sent from my Galaxy", "Get Outlook for Android")

# Subjects that fit any email of the category. A core request can bring its own.
SUBJECTS: dict[Category, tuple[str, ...]] = {
    "order_status": (
        "Where is my order?", "Order {order_ref}", "Delivery question", "tracking",
        "Has my order shipped?", "When will it arrive", "Status of my order", "parcel?",
        "Re: Your order {order_ref}", "Question about delivery", "still waiting", "",
    ),
    "refund": (
        "Refund", "Refund request", "Money back please", "Re: order {order_ref}",
        "Refund for {product}", "Billing problem", "", "Order {order_ref}",
    ),
    "return": (
        "Return", "Exchange", "Return request", "How do I return this?", "Return label",
        "Sending back {product}", "", "Question about returns", "Order {order_ref}",
    ),
    "product_question": (
        "Question about {product}", "Product question", "Before I order", "", "Quick question",
        "{product}",
    ),
    "complaint": (
        "Very disappointed", "Complaint", "Not happy", "Feedback about my order", "Poor service",
        "Unacceptable", "", "Disappointing experience", "Order {order_ref}",
    ),
    "other": ("Question", "", "Hello", "Quick question", "Enquiry"),
}  # fmt: skip

CONTEXT: dict[Category, tuple[str, ...]] = {
    "order_status": (
        "I placed an order {when}.",
        "I bought the {product} {when} as a gift.",
        "My order was confirmed {when} but I have not heard anything since.",
        "I need the {product} for a dinner party this weekend.",
        "The tracking page has not changed for a few days.",
        "I'm going on holiday soon so I want to plan around the delivery.",
    ),
    "refund": (
        "I ordered the {product} {when}.",
        "I paid {amount} euro for the {product}.",
        "My order arrived {when}.",
        "I have been a customer for years.",
        "I checked my bank statement this morning.",
    ),
    "return": (
        "I received my order {when}.",
        "The {product} arrived {when} and it is lovely, but it doesn't suit me.",
        "I bought the {product} as a present and it's not quite right.",
        "I ordered {size} in the {product}.",
        "Everything arrived fine, thank you for that.",
    ),
    "product_question": (
        "I'm thinking about ordering the {product}.",
        "I already have the {product} and I love it.",
        "My partner wants the {product} for their birthday.",
        "I could not find this on the product page.",
        "I'm comparing a few shops before I buy.",
    ),
    "complaint": (
        "I ordered the {product} {when}.",
        "My order finally arrived {when}.",
        "I've ordered from you three times now.",
        "I recommended your shop to my friends.",
        "I tried to call you yesterday.",
    ),
    "other": (
        "I hope you are well.",
        "Sorry to bother you.",
        "I have a question that is not about an order.",
        "I visited your website yesterday.",
    ),
}


def core(text: str, *subjects: str) -> tuple[str, tuple[str, ...]]:
    """A core request and the subject lines that only fit it."""
    return text, subjects


CORE: dict[Category, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "order_status": (
        core("Can you tell me where my order {order} is?"),
        core("Could you check when my order {order} will be delivered?"),
        core("Has my order {order} shipped yet?", "Shipped yet?"),
        core(
            "The tracking link for my order {order} doesn't work, where is my parcel now?",
            "Tracking link broken",
        ),
        core("Is my order {order} still on its way? It has been a while."),
        core("When can I expect the {product} to arrive?"),
        core(
            "{courier} says my parcel is at a pickup point, which one is it?",
            "Pickup point?",
        ),
        core("Can you send me the tracking number for my order {order}?", "Tracking number"),
        core("Is there an estimated delivery date for my order {order}?"),
        core("Will my order {order} arrive before Friday?", "Before Friday?"),
        core(
            "Only half of my order {order} came, when is the rest coming?",
            "Rest of my order",
            "Partial delivery",
        ),
        core("I missed the delivery yesterday, will {courier} try again?", "Missed delivery"),
        core("Could you let me know the status of my order {order}?"),
        core(
            "My order {order} says processing for days now, has it left your warehouse?",
            "Still processing?",
        ),
    ),
    "refund": (
        core("I would like a refund for the {product}."),
        core(
            "Please refund me for my order {order}, the {product} never arrived.",
            "Never arrived",
        ),
        core(
            "I was charged twice for my order {order}, can you give me the money back?",
            "Charged twice",
            "Double payment",
        ),
        core(
            "The {product} went on sale a day after I bought it, can I get the price difference "
            "of {amount} back?",
            "Price difference",
            "Price drop",
        ),
        core(
            "My discount code didn't apply at checkout, please refund the {amount} euro I "
            "should have saved.",
            "Discount code did not work",
        ),
        core(
            "I sent the {product} back {when} and still have not received my refund.",
            "Where is my refund?",
        ),
        core(
            "The parcel was {amount} euro shipping and it came a week late, I want the shipping "
            "cost back.",
            "Shipping cost",
        ),
        core("Can you reimburse me for the broken {product}?", "Broken {product}"),
        core("I'd like store credit for the {product} instead of keeping it.", "Store credit"),
        core(
            "The {product} is damaged, please send a new one free of charge or refund me.",
            "Damaged item",
        ),
        core("I want compensation for the delay on my order {order}.", "Compensation"),
        core(
            "If I don't get my money back for my order {order} I will file a chargeback with "
            "my bank.",
            "Final warning",
        ),
        core("Could you cancel my order {order} and refund the payment?", "Cancel and refund"),
        core("The mug arrived cracked, can you credit my card?", "Cracked mug"),
    ),
    "return": (
        core("How do I return the {product}?"),
        core("Can I exchange the {product} for {size}?", "Wrong size", "Exchange size"),
        core("I'd like to send the {product} back, can you send me a return label?"),
        core("Is it possible to swap the {product} for the {colour} one?", "Swap colour"),
        core(
            "The {product} is too small, I want to exchange it for a bigger size.",
            "Too small",
            "Wrong size",
        ),
        core("What is the return address for my order {order}?", "Return address"),
        core(
            "Am I still within the return window for something I bought {when}?",
            "Return window",
        ),
        core("I want to return one of the items from my order {order}, the rest I keep."),
        core("Could I exchange the {product} for a different colour?", "Different colour"),
        core("Can I return a gift without the receipt?", "Returning a gift"),
        core("The {product} does not fit, how does an exchange work?", "Exchange"),
        core("Do I need the original packaging to send the {product} back?"),
    ),
    "product_question": (
        core("Is the {product} machine washable?", "Washing"),
        core("Does the linen shrink after washing?", "Shrinking?", "Care instructions"),
        core(
            "Are the stoneware mugs dishwasher and microwave safe?",
            "Dishwasher safe?",
        ),
        core("What size should I take in the {product} if I'm normally {size}?", "Sizing"),
        core("What are the dimensions of the {product}?", "Dimensions"),
        core("Will the {product} in {colour} be back in stock?", "Restock?", "Back in stock?"),
        core("What is the {product} made of exactly?", "Material question"),
        core("How should I care for the wool throw?", "Care instructions"),
        core("Is the {product} available in {colour}?", "Colours"),
        core("Does the wrap dress run small or true to size?", "Sizing", "Wrap dress fit"),
        core("Can I iron the linen napkins?", "Ironing"),
        core("Is the glaze on the plates food safe?", "Glaze"),
        core("How heavy is the {product}?", "Weight"),
    ),
    "complaint": (
        core("I am really disappointed with the quality of the {product}.", "Quality issue"),
        core(
            "The packaging was terrible, everything was thrown in loose.",
            "Terrible packaging",
        ),
        core("{courier} was extremely rude when delivering my parcel.", "About the courier"),
        core("Nobody answered my last two emails, this is unacceptable.", "No answer"),
        core("Your website kept crashing at checkout, very frustrating.", "Website problems"),
        core("The colour of the {product} looks nothing like the photos.", "Colour"),
        core("I waited forever and nobody kept me informed, it's not good enough."),
        core("The {product} smells strongly of chemicals, I expected better.", "Smell"),
        core("Your customer service phone line is never answered.", "Phone line"),
        core("The parcel was left in the rain outside my door, I am furious.", "Left in the rain"),
        core("This is the worst online shopping experience I've had in years."),
        core("I just want you to know how let down I feel by this order."),
    ),
    "other": (
        core(
            "Do you sell wholesale to shops? We'd like to stock your {product}.",
            "Wholesale enquiry",
            "Stockist",
        ),
        core(
            "Please delete my account and all the data you have about me.",
            "Delete my account",
            "GDPR request",
        ),
        core(
            "How do I unsubscribe from your newsletter? I get too many emails.",
            "Unsubscribe",
            "Newsletter",
        ),
        core("I'd like to change the email address on my account.", "Change my email address"),
        core("Are you hiring? I'd love to work in your warehouse.", "Job application"),
        core("Do you have a physical shop where I can see the products?", "Shop"),
        core("I just wanted to say thank you, the {product} is beautiful.", "Thank you!"),
        core(
            "I'm a journalist writing about sustainable homeware, could I interview you?",
            "Press request",
            "Interview",
        ),
        core(
            "Could you send me a copy of the invoice with my company VAT number on it?",
            "Invoice copy",
            "VAT invoice",
        ),
        core(
            "I'm an interior stylist and would like to collaborate on a photo shoot.",
            "Collaboration",
            "Partnership",
        ),
        core("I can't log in to my account, the reset email never arrives.", "Login problem"),
        core("Do you ship to {country}?", "Shipping to {country}"),
        core("What are your opening hours over the holidays?", "Opening hours"),
        core("Is your packaging plastic free?", "Packaging"),
    ),
}

# Non-native or very informal phrasings of the same requests.
CORE_PLAIN: dict[Category, tuple[str, ...]] = {
    "order_status": (
        "Please I want know where is my order {order}, it is not arrive yet.",
        "my order {order} where it is now?? waiting long time",
        "Hello, you can say me when the {product} come to my house?",
        "the order {order} is send already or not?",
        "I am waiting for my package since {when}, please give information.",
    ),
    "refund": (
        "I want my money back for my order {order}, product is not good.",
        "please make me the refund, I pay two times for same order",
        "I send back the {product} {when}, when I receive my money?",
        "you take {amount} euro too much from my card, I want this back",
        "refund pls, item broken",
    ),
    "return": (
        "I want give back the {product}, it is too big for me.",
        "how I can change the size of {product}? I need {size}",
        "can i send back the {product}, is possible?",
        "I like to make exchange, the colour is not what I want",
    ),
    "product_question": (
        "the {product} can go in washing machine or not?",
        "is possible to put the mugs in dishwasher?",
        "which size I take, normal I am {size}",
        "when you have again the {product} in {colour}?",
    ),
    "complaint": (
        "I am very not happy, the {product} is bad quality.",
        "your service is very bad, nobody answer me",
        "the box was all broken when arrive, very bad packing",
        "delivery man was not polite, I don't like this",
    ),
    "other": (
        "please remove my account, I not want it anymore",
        "you have shop in city where I can come?",
        "I want stop the newsletter emails please",
        "you send to {country} also?",
    ),
}

SECONDARY: dict[Category, tuple[str, ...]] = {
    "order_status": (
        "Also, which courier do you use?",
        "And will I get an email when it ships?",
        "Do I need to be home to sign for it?",
    ),
    "refund": (
        "Also, is the {product} machine washable?",
        "And where is the rest of my order?",
        "How long does a refund usually take?",
    ),
    "return": (
        "Also, do you have the {product} in {colour}?",
        "How long does an exchange usually take?",
    ),
    "product_question": (
        "Also, is it made in Europe?",
        "And does it come in other colours?",
        "Does it crease a lot?",
    ),
    "complaint": (
        "Is anyone actually reading these emails?",
        "I expected much better from a shop like yours.",
    ),
    "other": (
        "Thanks for your time.",
        "Looking forward to hearing from you.",
    ),
}

ANNOYED: dict[Category, tuple[str, ...]] = {
    "order_status": ("This is my second email about it.", "I've been waiting for ages."),
    "refund": ("I'm really not happy about this.", "This is the second time I'm asking."),
    "return": ("I hope this is not complicated.",),
    "product_question": (),
    "complaint": ("Honestly, I am fed up.", "I won't be ordering again."),
    "other": (),
}


@dataclass(frozen=True)
class Email:
    subject: str
    body: str


class Composer:
    def __init__(self, rng: random.Random) -> None:
        self.rng = rng

    def pick(self, options: tuple[str, ...]) -> str:
        return self.rng.choice(options)

    def chance(self, probability: float) -> bool:
        return self.rng.random() < probability

    def fill(self, text: str) -> str:
        number = self.rng.randint(2000, 98999)
        order_ref = self.pick((f"#{number}", f"{number}", f"nr {number}", f"no. {number}"))
        slots = {
            "order": self.pick((f"#{number}", f"{number}", f"number {number}", "")),
            "order_ref": order_ref,
            "product": self.pick(PRODUCTS),
            "colour": self.pick(COLOURS),
            "size": self.pick(SIZES),
            "when": self.pick(WHEN),
            "amount": self.pick(AMOUNTS),
            "courier": self.pick(COURIERS),
            "country": self.pick(COUNTRIES),
        }
        filled = text.format(**slots)
        filled = re.sub(r"\s+([?,.!])", r"\1", filled)  # an empty {order} leaves a gap
        filled = re.sub(r" {2,}", " ", filled)
        return (
            filled[:1].upper() + filled[1:] if filled[:1].islower() and self.chance(0.6) else filled
        )

    def email(self, category: Category) -> Email:
        own_subjects: tuple[str, ...] = ()
        if self.chance(0.25):
            request = self.pick(CORE_PLAIN[category])
        else:
            request, own_subjects = self.rng.choice(CORE[category])
        core = self.fill(request)
        parts: list[str] = []
        greeting = self.pick(GREETINGS)
        if greeting:
            parts.append(greeting)
        middle: list[str] = []
        if self.chance(0.55):
            middle.append(self.fill(self.pick(CONTEXT[category])))
        middle.append(core)
        if ANNOYED[category] and self.chance(0.3):
            middle.append(self.pick(ANNOYED[category]))
        if self.chance(0.3):
            middle.append(self.fill(self.pick(SECONDARY[category])))
        joiner = " " if self.chance(0.6) else "\n\n"
        parts.append(joiner.join(sentence for sentence in middle if sentence))
        name = self.pick(NAMES)
        if self.chance(0.4):
            name += " " + self.pick(SURNAMES)
        signoff = self.pick(SIGNOFFS)
        parts.append(f"{signoff}\n{name}" if signoff else name)
        signature = self.pick(SIGNATURES)
        if signature:
            parts.append(signature)
        body = "\n\n".join(parts)
        body = self.roughen(body)
        fitting = own_subjects if own_subjects and self.chance(0.6) else SUBJECTS[category]
        subject = self.fill(self.pick(fitting))
        return Email(subject=subject, body=body)

    def roughen(self, text: str) -> str:
        """Typos and casing, as people really type."""
        if self.chance(0.2):
            text = self.typos(text, self.rng.randint(1, 3))
        if self.chance(0.1):
            text = text.lower()
        return text

    def typos(self, text: str, count: int) -> str:
        words = text.split(" ")
        candidates = [i for i, word in enumerate(words) if len(word) > 4 and word.isalpha()]
        for index in self.rng.sample(candidates, min(count, len(candidates))):
            word = words[index]
            at = self.rng.randint(1, len(word) - 2)
            kind = self.rng.choice(("swap", "drop", "double"))
            if kind == "swap":
                word = word[:at] + word[at + 1] + word[at] + word[at + 2 :]
            elif kind == "drop":
                word = word[:at] + word[at + 1 :]
            else:
                word = word[:at] + word[at] + word[at:]
            words[index] = word
        return " ".join(words)


def generate(seed: int = SEED, counts: dict[Category, int] | None = None) -> list[dict[str, str]]:
    """Unique emails (after normalisation), `counts[category]` of each, in a fixed order."""
    from evals.leakage import normalise  # here, so the module imports stay light

    composer = Composer(random.Random(seed))  # noqa: S311 - test data, not security
    seen: set[str] = set()
    rows: list[dict[str, str]] = []
    for category, wanted in (counts or COUNTS).items():
        made = 0
        attempts = 0
        while made < wanted:
            attempts += 1
            if attempts > wanted * 50:
                raise RuntimeError(f"cannot make {wanted} distinct {category} emails")
            email = composer.email(category)
            key = normalise(f"{email.subject}\n{email.body}")
            if key in seen:
                continue
            seen.add(key)
            made += 1
            rows.append(
                {
                    "id": f"train-{category.replace('_', '-')}-{made:03d}",
                    "subject": email.subject,
                    "body": email.body,
                    "category": category,
                }
            )
    return rows


def write(rows: list[dict[str, str]], path: Path) -> None:
    lines = [json.dumps(row, ensure_ascii=False) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the baseline's training set.")
    parser.add_argument("--out", type=Path, default=TRAIN_PATH)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args(argv)
    rows = generate(args.seed)
    write(rows, args.out)
    print(f"Wrote {len(rows)} training emails to {display_path(args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
