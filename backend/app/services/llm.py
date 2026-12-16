"""Optional LLM checker (any OpenAI-compatible endpoint). It only judges what code is unsure of and never acts."""
import base64
import json
import logging
import re
import time
from dataclasses import dataclass, field

import httpx

from app.config import get_settings
from app.services import settings_row
from app.services.http import client

log = logging.getLogger(__name__)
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
    except (httpx.HTTPError, KeyError, ValueError) as e:
        log.warning("same-show check for %s season %d: no answer (%s), the release waits for you", name_zh, season, type(e).__name__)
        return None
    if not data or "same" not in data:
        log.warning("same-show check for %s season %d: the answer held no verdict, the release waits for you: %s",
                    name_zh, season, (msg.get("content") or "")[:2000])
        return None
    verdict = LlmVerdict(same=bool(data["same"]), confidence=float(data.get("confidence") or 0), reason=str(data.get("reason") or ""))
    _cache[key] = verdict
    return verdict


async def ai_on(session) -> bool:
    """The AI is used when .env names an endpoint and Settings → AI is on."""
    if not get_settings().llm_configured:
        return False
    row = await settings_row.load(session)
    return bool(row and row.llm_enabled)


async def _ask(content, *, what: str, max_tokens: int = 4000) -> dict | None:
    """One chat call; the JSON object in the answer, or None when the AI is not set up or does not answer."""
    s = get_settings()
    if not s.llm_configured:
        return None
    started = time.monotonic()
    shown = content if isinstance(content, str) else " ".join(p.get("text", "[image]") for p in content)
    log.debug("%s prompt: %s", what, shown[:2000])
    try:
        r = await client().post(f"{s.llm_base_url.rstrip('/')}/chat/completions", timeout=180,
                                headers={"Authorization": f"Bearer {s.llm_api_key}"},
                                json={"model": s.llm_model, "messages": [{"role": "user", "content": content}],
                                      "max_tokens": max_tokens, "temperature": 0})
        r.raise_for_status()
        msg = r.json()["choices"][0]["message"]
        answer = msg.get("content") or ""
        data = _json(answer) or _json(msg.get("reasoning_content") or "")
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
        log.warning("%s: no answer (%s), the code decides", what, type(e).__name__)
        return None
    log.debug("%s answer: %s", what, answer[:2000])
    if not isinstance(data, dict):
        log.warning("%s: the answer held no JSON, the code decides", what)
        return None
    log.info("%s: asked, answered in %.1f s", what, time.monotonic() - started)
    return data


def _confidence(v) -> float:
    try:
        return max(0.0, min(1.0, float(v)))
    except (TypeError, ValueError):
        return 0.0


@dataclass
class GroupGuess:
    name: str
    confidence: float
    reason: str


SUBGROUP_PROMPT = """You read anime release titles from dmhy for an anime downloader. They all come from one RSS link, and code
found no release group in brackets at their start.
Titles:
{titles}
Which release group (字幕組 or encoder) made these? Write its name exactly as the titles write it.
Reply with JSON only:
{{"name": "the group's name, or empty when the titles do not say", "confidence": 0.0 to 1.0, "reason": "one sentence in Traditional Chinese (Taiwan)"}}"""


async def subgroup_name(titles: list[str]) -> GroupGuess | None:
    """The group of titles code could not read, one call on up to 5 titles. None when the AI is not set up, does not answer,
    or names a group none of the titles holds: the name then waits for you."""
    titles = titles[:5]
    if not titles:
        return None
    data = await _ask(SUBGROUP_PROMPT.format(titles="\n".join(f"- {t}" for t in titles)), what="subgroup name")
    if not data:
        return None
    name = str(data.get("name") or "").strip()
    if not name:
        log.info("subgroup name: the AI found no group name in the titles, so you decide")
        return None
    if not any(name.lower() in t.lower() for t in titles):
        log.warning("subgroup name: the AI named %r, which no title holds, so you decide", name[:100])
        return None
    return GroupGuess(name, _confidence(data.get("confidence")), str(data.get("reason") or ""))


@dataclass
class FolderGuess:
    name_ja: str
    name_en: str
    confidence: float
    reason: str


