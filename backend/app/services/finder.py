"""Find a season's releases the way you would by hand, then build its link, filter and offset.

Code does the work: keywords, dmhy search across every group, title parsing, the name, season, date and
episode checks, ranking by your subgroup list, the link and the filter. The LLM is asked only about a group
code is unsure of (a romaji-only title), and its answer is shown as such. Off or down, that group waits for you.
"""
import asyncio
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Anime, AnimeAlias, AnimeEpisode, AnimeSeason, Subgroup
from app.services import dmhy, llm, media, subgroups, titles
from app.services.names import has_cjk, normalize

SEASON_WORDS = re.compile(r"\s*(第\s*[一二三四五六七八九十\d]+\s*[季期]|Season\s*\d+|\d+(?:st|nd|rd|th)\s+Season|S\d{1,2})\s*$", re.I)
SPLIT = re.compile(r"[\s【】「」『』（）()？?！!～~：:，,。、×・/／\-－—]+")
CONFIDENCE = {"ok": 0.97, "ok_simplified": 0.93, "ok_original": 0.93, "romaji_only": 0.62}
UNSURE = 0.9


@dataclass
class SeasonQuery:
    name_zh: str
    name_original: str = ""
    name_en: str | None = None
    season_number: int = 1
    episode_count: int = 12
    premiere: date | None = None
    previous_season_episodes: int = 0
    aliases: list[str] = field(default_factory=list)
    keywords: list[str] | None = None
    aired: int = 0


@dataclass
class Hit:
    item: dmhy.FeedItem
    parsed: titles.ParsedTitle
    keywords: set[str]


def base_name(name: str) -> str:
    return SEASON_WORDS.sub("", name or "").strip()


def keywords(name_zh: str, name_original: str = "", aliases: list[str] | None = None) -> list[str]:
    """2–3 short, distinctive parts of the name, the way you search dmhy by hand."""
    chunks = [c for c in SPLIT.split(base_name(name_zh)) if c]
    first = chunks[0] if chunks else base_name(name_zh)
    out = [first if len(first) <= 6 else first[:5]]
    if len(first) >= 10:
        out.append(first[-3:])
    elif len(chunks) > 1 and len(chunks[1]) >= 2:
        out.append(chunks[1][:5])
    romaji = next((a for a in aliases or [] if not has_cjk(a) and len(a.split()) >= 2 and len(a) >= 10), None)
    if romaji:
        out.append(" ".join(romaji.split()[:3]))
    elif name_original and has_cjk(name_original):
        jp = [c for c in SPLIT.split(name_original) if c]
        if jp and normalize(jp[0][:6]) != normalize(out[0]):
            out.append(jp[0][:6])
    seen, uniq = set(), []
    for k in out:
        if k and k not in seen:
            seen.add(k)
            uniq.append(k)
    return uniq[:3]


def _name_key(name: str) -> str:
    """The part of a name every group writes: the first chunk when the full name is long."""
    base = base_name(name)
    parts = [p for p in re.split(r"\s+", base) if p]
    if len(parts) > 1 and len(parts[0]) >= 4 and has_cjk(parts[0]):
        return parts[0]
    return base


def name_check(title: str, q: SeasonQuery) -> str | None:
    bare = re.sub(r"\s+", "", title)
    key = _name_key(q.name_zh)
    if re.sub(r"\s+", "", key) in bare:
        return "ok"
    nt = normalize(title)
    if normalize(key) and normalize(key) in nt:
        return "ok_simplified"
    original = _name_key(q.name_original) if q.name_original else ""
    if original and has_cjk(original) and normalize(original) in nt:
        return "ok_original"
    for alias in q.aliases:
        a = normalize(alias)
        if len(a) >= 8 and a in nt:
            return "ok_original" if has_cjk(alias) else "romaji_only"
    return None


def _team_of(groups: list[Subgroup], group: Subgroup | None) -> int | None:
    return group.dmhy_team_id if group else None


def _group_row(groups: list[Subgroup], g: Subgroup | None, raw: str | None) -> dict:
    if g is None:
        return {"id": None, "name": raw or "?", "priority": None, "source": "unknown", "confirmed": False, "teamId": None}
    return {"id": g.id, "name": g.name or f"dmhy team {g.dmhy_team_id}", "priority": groups.index(g) + 1,
            "source": g.subgroup_source_code, "confirmed": g.subgroup_source_code == "learned", "teamId": g.dmhy_team_id}


def _reject(hit: Hit, group: dict, code: str, **detail) -> dict:
    return {"id": f"r-{hit.item.info_hash[:10]}", "group": group, "titleSample": hit.item.title,
            "reason": {"code": code, "detail": detail}, "date": hit.item.published.date().isoformat()}


