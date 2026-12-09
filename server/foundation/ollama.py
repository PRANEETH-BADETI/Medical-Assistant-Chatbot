"""Local-only structured generation; never falls through to a paid provider."""
import json
import logging
import re
from time import monotonic
from urllib.request import Request

from pydantic import ValidationError

from .answering import LocalModel, ModelUnavailable, SelectionError
from .extraction import explicit_lab_title, explicit_report_kind

logger = logging.getLogger(__name__)


def source_schema(shape, parts):
    schema=shape.model_json_schema()
    allowed=None
    try:
        data=json.loads(parts[0]['text'])
        if isinstance(data.get('sources'),list): allowed=[s['id'] for s in data['sources']]
        elif isinstance(data.get('records'),list): allowed=[r['source'] for r in data['records']]
    except (ValueError,TypeError,KeyError,IndexError,AttributeError): pass
    def constrain(node):
        if isinstance(node,dict):
            field=node.get('properties',{}).get('sources')
            if allowed is not None and field and field.get('items',{}).get('type')=='integer':
                if allowed: field['items']['enum']=allowed
                else: field['maxItems']=0
            for value in node.values(): constrain(value)
        elif isinstance(node,list):
            for value in node: constrain(value)
    constrain(schema)
    if shape.__name__=='AgentAnswer':
        schema['properties']['paragraphs']['minItems']=2
        schema['properties']['paragraphs']['maxItems']=3
        schema['$defs']['AgentParagraph']['properties']['text']['maxLength']=650
        schema['$defs']['AgentParagraph']['properties']['sources']['maxItems']=4
    if shape.__name__=='Insight':
        schema['properties']['summary']['maxLength']=700
        schema['properties']['changes']['maxItems']=4
        schema['properties']['changes']['items']['maxLength']=180
        schema['properties']['questions']['maxItems']=3
        schema['properties']['questions']['items']['maxLength']=160
        schema['properties']['episodes']['maxItems']=2
        schema['$defs']['Episode']['properties']['title']['maxLength']=80
    if shape.__name__=='DocumentAnalysis':
        schema['required']=list(dict.fromkeys([*schema.get('required',[]),'events']))
        text='\n'.join(p.get('text','') for p in parts)
        kind=explicit_report_kind(text)
        if kind: schema['properties']['kind']['enum']=[kind]
        if kind=='procedure_report' or re.search(r'(?im)^\s*patient history\s*$',text):
            schema['properties']['labs']['maxItems']=0
        if re.search(r'(?im)^\s*patient history\s*$',text):
            schema['properties']['findings']['maxItems']=0
        if kind: schema['properties']['summary']={'type':'string','minLength':20,'maxLength':800}
    return schema


class Ollama:
    supports_pdf = False
    local = True

    def __init__(self, url, model, revision="", timeout=180):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]*", model) or "cloud" in model.casefold():
            raise ValueError("Use an installed local Ollama model")
        self.client = LocalModel(url)
        self.model = model
        self.revision = revision
        self.request_timeout = max(10, min(int(timeout), 240))
        self.deadline_seconds = 360

    def generate(self, instruction, parts, shape, *, timeout=None):
        try:
            with self.client.http.open(Request(self.client.base_url + "/api/tags"), timeout=3) as response:
                models = json.loads(response.read(100_000))["models"]
            installed = next((m for m in models if m.get("name") == self.model), None)
            if not installed or installed.get('remote_host') or installed.get('remote_model'):
                raise ModelUnavailable("Install a local generation model before asking")
            if self.revision and installed.get('digest') != self.revision:
                raise ModelUnavailable("The installed local generation model changed")
        except (OSError, ValueError, KeyError, TypeError):
            raise ModelUnavailable("Local model metadata unavailable") from None
        text, images = [], []
        for part in parts:
            if "text" in part:
                text.append(part["text"])
            else:
                data = part.get("inlineData", {})
                if data.get("mimeType") not in ("image/png", "image/jpeg"):
                    raise SelectionError("Render document pages as images for local vision")
                images.append(data["data"])
        schema = source_schema(shape, parts)
        user = {"role": "user", "content": "\n".join(text)}
        if images:
            user["images"] = images
        prompt_size = len(instruction) + len(json.dumps(schema)) + sum(len(t) for t in text)
        context = 8192 if prompt_size < 24000 else 16384
        payload = {
            "model": self.model, "stream": False, "keep_alive": "30m",
            "messages": [{"role": "system", "content": instruction +
                "\nReturn only JSON matching this schema:\n" + json.dumps(schema)}, user],
            "format": schema,
            "options": {"temperature": 0, "num_ctx": context,
                        "num_predict": 4096 if "labs" in shape.model_fields else 768 if shape.__name__ in ('AgentAnswer','Insight') else 512 if shape.__name__=='Decision' else 1536},
        }
        started = monotonic()
        result = self.client.post("/api/chat", payload, timeout=timeout or self.request_timeout)
        if not result.get("done") or result.get("done_reason") not in (None, "stop"):
            raise SelectionError("Local generation did not finish")
        try:
            answer = shape.model_validate_json(result["message"]["content"])
        except (KeyError, TypeError, ValueError, ValidationError):
            raise SelectionError("Invalid local structured response") from None
        logger.info("Local AI model=%s input_tokens=%s output_tokens=%s elapsed_ms=%s", self.model,
                    result.get("prompt_eval_count"), result.get("eval_count"), round((monotonic()-started)*1000))
        return answer
