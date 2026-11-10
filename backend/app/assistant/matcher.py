"""Score a question against every intent and help topic (no LLM).

Two signals per intent:
  * examples: character-trigram + word cosine with the closest example
    question (copes with typos and Hinglish spellings);
  * keywords: phrases that point to the intent (all words must appear).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from app.assistant.intents import INTENTS
from app.assistant.normalize import normalize

EX_WEIGHT = 0.6
KW_WEIGHT = 0.4
# "How do I / what does X mean": a help question.
HOW_WORDS = re.compile(
    r"\b(kaise|kese|kaisey|how to|how do|how can|how does|kya hota|kya matlab|matlab|meaning|what does|tarika|tareeka|process|"
    r"kahan (se|par|pe) (karu|kare|karein)|where do i|where can i|set kare|setup|guide|steps?|galti se)\b"
)
# Weaker: "X kya hai", "ab kya karu" are help only when no name / number / month was given.
HOW_WEAK = re.compile(r"(?<!mein )(?<!me )(?<!main )\b(kya hai|kya he|what is|what are|kya karu|kya karein|ab kya)\b")


def _vec(text: str) -> Counter:
    v: Counter = Counter()
    for w in text.split():
        if w.startswith("<"):
            v["W:" + w] += 3  # placeholders matter a lot
            continue
        v["W:" + w] += 2
        padded = f" {w} "
        for i in range(len(padded) - 2):
            v[padded[i:i + 3]] += 1
    return v


def _cos(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    common = set(a) & set(b)
    num = sum(a[k] * b[k] for k in common)
    den = math.sqrt(sum(x * x for x in a.values())) * math.sqrt(sum(x * x for x in b.values()))
    return num / den if den else 0.0


@lru_cache(maxsize=1)
def _intent_vectors() -> list[tuple[str, list[Counter]]]:
    return [(i.name, [_vec(normalize(e)) for e in i.examples]) for i in INTENTS]


def _word_in(word: str, toks: list[str]) -> bool:
    if word in toks:
        return True
    if len(word) < 5 or word.startswith("<"):
        return False
    return any(len(t) >= 4 and t[0] == word[0] and SequenceMatcher(None, word, t).ratio() >= 0.85 for t in toks)


def keyword_score(text: str, keywords: dict[str, float]) -> float:
    toks = text.split()
    miss = 1.0
    for phrase, w in keywords.items():
        words = normalize(phrase).split() if not phrase.startswith("<") else [phrase]
        if words and all(_word_in(x, toks) for x in words):
            miss *= 1 - w
    return 1 - miss


@dataclass
class Scored:
    name: str
    score: float
    ex: float
    kw: float


def taught_vectors(examples: list[tuple[str, str]]) -> dict[str, list[Counter]]:
    """Wordings the assistant learned by itself (learning.py): (text, intent or "help:<guide>")."""
    out: dict[str, list[Counter]] = {}
    for text, intent in examples:
        out.setdefault(intent, []).append(_vec(text))
    return out


def score_intents(text: str, taught: dict[str, list[Counter]] | None = None) -> list[Scored]:
    """`text` is already normalised, with slot placeholders. `taught`: learned examples per intent."""
    q = _vec(text)
    out = []
    by_name = {i.name: i for i in INTENTS}
    for name, vecs in _intent_vectors():
        ex = max((_cos(q, v) for v in [*vecs, *(taught or {}).get(name, [])]), default=0.0)
        kw = keyword_score(text, by_name[name].keywords)
        score = EX_WEIGHT * ex + KW_WEIGHT * kw
        if ex >= 0.85:  # (nearly) one of the example questions: trust it
            score = max(score, 0.8 * ex)
        out.append(Scored(name, score, ex, kw))
    out.sort(key=lambda s: -s.score)
    return out


# ---------------------------------------------------------------- help

HELP_DIR = Path(__file__).parent / "help"


@dataclass
class HelpTopic:
    slug: str
    title: str
    questions: list[str]
    related: list[str]
    link: tuple[str, str] | None
    answer: str


@lru_cache(maxsize=1)
def help_topics() -> list[HelpTopic]:
    topics = []
    for p in sorted(HELP_DIR.glob("*.md")):
        head, _, body = p.read_text(encoding="utf-8").partition("\n---\n")
        meta = {}
        for line in head.splitlines():
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip()
        link = None
        if meta.get("link"):
            path, _, label = meta["link"].partition("|")
            link = (path.strip(), label.strip() or "Open")
        topics.append(HelpTopic(
            p.stem, meta.get("title", p.stem), [q.strip() for q in meta.get("questions", "").split("|") if q.strip()],
            [r.strip() for r in meta.get("related", "").split(",") if r.strip()], link, body.strip()))
    return topics


@lru_cache(maxsize=1)
def _help_vectors() -> list[tuple[HelpTopic, list[Counter]]]:
    return [(t, [_vec(normalize(q)) for q in [t.title, *t.questions]]) for t in help_topics()]


def score_help(text: str, taught: dict[str, list[Counter]] | None = None) -> list[tuple[HelpTopic, float]]:
    q = _vec(text)
    out = [(t, max(_cos(q, v) for v in [*vecs, *(taught or {}).get("help:" + t.slug, [])])) for t, vecs in _help_vectors()]
    out.sort(key=lambda x: -x[1])
    return out


def is_how_question(text: str, has_slots: bool = False) -> bool:
    return bool(HOW_WORDS.search(text)) or (not has_slots and bool(HOW_WEAK.search(text)))
