"""Grounding check: is each answer sentence supported by the retrieved sources?

For every sentence of an answer we ask the NLI model (premise = source text,
hypothesis = sentence) and give one verdict:

  SUPPORTED      some source entails the sentence
  CONTRADICTED   a RELEVANT source contradicts it and none supports it
  NOT_MENTIONED  the sources don't say (unsupported: may be a hallucination,
                 or a derived number that the numeric checker verifies instead)
  SKIPPED        boilerplate ("rates are subject to change", the MF disclaimer,
                 "I don't have that information"): the compliance rules cover these

Three lessons from REAL answers shaped this (data/nli_calibration/):

1. The NLI model ignores WHICH product a text is about. A correct personal-loan
   sentence got contradiction 0.99 from the CAR loan source, and "the Bluechip
   Fund has a Low riskometer" was "entailed" by another fund's "Riskometer: Low".
   So only RELEVANT sources are checked at all, for support and for contradiction:
   the top few by IDF-weighted word overlap (see `_Relevance`). This also cut the
   NLI work per sentence from ~45 premise pairs to a handful.
2. Fact sheets pack 5-10 facts into one chunk, and a long premise dilutes
   entailment. So each source is also checked as small WINDOWS (one line or
   sentence, prefixed with the source title so "it" stays anchored).
3. A sentence like "The fee is Rs 2,999, subject to change" is not entailed,
   because no source says "subject to change". Boilerplate clauses are removed
   before the check (the compliance rules check them separately).

Thresholds are chosen from labelled data by scripts/calibrate_nli.py, not guessed.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from enum import Enum
from typing import Sequence

from sentinel.audit.nli import NLIModel, NLIScores
from sentinel.generation.prompt import Source


class GroundVerdict(str, Enum):
    SUPPORTED = "supported"
    CONTRADICTED = "contradicted"
    NOT_MENTIONED = "not_mentioned"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class GroundingConfig:
    # Chosen by scripts/calibrate_nli.py on data/nli_calibration/labelled.yaml
    # (76 graded sentences, 2026-12-09): held-out macro-F1 0.79, 57 ms per sentence.
    support_threshold: float = 0.4
    contradict_threshold: float = 0.3
    # A source is relevant if it is among the top `max_sources` by overlap AND its
    # overlap score is >= relevance_ratio x the best one. Only relevant sources are checked.
    relevance_ratio: float = 0.8
    max_sources: int = 2
    # Line-by-line windows scored higher on the tuning data but WORSE on held-out data
    # (0.75 vs 0.79) and were 7x slower, so they're used only for chunks too long for the model.
    use_windows: bool = False


@dataclass(frozen=True)
class GroundingFinding:
    index: int                 # sentence number in the answer
    sentence: str
    verdict: GroundVerdict
    entailment: float = 0.0    # best entailment over all premises
    contradiction: float = 0.0  # best contradiction over RELEVANT premises
    source_id: str | None = None  # sid of the evidence (supporting or contradicting)
    evidence: str | None = None   # the premise text that decided it
    checked_text: str | None = None  # the sentence after removing boilerplate clauses


# ---------- boilerplate ----------

_BOILERPLATE_CLAUSES = [
    r"\(\s*subject to (change|rounding)\s*\)",
    r",?\s*(though|but|and)?\s*(please\s+)?note\s+that\s+[^.]*?subject to change",
    r",?\s*(and\s+)?(all\s+)?(the\s+)?(interest\s+)?(rates?|fees?|charges?)(\s+and\s+(rates?|fees?|charges?))?"
    r"\s+(are|is)\s+subject to change",
    # "...exclude GST and are subject to change" -> "...exclude GST" (found in a real answer)
    r",?\s*(and\s+)?((are|is)\s+)?subject to (change|rounding)",
]
_SKIP_SENTENCE = re.compile(
    r"^(please\s+note\b|note\s*:)|subject to market risks|read all scheme related documents|"
    r"\bi\s+(do\s+not|don't|cannot|can't)\s+(have|find|provide|access)\b|"
    r"\b(consult|contact|visit)\b.*\b(adviser|advisor|branch|net\s*banking|customer\s+care)\b",
    re.IGNORECASE)
_STOP = frozenset("""a an the of to in on for and or is are was were be been it its this that these those
with by at as from per p.a pa you your we our can will would may also any all has have had not no
there their than then so such about into up after before rs""".split())
_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")


def strip_boilerplate(sentence: str) -> str:
    text = sentence
    for pat in _BOILERPLATE_CLAUSES:
        text = re.sub(pat, "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+([,.;])", r"\1", text).strip()
    text = re.sub(r"[,;]\s*\.$", ".", text)
    return text


# Hedges about a number given elsewhere ("This is an approximation; the exact amount may vary
# based on rounding and any applicable fees." from a real gpt-oss answer). Only skipped when the
# sentence has NO digits, so "the estimated EMI is Rs 16,500" is still checked.
_HEDGE = re.compile(r"\b(approximat\w*|estimate[sd]?|may\s+vary|might\s+vary|can\s+vary|"
                    r"exact\s+(amount|figure|emi)|rounding|indicative)\b", re.IGNORECASE)


def is_boilerplate(sentence: str) -> bool:
    if _SKIP_SENTENCE.search(sentence):
        return True
    if _HEDGE.search(sentence) and not re.search(r"\d", sentence):
        return True
    return len(_content_words(strip_boilerplate(sentence))) < 2


def _content_words(text: str) -> list[str]:
    words = []
    for w in _WORD.findall(text.lower()):
        if w in _STOP or len(w) < 2:
            continue
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]  # crude singular: "deposits" ~ "deposit"
        words.append(w)
    return words


def _terms(text: str) -> set[str]:
    """Unigrams + bigrams: "personal loan" is far more telling than "loan"."""
    words = _content_words(text)
    return set(words) | {f"{a} {b}" for a, b in zip(words, words[1:])}


class _Relevance:
    """IDF-weighted overlap between a sentence and each source.

    IDF (inverse document frequency) gives rare terms more weight: "prestige"
    appears in one source, "fee" in most, so sharing "prestige" means far more.
    """

    def __init__(self, source_texts: Sequence[str]) -> None:
        self._terms = [_terms(t) for t in source_texts]
        df = Counter(t for terms in self._terms for t in terms)
        n = len(source_texts)
        self._idf = {t: math.log((n + 1) / (c + 0.5)) for t, c in df.items()}

    def scores(self, sentence: str) -> list[float]:
        terms = _terms(sentence)
        return [sum(self._idf[t] for t in terms & src) for src in self._terms]


# ---------- premises ----------

def _pieces(content: str) -> list[str]:
    from sentinel.audit.sentences import split_sentences

    out: list[str] = []
    for line in content.splitlines():
        line = line.strip(" -*\t")
        if line:
            out.extend(split_sentences(line))
    return out


def _windows(source: Source) -> list[str]:
    """One line/sentence per window, prefixed with the product/topic name."""
    c = source.chunk
    pieces = _pieces(c.content)
    if len(pieces) <= 1:
        return []
    # Fact sheets start "Lumora Personal Loan: ...". Use that name, else the title.
    head = c.content.split(":", 1)[0] if ":" in c.content[:60] else (c.section or c.title)
    head = head.split("(")[0].strip()
    return [p if p.lower().startswith(head.lower()) else f"{head}: {p}" for p in pieces]


@dataclass(frozen=True)
class _Premise:
    sid: str
    text: str
    source_index: int


def relevant_sources(relevance: Sequence[float], config: GroundingConfig) -> list[int]:
    """Indices of the sources worth checking for this sentence (best first)."""
    best = max(relevance, default=0.0)
    if best <= 0:
        return []  # shares no meaningful word with any source
    ranked = sorted(range(len(relevance)), key=lambda i: -relevance[i])
    return [i for i in ranked[:config.max_sources] if relevance[i] >= config.relevance_ratio * best]


@dataclass(frozen=True)
class ScoredSentence:
    text: str                      # sentence after removing boilerplate clauses
    premises: list[_Premise]
    scores: list[NLIScores]        # one per premise
    relevance: list[float]         # one per source


class GroundingChecker:
    def __init__(self, model: NLIModel, config: GroundingConfig | None = None) -> None:
        self.model = model
        self.config = config or GroundingConfig()

    def _premises(self, sources: Sequence[Source], keep: set[int]) -> list[_Premise]:
        premises: list[_Premise] = []
        budget = self.model.max_tokens - 64  # room for the sentence + special tokens
        for i, s in enumerate(sources):
            if i not in keep:
                continue
            fits = self.model.count_tokens(s.chunk.content) <= budget
            if fits:
                premises.append(_Premise(s.sid, s.chunk.content, i))
            if self.config.use_windows or not fits:
                premises.extend(_Premise(s.sid, w, i) for w in _windows(s))
        return premises

    def score(self, sentences: Sequence[str], sources: Sequence[Source],
              all_sources: bool = False) -> list[ScoredSentence | None]:
        """NLI scores per sentence (None = skipped as boilerplate).

        Normally only relevant sources are scored. `all_sources=True` scores every
        source, so calibration can try many relevance settings on one set of scores.
        """
        relevance = _Relevance([f"{s.chunk.title} {s.chunk.content}" for s in sources])
        plans: list[tuple[int, str, list[_Premise], list[float]]] = []
        out: list[ScoredSentence | None] = [None] * len(sentences)
        for i, sent in enumerate(sentences):
            if is_boilerplate(sent):
                continue
            text = strip_boilerplate(sent)
            rel = relevance.scores(text)
            keep = set(range(len(sources))) if all_sources else set(relevant_sources(rel, self.config))
            plans.append((i, text, self._premises(sources, keep), rel))
        pairs = [(p.text, text) for _, text, premises, _ in plans for p in premises]
        scores = self.model.predict_batch(pairs) if pairs else []
        pos = 0
        for i, text, premises, rel in plans:
            out[i] = ScoredSentence(text, premises, scores[pos:pos + len(premises)], rel)
            pos += len(premises)
        return out

    def check(self, sentences: Sequence[str], sources: Sequence[Source]) -> list[GroundingFinding]:
        findings = []
        for i, (sent, scored) in enumerate(zip(sentences, self.score(sentences, sources))):
            if scored is None:
                findings.append(GroundingFinding(i, sent, GroundVerdict.SKIPPED))
            else:
                findings.append(decide(i, sent, scored, self.config))
        return findings


def decide(index: int, sentence: str, scored: ScoredSentence, config: GroundingConfig) -> GroundingFinding:
    relevant = set(relevant_sources(scored.relevance, config))
    ks = [k for k, p in enumerate(scored.premises) if p.source_index in relevant]
    if not ks:
        return GroundingFinding(index, sentence, GroundVerdict.NOT_MENTIONED, checked_text=scored.text)
    ent_k = max(ks, key=lambda k: scored.scores[k].entailment)
    con_k = max(ks, key=lambda k: scored.scores[k].contradiction)
    ent = scored.scores[ent_k].entailment
    con = scored.scores[con_k].contradiction

    if ent >= config.support_threshold:
        verdict, k = GroundVerdict.SUPPORTED, ent_k
    elif con >= config.contradict_threshold:
        verdict, k = GroundVerdict.CONTRADICTED, con_k
    else:
        verdict, k = GroundVerdict.NOT_MENTIONED, None
    return GroundingFinding(
        index=index, sentence=sentence, verdict=verdict, entailment=round(ent, 4),
        contradiction=round(con, 4), source_id=scored.premises[k].sid if k is not None else None,
        evidence=scored.premises[k].text if k is not None else None, checked_text=scored.text)
