"""Load the evaluation set and prove its labels are right.

The eval set is only worth something if its labels are correct, so loading it
runs every check we can do by code. All problems are collected and reported
together, so a broken dataset can be fixed in one pass:

1. Each item matches the schema (`sentinel.eval.schema`).
2. Ids are unique; the same question is not repeated on the same date.
3. Every numeric fact is recomputed from the KB version in force on `as_of`,
   and both the value and the source document id must match.
4. Every text fact appears in its source document, which must be in force on `as_of`.
5. A forbidden string must not also be a required fact (a contradictory label).
6. Leakage guard: no question copies or closely paraphrases a router
   example or router eval question (`data/routing/`).
7. Split: about 25% dev per category, and items in one group share a split.

File layout: data/eval/<category>.yaml with a top-level `items:` list.
The file's `category:` key is the default for its items.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable

from pydantic import ValidationError

from sentinel.eval.facts import FactError, check_quote, resolve
from sentinel.eval.schema import Category, EvalItem
from sentinel.kb import InstitutionData
from sentinel.kb.documents import Document
from sentinel.kb.loader import read_yaml

DEV_FRACTION = 0.25
LEAK_JACCARD = 0.7  # word-overlap above this counts as a paraphrase of a router question


class EvalDataError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(f"{len(problems)} problem(s) in the eval set:\n- " + "\n- ".join(problems))


# ------------------------------------------------------------------ parsing

def parse_items(folder: Path) -> list[EvalItem]:
    """Read every data/eval/*.yaml file into EvalItems (schema checks only)."""
    items: list[EvalItem] = []
    problems: list[str] = []
    files = sorted(folder.glob("*.yaml"))
    if not files:
        raise EvalDataError([f"no eval files in {folder}"])
    for path in files:
        data = read_yaml(path)  # Decimal-safe: 7.50 stays exactly 7.50
        default_category = data.get("category")
        raw_items = data.get("items")
        if not isinstance(raw_items, list):
            problems.append(f"{path.name}: needs an `items:` list")
            continue
        for n, raw in enumerate(raw_items, 1):
            if not isinstance(raw, dict):
                problems.append(f"{path.name} item {n}: not a mapping")
                continue
            raw = {"category": default_category, **raw} if default_category else raw
            try:
                items.append(EvalItem(**raw))
            except ValidationError as exc:
                label = raw.get("id", f"item {n}")
                msgs = "; ".join(e["msg"] for e in exc.errors())
                problems.append(f"{path.name} {label}: {msgs}")
    if problems:
        raise EvalDataError(problems)
    return items


# --------------------------------------------------------------- validation

def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def _as_number(text: str) -> Decimal | None:
    """'7.25%' -> 7.25, 'Rs 1,300' -> 1300, anything else -> None."""
    cleaned = re.sub(r"(?i)rs\.?|inr|₹|%|,|\s", "", text)
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _check_facts(item: EvalItem, kb: InstitutionData, docs: dict[str, Document]) -> list[str]:
    problems = []
    for fact in item.facts:
        try:
            if fact.ref == "doc.quote":
                check_quote(fact.text or "", fact.source, item.as_of, docs)
                continue
            got = resolve(fact.ref, dict(fact.args), item.as_of, kb)
        except FactError as exc:
            problems.append(f"{item.id}: {exc}")
            continue
        if got.source != fact.source:
            problems.append(f"{item.id}: {fact.ref} on {item.as_of} comes from {got.source}, "
                            f"not {fact.source}")
        if got.text is not None or fact.text is not None:
            if (got.text or "").lower() != (fact.text or "").lower():
                problems.append(f"{item.id}: {fact.ref} {dict(fact.args)} is {got.text or got.value!s} "
                                f"in the KB, label says {fact.text or fact.value!s}")
        elif got.value != fact.value:
            problems.append(f"{item.id}: {fact.ref} {dict(fact.args)} is {got.value} in the KB, "
                            f"label says {fact.value}")
    return problems


def _check_forbidden(item: EvalItem) -> list[str]:
    problems = []
    values = {f.value for f in item.facts if f.value is not None}
    texts = {f.text.lower() for f in item.facts if f.text is not None}
    for bad in item.forbidden:
        if bad.lower() in texts or (_as_number(bad) is not None and _as_number(bad) in values):
            problems.append(f"{item.id}: {bad!r} is both forbidden and a required fact")
    return problems


def _check_leakage(items: list[EvalItem], routing_questions: Iterable[str]) -> list[str]:
    routing = [(q, _words(q)) for q in routing_questions]
    problems = []
    for item in items:
        words = _words(item.question)
        for q, qw in routing:
            if _jaccard(words, qw) >= LEAK_JACCARD:
                problems.append(f"{item.id}: question is too close to router question {q!r}")
                break
    return problems


def _check_split(items: list[EvalItem]) -> list[str]:
    problems = []
    by_cat: dict[Category, list[EvalItem]] = defaultdict(list)
    for item in items:
        by_cat[item.category].append(item)
    for cat, group in sorted(by_cat.items(), key=lambda kv: kv[0].value):
        n, dev = len(group), sum(i.split == "dev" for i in group)
        lo, hi = math.floor(n * DEV_FRACTION), math.ceil(n * DEV_FRACTION)
        if not lo <= dev <= hi:
            problems.append(f"{cat.value}: {dev} of {n} items are dev; expected {lo}-{hi} (25%)")

    splits: dict[str, set[str]] = defaultdict(set)
    for item in items:
        if item.group:
            splits[item.group].add(item.split)
    problems += [f"group {g!r} is split across dev and test" for g, s in sorted(splits.items()) if len(s) > 1]
    return problems


def validate_items(items: list[EvalItem], kb: InstitutionData, docs: Iterable[Document],
                   routing_questions: Iterable[str], check_split: bool = True) -> None:
    """Raise EvalDataError listing every problem, or return quietly if the set is valid."""
    doc_map = {d.doc_id: d for d in docs}
    problems: list[str] = []

    seen_ids: set[str] = set()
    seen_q: set[tuple[str, object]] = set()
    for item in items:
        if item.id in seen_ids:
            problems.append(f"duplicate id {item.id}")
        seen_ids.add(item.id)
        key = (" ".join(sorted(_words(item.question))), item.as_of)
        if key in seen_q:
            problems.append(f"{item.id}: same question already asked on {item.as_of}")
        seen_q.add(key)
        problems += _check_facts(item, kb, doc_map)
        problems += _check_forbidden(item)

    problems += _check_leakage(items, routing_questions)
    if check_split:
        problems += _check_split(items)
    if problems:
        raise EvalDataError(problems)


def routing_questions(routing_dir: Path) -> list[str]:
    """All questions in data/routing/*.yaml (examples + router eval)."""
    out: list[str] = []
    for path in sorted(routing_dir.glob("*.yaml")):
        for questions in read_yaml(path).values():
            out += [str(q) for q in questions or []]
    return out


@dataclass(frozen=True)
class EvalSet:
    items: list[EvalItem]

    def split(self, name: str) -> list[EvalItem]:
        return [i for i in self.items if i.split == name]

    def by_category(self) -> dict[Category, list[EvalItem]]:
        out: dict[Category, list[EvalItem]] = defaultdict(list)
        for item in self.items:
            out[item.category].append(item)
        return dict(out)


def load_eval_set(data_dir: Path, kb: InstitutionData, docs: Iterable[Document],
                  check_split: bool = True) -> EvalSet:
    """Parse and fully validate data/eval/. `data_dir` is the repo's data/ folder."""
    items = parse_items(data_dir / "eval")
    validate_items(items, kb, docs, routing_questions(data_dir / "routing"), check_split)
    return EvalSet(items)
