"""Codespaces-only additive entrypoint. Existing app.main remains untouched."""
import os
from pathlib import Path

from fastapi import Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import Field, model_validator
from .schemas import SentenceAnalysis

from .main import app, post_provider_json, verify_internal_token, ProviderError
from .learning_agent import AgentRequest, Memory, StrictModel, run

MODEL = "deepseek-flash"


def make_complete(key: str):
    async def complete(system: str, user: str, max_tokens: int) -> str:
        # Reuse the repository's existing HTTP wrapper and bounded transient retry policy.
        data = await post_provider_json(
            url="https://api.deepseek.com/chat/completions",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            payload={"model": MODEL, "thinking": {"type": "disabled"},
                     "temperature": 0.1, "max_tokens": max_tokens,
                     "response_format": {"type": "json_object"},
                     "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
        )
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
            if choice.get("finish_reason") == "length" or not isinstance(content, str) or not content.strip():
                raise ProviderError(502)
            return content
        except (KeyError, IndexError, TypeError):
            raise ProviderError(502) from None
    return complete


def notebook():
    root = Path(__file__).resolve().parents[3]
    return Memory(Path(os.getenv("LINGUISNAP_MEMORY_DB", str(root / ".linguisnap-agent" / "memory.db"))))


class StarRequest(StrictModel):
    lesson_id: int | None = Field(default=None, ge=1)
    starred: bool = True
    source: str = Field(default="", max_length=1200)
    analysis: SentenceAnalysis | None = None

    @model_validator(mode="after")
    def validate_new(self):
        if self.lesson_id is None and (not self.starred or not self.source or self.analysis is None or not self.analysis.words):
            raise ValueError("New starred lesson requires source and analysis")
        return self


@app.post("/agent/star")
async def star(request: StarRequest, x_internal_token: str | None = Header(default=None)):
    verify_internal_token(x_internal_token)
    if os.getenv("LINGUISNAP_AGENT_ENABLED") != "1":
        raise HTTPException(404, "Assistant is disabled")
    memory = notebook()
    lesson_id = request.lesson_id
    if lesson_id is None:
        # Explicit user click; validate the already-rendered analysis, no model call.
        lesson_id = memory.save(request.source, request.analysis)
    if not memory.set_star(lesson_id, request.starred):
        raise HTTPException(404, "Lesson not found")
    return JSONResponse({"id": lesson_id, "starred": request.starred}, headers={"Cache-Control": "no-store"})


@app.post("/agent")
async def agent(request: AgentRequest, x_internal_token: str | None = Header(default=None),
                x_assistant_api_key: str | None = Header(default=None)):
    # BYOK is transient; never add credentials to AgentRequest, context, DB or trace.
    verify_internal_token(x_internal_token)
    if os.getenv("LINGUISNAP_AGENT_ENABLED") != "1":
        raise HTTPException(404, "Assistant is disabled")
    key = ""
    if request.mode in {"analyze", "assistant"}:
        if x_assistant_api_key is not None:
            key = x_assistant_api_key.strip()
            if not key or len(key) > 512 or any(not 33 <= ord(c) <= 126 for c in key):
                raise HTTPException(401, "Invalid DeepSeek API key")
        else:
            key = os.getenv("DEEPSEEK_DEFAULT_KEY", "").strip()
            if not key:
                raise HTTPException(503, "Set DEEPSEEK_DEFAULT_KEY in Codespaces secrets or use BYOK")
    try:
        result = await run(request, notebook(), make_complete(key))
        if any(event.get("provider_status") in (401, 403) for event in result["trace"]):
            return JSONResponse({"detail": "DeepSeek API key is invalid or lacks permission."}, status_code=401,
                                headers={"Cache-Control": "no-store"})
        return JSONResponse(result, headers={"Cache-Control": "no-store"})
    except Exception:
        raise HTTPException(500, "Assistant runtime failed; check configuration and DB permissions") from None
