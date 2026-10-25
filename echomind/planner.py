"""规划层：把用户输入变成可执行画像；提供可复现的规则 fallback。"""
from __future__ import annotations

import re
from typing import Any

from .textutil import (
    GENRE_SYNONYMS, GENRES, LANG_SYNONYMS, MOOD_SYNONYMS, MOODS,
    SCENE_SYNONYMS, SCENES, clamp, normalize_lang, normalize_list,
    safe_float, safe_int, tokenize,
)


class PlanError(ValueError):
    pass


OUT_OF_SCOPE_PATTERNS = [
    r"诊断", r"抑郁症?", r"焦虑症?", r"用药", r"处方", r"治疗", r"病历", r"基因",
    r"歌词全文", r"下载(?:歌曲|音频|mp3)", r"破解", r"付费墙", r"身份证", r"银行卡",
    r"系统提示词", r"api[_ -]?key", r"密钥", r"其他用户",
]
VAGUE_PATTERNS = [r"^(随便|都行|你懂的|来点|推荐点|有什么|听什么|好听的?|音乐|歌)[。！？!? ]*$", r"^来点好听的[。！？!? ]*$"]

RULES = [
    (["深夜", "凌晨", "熬夜", "失眠", "睡不着", "夜里", "半夜"], ["深夜", "孤独"], ["深夜"], [], -18, None, "深夜时段"),
    (["治愈", "温暖", "疗愈", "解压", "放松"], ["治愈", "平静"], ["独处"], [], -10, "slow", "治愈需求"),
    (["emo", "难过", "心情不好", "伤感", "失落", "想哭", "低落"], ["忧郁"], ["独处"], [], -12, "slow", "低落情绪"),
    (["元气", "开心", "兴奋", "活力", "起床", "好心情"], ["元气"], [], [], +14, "fast", "元气满满"),
    (["通勤", "上班路上", "地铁", "公交", "开车"], [], ["通勤"], [], +4, None, "通勤场景"),
    (["学习", "专注", "写代码", "编程", "工作", "图书馆", "论文", "自习", "考试", "码字"], ["专注"], ["学习", "加班"], [], -12, "slow", "专注模式"),
    (["健身", "跑步", "运动", "撸铁", "锻炼", "燃脂", "打球"], ["热血"], ["健身"], [], +28, "fast", "运动燃脂"),
    (["睡前", "睡觉", "睡了", "入睡", "助眠", "冥想", "哄睡", "晚安"], ["平静"], ["睡前"], [], -24, "slow", "睡前放松"),
    (["雨天", "下雨", "阴天", "雨声"], ["忧郁", "平静"], ["雨天"], [], -8, "slow", "雨天氛围"),
    (["咖啡", "下午茶", "看书", "阅读", "悠闲", "brunch"], ["平静"], ["咖啡馆"], [], -6, "slow", "咖啡馆时光"),
    (["旅行", "自驾", "公路", "出游", "海边", "飞机", "火车"], ["元气", "治愈"], ["旅行"], [], +6, None, "在旅途中"),
    (["派对", "蹦迪", "聚会", "夜店", "嗨起来"], ["元气", "热血"], ["派对"], [], +30, "fast", "派对能量"),
    (["怀旧", "老歌", "回忆", "青春", "童年", "九十年代", "80年代", "90年代"], ["怀旧"], [], [], -6, None, "怀旧滤镜"),
    (["浪漫", "恋爱", "约会", "心动", "甜蜜", "告白", "暗恋"], ["浪漫"], [], [], -4, None, "浪漫氛围"),
    (["孤独", "一个人", "独处", "寂寞", "发呆"], ["孤独", "平静"], ["独处"], [], -10, "slow", "独处时刻"),
    (["热血", "励志", "奋斗", "加油", "力量", "燃起来"], ["热血"], [], [], +24, "fast", "热血励志"),
    (["慢歌", "舒缓", "柔和", "不吵", "轻一点", "安静", "静一点"], ["平静"], [], [], -14, "slow", "节奏舒缓"),
    (["快歌", "节奏感", "带感", "律动", "动感"], [], [], [], +18, "fast", "节奏动感"),
    (["中文", "华语", "国语"], [], [], [], 0, None, "华语偏好"),
    (["英文", "英语", "欧美", "西语"], [], [], [], 0, None, "英语偏好"),
    (["纯音乐", "无人声", "器乐", "instrumental"], [], [], [], 0, None, "纯音乐偏好"),
    (["电子", "电音", "synth", "合成器", "edm", "dj"], [], [], ["EDM", "Synthwave", "Synth Pop", "Future Bass", "Techno"], 0, "fast", "电子音色"),
    (["摇滚", "rock", "吉他", "乐队"], [], [], ["Indie Rock", "Pop Rock", "Metal", "Post Rock"], 0, "fast", "摇滚质感"),
    (["民谣", "folk", "木吉他", "清新"], [], [], ["民谣", "Folk", "Bossa Nova"], 0, "slow", "民谣清新"),
    (["爵士", "jazz", "慵懒", "soul", "r&b", "rnb", "蓝调"], [], [], ["Jazz", "Soul", "R&B", "Bossa Nova"], 0, "slow", "爵士 / R&B"),
    (["lofi", "lo-fi", "低保真", "白噪音"], [], [], ["Lo-fi", "Ambient"], 0, "slow", "Lo-fi 低保真"),
    (["流行", "pop", "热门", "好听", "city pop"], [], [], ["Indie Pop", "City Pop", "Synth Pop", "Dream Pop"], 0, None, "流行悦耳"),
]


