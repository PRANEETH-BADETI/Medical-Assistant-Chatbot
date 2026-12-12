import json
import re
import logging
from http.client import HTTPException
from urllib.request import ProxyHandler, Request, build_opener
from urllib.error import HTTPError

from pydantic import BaseModel

from .answering import MAX_MODEL_RESPONSE, ModelUnavailable, NoRedirect, SelectionError

logger = logging.getLogger(__name__)


class Groq:
    supports_pdf = False

    def __init__(self, key: str, model: str):
        if not re.fullmatch(r"[a-z0-9][a-z0-9./_-]+", model):
            raise ValueError("Invalid Groq model identifier")
        self.key = key
        self.model = model
        self.http = build_opener(ProxyHandler({}), NoRedirect)

    def generate(self, instruction: str, parts: list[dict], shape: type[BaseModel], *, timeout=22):
        content = []
        for part in parts:
            if "text" in part:
                content.append({"type": "text", "text": part["text"]})
            else:
                image = part["inlineData"]
                content.append({"type": "image_url", "image_url": {
                    "url": f"data:{image['mimeType']};base64,{image['data']}",
                }})
        schema = json.dumps(shape.model_json_schema(), separators=(",", ":"))
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": instruction + "\nReturn a JSON object matching this schema:\n" + schema},
                {"role": "user", "content": content},
            ],
            "max_completion_tokens": 8192 if "labs" in shape.model_fields else 2048,
            "response_format": {"type": "json_object"},
        }
        request = Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=json.dumps(payload).encode(), method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}",
                     "User-Agent": "VitaAI-Integration/2.0"},
        )
        try:
            with self.http.open(request, timeout=timeout) as response:
                raw = response.read(MAX_MODEL_RESPONSE + 1)
        except HTTPError as error:
            logger.warning("Groq request failed (HTTP %s, model %s)", error.code, self.model)
            error.close()
            raise ModelUnavailable(f"Groq HTTP {error.code}") from None
        except (OSError, HTTPException):
            raise ModelUnavailable("Groq unavailable") from None
        if len(raw) > MAX_MODEL_RESPONSE:
            raise SelectionError("Groq response exceeded its limit")
        try:
            choice, = json.loads(raw)["choices"]
            if choice["finish_reason"] != "stop":
                logger.warning("Groq response incomplete (reason %s, model %s)", choice["finish_reason"], self.model)
                raise SelectionError("Groq did not finish its response")
            return shape.model_validate_json(choice["message"]["content"])
        except (ValueError, TypeError, KeyError):
            raise SelectionError("Invalid Groq response") from None
