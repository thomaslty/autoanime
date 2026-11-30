"""Read release titles the way you read them on dmhy, and turn `:ep:` filters into regexes.

Real shapes this handles (all from dmhy, 2026-11-30):
  [ANi]  一覺醒來就有了最強裝備跟太空船 決定以自家獨棟建築為目標當傭兵自由過活 - 09 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]
  [搬運][ANi] 一覺醒來就有了最強裝備跟太空船 … - 02 [1080P][Baha]…          (repost, one space)
  [ANi] Sousou no Frieren S02 /  葬送的芙莉蓮 第二季 - 38 [1080P][Baha][WEB-DL][AAC AVC][CHT][MP4]
  【豌豆字幕組】[藥屋少女的呢喃（藥師少女的獨語）/ Kusuriya no Hitorigoto S3][09(57)][繁體][1080P][MP4]
  【喵萌奶茶屋】★10月新番★[藥師少女的獨語 / 藥屋少女的呢喃 / Kusuriya no Hitorigoto][55][1080p][繁日雙語]
  六四位元字幕組★與暗黑召喚師秘密戀愛中 Dark Summoner to Dekiteiru★08★1920x1080★AVC AAC MP4★繁體中文
  [DBD-Raws][药屋少女的呢喃 第二季/Kusuriya no Hitorigoto S2][01-24TV全集+SP][1080P][BDRip]…   (pack)
"""
import re
from dataclasses import dataclass, field

REPOST = re.compile(r"^\s*\[搬運\]\s*")
GROUP = re.compile(r"^\s*[【\[]([^】\]]+)[】\]]")
GROUP_STAR = re.compile(r"^\s*([^\s★\[【]{2,20})★")

CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
SEASON_PATTERNS = [
    re.compile(r"\bS(\d{1,2})(?:E\d+)?\b", re.I),
    re.compile(r"第\s*([一二三四五六七八九十\d]{1,3})\s*[季期]"),
    re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)\s+Season\b", re.I),
    re.compile(r"\bSeason\s*(\d{1,2})\b", re.I),
]

# A range is a pack: "01-12", "[01-24TV全集+SP]", "EP01-24", "25-48".
RANGE = re.compile(r"(?:^|[\[\s【(（EPep])(\d{1,3})\s*[-~～]\s*(\d{1,3})(?=$|[\]\s】)）+A-Za-z一-鿿])")
PACK_WORDS = re.compile(r"合集|全集|季度全集|\bFin\b|\bBatch\b|\bComplete\b|Vol\s*\d+\s*-\s*\d+", re.I)

# Where the episode number sits, most specific first. Each has one group "ep"; v2 may follow.
EPISODE_PATTERNS = [
    re.compile(r"\[(?P<ep>\d{1,3})\((?P<abs>\d{1,4})\)\]"),           # [09(57)]
    re.compile(r"\bS\d{1,2}E(?P<ep>\d{1,4})(?:v\d)?\b", re.I),          # S01E05
    re.compile(r"\s-\s+(?P<ep>\d{1,4})(?:v\d)?(?=[\s\[(（]|$)"),         # " - 09 ["
    re.compile(r"第\s*(?P<ep>\d{1,4})\s*[話话集]"),                     # 第24话
    re.compile(r"★(?P<ep>\d{1,4})(?:v\d)?★"),                            # ★08★
    re.compile(r"[\[【](?P<ep>\d{1,4})(?:v\d)?(?:\s*END)?[\]】]", re.I),   # [53] [12v2] [12 END]
    re.compile(r"\bEP?\s?(?P<ep>\d{1,4})(?:v\d)?\b", re.I),             # EP05
]
NOT_EPISODE = {480, 540, 576, 720, 1080, 1440, 2160}

RESOLUTION = [
    (re.compile(r"2160[pP]|4K|3840x2160", re.I), "2160p"),
    (re.compile(r"1080[pP]|1920x1080", re.I), "1080p"),
    (re.compile(r"720[pP]|1280x720", re.I), "720p"),
]
VERSION = re.compile(r"(?:\d)v(\d)\b|\[v(\d)\]", re.I)