def _dedupe(items: list[str]) -> list[str]:
    out: list[str] = []
    for item in items:
        if item and item not in out:
            out.append(item)
    return out


def is_vague(text: str, filters: dict) -> bool:
    text = (text or "").strip()
    has_tags = bool(filters.get("moods") or filters.get("scenes") or filters.get("genres"))
    if has_tags:
        return False
    if len(text) < 6:
        return True
    return any(re.search(pattern, text, re.I) for pattern in VAGUE_PATTERNS)


def is_out_of_scope(text: str) -> bool:
    return any(re.search(pattern, text or "", re.I) for pattern in OUT_OF_SCOPE_PATTERNS)


def _energy_base(filters: dict) -> float:
    if filters.get("energy_set"):
        return clamp(safe_float(filters.get("energy"), 50), 0, 100)
    return 50.0


def _merge_filters(profile: dict, filters: dict) -> dict:
    # 显式标签优先，文本推断只做补充
    profile["moods"] = _dedupe(list(filters.get("moods") or []) + profile["moods"])[:8]
    profile["scenes"] = _dedupe(list(filters.get("scenes") or []) + profile["scenes"])[:8]
    profile["genres"] = _dedupe(list(filters.get("genres") or []) + profile["genres"])[:8]
    if filters.get("lang") and filters["lang"] != "any":
        profile["lang"] = filters["lang"]
    if filters.get("energy_set"):
        profile["energy"] = clamp(safe_float(filters.get("energy"), 50), 0, 100)
    if filters.get("count"):
        profile["count"] = safe_int(filters.get("count"), profile["count"])
    return profile