async def search(words: list[str]) -> tuple[dict[str, Hit], dict[str, int]]:
    results = await asyncio.gather(*(dmhy.fetch(dmhy.search_url(w)) for w in words), return_exceptions=True)
    hits: dict[str, Hit] = {}
    counts: dict[str, int] = {}
    errors = []
    for w, res in zip(words, results):
        if isinstance(res, Exception):
            errors.append(res)
            counts[w] = 0
            continue
        counts[w] = len(res)
        for item in res:
            h = hits.get(item.info_hash)
            if h:
                h.keywords.add(w)
            else:
                hits[item.info_hash] = Hit(item=item, parsed=titles.parse(item.title), keywords={w})
    if errors and len(errors) == len(words):
        raise errors[0]
    return hits, counts


async def find_releases(q: SeasonQuery, groups: list[Subgroup], llm_enabled: bool) -> dict:
    words = q.keywords or keywords(q.name_zh, q.name_original, [a for a in q.aliases if a != q.name_en])
    hits, counts = await search(words)
    prev, count = q.previous_season_episodes, q.episode_count
    window_start = (q.premiere - timedelta(days=3)) if q.premiere else None

    rejected: list[dict] = []
    buckets: dict[tuple, list[tuple[Hit, str, int]]] = {}
    for h in sorted(hits.values(), key=lambda h: h.item.published, reverse=True):
        p = h.parsed
        g = subgroups.find(groups, h.item.title)
        grow = _group_row(groups, g, p.group)
        check = name_check(h.item.title, q)
        if check is None:
            rejected.append(_reject(h, grow, "name_mismatch", date=h.item.published.date().isoformat()))
            continue
        if p.season and p.season != q.season_number:
            rejected.append(_reject(h, grow, "season_mismatch", found=p.season))
            continue
        if p.is_pack:
            rejected.append(_reject(h, grow, "is_pack"))
            continue
        if p.episode is None:
            rejected.append(_reject(h, grow, "no_episode"))
            continue
        if window_start and h.item.published.date() < window_start:
            rejected.append(_reject(h, grow, "date_mismatch", date=h.item.published.date().isoformat()))
            continue
        if 1 <= p.episode <= count:
            offset = 0
        elif prev and prev < p.episode <= prev + count:
            offset = prev
        else:
            rejected.append(_reject(h, grow, "episode_mismatch", episode=p.episode))
            continue
        trad = "繁" in (p.subtitles or "") or "CHT" in h.item.title.upper()
        key = (g.id if g else normalize(p.group or "?"), trad, offset)
        buckets.setdefault(key, []).append((h, check, offset))

    candidates = []
    for key, rows in buckets.items():
        rows.sort(key=lambda r: (r[0].parsed.episode or 0, r[0].parsed.repost))
        sample_hit = max(rows, key=lambda r: (not r[0].parsed.repost, r[0].parsed.episode or 0))[0]
        g = subgroups.find(groups, sample_hit.item.title)
        grow = _group_row(groups, g, sample_hit.parsed.group)
        best = min((r[1] for r in rows), key=lambda c: -CONFIDENCE[c])
        offset = rows[0][2]
        try:
            flt = titles.build_filter(sample_hit.item.title, sample_hit.parsed)
        except titles.FilterError:
            continue
        episodes = sorted({r[0].parsed.episode for r in rows})
        reposts = [r[0] for r in rows if r[0].parsed.repost]
        common = set.intersection(*(r[0].keywords for r in rows))
        keyword = min(common or sample_hit.keywords, key=len)
        team = _team_of(groups, g)
        # Reposts come from other uploaders, so a team-only link would miss them.
        by_team = bool(team) and not reposts
        group_name = grow["name"]
        link_keyword = keyword if by_team else f"{group_name} {keyword}" if group_name.isascii() else keyword
        preview = []
        for r in rows:
            m = titles.match(flt, r[0].item.title, offset)
            preview.append({"title": r[0].item.title, "rssNumber": r[0].parsed.episode,
                            "episode": m[1] if m else None, "matched": bool(m),
                            "pubDate": r[0].item.published.date().isoformat(), "repost": r[0].parsed.repost})
        p = sample_hit.parsed
        candidates.append({
            "id": f"c-{sample_hit.item.info_hash[:10]}", "group": grow, "keyword": keyword,
            "fullName": titles.collapse(titles.strip_repost(sample_hit.item.title)),
            "titleSample": sample_hit.item.title, "episodes": episodes,
            "firstDate": min(r[0].item.published for r in rows).date().isoformat(),
            "lastDate": max(r[0].item.published for r in rows).date().isoformat(),
            "resolution": (p.resolution or "").upper() or None, "subtitles": p.subtitles or "—",
            "codec": p.codec or "—", "checks": {"name": best, "season": "ok", "dates": "ok", "episodes": "ok"},
            "decidedBy": "code", "confidence": CONFIDENCE[best],
            "reposts": [{"episode": r.parsed.episode, "title": r.item.title} for r in reposts],
            "filter": flt, "offset": offset,
            "link": {"url": dmhy.search_url(link_keyword, team if by_team else None), "keyword": link_keyword,
                     "group": group_name, "teamId": team if by_team else None, "filter": flt},
            "preview": preview, "_trad": key[1],
        })

    llm_used = False
    for c in candidates:
        if c["confidence"] >= UNSURE:
            continue
        verdict = await llm.same_show(name_zh=q.name_zh, name_ja=q.name_original, name_en=q.name_en, season=q.season_number,
                                      premiere=q.premiere.isoformat() if q.premiere else None, aliases=q.aliases,
                                      sample_titles=[p["title"] for p in c["preview"]]) if llm_enabled else None
        if verdict is None:
            c["decidedBy"] = "you"
        elif verdict.same:
            llm_used = True
            c.update(decidedBy="llm", confidence=round(max(min(verdict.confidence, 0.89), 0.5), 2), llmNote=verdict.reason)
        else:
            llm_used = True
            c["decidedBy"] = "llm_rejected"
            rejected.append({"id": "r-" + c["id"], "group": c["group"], "titleSample": c["titleSample"],
                             "reason": {"code": "llm_different_show", "detail": {"reason": verdict.reason}}, "date": c["lastDate"]})
    candidates = [c for c in candidates if c["decidedBy"] != "llm_rejected"]
    # What the subtitles are: code reads the title; only the titles it cannot read go to the AI, in one call.
    for c in candidates:
        read = media.title_subtitles(c["titleSample"])
        c.update(subtitleSource=read.source, subtitleLanguages=read.languages, subtitleReadBy="code" if read.source else None,
                 subtitleNote=None)
    unread = [c for c in candidates if c["subtitleSource"] is None]
    reads = await llm.subtitles_in_titles([c["titleSample"] for c in unread]) if unread and llm_enabled else None
    for c in unread:
        r = (reads or {}).get(c["titleSample"])
        if r and r.source:
            llm_used = True
            c.update(subtitleSource=r.source, subtitleLanguages=r.languages, subtitleReadBy="llm", subtitleNote=r.reason or None)
    candidates.sort(key=lambda c: (c["group"]["priority"] or 999, 0 if c["_trad"] else 1, -c["confidence"], -len(c["episodes"])))
    for c in candidates:
        c.pop("_trad")
    best = candidates[0] if candidates else None
    offset = best["offset"] if best else 0
    return {
        "keywords": [{"text": w, "hits": counts.get(w, 0)} for w in words],
        "candidates": candidates,
        "rejected": rejected[:40],
        "rejectedTotal": len(rejected),
        "recommendedId": best["id"] if best and best["decidedBy"] != "you" else (best["id"] if best else None),
        "offsetSuggested": offset,
        "offsetReason": {"code": "previous_season", "detail": {"episodes": offset}} if offset else None,
        "aired": q.aired,
        "llmUsed": llm_used,
    }


