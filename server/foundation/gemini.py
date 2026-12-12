import json
import re
import logging
import os
from time import monotonic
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
        return {key: ({name:provider_schema(schema) for name,schema in item.items()} if key in ("properties","$defs") else provider_schema(item)) for key, item in value.items()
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
        from .ai_budget import cap_enabled
        if cap_enabled() and not os.getenv('AI_TEST_BUDGET_USD'):
            raise ModelUnavailable('Configure an authorized AI spending limit before paid requests')
        schema = provider_schema(shape.model_json_schema())
        if "episodes" in shape.model_fields:
            schema["required"] = list(dict.fromkeys([*schema.get("required", []), "episodes"]))
        if "events" in shape.model_fields:
            schema["required"] = list(dict.fromkeys([*schema.get("required", []), "events"]))
        if "history_items" in shape.model_fields:
            schema["required"] = list(dict.fromkeys([*schema.get("required", []), "history_items"]))
        payload = {
            "systemInstruction": {"parts": [{"text": instruction}]},
            "contents": [{"parts": parts}],
            "generationConfig": {
                "temperature": 0.2,
                "maxOutputTokens": 768 if shape.__name__ == 'Decision' else 512 if shape.__name__ == 'CitationLinks' else 256 if shape.__name__ == 'SocialReply' else 2048 if shape.__name__ == 'AgentAnswer' else 4096,
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
            },
        }
        if self.model in ('gemini-3.1-flash-lite','gemini-3.5-flash-lite','gemini-3.6-flash'):
            payload['generationConfig']['thinkingConfig'] = {'thinkingLevel': 'MINIMAL' if shape.__name__ in ('Decision','SocialReply','CitationLinks') else 'LOW'}
        if cap_enabled() and os.getenv('AI_TEST_BUDGET_USD'):
            # countTokens is a non-generative request; reserve its exact input plus maximum output.
            count_request=Request(self.url.replace(':generateContent', ':countTokens'),
                data=json.dumps({'generateContentRequest':{'model':'models/'+self.model,**payload}}).encode(),
                headers={'Content-Type':'application/json','x-goog-api-key':self.key,'User-Agent':'VitaAI-Integration/3.0'},method='POST')
            try:
                with self.http.open(count_request,timeout=12) as counted:
                    tokens=int(json.loads(counted.read(4096))['totalTokens'])
                from .ai_budget import reserve
                reserve(self.model,tokens,payload['generationConfig']['maxOutputTokens'])
            except ModelUnavailable: raise
            except Exception:
                raise ModelUnavailable('Cannot reserve authorized AI budget') from None
        request = Request(
            self.url, data=json.dumps(payload).encode(), method="POST",
            headers={"Content-Type": "application/json", "x-goog-api-key": self.key,
                     "User-Agent": "VitaAI-Integration/2.0"},
        )
        started = monotonic()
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
            decoded = json.loads(raw)
            usage = decoded.get("usageMetadata", {})
            logger.info("AI call model=%s input_tokens=%s output_tokens=%s elapsed_ms=%s", self.model, usage.get("promptTokenCount"), usage.get("candidatesTokenCount"), round((monotonic()-started)*1000))
            candidate, = decoded["candidates"]
            if candidate["finishReason"] != "STOP":
                raise SelectionError("Gemini did not finish its response")
            content = "".join(part["text"] for part in candidate["content"]["parts"] if not part.get("thought"))
            return shape.model_validate_json(content)
        except ValidationError as error:
            logger.warning("AI response schema mismatch: %s",[(e["loc"],e["type"]) for e in error.errors(include_input=False)])
            raise SelectionError("Invalid Gemini response") from None
        except (ValueError, TypeError, KeyError, AttributeError):
            raise SelectionError("Invalid Gemini response") from None
