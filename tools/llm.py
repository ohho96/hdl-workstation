"""One interface to several chat models: local Ollama, Claude (Anthropic), OpenAI and Gemini.

Used by tools/ai.py (verified fix / port) and by HDL Studio's assistant.

Choosing the provider and model (first match wins):
  1. environment: HDL_AI_PROVIDER (ollama | anthropic | openai | gemini), HDL_AI_MODEL
  2. the settings file written by HDL Studio: %USERPROFILE%\\.hdl-studio\\settings.json
  3. defaults: local Ollama with qwen3.6:latest
API keys: ANTHROPIC_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY, else the settings file.
The settings file lives in your user folder, outside the repository, so keys are never committed.
Cloud providers receive the prompt (your code and tool output); Ollama keeps everything on this PC.
"""

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

PROVIDERS = {
    "ollama": {"label": "Local AI (Ollama)", "model": "qwen3.6:latest", "key_env": None},
    "anthropic": {"label": "Claude", "model": "claude-sonnet-5-5", "key_env": "ANTHROPIC_API_KEY"},
    "openai": {"label": "OpenAI", "model": "gpt-5", "key_env": "OPENAI_API_KEY"},
    "gemini": {"label": "Gemini", "model": "gemini-2.5-pro", "key_env": "GEMINI_API_KEY"},
}
# Base URLs can be overridden (used by the offline self-test with a fake server).
BASE = {
    "ollama": os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434"),
    "anthropic": os.environ.get("HDL_AI_ANTHROPIC_URL", "https://api.anthropic.com"),
    "openai": os.environ.get("HDL_AI_OPENAI_URL", "https://api.openai.com"),
    "gemini": os.environ.get("HDL_AI_GEMINI_URL", "https://generativelanguage.googleapis.com"),
}
BASE = {k: v.rstrip("/") for k, v in BASE.items()}
OLLAMA_CTX = int(os.environ.get("HDL_AI_CTX", "32768"))
THINK_CAP = 8000
MAX_OUT = 16000  # enough for a complete corrected file


class LLMError(RuntimeError):
    pass


# ---------------------------------------------------------------- settings

def settings_path() -> Path:
    if os.environ.get("HDL_STUDIO_HOME"):
        return Path(os.environ["HDL_STUDIO_HOME"]) / "settings.json"
    profile = os.environ.get("USERPROFILE") or (os.environ.get("HOMEDRIVE", "") + os.environ.get("HOMEPATH", ""))
    if not profile and os.name != "nt":  # macOS / Linux
        profile = str(Path.home())
    if not profile:  # bare MSYS shell: native Python sees HOME as C:/msys64/home/<user>
        home = os.environ.get("HOME", "/home/user")
        profile = home if re.match(r"[A-Za-z]:", home) else "C:/msys64" + home
    return Path(profile) / ".hdl-studio" / "settings.json"


def load_settings() -> dict:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(data: dict) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def current() -> tuple[str, str]:
    s = load_settings()
    provider = os.environ.get("HDL_AI_PROVIDER") or s.get("provider") or "ollama"
    if provider not in PROVIDERS:
        raise LLMError(f"unknown AI provider '{provider}' (use one of {', '.join(PROVIDERS)})")
    model = (os.environ.get("HDL_AI_MODEL") or s.get("models", {}).get(provider)
             or PROVIDERS[provider]["model"])
    return provider, model


def api_key(provider: str) -> str:
    env = PROVIDERS[provider]["key_env"]
    return (os.environ.get(env, "") if env else "") or load_settings().get("keys", {}).get(provider, "")


def label(provider: str) -> str:
    return PROVIDERS[provider]["label"]


# ---------------------------------------------------------------- HTTP

def _error_text(body: str) -> str:
    try:
        d = json.loads(body)
        e = d.get("error", d)
        return e.get("message", str(e)) if isinstance(e, dict) else str(e)
    except ValueError:
        return body.strip()[:300]