FOLDER_PROMPT = """You name the anime in a folder of an anime library. Code could not tell which show it is.
Folder: {folder}
Files in it: {files}
Reply with JSON only. Give the show's official titles, not the words of the folder:
{{"name_ja": "official Japanese title", "name_en": "official English title or empty", "confidence": 0.0 to 1.0, "reason": "one sentence in Traditional Chinese (Taiwan)"}}
When you do not know the show, answer empty titles and confidence 0."""
_folders: dict[str, FolderGuess] = {}  # an answer is kept while the app runs: one takes up to a minute


async def folder_show(folder: str, files: list[str]) -> FolderGuess | None:
    """The show in a folder code can't name. The AI answers a name, never an id: code looks the name up on TMDB. None when
    the AI is not set up, does not answer or does not know."""
    if folder in _folders:
        return _folders[folder]
    data = await _ask(FOLDER_PROMPT.format(folder=folder, files=", ".join(files[:5]) or "none"), what="folder show")
    name_ja, name_en = (str((data or {}).get(k) or "").strip() for k in ("name_ja", "name_en"))
    if not (name_ja or name_en):
        return None
    _folders[folder] = FolderGuess(name_ja, name_en, _confidence(data.get("confidence")), str(data.get("reason") or ""))
    return _folders[folder]


@dataclass
class PackSeason:
    season: int | None     # None: not one whole season of this show
    confidence: float
    reason: str


PACKS_PROMPT = """You read whole-season release titles from dmhy for an anime downloader.
Show: {show}
Its seasons (number: episodes, first aired): {seasons}
We look for season {target}. Code could not tell which season these titles hold:
{titles}
For each title, say which season it holds: one season number, or null when it is not one whole season of this show.
Groups often number a later season on from the earlier ones (season 2 as 25-48), and a pack posted before a season began cannot hold it.
Reply with JSON only:
{{"titles": [{{"n": 1, "season": 2 or null, "confidence": 0.0 to 1.0, "reason": "one sentence in Traditional Chinese (Taiwan)"}}]}}"""


async def pack_seasons(*, show: str, seasons: list[tuple[int, int, str | None]], target: int,
                       titles: list[tuple[str, str]]) -> dict[int, PackSeason] | None:
    """Which season each title (with its posted date) holds, by its index in `titles`. None when the AI is not set up or
    does not answer: code's reading stands, and what it can't place waits for you."""
    lines = "\n".join(f"{i}. {t} (posted {d})" for i, (t, d) in enumerate(titles, 1))
    data = await _ask(PACKS_PROMPT.format(show=show, target=target, titles=lines,
                                          seasons="; ".join(f"{n}: {c} episodes, {d or 'unknown'}" for n, c, d in seasons)),
                      what="pack seasons")
    if data is None or not isinstance(data.get("titles"), list):
        return None
    out = {}
    for row in data["titles"]:
        if not isinstance(row, dict):
            continue
        try:
            n = int(row.get("n"))
        except (TypeError, ValueError):
            continue
        if not 1 <= n <= len(titles):
            continue
        s = row.get("season")
        season = int(s) if isinstance(s, (int, float)) and not isinstance(s, bool) else int(s) if isinstance(s, str) and s.isdigit() else None
        out[n - 1] = PackSeason(season=season, confidence=_confidence(row.get("confidence")), reason=str(row.get("reason") or ""))
    return out


@dataclass
class FrameVerdict:
    seen: bool
    traditional: bool
    confidence: float
    reason: str


FRAMES_PROMPT = """These {n} frames come from one anime episode, taken where a subtitle line should be on screen.
Look at the bottom and top of each picture. Are Chinese subtitles drawn on the picture, and are they Traditional Chinese?
Reply with JSON only:
{{"seen": true or false, "traditional": true or false, "confidence": 0.0 to 1.0, "reason": "one sentence in Traditional Chinese (Taiwan)"}}"""


async def frames_show_subtitles(jpegs: list[bytes]) -> FrameVerdict | None:
    """The picture check: one call with every frame. None when the AI is not set up or does not answer."""
    if not jpegs:
        return None
    parts = [{"type": "text", "text": FRAMES_PROMPT.format(n=len(jpegs))}]
    parts += [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(j).decode()}} for j in jpegs]
    data = await _ask(parts, what="picture check")
    if not data or "seen" not in data:
        return None
    return FrameVerdict(seen=bool(data["seen"]), traditional=bool(data.get("traditional")),
                        confidence=_confidence(data.get("confidence")), reason=str(data.get("reason") or ""))


