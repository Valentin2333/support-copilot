"""Unit tests for markdown chunking. Pure functions, no database."""

import re

import pytest

from app.rag.chunking import (
    DEFAULT_MAX_CHARS,
    chunk_document,
    make_chunk_id,
    pack_blocks,
    parse_markdown,
    slugify,
    split_long_block,
    split_sentences,
)
from app.rag.ingest import SEED_DIR, load_documents

SAMPLE = """# Refund policy

Intro paragraph about refunds.

## When you can get a refund

You can ask within 30 days.

- unused;
- with tags.

### Exceptions

Gift cards cannot be refunded.

## How you get your money back

We refund the original payment method.
"""


def test_parse_markdown_keeps_heading_paths() -> None:
    document = parse_markdown(SAMPLE)

    assert document.title == "Refund policy"
    assert [section.heading_path for section in document.sections] == [
        ("Refund policy",),
        ("Refund policy", "When you can get a refund"),
        ("Refund policy", "When you can get a refund", "Exceptions"),
        ("Refund policy", "How you get your money back"),
    ]
    assert document.sections[1].blocks == ("You can ask within 30 days.", "- unused;\n- with tags.")


def test_a_shallower_heading_closes_deeper_ones() -> None:
    sections = parse_markdown(SAMPLE).sections

    assert sections[3].heading_path == ("Refund policy", "How you get your money back")


def test_headings_inside_code_fences_are_content() -> None:
    document = parse_markdown("# Title\n\n```\n# not a heading\n```\n")

    assert len(document.sections) == 1
    assert "# not a heading" in document.sections[0].blocks[0]


def test_document_without_title_is_rejected() -> None:
    with pytest.raises(ValueError, match="H1 title"):
        parse_markdown("## Only a subheading\n\nText.")


def ids_by_content(markdown: str, max_chars: int = DEFAULT_MAX_CHARS) -> dict[str, str]:
    return {
        chunk.content: chunk.chunk_id
        for chunk in chunk_document("refund-policy", markdown, max_chars=max_chars)
    }


def test_chunk_ids_come_from_headings() -> None:
    chunks = chunk_document("refund-policy", SAMPLE)

    assert [chunk.chunk_id for chunk in chunks] == [
        "refund-policy#overview",
        "refund-policy#when-you-can-get-a-refund",
        "refund-policy#exceptions",
        "refund-policy#how-you-get-your-money-back",
    ]
    assert [chunk.position for chunk in chunks] == [1, 2, 3, 4]
    assert chunk_document("refund-policy", SAMPLE) == chunks
    assert make_chunk_id("faq", "sizing") == "faq#sizing"


def test_inserting_a_section_does_not_change_other_ids() -> None:
    inserted = SAMPLE.replace(
        "## When you can get a refund",
        "## A brand new first section\n\nNew rules.\n\n## When you can get a refund",
    )
    before = ids_by_content(SAMPLE)
    after = ids_by_content(inserted)

    assert after["New rules."] == "refund-policy#a-brand-new-first-section"
    assert {content: after[content] for content in before} == before


def test_split_section_gets_numbered_suffixes() -> None:
    sentences = " ".join(f"Rule number {index} applies to every order." for index in range(6))
    chunks = chunk_document("doc", f"# Doc\n\n## Eligibility\n\n{sentences}", max_chars=100)

    assert len(chunks) > 2
    assert [chunk.chunk_id for chunk in chunks[:3]] == [
        "doc#eligibility",
        "doc#eligibility-2",
        "doc#eligibility-3",
    ]


def test_repeated_headings_get_numbered_suffixes() -> None:
    markdown = "# Doc\n\n## Linen\n\n### Care\n\nWash cool.\n\n## Wool\n\n### Care\n\nAir it.\n"
    chunk_ids = [chunk.chunk_id for chunk in chunk_document("faq", markdown)]

    assert chunk_ids == ["faq#care", "faq#care-2"]


def test_slugify_makes_readable_anchors() -> None:
    assert slugify("Delayed or late packages") == "delayed-or-late-packages"
    assert slugify("Will linen shrink?") == "will-linen-shrink"
    assert slugify("Crème & café: 100% wool") == "creme-cafe-100-wool"
    assert len(slugify("word " * 40)) <= 60
    assert not slugify("word " * 40).endswith("-")


def test_chunk_carries_heading_path_into_embedding_text() -> None:
    chunk = chunk_document("refund-policy", SAMPLE)[2]

    assert chunk.heading_path == "Refund policy > When you can get a refund > Exceptions"
    assert chunk.text_for_embedding.startswith(chunk.heading_path + "\n\n")
    assert chunk.content == "Gift cards cannot be refunded."


