"""Chinese script conversion (OpenCC) and the name normalisation the finder compares with."""
import re
import unicodedata
from functools import lru_cache

import opencc

_s2twp = opencc.OpenCC("s2twp")
_t2s = opencc.OpenCC("t2s")


def to_taiwan(text: str) -> str:
    return _s2twp.convert(text) if text else text


def to_simplified(text: str) -> str:
    return _t2s.convert(text) if text else text


@lru_cache(maxsize=4096)
def normalize(text: str) -> str:
    """Simplified, lower case, no spaces or punctuation: '藥屋少女的呢喃（藥師…）' and '药屋少女的呢喃' compare equal."""
    text = unicodedata.normalize("NFKC", text or "")
    text = to_simplified(text).lower()
    return re.sub(r"[\W_]+", "", text)


def has_cjk(text: str) -> bool:
    return bool(re.search(r"[぀-ヿ一-鿿]", text or ""))
