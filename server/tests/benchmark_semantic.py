"""Compare the two retrieval paths against held-out, authored public queries."""

import os
from statistics import median
from time import perf_counter

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from server.foundation.retrieval import retrieve_general
from server.foundation.semantic import SemanticEmbedding


QUESTIONS = (
    ("The test for inflammation made in the liver", "c-reactive-protein-crp-test"),
    ("What checks my average sugar over the last few months?", "hemoglobin-a1c-hba1c-test"),
    ("Which lab measurement is the pituitary signal for the thyroid?", "thyroid-stimulating-hormone-tsh-test"),
    ("Which panel checks bilirubin and liver enzymes?", "liver-function-tests"),
    ("Which protein in red cells carries oxygen to tissues?", "hemoglobin-test"),
    ("What test counts the platelets in a sample?", "complete-blood-count-cbc"),
    ("Do different laboratories print their own comparison intervals?", "how-to-understand-your-lab-results"),
    ("Which blood test checks sugars after fasting?", "blood-glucose-test"),
)


def main():
    model = SemanticEmbedding(os.environ["RAG_MODEL_URL"], os.environ["SEMANTIC_MODEL"],
                              os.environ["SEMANTIC_MODEL_REVISION"])
    engine = create_engine(os.environ["DATABASE_URL"], hide_parameters=True)
    with Session(engine) as db:
        model.vectors(["warmup"])
        for name, trained in (("Legacy hashed baseline", False), ("Trained hybrid", True)):
            first = top_three = 0
            times = []
            for query, expected in QUESTIONS:
                start = perf_counter()
                options = {"semantic": model.vectors([query])[0], "model_id": model.model_id} if trained else {}
                urls = [item.url.rstrip("/").rsplit("/", 1)[1] for item in retrieve_general(db, query, **options)]
                times.append((perf_counter() - start) * 1000)
                first += urls[:1] == [expected]
                top_three += expected in urls[:3]
            print(f"{name}: top-1 {first}/{len(QUESTIONS)}, recall@3 {top_three}/{len(QUESTIONS)}, "
                  f"median {median(times):.1f} ms")
    engine.dispose()


if __name__ == "__main__":
    main()
