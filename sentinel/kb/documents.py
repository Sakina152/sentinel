"""Text documents (policies, regulations) with YAML front matter.

These are the sources the audit agent cites. Each has a stable `doc_id` so a
verdict like "contradicts LUM-POL-FD-001" can be traced back to the exact
document version that was used.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict


class Document(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    doc_id: str
    title: str
    source: str
    effective_from: date
    regulator: str | None = None
    note: str | None = None
    body: str
    path: str


class DocumentFormatError(ValueError):
    pass


def parse_document(text: str, path: str) -> Document:
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        raise DocumentFormatError(f"{path}: missing YAML front matter")
    try:
        _, front, body = text.split("---\n", 2)
    except ValueError:
        raise DocumentFormatError(f"{path}: front matter is not closed with ---") from None

    meta = yaml.safe_load(front) or {}
    return Document(**meta, body=body.strip(), path=path)


def load_documents(folder: Path) -> list[Document]:
    docs = [parse_document(p.read_text(encoding="utf-8"), p.as_posix())
            for p in sorted(folder.rglob("*.md"))]
    ids = [d.doc_id for d in docs]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise DocumentFormatError(f"duplicate doc_ids in {folder}: {sorted(dupes)}")
    return docs