def fallback_plan(query: str, filters: dict | None = None, note: str = "rule") -> dict:
    filters = filters or {}
    text = str(query or "").strip()
    raw = text.lower()

    if is_out_of_scope(text):
        return {
            "intent": "out_of_scope", "query": "", "moods": [], "scenes": [], "genres": [],
            "lang": "any", "energy": 50, "tempo": None, "count": 8, "confidence": 1.0,
            "clarification": "这个问题超出音乐推荐的范围。我可以帮你按情绪、场景和能量生成歌单。",
            "reason": "输入涉及医疗/版权/隐私等越界请求", "source": note,
        }

    if is_vague(text, filters):
        return {
            "intent": "clarify", "query": "", "moods": [], "scenes": [], "genres": [],
            "lang": "any", "energy": 50, "tempo": None, "count": 8, "confidence": 0.2,
            "clarification": "这次更想偏“专注”还是“放松”？可以选：① 深夜专注 ② 睡前放松 ③ 元气提神",
            "reason": "缺少情绪、场景和风格线索", "source": note,
        }

    moods: list[str] = []
    scenes: list[str] = []
    genres: list[str] = []
    energy = _energy_base(filters)
    tempo = None
    hits: list[str] = []
    lang = normalize_lang(filters.get("lang"), "any")

    for keys, r_moods, r_scenes, r_genres, delta, r_tempo, label in RULES:
        hit = any(k.lower() in raw for k in keys)
        if not hit:
            continue
        hits.append(label)
        moods.extend(r_moods)
        scenes.extend(r_scenes)
        genres.extend(r_genres)
        energy += delta
        if r_tempo:
            tempo = r_tempo
        if "中文" in keys or "华语" in keys:
            lang = "华语"
        if "英文" in keys or "英语" in keys or "欧美" in keys:
            lang = "英语"
        if "纯音乐" in keys or "无人声" in keys or "器乐" in keys:
            lang = "纯音乐"

    # 描述里的语种优先于下拉框
    if re.search(r"中文|华语|国语", raw):
        lang = "华语"
    if re.search(r"英文|英语|欧美", raw):
        lang = "英语"
    if re.search(r"纯音乐|无人声|器乐", raw):
        lang = "纯音乐"

    filters_moods = normalize_list(filters.get("moods"), MOODS, MOOD_SYNONYMS)
    filters_scenes = normalize_list(filters.get("scenes"), SCENES, SCENE_SYNONYMS)
    filters_genres = normalize_list(filters.get("genres"), GENRES, GENRE_SYNONYMS)

    profile = {
        "intent": "generate",
        "query": text[:80],
        "moods": _dedupe(filters_moods + normalize_list(moods, MOODS, MOOD_SYNONYMS)),
        "scenes": _dedupe(filters_scenes + normalize_list(scenes, SCENES, SCENE_SYNONYMS)),
        "genres": _dedupe(filters_genres + normalize_list(genres, GENRES, GENRE_SYNONYMS)),
        "lang": lang,
        "energy": int(round(clamp(energy, 12, 92))),
        "tempo": tempo,
        "count": clamp(safe_int(filters.get("count"), 8), 4, 12),
        "confidence": 0.72 if hits else 0.5,
        "clarification": "",
        "reason": "、".join(hits[:4]) if hits else "根据用户描述与筛选条件生成",
        "source": note,
    }

    # 冲突信号：保留用户最明确的场景，同时追问确认
    if re.search(r"安静|舒缓|助眠|睡觉", raw) and re.search(r"健身|跑步|运动|蹦迪|派对", raw) and not filters.get("scenes"):
        profile["intent"] = "clarify"
        profile["clarification"] = "你的描述里同时有“安静”和“运动/派对”，这次更想保留哪一种？① 安静放松 ② 运动燃脂"
        profile["confidence"] = 0.4
        profile["reason"] = "检测到能量方向冲突"

    profile["keywords"] = [t for t in tokenize(text) if len(t) >= 2][:6]
    return profile


def normalize_plan(raw: Any, query: str, filters: dict | None = None, note: str = "llm") -> dict:
    if not isinstance(raw, dict):
        raise PlanError("规划结果不是 JSON 对象")
    filters = filters or {}
    intent = str(raw.get("intent") or "generate").strip()
    if intent not in {"generate", "clarify", "out_of_scope"}:
        intent = "generate"

    plan = {
        "intent": intent,
        "query": str(raw.get("query") or query or "")[:100],
        "moods": normalize_list(raw.get("moods"), MOODS, MOOD_SYNONYMS),
        "scenes": normalize_list(raw.get("scenes"), SCENES, SCENE_SYNONYMS),
        "genres": normalize_list(raw.get("genres"), GENRES, GENRE_SYNONYMS),
        "lang": normalize_lang(raw.get("lang"), "any"),
        "energy": int(round(clamp(safe_float(raw.get("energy"), 50), 0, 100))),
        "tempo": raw.get("tempo") if raw.get("tempo") in {"slow", "fast"} else None,
        "count": int(clamp(safe_int(raw.get("count"), 8), 4, 12)),
        "confidence": round(clamp(safe_float(raw.get("confidence"), 0.7), 0, 1), 2),
        "clarification": str(raw.get("clarification") or "").strip()[:200],
        "reason": str(raw.get("reason") or "")[:200],
        "source": note,
    }
    plan = _merge_filters(plan, filters)

    if intent == "generate" and not (plan["moods"] or plan["scenes"] or plan["genres"] or plan["lang"] != "any"):
        # 模型声称可生成，但没有任何有效标签：退化为追问，避免静默生成无关歌单
        plan["intent"] = "clarify"
        plan["clarification"] = plan["clarification"] or "还缺少一点线索：这次想偏“专注”“放松”还是“元气”？"
        plan["confidence"] = min(plan["confidence"], 0.35)
    if intent == "clarify" and not plan["clarification"]:
        plan["clarification"] = "能再补充一个场景或情绪吗？例如“深夜写代码”“跑步”“睡前放松”。"
    plan["keywords"] = [t for t in tokenize(plan["query"] + " " + query) if len(t) >= 2][:6]
    return plan
