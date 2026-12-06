import json
import re
import logging
from urllib.error import HTTPError
from http.client import HTTPException
from urllib.request import ProxyHandler, Request, build_opener

from pydantic import BaseModel, ValidationError

from .answering import MAX_MODEL_RESPONSE, ModelUnavailable, NoRedirect, SelectionError

logger = logging.getLogger(__name__)


def provider_schema(value):
    """Keep types/required fields while enforcing size bounds locally with Pydantic.

    Nested bounded arrays and strings can exceed Gemini's constraint-state limit.
    """
    if isinstance(value, dict):
        return {key: provider_schema(item) for key, item in value.items()
                if key not in {"minLength", "maxLength", "minItems", "maxItems", "minimum", "maximum", "title"}}
    if isinstance(value, list):
        return [provider_schema(item) for item in value]
    return value


class Gemini:
    """Bounded Gemini REST transport. Request and response data stay out of logs."""

    supports_pdf = True

    def __init__(self, key: str, model: str):
        if not re.fullmatch(r"gemini-[a-z0-9.-]+", model):
            raise ValueError("Invalid Gemini model identifier")
        self.key = key
        self.model = model
        self.url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        self.http = build_opener(ProxyHandler({}), NoRedirect)

    def generate(self, instruction: str, parts: list[dict], shape: type[BaseModel], *, timeout=22):
        payload = {
            "systemInstruction": {"parts": [{"text": instruction}]},
            "contents": [{"parts": parts}],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 4096,
                "responseMimeType": "application/json",
                "responseJsonSchema": provider_schema(shape.model_json_schema()),
            },
        }
        request = Request(
            self.url, data=json.dumps(payload).encode(), method="POST",
            headers={"Content-Type": "application/json", "x-goog-api-key": self.key,
                     "User-Agent": "VitaAI-Integration/2.0"},
        )
        try:
            with self.http.open(request, timeout=timeout) as response:
                raw = response.read(MAX_MODEL_RESPONSE + 1)
        except HTTPError as error:
            logger.warning("Gemini request failed (HTTP %s, model %s)", error.code, self.model)
            error.close()
            raise ModelUnavailable(f"Gemini HTTP {error.code}") from None
        except (OSError, HTTPException):
            raise ModelUnavailable("Gemini unavailable") from None
        if len(raw) > MAX_MODEL_RESPONSE:
            raise SelectionError("Gemini response exceeded its limit")
        try:
            candidate, = json.loads(raw)["candidates"]
            if candidate["finishReason"] != "STOP":
                raise SelectionError("Gemini did not finish its response")
            content = "".join(part["text"] for part in candidate["content"]["parts"] if not part.get("thought"))
            return shape.model_validate_json(content)
        except (ValueError, TypeError, KeyError, AttributeError, ValidationError):
            raise SelectionError("Invalid Gemini response") from None
