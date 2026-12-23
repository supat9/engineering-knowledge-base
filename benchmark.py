"""Measure Thai and English passage retrieval on the public XQuAD dataset."""

import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from urllib.request import urlopen
from uuid import uuid4

import kb
from ingestion import Section, split_passage


DATASET = Path(__file__).resolve().parent / ".kb-cache" / "xquad"
# XQuAD by Google DeepMind, CC BY-SA 4.0. Fetched on demand and never committed.
DATASET_URL = (
    "https://raw.githubusercontent.com/google-deepmind/xquad/"
    "7d30520c717524000f0d9d2f9c10a069acd9d285/"
)
CHECKSUMS = {
    "en": "e4c57d1c9143aaa1c5d265ba5987a65f4e69528d2a98f29d6e75019b10344f29",
    "th": "5cdda11d0e1e075f7872abf4e6ae830388ce7f617964d542308e9ae4257e0f43",
}
# Question language, then passage language.
TASKS = (("en", "en"), ("th", "th"), ("th", "en"))
SPLITS = ("dev", "test", "all")


def fetch(language):
    """Return one pinned language file, downloading it on first use."""
    target = DATASET / f"xquad.{language}.json"
    expected = CHECKSUMS[language]
    try:
        if target.is_file():
            data = target.read_bytes()
            if sha256(data).hexdigest() == expected:
                return json.loads(data)["data"]
        with urlopen(DATASET_URL + target.name, timeout=30) as response:
            data = response.read(4 * 1024 * 1024)
        if sha256(data).hexdigest() != expected:
            raise RuntimeError("Benchmark file failed verification. Run the benchmark again to retry.")
        DATASET.mkdir(exist_ok=True, parents=True)
        temporary = target.with_suffix(f".{uuid4().hex}.tmp")
        try:
            temporary.write_bytes(data)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    except OSError as exc:
        raise RuntimeError("Could not download the benchmark. Check your internet connection.") from exc
    return json.loads(data)["data"]


def load(articles, language):
    """Split passages as uploads are split, and label each question with its passage."""
    sections = []
    cases = []
    number = 0
    for position, article in enumerate(articles):
        # Whole articles stay in one split, so tuning never sees a test article's questions.
        split = "test" if position % 2 else "dev"
        for paragraph in article["paragraphs"]:
            number += 1
            for part, passage in enumerate(split_passage(paragraph["context"]), 1):
                sections.append(Section(f"{number}#{part}", "", passage))
            cases.extend((split, qa["question"], str(number)) for qa in paragraph["qas"])
    return [{"path": f"xquad/{language}", "title": "XQuAD", "sections": sections}], cases


def first_hit(sections, expected):
    return next((rank for rank, section in enumerate(sections, 1)
                 if section.source.split("#")[0] == expected), None)


def run(documents, questions, mode):
    """Return the rank of the correct passage for every question, or None for a miss."""
    vectors = kb.build_vector_index(documents) if mode != "keyword" else None
    queries = kb.embed_questions([q for q, _ in questions]) if vectors else [None] * len(questions)
    with closing(sqlite3.connect(":memory:")) as index:
        kb.build_index(index, documents)
        return [first_hit(kb.retrieve(index, question, mode, vectors, query), expected)
                for (question, expected), query in zip(questions, queries, strict=True)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--search-mode", choices=kb.SEARCH_MODES, default="keyword",
                        help="Ranking method; semantic and hybrid use Gemini embeddings.")
    parser.add_argument("--split", choices=SPLITS, default="test",
                        help="Tune on dev and report test (default: test).")
    args = parser.parse_args()
    try:
        data = {language: load(fetch(language), language) for language in CHECKSUMS}
        print(f"XQuAD {args.split} split, {args.search_mode} search")
        for asked, stored in TASKS:
            documents = data[stored][0]
            questions = [(question, expected) for split, question, expected in data[asked][1]
                         if args.split in (split, "all")]
            ranks = run(documents, questions, args.search_mode)
            total = len(ranks)
            top = sum(rank == 1 for rank in ranks)
            found = sum(rank is not None for rank in ranks)
            print(f"{asked.upper()} questions, {stored.upper()} passages ({len(documents[0]['sections'])}): "
                  f"hit@1 {top}/{total} ({top / total:.1%}), "
                  f"hit@{kb.RESULT_LIMIT} {found}/{total} ({found / total:.1%})")
    except (RuntimeError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
