"""Split markdown policy documents into retrieval chunks. Pure functions, no I/O.

How a document becomes chunks:

1. The H1 is the document title. Every later heading starts a new section, and the
   section remembers its heading path, e.g. "Refund policy > How you get your money back".
2. A section's body is split into blocks: paragraphs, lists and tables (runs of
   non-blank lines).
3. Blocks are packed into chunks of at most `max_chars` characters. Chunks never cross
   a section boundary. A block that is too long on its own is split between sentences.
4. When a section needs more than one chunk, the next chunk starts with the last
   sentence of the previous one (if it is short), so a rule that spans the cut is
   still readable in either chunk.
5. Each chunk's ID is the document slug plus a slug of its section's own heading,
   e.g. 'refund-policy#how-you-get-your-money-back'. IDs do not depend on position,
   so adding or moving a section does not change the IDs of the others.

See docs/adr/0002-rag-design.md for the size and ID choices.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass

# About 150-200 tokens of English: one or two policy rules per chunk.
DEFAULT_MAX_CHARS = 800
# The carried-over sentence is dropped when it is longer than this.
DEFAULT_OVERLAP_CHARS = 200

HEADING_PATH_SEPARATOR = " > "
# Anchor for text before the first subheading (the document's introduction).
INTRO_ANCHOR = "overview"
# Long headings are cut to keep IDs readable in replies and logs.
MAX_ANCHOR_CHARS = 60

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_NON_SLUG_CHARS_RE = re.compile(r"[^a-z0-9]+")
# A sentence ends with . ! or ? after a non-digit (so "1." in a list does not count),
# followed by whitespace and something that can start a sentence.
_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[^\s\d][.!?])\s+(?=[A-Z0-9\"'(\[])")


@dataclass(frozen=True)
class Section:
    heading_path: tuple[str, ...]
    blocks: tuple[str, ...]


@dataclass(frozen=True)
class ParsedDocument:
    title: str
    sections: tuple[Section, ...]


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_slug: str
    doc_title: str
    position: int
    heading_path: str
    content: str

    @property
    def text_for_embedding(self) -> str:
        """The heading path is embedded with the content, so a chunk keeps its context."""
        return f"{self.heading_path}\n\n{self.content}"

    @property
    def content_hash(self) -> str:
        return sha256_hex(self.text_for_embedding)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def slugify(text: str) -> str:
    """'Delayed or late packages' -> 'delayed-or-late-packages'. Accents are dropped."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = _NON_SLUG_CHARS_RE.sub("-", ascii_text.lower()).strip("-")
    return slug[:MAX_ANCHOR_CHARS].rstrip("-")


def section_anchor(section: Section) -> str:
    """Slug of the section's own (deepest) heading, or 'overview' for the intro."""
    if len(section.heading_path) == 1:
        return INTRO_ANCHOR
    return slugify(section.heading_path[-1]) or "section"


def make_chunk_id(doc_slug: str, anchor: str) -> str:
    """Stable, human-readable citation key, e.g. 'refund-policy#how-you-get-your-money-back'."""
    return f"{doc_slug}#{anchor}"


def unique_anchor(base: str, taken: set[str]) -> str:
    """`base` if it is free, else the first free `base-2`, `base-3`, ..."""
    if base not in taken:
        return base
    suffix = 2
    while f"{base}-{suffix}" in taken:
        suffix += 1
    return f"{base}-{suffix}"


def parse_markdown(text: str) -> ParsedDocument:
    """Split a markdown document into its title and sections of blocks."""
    title: str | None = None
    headings: list[tuple[int, str]] = []  # the open headings below the title, outermost first
    sections: list[Section] = []
    blocks: list[str] = []
    block_lines: list[str] = []
    in_code_fence = False

    def end_block() -> None:
        if block_lines:
            blocks.append("\n".join(block_lines))
            block_lines.clear()

    def end_section() -> None:
        end_block()
        if blocks:
            path = (title or "", *(heading for _, heading in headings))
            sections.append(Section(heading_path=path, blocks=tuple(blocks)))
            blocks.clear()

    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if line.lstrip().startswith("```"):
            in_code_fence = not in_code_fence
        heading = None if in_code_fence else _HEADING_RE.match(line)
        if heading:
            end_section()
            level, heading_text = len(heading.group(1)), heading.group(2)
            if level == 1 and title is None:
                title = heading_text
                continue
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, heading_text))
        elif line.strip():
            block_lines.append(line)
        else:
            end_block()
    end_section()

    if title is None:
        raise ValueError("a policy document needs an H1 title ('# Title') before its content")
    return ParsedDocument(title=title, sections=tuple(sections))


