"""Optional LLM checker (any OpenAI-compatible endpoint). It only judges what code is unsure of and never acts."""
import json
import re
import time
from dataclasses import dataclass

import httpx

from app.config import get_settings
from app.services.http import client

_cache: dict[tuple, "LlmVerdict"] = {}


@dataclass
class LlmVerdict:
    same: bool
    confidence: float
    reason: str


PROMPT = """You check anime release titles for an anime downloader.
Show: Traditional Chinese name「{name_zh}」, Japanese name「{name_ja}」, English name "{name_en}", season {season}, first aired {premiere}.
Known other names: {aliases}
Release titles from one group:
{titles}
Is this the same show and season? Reply with JSON only:
{{"same": true or false, "confidence": 0.0 to 1.0, "reason": "one sentence in Traditional Chinese (Taiwan)"}}"""


async def ping() -> dict:
    s = get_settings()
    started = time.monotonic()
    r = await client().post(f"{s.llm_base_url.rstrip('/')}/chat/completions", timeout=60,
                            headers={"Authorization": f"Bearer {s.llm_api_key}"},
                            json={"model": s.llm_model, "messages": [{"role": "user", "content": "Reply with: yes"}], "max_tokens": 2000})
    r.raise_for_status()
    return {"ok": True, "model": s.llm_model, "latencyMs": int((time.monotonic() - started) * 1000)}


def _json(text: str) -> dict | None:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


async def same_show(*, name_zh: str, name_ja: str, name_en: str | None, season: int, premiere: str | None,
                    aliases: list[str], sample_titles: list[str]) -> LlmVerdict | None:
    """None when the LLM is not set up or does not answer: the candidate then waits for you."""
    s = get_settings()
    if not s.llm_configured:
        return None
    key = (name_zh, season, tuple(sample_titles[:3]))
    if key in _cache:
        return _cache[key]
    prompt = PROMPT.format(name_zh=name_zh, name_ja=name_ja, name_en=name_en or "", season=season, premiere=premiere or "unknown",
                           aliases=", ".join(aliases[:12]) or "none", titles="\n".join(f"- {t}" for t in sample_titles[:5]))
    try:
        r = await client().post(f"{s.llm_base_url.rstrip('/')}/chat/completions", timeout=120,
                                headers={"Authorization": f"Bearer {s.llm_api_key}"},
                                json={"model": s.llm_model, "messages": [{"role": "user", "content": prompt}],
                                      "max_tokens": 4000, "temperature": 0})
        r.raise_for_status()
        msg = r.json()["choices"][0]["message"]
        data = _json(msg.get("content") or "") or _json(msg.get("reasoning_content") or "")
    except (httpx.HTTPError, KeyError, ValueError):
        return None
    if not data or "same" not in data:
        return None
    verdict = LlmVerdict(same=bool(data["same"]), confidence=float(data.get("confidence") or 0), reason=str(data.get("reason") or ""))
    _cache[key] = verdict
    return verdict
