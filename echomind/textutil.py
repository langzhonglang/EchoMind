"""文本规范化、标签归一化与 JSON 解析工具。"""
from __future__ import annotations

import json
import math
import re
import time
from typing import Any, Iterable

MOODS = ["治愈", "元气", "深夜", "孤独", "怀旧", "浪漫", "专注", "热血", "平静", "忧郁"]
SCENES = ["通勤", "学习", "健身", "睡前", "咖啡馆", "雨天", "派对", "旅行", "加班", "独处", "深夜"]
GENRES = [
    "Indie Pop", "Synthwave", "Dream Pop", "民谣", "EDM", "Lo-fi", "Post Rock",
    "City Pop", "Metal", "Jazz", "Indie Rock", "Pop Rock", "Bedroom Pop", "Ambient",
    "R&B", "Future Bass", "Bossa Nova", "Synth Pop", "Folk", "Techno", "Ballad", "Soul",
]
LANGS = ["华语", "英语", "纯音乐"]

MOOD_SYNONYMS = {
    "安静": "平静", "放松": "平静", "舒缓": "平静", "轻松": "平静", "平静": "平静",
    "开心": "元气", "快乐": "元气", "活力": "元气", "兴奋": "元气", "元气": "元气",
    "伤感": "忧郁", "难过": "忧郁", "emo": "忧郁", "悲伤": "忧郁", "低落": "忧郁", "忧郁": "忧郁",
    "怀旧": "怀旧", "复古": "怀旧", "回忆": "怀旧",
    "浪漫": "浪漫", "甜蜜": "浪漫", "恋爱": "浪漫",
    "专注": "专注", "集中": "专注", "学习": "专注", "study": "专注", "focus": "专注",
    "热血": "热血", "燃": "热血", "励志": "热血", "有力量": "热血",
    "治愈": "治愈", "温暖": "治愈", "疗愈": "治愈",
    "孤独": "孤独", "寂寞": "孤独", "独处": "孤独",
    "深夜": "深夜", "夜晚": "深夜", "熬夜": "深夜", "night": "深夜",
    "chill": "平静", "relax": "平静", "sad": "忧郁", "happy": "元气",
}

SCENE_SYNONYMS = {
    "写代码": "学习", "编程": "学习", "工作": "加班", "自习": "学习", "图书馆": "学习", "学习": "学习",
    "跑步": "健身", "运动": "健身", "撸铁": "健身", "锻炼": "健身", "健身": "健身",
    "睡觉": "睡前", "入睡": "睡前", "助眠": "睡前", "晚安": "睡前", "睡前": "睡前",
    "咖啡": "咖啡馆", "下午茶": "咖啡馆", "看书": "咖啡馆", "阅读": "咖啡馆", "咖啡馆": "咖啡馆",
    "下雨": "雨天", "雨天": "雨天", "阴天": "雨天",
    "蹦迪": "派对", "聚会": "派对", "夜店": "派对", "派对": "派对",
    "自驾": "旅行", "公路": "旅行", "出游": "旅行", "海边": "旅行", "旅行": "旅行",
    "上班": "通勤", "地铁": "通勤", "公交": "通勤", "开车": "通勤", "通勤": "通勤",
    "独处": "独处", "一个人": "独处", "发呆": "独处", "寂寞": "独处",
    "深夜": "深夜", "半夜": "深夜", "凌晨": "深夜",
    "加班": "加班", "熬夜工作": "加班",
    "night": "深夜", "study": "学习", "coding": "学习", "work": "加班",
    "workout": "健身", "sleep": "睡前",
}

GENRE_SYNONYMS = {
    "电子": "EDM", "电音": "EDM", "edm": "EDM", "electronic": "EDM", "synth": "Synthwave", "合成器": "Synthwave",
    "摇滚": "Indie Rock", "rock": "Indie Rock", "吉他": "Indie Rock",
    "民谣": "民谣", "folk": "Folk", "清新": "Folk",
    "爵士": "Jazz", "jazz": "Jazz", "慵懒": "Jazz", "蓝调": "Soul", "soul": "Soul",
    "r&b": "R&B", "rnb": "R&B",
    "lofi": "Lo-fi", "lo-fi": "Lo-fi", "低保真": "Lo-fi", "白噪音": "Ambient",
    "流行": "Indie Pop", "pop": "Indie Pop", "热门": "Indie Pop",
    "纯音乐": "Ambient", "轻音乐": "Ambient", "器乐": "Ambient", "ambient": "Ambient",
    "instrumental": "Ambient", "chill": "Lo-fi",
    "城市流行": "City Pop", "city pop": "City Pop",
    "梦幻": "Dream Pop", "dream pop": "Dream Pop",
    "金属": "Metal", "metal": "Metal",
    "说唱": "", "rap": "", "嘻哈": "", "古典": "", "classical": "",
}