def split_sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_BOUNDARY_RE.split(text) if part.strip()]


def split_long_block(block: str, max_chars: int) -> list[str]:
    """Split a block longer than `max_chars` into pieces that fit.

    Multi-line blocks (lists, tables) are split between lines, paragraphs between
    sentences. Only a single sentence longer than `max_chars` is cut between words.
    """
    if len(block) <= max_chars:
        return [block]
    lines = block.split("\n")
    if len(lines) > 1:
        units, separator = lines, "\n"
    else:
        units, separator = split_sentences(block), " "

    pieces: list[str] = []
    current = ""
    for unit in units:
        for part in _split_between_words(unit, max_chars):
            candidate = f"{current}{separator}{part}" if current else part
            if current and len(candidate) > max_chars:
                pieces.append(current)
                current = part
            else:
                current = candidate
    if current:
        pieces.append(current)
    return pieces


def _split_between_words(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    parts: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if current and len(candidate) > max_chars:
            parts.append(current)
            current = word
        else:
            current = candidate
    if current:
        parts.append(current)
    return parts


def overlap_sentence(piece: str, overlap_chars: int) -> str | None:
    """The last sentence of a chunk piece, if it is short enough to repeat."""
    last_line = piece.split("\n")[-1]
    sentences = split_sentences(last_line)
    if not sentences or len(sentences[-1]) > overlap_chars:
        return None
    return sentences[-1]


def pack_blocks(blocks: tuple[str, ...], max_chars: int, overlap_chars: int) -> list[str]:
    """Pack one section's blocks into chunk texts of at most `max_chars` characters.

    Blocks are separated by a blank line. If the overlap sentence and the next piece do
    not fit together, the overlap is dropped, so a chunk only exceeds `max_chars` when
    a single word is longer than that.
    """
    pieces = [piece for block in blocks for piece in split_long_block(block, max_chars)]
    chunks: list[str] = []
    current: list[str] = []
    for piece in pieces:
        if current and len("\n\n".join([*current, piece])) > max_chars:
            chunks.append("\n\n".join(current))
            overlap = overlap_sentence(current[-1], overlap_chars)
            current = [overlap] if overlap else []
            if current and len("\n\n".join([*current, piece])) > max_chars:
                current = []
        current.append(piece)
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def chunk_document(
    doc_slug: str,
    markdown: str,
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> list[Chunk]:
    """Turn one markdown document into chunks with stable, heading-based IDs.

    A section that fits in one chunk gets its heading's slug as the anchor. A section
    split into several chunks, or a heading that repeats within the document, gets
    `-2`, `-3`, ... on the later chunks. `position` only records reading order.
    """
    if not _SLUG_RE.match(doc_slug):
        raise ValueError(f"invalid document slug {doc_slug!r}: use lowercase words and hyphens")
    document = parse_markdown(markdown)
    chunks: list[Chunk] = []
    taken_anchors: set[str] = set()
    for section in document.sections:
        heading_path = HEADING_PATH_SEPARATOR.join(section.heading_path)
        base_anchor = section_anchor(section)
        for content in pack_blocks(section.blocks, max_chars, overlap_chars):
            anchor = unique_anchor(base_anchor, taken_anchors)
            taken_anchors.add(anchor)
            position = len(chunks) + 1
            chunks.append(
                Chunk(
                    chunk_id=make_chunk_id(doc_slug, anchor),
                    doc_slug=doc_slug,
                    doc_title=document.title,
                    position=position,
                    heading_path=heading_path,
                    content=content,
                )
            )
    return chunks
