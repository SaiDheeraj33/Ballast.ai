"""Knowledge base: heading-aware chunking + BM25 retrieval with citations.

BM25 needs no embedding model or vector database, runs in-process in microseconds for the corpus sizes a
single agent uses, and is fully explainable (you can show *why* a chunk matched) - a deliberate choice for
a free-tier deployment. The retrieval interface is narrow so a pgvector / embedding retriever can be
swapped in without touching the agent runtime.
"""

import math
import re
import uuid
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ballast.models import KnowledgeChunk, KnowledgeDoc

STOPWORDS = set(
    "a an the and or but if then so of to in on at for from by with about as is are was were be been being do does "
    "did have has had i you he she it we they me my your our their this that these those what which who whom how "
    "when where why can could would should will shall may might must not no yes please tell know want need get "
    "there here any some just also than too very "
    # question filler: "how long does it take", "how much", "can I use"
    "long take much many use like make does".split()
)


def _stem(t: str) -> str:
    """Tiny, predictable stemmer (plural, -ing, -ed with consonant un-doubling)."""
    if len(t) > 4 and t.endswith("ies"):
        return t[:-3] + "y"
    if len(t) > 4 and t.endswith(("sses", "xes", "zes", "ches", "shes")):
        t = t[:-2]
    elif len(t) > 3 and t.endswith("s") and not t.endswith(("ss", "us", "is")):
        t = t[:-1]
    for suf in ("ing", "ed"):
        if len(t) > len(suf) + 3 and t.endswith(suf):
            t = t[: -len(suf)]
            if len(t) > 3 and t[-1] == t[-2] and t[-1] not in "lsz":
                t = t[:-1]
            break
    return t


def tokenize(text: str) -> list[str]:
    return [_stem(t) for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if t not in STOPWORDS and len(t) >= 2]


def chunk_document(content: str, max_chars: int = 700) -> list[tuple[str, str]]:
    """Split markdown-ish text into (heading, chunk) pairs, keeping paragraphs intact."""
    chunks: list[tuple[str, str]] = []
    heading = ""
    buf: list[str] = []

    def flush() -> None:
        text = "\n".join(buf).strip()
        if text:
            chunks.append((heading, text))
        buf.clear()

    for block in re.split(r"\n\s*\n", content.strip()):
        block = block.strip()
        if not block:
            continue
        first, _, rest = block.partition("\n")
        if re.match(r"^#{1,4}\s+", first) or (first.endswith(":") and len(first) < 80 and not rest) or (
            first.isupper() and len(first) < 80
        ):
            flush()
            heading = re.sub(r"^#{1,4}\s+", "", first).rstrip(":").strip()
            block = rest.strip()
            if not block:
                continue
        if sum(len(b) for b in buf) + len(block) > max_chars:
            flush()
        buf.append(block)
    flush()
    return chunks


@dataclass
class Hit:
    chunk_id: str
    doc_id: str
    doc_title: str
    heading: str
    text: str
    score: float
    matched_terms: list[str]


class BM25Index:
    def __init__(self, rows: list[tuple[str, str, str, str, str]], k1: float = 1.4, b: float = 0.72):
        # rows: (chunk_id, doc_id, doc_title, heading, text)
        self.rows = rows
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(f"{r[3]} {r[3]} {r[4]}")) for r in rows]  # heading weighted x2
        self.headings = [set(tokenize(r[3])) for r in rows]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avgdl = (sum(self.lengths) / len(self.lengths)) if self.lengths else 0
        df: Counter[str] = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(rows)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        # Terms in a document's title describe the whole document ("clinic" in "CityCare Clinic Guide"), so
        # they say little about which *section* answers the question - damp them.
        for title in {r[2] for r in rows}:
            for t in tokenize(title):
                if t in self.idf:
                    self.idf[t] *= 0.3

    def search(self, query: str, k: int = 3, min_score: float = 0.8, min_coverage: float = 0.5) -> list[Hit]:
        """BM25 top-k. ``min_coverage``: share of the question's meaningful terms a chunk must contain, so a
        question about something the knowledge base doesn't cover ("car insurance on Mars") gets no answer
        instead of a confidently wrong one."""
        q = tokenize(query)
        if not q or not self.rows:
            return []
        need = len(set(q)) * min_coverage
        scored: list[tuple[float, int, list[str]]] = []
        for i, doc in enumerate(self.docs):
            score, matched = 0.0, []
            for term in set(q):
                tf = doc.get(term, 0)
                if not tf:
                    continue
                matched.append(term)
                denom = tf + self.k1 * (1 - self.b + self.b * self.lengths[i] / (self.avgdl or 1))
                score += self.idf.get(term, 0) * tf * (self.k1 + 1) / denom
                if term in self.headings[i]:  # the heading says what the section answers
                    score += self.idf.get(term, 0)
            if score >= min_score and len(matched) >= need:
                scored.append((score, i, matched))
        scored.sort(key=lambda x: -x[0])
        return [
            Hit(self.rows[i][0], self.rows[i][1], self.rows[i][2], self.rows[i][3], self.rows[i][4], round(s, 3), m)
            for s, i, m in scored[:k]
        ]


async def load_index(db: AsyncSession, tenant_id: uuid.UUID, agent_id: uuid.UUID) -> BM25Index:
    rows = (
        await db.execute(
            select(KnowledgeChunk.id, KnowledgeDoc.id, KnowledgeDoc.title, KnowledgeChunk.heading, KnowledgeChunk.text)
            .join(KnowledgeDoc, KnowledgeDoc.id == KnowledgeChunk.doc_id)
            .where(
                KnowledgeChunk.tenant_id == tenant_id,
                or_(KnowledgeDoc.agent_id == agent_id, KnowledgeDoc.agent_id.is_(None)),
            )
            .order_by(KnowledgeDoc.created_at, KnowledgeChunk.position)
        )
    ).all()
    return BM25Index([(str(r[0]), str(r[1]), r[2], r[3], r[4]) for r in rows])


def best_answer_sentences(hit: Hit, query: str, max_sentences: int = 2) -> str:
    """Extractive answer: the sentences of the chunk that overlap most with the question."""
    q = set(tokenize(query))
    # re-flow hard-wrapped lines (keep list items separate), then split into sentences
    flowed = re.sub(r"\n(?!\s*[-*•]|\s*\n)", " ", hit.text)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", flowed) if len(s.strip()) > 3]
    if not sentences:
        return hit.text[:300]
    ranked = sorted(enumerate(sentences), key=lambda p: (-len(q & set(tokenize(p[1]))), p[0]))
    chosen = sorted(ranked[:max_sentences], key=lambda p: p[0])
    answer = " ".join(s.lstrip("-*• ").strip() for _, s in chosen)[:420].strip()
    return answer if answer.endswith((".", "!", "?")) else answer + "."