def test_content_hash_changes_when_heading_changes() -> None:
    original = chunk_document("doc", "# Doc\n\n## A\n\nSame text.")[0]
    renamed = chunk_document("doc", "# Doc\n\n## B\n\nSame text.")[0]

    assert original.content == renamed.content
    assert original.content_hash != renamed.content_hash


def test_invalid_slug_is_rejected() -> None:
    with pytest.raises(ValueError, match="slug"):
        chunk_document("Refund Policy", SAMPLE)


def test_split_sentences_ignores_list_numbers() -> None:
    assert split_sentences("1. Go to the page. Then pay! Done? Yes.") == [
        "1. Go to the page.",
        "Then pay!",
        "Done?",
        "Yes.",
    ]


def test_long_paragraph_is_split_between_sentences() -> None:
    sentences = [f"Sentence number {index} explains one rule." for index in range(10)]
    pieces = split_long_block(" ".join(sentences), max_chars=100)

    assert all(len(piece) <= 100 for piece in pieces)
    assert " ".join(pieces) == " ".join(sentences)
    assert all(piece.endswith(".") for piece in pieces)


def test_long_list_is_split_between_lines() -> None:
    items = [f"- item {index} with some words" for index in range(10)]
    pieces = split_long_block("\n".join(items), max_chars=80)

    assert all(len(piece) <= 80 for piece in pieces)
    assert "\n".join(pieces).split("\n") == items


def test_single_overlong_sentence_is_split_between_words() -> None:
    pieces = split_long_block("word " * 50, max_chars=40)

    assert all(len(piece) <= 40 for piece in pieces)
    assert " ".join(pieces).split() == ["word"] * 50


def test_packing_respects_the_limit_and_overlaps_one_sentence() -> None:
    blocks = (
        "First paragraph has some words. It ends with a short sentence.",
        "Second paragraph is here. It also ends briefly.",
        "Third paragraph closes the section.",
    )
    chunks = pack_blocks(blocks, max_chars=120, overlap_chars=60)

    assert len(chunks) > 1
    assert all(len(chunk) <= 120 for chunk in chunks)
    # Each new chunk starts with the last sentence of the previous one.
    assert chunks[1].startswith("It also ends briefly.\n\nThird paragraph")


def test_packing_skips_overlap_longer_than_overlap_chars() -> None:
    blocks = ("A" * 50 + " ends here.", "B" * 50 + " ends here.")
    chunks = pack_blocks(blocks, max_chars=70, overlap_chars=10)

    assert chunks == ["A" * 50 + " ends here.", "B" * 50 + " ends here."]


def test_packing_drops_overlap_that_would_not_fit() -> None:
    blocks = ("Intro. Short end.", "X" * 65)
    chunks = pack_blocks(blocks, max_chars=70, overlap_chars=20)

    assert chunks == ["Intro. Short end.", "X" * 65]


def test_seed_corpus_chunks_cleanly() -> None:
    documents = load_documents(SEED_DIR)
    chunks = [chunk for document in documents for chunk in document.chunks]
    chunk_ids = [chunk.chunk_id for chunk in chunks]

    assert 8 <= len(documents) <= 10
    assert len(chunk_ids) == len(set(chunk_ids))
    assert all(0 < len(chunk.content) <= DEFAULT_MAX_CHARS for chunk in chunks)
    assert {document.slug for document in documents} >= {"refund-policy", "shipping-and-delivery"}


# Words that mean money or goods leaving the store, and the wording that must go with them.
MONEY_WORDS = re.compile(
    r"refund|credit|replac|discount|price adjustment|money back|compensat|reimburs|goodwill"
    r"|no cost|free of charge|free repair",
    re.IGNORECASE,
)
APPROVAL_WORDS = re.compile(r"approv", re.IGNORECASE)


def test_every_money_chunk_says_a_person_approves_it() -> None:
    """Each chunk is retrieved on its own, so each one must carry the approval rule.

    A chunk that says "we refund the full amount" with no approval wording would let
    the agent quote a promise the store never makes without staff review.
    """
    chunks = [chunk for document in load_documents(SEED_DIR) for chunk in document.chunks]
    money_chunks = [chunk for chunk in chunks if MONEY_WORDS.search(chunk.content)]
    missing = [chunk.chunk_id for chunk in money_chunks if not APPROVAL_WORDS.search(chunk.content)]

    assert len(money_chunks) >= 20
    assert missing == []
