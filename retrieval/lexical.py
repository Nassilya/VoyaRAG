from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from retrieval.chunking import read_jsonl
from retrieval.geo import normalize

RARE_MAX = 150
MIN_LEN = 4
FIX_MIN_LEN = 5
_TOKEN = re.compile(r"\w+")
_LETTERS = re.compile(r"[^\W\d_]+")


def stem(word: str) -> str:
    return word[:-1] if len(word) > MIN_LEN and word[-1] in "sx" else word


def terms(text: str) -> list[str]:
    return [stem(w) for w in _TOKEN.findall(normalize(text)) if len(w) >= MIN_LEN and w.isalpha()]


def edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


class Lexicon:
    def __init__(self, df: dict[str, int], postings: dict[str, list[int]]):
        self.df = df
        self.postings = postings
        self.buckets: dict[tuple[str, int], list[str]] = defaultdict(list)
        for word in df:
            self.buckets[(word[0], len(word))].append(word)

    @classmethod
    def build(cls, chunks_path: Path) -> "Lexicon":
        df = Counter()
        for chunk in read_jsonl(chunks_path):
            df.update(set(terms(chunk["text"])))
        postings = defaultdict(list)
        for i, chunk in enumerate(read_jsonl(chunks_path)):
            for word in set(terms(chunk["text"])):
                if df[word] <= RARE_MAX:
                    postings[word].append(i)
        return cls({w: n for w, n in df.items() if n >= 2}, dict(postings))

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({"df": self.df, "postings": self.postings}, ensure_ascii=False),
                        encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Lexicon":
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(data["df"], data["postings"])

    def rare(self, text: str) -> list[str]:
        return sorted({w for w in terms(text) if w in self.postings})

    def ids(self, words: list[str]) -> list[int]:
        return sorted({i for w in words for i in self.postings[w]})

    def correct(self, text: str) -> str:
        return _LETTERS.sub(lambda m: self._fix(m.group(0)), text)

    def _fix(self, word: str) -> str:
        if len(word) < FIX_MIN_LEN:
            return word
        norm = normalize(word)
        base = stem(norm)
        if base in self.df:
            return word
        found = [(d, n, cand + norm[len(base):]) for d, n, cand in self._closest(base)]
        if base != norm:
            found += self._closest(norm)
        if not found:
            return word
        fixed = min(found)[2]
        return fixed.capitalize() if word[0].isupper() else fixed

    def _closest(self, word: str) -> list[tuple[int, int, str]]:
        limit = 1 if len(word) <= 7 else 2
        found = []
        for size in range(len(word) - limit, len(word) + limit + 1):
            for cand in self.buckets.get((word[0], size), []):
                d = edit_distance(word, cand)
                if d <= limit:
                    found.append((d, -self.df[cand], cand))
        return sorted(found)[:1]


def main() -> int:
    from retrieval.index import INDEX

    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="bge-m3")
    ap.add_argument("--index", type=Path, default=INDEX)
    args = ap.parse_args()

    lexicon = Lexicon.build(args.index / args.model / "chunks.jsonl")
    lexicon.save(args.index / "lexicon.json")
    print(f"Lexique : {len(lexicon.df)} mots, {len(lexicon.postings)} mots rares indexés")
    return 0


if __name__ == "__main__":
    sys.exit(main())
