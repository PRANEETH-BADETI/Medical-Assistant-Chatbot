"""Measure a small loopback workload using only generated data and the default assistant."""

from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from math import ceil
from statistics import median
from time import perf_counter

from server.tests.benchmark_assistant import QUERIES
from server.tests.document_fixtures import report_pdf
from server.tests.smoke_assistant import ask, create_chat
from server.tests.smoke_compose import API, request, verified_account
from server.tests.smoke_documents import await_job, upload


def report(label, durations, elapsed):
    ordered = sorted(durations)
    p95 = ordered[ceil(len(ordered) * 0.95) - 1]
    print(
        f"{label}: {len(ordered)} requests, "
        f"median={median(ordered) * 1000:.1f} ms, p95={p95 * 1000:.1f} ms, "
        f"throughput={len(ordered) / elapsed:.1f} req/s"
    )


def time_reads(token, document_id):
    def read():
        started = perf_counter()
        documents = request(f"{API}/documents?limit=20", token=token)
        assert [item["id"] for item in documents] == [document_id]
        return perf_counter() - started

    read()
    for users, count in ((1, 20), (4, 80)):
        durations = []

        def batch():
            return [read() for _ in range(count // users)]

        with ThreadPoolExecutor(max_workers=users) as pool:
            started = perf_counter()
            futures = [pool.submit(batch) for _ in range(users)]
            for future in futures:
                durations.extend(future.result())
            elapsed = perf_counter() - started
        report(f"Owned record listing, {users} worker(s)", durations, elapsed)


def time_answers(token, chat):
    corpus = import_module("server.migrations.versions.0003_assistant").KNOWLEDGE
    expected_path = {slug: f"/lab-tests/{path}/" for slug, _, path, _ in corpus}
    ask(chat, token, QUERIES[0][0], scope="general")
    durations = []
    matches = 0
    started = perf_counter()
    for question, expected in QUERIES:
        request_start = perf_counter()
        result = ask(chat, token, question, scope="general")
        durations.append(perf_counter() - request_start)
        sources = result["citations"]
        if result["status"] == "evidence" and sources and sources[0]["url"].endswith(expected_path[expected]):
            matches += 1
    report("Default cited answer, sequential", durations, perf_counter() - started)
    print(f"Matched expected first public citation: {matches}/{len(QUERIES)}")


def main():
    token = verified_account()
    uploaded = upload(token, "benchmark-synthetic.pdf", "application/pdf", report_pdf())
    document_id = uploaded["document"]["id"]
    try:
        await_job(token, f"{API}/jobs/{uploaded['job']['id']}", "ready")
        time_reads(token, document_id)
        chat = create_chat(token)
        try:
            time_answers(token, chat)
        finally:
            request(chat, token=token, method="DELETE", expected=204)
    finally:
        request(f"{API}/documents/{document_id}", token=token, method="DELETE", expected=204)


if __name__ == "__main__":
    main()