LANG_SYNONYMS = {
    "中文": "华语", "华语": "华语", "国语": "华语", "汉语": "华语", "chinese": "华语",
    "英文": "英语", "英语": "英语", "欧美": "英语", "english": "英语",
    "纯音乐": "纯音乐", "无人声": "纯音乐", "器乐": "纯音乐", "instrumental": "纯音乐",
}

_STOPWORDS = {
    "的", "了", "是", "在", "和", "与", "也", "就", "都", "而", "及", "或", "一个", "什么",
    "怎么", "如何", "为什么", "可以", "应该", "需要", "这", "那", "我", "你", "他", "她",
    "想", "要", "听", "歌", "歌曲", "音乐", "一下", "哪些", "有", "吗", "呢", "吧", "啊",
    "the", "a", "an", "and", "or", "to", "of", "in", "is", "are", "for", "with",
}


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def safe_int(value: Any, default: int) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def safe_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def normalize_tag(raw: Any, canonical: Iterable[str], synonyms: dict[str, str]) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    canon = list(canonical)
    for item in canon:
        if text.lower() == item.lower():
            return item
    key = text.lower()
    mapped = synonyms.get(key)
    if mapped is None:
        for k, v in synonyms.items():
            if k and k in key:
                mapped = v
                break
    if mapped in canon:
        return mapped
    return None


def normalize_list(raw: Any, canonical: Iterable[str], synonyms: dict[str, str], limit: int = 8) -> list[str]:
    if not isinstance(raw, list):
        raw = [raw] if raw else []
    out: list[str] = []
    for item in raw:
        tag = normalize_tag(item, canonical, synonyms)
        if tag and tag not in out:
            out.append(tag)
        if len(out) >= limit:
            break
    return out


def normalize_lang(raw: Any, default: str = "any") -> str:
    if raw is None:
        return default
    text = str(raw).strip()
    if not text or text.lower() in {"any", "不限", "auto"}:
        return default
    mapped = LANG_SYNONYMS.get(text.lower()) or LANG_SYNONYMS.get(text)
    return mapped if mapped in LANGS else default


def tokenize(text: str) -> list[str]:
    """中文按二元/三元组，英文按词。用于 BM25 与哈希向量。"""
    text = (text or "").lower()
    tokens: list[str] = []
    for word in re.findall(r"[a-z][a-z0-9&+#.-]*|\d+", text):
        if word not in _STOPWORDS:
            tokens.append(word)
    for seq in re.findall(r"[\u4e00-\u9fff]+", text):
        # 单字会把“不/在/的”等常见字算作命中，让无关问题获得虚高 BM25 分数；
        # 只有整个片段就是一个字时才保留单字（例如“雨”）。
        if len(seq) == 1:
            if seq not in _STOPWORDS:
                tokens.append(seq)
        else:
            grams2 = [seq[i:i + 2] for i in range(len(seq) - 1)]
            tokens.extend(g for g in grams2 if all(ch not in _STOPWORDS for ch in g))
            if len(seq) >= 3:
                grams3 = [seq[i:i + 3] for i in range(len(seq) - 2)]
                tokens.extend(g for g in grams3 if all(ch not in _STOPWORDS for ch in g))
    return [t for t in tokens if t not in _STOPWORDS and t.strip()]


def hash_token(token: str, dim: int) -> tuple[int, float]:
    """带符号的稳定哈希：同一 token 总落到同一维，符号用于降低碰撞偏差。"""
    h = 2166136261
    for ch in token:
        h ^= ord(ch)
        h = (h * 16777619) & 0xFFFFFFFF
    sign = 1.0 if (h & 1) else -1.0
    return h % dim, sign


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def extract_json(text: str) -> Any:
    """从模型输出中提取第一个 JSON 对象/数组，容忍代码围栏和前后说明。"""
    if not text:
        raise ValueError("empty model output")
    cleaned = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", cleaned, re.S | re.I)
    if fenced:
        cleaned = fenced.group(1).strip()

    # 先直接尝试，模型通常被要求只输出 JSON
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # 扫描第一个平衡的 {...} 或 [...]
    start = None
    opener = ""
    for i, ch in enumerate(cleaned):
        if ch in "{[":
            start = i
            opener = ch
            break
    if start is None:
        raise ValueError("no JSON object found")
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(cleaned)):
        ch = cleaned[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                candidate = cleaned[start:i + 1]
                return json.loads(candidate)
    raise ValueError("unbalanced JSON object")


def now_ms() -> int:
    return int(time.time() * 1000)


def iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def truncate(text: Any, limit: int = 120) -> str:
    s = str(text if text is not None else "")
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= limit else s[:limit] + "…"