@dataclass
class FolderVerdict:
    season: int | None
    season_confidence: float
    season_note: str
    episodes: dict[int, int | None] = field(default_factory=dict)   # file index → episode number, None = not an episode
    folders_confidence: float = 0.0
    folders_note: str = ""


FOLDERS_PROMPT = """You read the file list of one anime torrent for an anime downloader.
Torrent title: {title}
Show: {show}
Its seasons (number: episodes, first aired): {seasons}
Files (index · path · size):
{files}
Which files are episodes of the show, and which episode number of the season is each one? Which season is it?
Fonts, subtitle archives, extras (NCOP, NCED, menus, PV, CM), music and scans are not episodes.
Reply with JSON only:
{{"season": number, "seasonConfidence": 0.0 to 1.0, "seasonNote": "one sentence in Traditional Chinese (Taiwan)",
"files": [{{"index": number, "episode": number or null}}],
"confidence": 0.0 to 1.0, "note": "one sentence in Traditional Chinese (Taiwan) on what the folders hold"}}"""


async def read_folders(*, title: str, files: list[tuple[int, str, int]], show: str,
                       seasons: list[tuple[int, int, str | None]]) -> FolderVerdict | None:
    """The collection's AI step. files: (index, path, size bytes); seasons: (number, episode count, first aired)."""
    listed = "\n".join(f"{i} · {path} · {size / 1048576:.0f} MB" for i, path, size in files[:400])
    prompt = FOLDERS_PROMPT.format(title=title, show=show, files=listed,
                                   seasons=", ".join(f"{n}: {c} ep, {d or 'unknown'}" for n, c, d in seasons) or "unknown")
    data = await _ask(prompt, what="collection folders", max_tokens=8000)
    if not data or not isinstance(data.get("files"), list):
        return None
    known = {i for i, _, _ in files}
    episodes: dict[int, int | None] = {}
    for f in data["files"]:
        if not isinstance(f, dict) or f.get("index") not in known:
            continue
        ep = f.get("episode")
        episodes[f["index"]] = int(ep) if isinstance(ep, (int, float)) and ep > 0 else None
    season = data.get("season")
    return FolderVerdict(season=int(season) if isinstance(season, (int, float)) and season >= 0 else None,
                         season_confidence=_confidence(data.get("seasonConfidence")), season_note=str(data.get("seasonNote") or ""),
                         episodes=episodes, folders_confidence=_confidence(data.get("confidence")), folders_note=str(data.get("note") or ""))


@dataclass
class TitleRead:
    """What the AI read about one release title's subtitles."""
    source: str | None          # track | file | burned_in; None: none, or the title does not say
    languages: list[str]        # zh-Hant, zh-Hans
    reason: str


TITLES_PROMPT = """You read anime release titles for an anime downloader. Code could not tell from these titles where their
Chinese subtitles are. For each title, say:
- "track": a subtitle track inside the video file (内封, soft subtitles)
- "file": a separate subtitle file (外挂)
- "burned_in": on the picture (内嵌, hard subtitles)
- "none": no Chinese subtitles, or the title does not say
Titles (index · title):
{titles}
Reply with JSON only:
{{"titles": [{{"index": number, "source": "track" or "file" or "burned_in" or "none", "languages": ["zh-Hant" and/or "zh-Hans"],
"reason": "one sentence in Traditional Chinese (Taiwan)"}}]}}"""
SOURCES = ("track", "file", "burned_in")
LANGUAGES = ("zh-Hant", "zh-Hans")


async def subtitles_in_titles(titles: list[str]) -> dict[str, TitleRead] | None:
    """Find releases' AI step, one call for every title code could not read; None when the AI is not set up or does not answer."""
    if not titles:
        return {}
    data = await _ask(TITLES_PROMPT.format(titles="\n".join(f"{i} · {t}" for i, t in enumerate(titles))), what="subtitles in titles")
    if not data or not isinstance(data.get("titles"), list):
        return None
    reads: dict[str, TitleRead] = {}
    for row in data["titles"]:
        if not isinstance(row, dict) or not isinstance(row.get("index"), int) or not 0 <= row["index"] < len(titles):
            continue
        source = row.get("source") if row.get("source") in SOURCES else None
        languages = [l for l in (row.get("languages") or []) if l in LANGUAGES] if source else []
        reads[titles[row["index"]]] = TitleRead(source, sorted(languages), str(row.get("reason") or ""))
    return reads