def _open(provider: str, url: str, body: dict | None, headers: dict, timeout: float):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        msg = _error_text(exc.read().decode("utf-8", "replace"))
        hint = {401: " (check the API key in Settings)", 403: " (the key lacks access)",
                404: " (unknown model? pick one from the list in Settings)", 429: " (rate limit or no credit)"}
        raise LLMError(f"{label(provider)}: HTTP {exc.code}: {msg}{hint.get(exc.code, '')}") from None
    except (urllib.error.URLError, OSError) as exc:
        if provider == "ollama":
            raise LLMError(f"Ollama is not reachable at {BASE['ollama']}. Start the Ollama app "
                           f"(Start menu) or run: ollama serve") from None
        raise LLMError(f"{label(provider)}: cannot connect ({exc}). Check the internet connection.") from None


def _headers(provider: str) -> dict:
    key = api_key(provider)
    if provider != "ollama" and not key:
        raise LLMError(f"No API key for {label(provider)}. Add one in HDL Studio > Settings, "
                       f"or set {PROVIDERS[provider]['key_env']}.")
    return {"ollama": {},
            "anthropic": {"x-api-key": key, "anthropic-version": "2023-06-01"},
            "openai": {"Authorization": f"Bearer {key}"},
            "gemini": {"x-goog-api-key": key}}[provider]


def _sse(resp):
    """Yield the JSON payload of each 'data:' line of a server-sent-events stream."""
    for raw in resp:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        if data:
            yield json.loads(data)


def list_models(provider: str) -> list[str]:
    h = _headers(provider)
    if provider == "ollama":
        with _open(provider, BASE[provider] + "/api/tags", None, h, 10) as r:
            return sorted(m["name"] for m in json.load(r).get("models", []))
    if provider == "anthropic":
        with _open(provider, BASE[provider] + "/v1/models?limit=100", None, h, 20) as r:
            return [m["id"] for m in json.load(r).get("data", [])]
    if provider == "openai":
        with _open(provider, BASE[provider] + "/v1/models", None, h, 20) as r:
            ids = [m["id"] for m in json.load(r).get("data", [])]
        skip = re.compile(r"audio|realtime|tts|transcribe|embedding|image|dall-e|whisper|moderation|search|davinci|babbage")
        return sorted((i for i in ids if re.match(r"(gpt|o\d|chatgpt)", i) and not skip.search(i)), reverse=True)
    with _open(provider, BASE[provider] + "/v1beta/models?pageSize=200", None, h, 20) as r:
        models = json.load(r).get("models", [])
    return [m["name"].removeprefix("models/") for m in models
            if "generateContent" in m.get("supportedGenerationMethods", []) and "gemini" in m["name"]]


def check(provider: str, model: str) -> None:
    """Raise LLMError with a helpful message unless the provider can be used."""
    if provider == "ollama":
        names = list_models(provider)
        if model not in names:
            raise LLMError(f"Model {model} is not installed in Ollama (have: {', '.join(names) or 'none'}). "
                           f"Install it with: ollama pull {model}")
    else:
        _headers(provider)  # raises if there is no key


# ---------------------------------------------------------------- chat

def extract_json(text: str) -> str:
    """Return the JSON object in a reply, tolerating ``` fences or text around it."""
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    start, end = t.find("{"), t.rfind("}")
    return t[start:end + 1] if start >= 0 and end > start else t


def stream(provider: str, model: str, messages: list[dict], json_schema: dict | None = None,
           think: bool = False, on_text=None, on_progress=None, stop=None) -> tuple[str, dict]:
    """Send a chat and stream the reply. messages: [{role: system|user|assistant, content}].

    on_text(piece) receives answer text as it arrives; on_progress(tokens) is called while the
    model reasons or writes JSON; stop() returning True aborts. Returns (text, stats)."""
    t0 = time.time()
    fn = {"ollama": _ollama, "anthropic": _anthropic, "openai": _openai, "gemini": _gemini}[provider]
    parts: list[str] = []
    stats = {"in": 0, "out": 0}

    def emit(piece: str) -> None:
        parts.append(piece)
        if on_text:
            on_text(piece)
        if stop and stop():
            raise LLMError("stopped")

    fn(model, messages, json_schema, think, emit, on_progress or (lambda n: None), stats)
    stats["seconds"] = time.time() - t0
    return "".join(parts), stats


def _split_system(messages):
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    return system, [m for m in messages if m["role"] != "system"]


JSON_RULE = "\n\nRespond with a single JSON object only: no prose, no code fences."


