"""Compare local retrieval candidates on a small, reproducible public-reference fixture."""

import argparse
import os
from importlib import import_module
from statistics import median
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from server.foundation.answering import LocalModel, SelectionError, cosine
from server.foundation.embeddings import embed_baseline, terms
from server.foundation.retrieval import Evidence, retrieve_general


QUERIES = (
    ("What is a CBC?", "cbc"),
    ("Which test counts platelets?", "cbc"),
    ("Which protein transports oxygen?", "hemoglobin"),
    ("What is hemoglobin?", "hemoglobin"),
    ("What does a BMP measure?", "bmp"),
    ("Which panel checks electrolytes and kidney function?", "bmp"),
    ("Which test measures fasting blood sugar?", "glucose"),
    ("What is a glucose test?", "glucose"),
    ("Why do laboratories use different reference intervals?", "reference-ranges"),
    ("Which range should I use when comparing a laboratory result?", "reference-ranges"),
)


def report(name, rankings, outcomes, durations):
    top_one = sum(bool(ranking) and ranking[0] == target for ranking, target in zip(rankings, outcomes))
    top_three = sum(target in ranking[:3] for ranking, target in zip(rankings, outcomes))
    print(f"{name}: top-1 {top_one}/{len(outcomes)}, recall@3 {top_three}/{len(outcomes)}, "
          f"median warm request {median(durations) * 1000:.1f} ms")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    parser.add_argument("--embedding-model")
    parser.add_argument("--answer-model")
    parser.add_argument("--postgres", action="store_true")
    args = parser.parse_args()
    corpus = import_module("server.migrations.versions.0003_assistant").KNOWLEDGE
    corpus += import_module("server.migrations.versions.0006_reference_topics").REFERENCES
    passages = [(slug, text) for slug, _, _, text in corpus]
    hashed = [(slug, embed_baseline(text)) for slug, text in passages]
    expected = [target for _, target in QUERIES]
    client = LocalModel(args.url)

    def keyword(q):
        words = set(terms(q))
        return sorted(passages, key=lambda passage: -len(words & set(terms(passage[1]))))

    def baseline(q):
        vector = embed_baseline(q)
        return sorted(hashed, key=lambda passage: -cosine(vector, passage[1]))

    def measure(name, rank):
        order, durations = [], []
        for question, _ in QUERIES:
            started = perf_counter()
            order.append([slug for slug, _ in rank(question)])
            durations.append(perf_counter() - started)
        report(name, order, expected, durations)

    measure("keyword-overlap", keyword)
    measure("hashed-tokens-v1", baseline)
    if args.postgres:
        source_ids = {
            uuid5(NAMESPACE_URL, f"https://medlineplus.gov/lab-tests/{path}/"): slug
            for slug, _, path, _ in corpus
        }
        engine = create_engine(os.environ["DATABASE_URL"])
        with Session(engine) as db:
            retrieve_general(db, QUERIES[0][0])
            measure("PostgreSQL hybrid", lambda query: [
                (source_ids[item.id], None) for item in retrieve_general(db, query)
            ])
        engine.dispose()
    if args.embedding_model:
        try:
            started = perf_counter()
            vectors = client.embed(args.embedding_model, [text for _, text in passages], timeout=90)
            print(f"{args.embedding_model}: initial load and corpus encoding {perf_counter() - started:.2f} s")
            indexed = list(zip((slug for slug, _ in passages), vectors))

            def learned(q):
                vector, = client.embed(args.embedding_model, [q])
                return sorted(indexed, key=lambda p: -cosine(vector, p[1]))

            measure(args.embedding_model, learned)
        except SelectionError as error:
            print(f"{args.embedding_model}: no complete measurement ({error})")

    if args.answer_model:
        by_id = {uuid5(NAMESPACE_URL, slug): slug for slug, _ in passages}
        evidence = [Evidence(uuid5(NAMESPACE_URL, slug), "knowledge", slug, text) for slug, text in passages]
        correct = failures = 0
        timing = []
        try:
            started = perf_counter()
            client.select(args.answer_model, QUERIES[0][0], evidence, timeout=90)
            print(f"{args.answer_model}: initial warm-up request {perf_counter() - started:.2f} s")
        except SelectionError as error:
            print(f"{args.answer_model}: no complete measurement ({error})")
            return
        for question, target in QUERIES:
            started = perf_counter()
            try:
                selected = client.select(args.answer_model, question, evidence)
                correct += bool(selected) and by_id[selected[0].id] == target
            except SelectionError:
                failures += 1
            timing.append(perf_counter() - started)
        print(f"{args.answer_model}: first citation matched {correct}/{len(QUERIES)}, "
              f"invalid/unavailable {failures}, median warm selection {median(timing) * 1000:.1f} ms")


if __name__ == "__main__":
    main()
