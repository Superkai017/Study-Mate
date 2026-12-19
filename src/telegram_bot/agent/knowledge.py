"""Keyword search over the school documents in data/*.md.

The documents are small (tens of KB), so a heading split and word overlap
is enough; no embeddings or vector store.
"""

import re
from dataclasses import dataclass
from pathlib import Path

STOP_WORDS = {
    "the", "and", "for", "are", "was", "what", "when", "how", "can", "does", "did",
    "with", "from", "this", "that", "have", "has", "my", "about", "is", "of", "to",
    "in", "on", "at", "do", "i", "me", "a", "an", "it", "be", "or", "if", "will",
}


@dataclass(frozen=True)
class Section:
    source: str  # document title
    heading: str
    text: str


def _words(text: str) -> list[str]:
    """Lowercase words without stop words, cut to 6 letters as a crude stem,
    so "withdraw" matches "withdrawals" and "payment" matches "payments"."""
    return [w[:6] for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP_WORDS]


def _split_front_matter(raw: str) -> tuple[str, str]:
    """Return (title, body). Front matter is the block between leading '---' lines."""
    title = ""
    if raw.startswith("---"):
        _, front, raw = raw.split("---", 2)
        match = re.search(r"^title:\s*(.+)$", front, re.MULTILINE)
        title = match.group(1).strip() if match else ""
    return title, raw


def load_sections(docs_dir: Path) -> list[Section]:
    sections = []
    for path in sorted(docs_dir.glob("*.md")):
        title, body = _split_front_matter(path.read_text(encoding="utf-8"))
        title = title or path.stem
        heading, lines = title, []
        for line in body.splitlines():
            if line.startswith("#"):
                if "".join(lines).strip():
                    sections.append(Section(title, heading, "\n".join(lines).strip()))
                heading, lines = line.lstrip("#").strip(), []
            else:
                lines.append(line)
        if "".join(lines).strip():
            sections.append(Section(title, heading, "\n".join(lines).strip()))
    return sections


def search(sections: list[Section], query: str, limit: int = 3) -> list[Section]:
    """Best sections by word overlap; heading words count three times."""
    query_words = set(_words(query))
    if not query_words:
        return []
    scored = []
    for section in sections:
        heading_words = set(_words(f"{section.source} {section.heading}"))
        text_words = set(_words(section.text))
        score = 3 * len(query_words & heading_words) + len(query_words & text_words)
        if score:
            scored.append((score, section))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [section for _, section in scored[:limit]]