def _ollama(model, messages, schema, think, emit, progress, stats):
    body = {"model": model, "messages": messages, "stream": True, "think": think, "keep_alive": "30m",
            "options": {"num_ctx": OLLAMA_CTX, "temperature": 0.2}}
    if think:
        body["options"]["num_predict"] = THINK_CAP + 6000
    if schema:
        body["format"] = schema
    n = 0
    with _open("ollama", BASE["ollama"] + "/api/chat", body, {}, 1800) as r:
        for raw in r:
            msg = json.loads(raw)
            if "error" in msg:
                raise LLMError(f"Ollama: {msg['error']}")
            m = msg.get("message", {})
            if m.get("thinking") or (schema and m.get("content")):
                n += 1
                if n % 50 == 0:
                    progress(n)
            if m.get("content"):
                emit(m["content"])
            if msg.get("done"):
                if msg.get("done_reason") == "length" and not m.get("content"):
                    raise LLMError("the model used its whole token budget reasoning without answering; "
                                   "try again without the reasoning option")
                stats["in"], stats["out"] = msg.get("prompt_eval_count", 0), msg.get("eval_count", 0)


def _anthropic(model, messages, schema, think, emit, progress, stats):
    system, rest = _split_system(messages)
    body = {"model": model, "max_tokens": MAX_OUT, "stream": True,
            "system": system + (JSON_RULE if schema else ""), "messages": rest}
    n = 0
    with _open("anthropic", BASE["anthropic"] + "/v1/messages", body, _headers("anthropic"), 900) as r:
        for ev in _sse(r):
            kind = ev.get("type")
            if kind == "error":
                raise LLMError(f"Claude: {ev.get('error', {}).get('message', ev)}")
            if kind == "message_start":
                stats["in"] = ev.get("message", {}).get("usage", {}).get("input_tokens", 0)
            elif kind == "content_block_delta" and ev.get("delta", {}).get("type") == "text_delta":
                emit(ev["delta"]["text"])
                n += 1
                if schema and n % 50 == 0:
                    progress(n)
            elif kind == "message_delta":
                stats["out"] = ev.get("usage", {}).get("output_tokens", stats["out"])
                if ev.get("delta", {}).get("stop_reason") == "max_tokens":
                    raise LLMError("Claude: the reply hit the length limit")


def _openai(model, messages, schema, think, emit, progress, stats):
    if schema:
        messages = [dict(m) for m in messages]
        messages[0]["content"] += JSON_RULE
    body = {"model": model, "messages": messages, "stream": True, "stream_options": {"include_usage": True}}
    if schema:
        body["response_format"] = {"type": "json_object"}
    n = 0
    with _open("openai", BASE["openai"] + "/v1/chat/completions", body, _headers("openai"), 900) as r:
        for ev in _sse(r):
            if ev.get("error"):
                raise LLMError(f"OpenAI: {_error_text(json.dumps(ev))}")
            for ch in ev.get("choices", []):
                piece = (ch.get("delta") or {}).get("content")
                if piece:
                    emit(piece)
                    n += 1
                    if schema and n % 50 == 0:
                        progress(n)
            if ev.get("usage"):
                stats["in"] = ev["usage"].get("prompt_tokens", 0)
                stats["out"] = ev["usage"].get("completion_tokens", 0)


def _gemini(model, messages, schema, think, emit, progress, stats):
    system, rest = _split_system(messages)
    body = {"contents": [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                         for m in rest],
            "systemInstruction": {"parts": [{"text": system + (JSON_RULE if schema else "")}]}}
    if schema:
        body["generationConfig"] = {"responseMimeType": "application/json"}
    url = f"{BASE['gemini']}/v1beta/models/{model}:streamGenerateContent?alt=sse"
    n = 0
    with _open("gemini", url, body, _headers("gemini"), 900) as r:
        for ev in _sse(r):
            if ev.get("error"):
                raise LLMError(f"Gemini: {_error_text(json.dumps(ev))}")
            for cand in ev.get("candidates", []):
                for part in cand.get("content", {}).get("parts", []):
                    if part.get("text") and not part.get("thought"):
                        emit(part["text"])
                        n += 1
                        if schema and n % 50 == 0:
                            progress(n)
            usage = ev.get("usageMetadata")
            if usage:
                stats["in"] = usage.get("promptTokenCount", 0)
                stats["out"] = usage.get("candidatesTokenCount", 0)