@dataclass
class ParsedTitle:
    title: str
    repost: bool = False
    group: str | None = None
    episode: int | None = None
    episode_absolute: int | None = None
    episode_span: tuple[int, int] | None = None
    episode_range: tuple[int, int] | None = None
    season: int | None = None
    resolution: str | None = None
    subtitles: str | None = None
    codec: str | None = None
    version: int = 1
    tags: list[str] = field(default_factory=list)

    @property
    def is_pack(self) -> bool:
        return self.episode_range is not None


def collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def strip_repost(title: str) -> str:
    return REPOST.sub("", title)


def group_of(title: str) -> str | None:
    rest = strip_repost(title)
    m = GROUP.match(rest)
    if m:
        name = m.group(1).strip()
        # "[個人製作合集]【喵萌奶茶屋】…": the second bracket is the group.
        if "合集" in name or "搬運" == name:
            m2 = GROUP.match(rest[m.end():])
            if m2:
                return m2.group(1).strip()
        return name
    m = GROUP_STAR.match(rest)
    return m.group(1) if m else None


def _cn(text: str) -> int | None:
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if text.startswith("十"):
        return 10 + CN_NUM.get(text[1:], 0)
    if text.endswith("十"):
        return CN_NUM.get(text[0], 0) * 10
    if len(text) == 2 and text[1] in CN_NUM and text[0] in CN_NUM:
        return CN_NUM[text[0]] * 10 + CN_NUM[text[1]]
    return CN_NUM.get(text)


def season_of(title: str) -> int | None:
    for pattern in SEASON_PATTERNS:
        m = pattern.search(title)
        if m:
            value = _cn(m.group(1))
            if value:
                return value
    return None


def _subtitles(title: str) -> str | None:
    t = title
    trad = bool(re.search(r"繁|CHT|BIG5|TC\b", t, re.I))
    simp = bool(re.search(r"简|簡|CHS|GB\b|SC\b", t, re.I))
    hard = "内嵌" in t or "內嵌" in t or "HardSub" in t
    soft = "内封" in t or "內封" in t or "外挂" in t or "外掛" in t
    if not trad and not simp:
        return None
    base = "繁簡" if trad and simp else "繁" if trad else "簡"
    japanese = bool(re.search(r"[繁简簡]日|日[繁简簡]|JP", t))
    lang = base + "日" if japanese else base if len(base) == 2 else base + "體"
    return lang + ("內封" if soft else "內嵌" if hard else "")


def parse(title: str) -> ParsedTitle:
    p = ParsedTitle(title=title)
    p.repost = bool(REPOST.match(title))
    rest = strip_repost(title)
    p.group = group_of(title)
    body = rest
    gm = GROUP.match(rest) or GROUP_STAR.match(rest)
    if gm:
        body = rest[gm.end():]
    offset = len(title) - len(body)

    if PACK_WORDS.search(body):
        r = RANGE.search(body)
        p.episode_range = (int(r.group(1)), int(r.group(2))) if r else (0, 0)
    else:
        for r in RANGE.finditer(body):
            a, b = int(r.group(1)), int(r.group(2))
            if 0 <= a < b <= 999 and not (a >= 19 and b >= 1900):
                p.episode_range = (a, b)
                break

    if not p.is_pack:
        for pattern in EPISODE_PATTERNS:
            for m in pattern.finditer(body):
                value = int(m.group("ep"))
                if value in NOT_EPISODE or (1900 <= value <= 2100):
                    continue
                # "10月新番" is a month, not an episode.
                if body[m.end("ep"):m.end("ep") + 1] == "月":
                    continue
                p.episode = value
                p.episode_span = (offset + m.start("ep"), offset + m.end("ep"))
                if "abs" in m.groupdict() and m.group("abs"):
                    p.episode_absolute = int(m.group("abs"))
                break
            if p.episode is not None:
                break

    p.season = season_of(body)
    for pattern, name in RESOLUTION:
        if pattern.search(title):
            p.resolution = name
            break
    p.subtitles = _subtitles(body)
    if re.search(r"HEVC|H\.?265|x265", title, re.I):
        p.codec = "HEVC" + (" 10-bit" if re.search(r"10-?bit|Ma10p", title, re.I) else "")
    elif re.search(r"AVC|H\.?264|x264", title, re.I):
        p.codec = "AVC"
    v = VERSION.search(title)
    if v:
        p.version = int(v.group(1) or v.group(2))
    return p