def preview(episode_filter: str, offset: int, sample: list[dict]) -> list[dict]:
    titles.filter_to_regex(episode_filter)  # raises filter_missing_ep
    out = []
    for row in sample:
        m = titles.match(episode_filter, row["title"], offset)
        out.append({**row, "matched": bool(m), "rssNumber": m[0] if m else row.get("rssNumber"), "episode": m[1] if m else None})
    return out


async def season_query_from_db(session: AsyncSession, anime: Anime, season: AnimeSeason, *, name_zh: str | None = None,
                               keywords_: list[str] | None = None) -> SeasonQuery:
    """The same query for a tracked season, from what the 12-hourly fetch stored: no TMDB or TheTVDB call."""
    eps = (await session.scalars(select(AnimeEpisode).where(AnimeEpisode.anime_season_id == season.id)
                                 .order_by(AnimeEpisode.episode_number))).all()
    aliases = (await session.scalars(select(AnimeAlias.name).where(AnimeAlias.anime_id == anime.id).order_by(AnimeAlias.id))).all()
    today = date.today()
    return SeasonQuery(
        name_zh=name_zh or anime.name_zh, name_original=anime.name_original, name_en=anime.name_en, season_number=season.season_number,
        episode_count=len(eps) or 12, premiere=eps[0].air_date if eps else None, previous_season_episodes=season.previous_episode_count,
        aliases=list(aliases), keywords=keywords_ or None, aired=sum(1 for e in eps if e.air_date and e.air_date <= today),
    )


async def season_query(tmdb_id: int, season_number: int, *, name_zh: str | None = None, tvdb_id: int | None = None,
                       keywords_: list[str] | None = None) -> SeasonQuery:
    """Everything the finder needs about one season, from TMDB (names) and TheTVDB (numbers and dates)."""
    from app.services import tmdb, tvdb

    show = await tmdb.details(tmdb_id)
    series = await tvdb.series(tvdb_id or show.tvdb_id) if (tvdb_id or show.tvdb_id) else None
    eps = series.season(season_number) if series else []
    prev = sum(len(series.season(n)) for n in series.season_numbers if 0 < n < season_number) if series else 0
    today = date.today()
    name = name_zh or show.name_zh
    return SeasonQuery(
        name_zh=name, name_original=show.name_original, name_en=(series.name_en if series else None) or show.name_en,
        season_number=season_number, episode_count=len(eps) or 12, premiere=eps[0].air_date if eps else None,
        previous_season_episodes=prev, aliases=(series.aliases if series else []) + show.alt_titles,
        keywords=keywords_ or None, aired=sum(1 for e in eps if e.air_date and e.air_date <= today),
    )
