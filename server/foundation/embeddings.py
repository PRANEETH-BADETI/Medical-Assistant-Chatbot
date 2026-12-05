import hashlib
import json
import math
import re
from collections import Counter


VECTOR_DIMENSIONS = 384
BASELINE_EMBEDDING = "hashed-tokens-v1"
COMMON_WORDS = frozenset(
    "a an and are as at be by can could did do does for from had has have how i in is it its "
    "me my of on or our please report record said should tell than that the their these they "
    "this those to unit units up us value values was were what when where which who why will "
    "with would you your result results lab labs blood test tests show shows".split()
)


def terms(text: str) -> list[str]:
    words = re.findall(r"[^\W_]+", text.casefold())
    return [
        word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us")) else word
        for word in words if word not in COMMON_WORDS and len(word) >= 2 and not word.isdecimal()
    ]


def embed_baseline(text: str) -> list[float]:
    tokens = terms(text)
    features = Counter(tokens)
    features.update(a + " " + b for a, b in zip(tokens, tokens[1:]))
    vector = [0.0] * VECTOR_DIMENSIONS
    for feature, count in features.items():
        digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "big") % VECTOR_DIMENSIONS
        sign = 1 if digest[4] & 1 else -1
        vector[bucket] += sign * (1 + math.log(count))
    norm = math.sqrt(sum(value * value for value in vector))
    return [round(value / norm, 8) for value in vector] if norm else vector


def vector_literal(text: str) -> str:
    return json.dumps(embed_baseline(text), separators=(",", ":"), allow_nan=False)


def page_passages(text: str) -> list[str]:
    # Keep passages as contiguous substrings so citations can display exact source text.
    remainder = text.strip()
    passages = []
    while remainder:
        stop = len(remainder)
        if stop > 800:
            boundary = max(remainder.rfind("\n", 480, 800), remainder.rfind(" ", 480, 800))
            stop = boundary if boundary >= 480 else 800
        passages.append(remainder[:stop].strip())
        remainder = remainder[stop:].lstrip()
    return passages