def quality_source(title: str) -> str:
    """Sonarr's source name from a release title."""
    if re.search(r"web-?dl", title, re.I):
        return "WEBDL"
    if re.search(r"web-?rip", title, re.I):
        return "WEBRip"
    if re.search(r"blu-?ray|bdrip|\bbd\b", title, re.I):
        return "Bluray"
    if re.search(r"\bweb\b|baha|crunchyroll|\bcr\b|netflix|viutv", title, re.I):
        return "WEBDL"
    return "HDTV"


# --- `:ep:` filters -------------------------------------------------------------------

EP_TOKEN = ":ep:"
ANY_TOKEN = ":*:"


class FilterError(ValueError):
    pass


def filter_to_regex(episode_filter: str) -> re.Pattern:
    """`:ep:` reads the episode number where it sits, `:*:` is any text, everything else is literal.
    Spaces collapse to one and a leading `[搬運]` repost prefix is always allowed."""
    if EP_TOKEN not in episode_filter:
        raise FilterError("filter_missing_ep")
    text = collapse(episode_filter)
    out = []
    for part in re.split(r"(:ep:|:\*:)", text):
        if part == EP_TOKEN:
            out.append(r"(?P<ep>\d{1,4})(?:v\d)?" if "(?P<ep>" not in "".join(out) else r"\d{1,4}")
        elif part == ANY_TOKEN:
            out.append(r".*?")
        elif part:
            out.append(r"\s+".join(re.escape(w) for w in part.split(" ")) if part.strip() else r"\s+")
    return re.compile("".join(out), re.I)


def match(episode_filter: str, title: str, offset: int = 0) -> tuple[int, int] | None:
    """(rss episode, episode after offset) when the filter matches the title, else None."""
    m = filter_to_regex(episode_filter).search(collapse(strip_repost(title)))
    if not m:
        return None
    rss = int(m.group("ep"))
    return rss, rss - offset


def build_filter(title: str, parsed: ParsedTitle | None = None) -> str:
    """A filter from one real title: the text after the group up to the episode, `:ep:`,
    the next tag, then `:*:` and the subtitle-language tag so a 简体 twin is not matched."""
    p = parsed or parse(title)
    if not p.episode_span:
        raise FilterError("no_episode")
    start, end = p.episode_span
    rest = strip_repost(title)
    shift = len(title) - len(rest)
    head = rest[: start - shift]
    gm = GROUP.match(head) or GROUP_STAR.match(head)
    if gm:
        head = head[gm.end():]
    head = re.sub(r"^\s*★[^★]*★", ":*:", head)  # "★10月新番★" changes every season
    head = collapse(head) + (" " if head[-1:].isspace() else "")
    tail = title[end:]
    m = re.match(r"(?:v\d)?(\([^)]*\))?(\s*[\]】★]|\s+\[[^\]]*\]|\s+\S+)?", tail)
    keep = re.sub(r"^v\d", "", tail[: m.end()])
    keep = re.sub(r"\(\d+\)", "(:*:)", keep)
    keep = (" " if keep[:1].isspace() else "") + collapse(keep)
    lang = re.search(r"[\[【★](繁[^\]】★]*|CHT|BIG5)[\]】★]?", tail[m.end():])
    return f"{head}{EP_TOKEN}{keep}{ANY_TOKEN}{lang.group(1) if lang else ''}"
