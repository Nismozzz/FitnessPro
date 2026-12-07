"""Comparable fields for structured memories, including legacy free text."""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.rag.schema import EQUIPMENT

PROFILE_MEMORY_KINDS = {"equipment", "dietary_habit"}
STRUCTURED_KINDS = {"injury", "goal", "preference"} | PROFILE_MEMORY_KINDS

BODY_PARTS = {
    "knee": r"膝盖?|\bknees?\b",
    "leg": r"腿(?!后侧)|\blegs?\b",
    "ankle": r"脚踝|足踝|踝|\bankles?\b",
    "foot": r"脚掌|足底|足部|\b(feet|foot)\b",
    "hip": r"髋|胯|\bhips?\b",
    "shoulder": r"肩膀?|\bshoulders?\b",
    "elbow": r"手肘|肘|\belbows?\b",
    "wrist": r"手腕|腕|\bwrists?\b",
    "back": r"下背|腰[部椎]?|背部|\b(?:lower )?back\b",
    "neck": r"脖子|颈|\bneck\b",
    "thigh": r"大腿|股四头肌|腘绳肌|\bthigh\b",
    "calf": r"小腿|\bcalf\b",
}
SIDES = {"left": r"左|\bleft\b", "right": r"右|\bright\b", "both": r"双|两侧|\bboth\b"}
ISSUES = {
    "meniscus": r"半月板|\bmeniscus\b",
    "acl": r"前交叉韧带|\bacl\b",
    "pcl": r"后交叉韧带|\bpcl\b",
    "tendon": r"肌腱|髌腱|跟腱|\btend(?:on|initis)\b",
    "rotator_cuff": r"肩袖|\brotator cuff\b",
    "sprain": r"扭伤|\bsprain(?:ed)?\b",
    "fracture": r"骨折|\bfractur(?:e|ed)\b",
}
GOALS = {
    "fat_loss": r"减脂|减肥|减重|掉秤|减(?:少|掉)?\s*\d+(?:\.\d+)?\s*(?:公斤|千克|斤|kg)|\b(?:fat loss|weight loss|lose weight)\b",
    "muscle_gain": r"增肌|长肌肉|\b(?:muscle gain|build muscle)\b",
    "bench_press": r"卧推|\bbench press\b",
    "squat": r"深蹲|\bsquat\b",
    "deadlift": r"硬拉|\bdeadlift\b",
    "running": r"跑步|马拉松|\b(?:running|marathon)\b",
}
INJURY_STATES = {
    "recovering": r"恢复中|正在恢复|康复中|还在康复|还没好|好转|好一些|好多了|(?:没|未|没有|尚未)(?:完全)?(?:康复|恢复|痊愈)|\b(?:recovering|not healed)\b",
    "recovered": r"已(?:经|完全)?(?:恢复|康复|痊愈)|完全(?:恢复|康复)|(?:恢复|康复|痊愈)了|好了|不(?:再|会)?(?:疼|痛)|无痛|\b(?:recovered|healed|pain[- ]free)\b",
    "injured": r"旧伤|受伤|有伤|伤病|疼|痛|不适|发作|拉伤|扭伤|骨折|\b(?:injur\w*|pain\w*|sore|sprain\w*)\b",
}
GOAL_STATES = {
    "completed": r"达成|已完成|\b(?:completed|achieved)\b",
    "abandoned": r"放弃|取消|不再以|\b(?:abandoned|cancelled)\b",
}
TARGET = re.compile(r"(?:\d+(?:\.\d+)?\s*(?:公斤|千克|斤|kg|磅|lb|公里|km|%|分钟|次))")
DEADLINE = re.compile(
    r"\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?|"
    r"(?:\d{4}年|明年|今年)?(?:\d{1,2}|[一二三四五六七八九十]{1,2})月(?:份|\d{1,2}[日号])?|"
    r"下周|下个月|年底|\d+\s*(?:周|个月|天)内"
)


class FactInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    part: str | None = Field(None, max_length=40)
    side: Literal["left", "right", "both"] | None = None
    issue: str | None = Field(None, max_length=60)
    metric: str | None = Field(None, max_length=60)
    state: Literal[
        "injured", "recovering", "recovered", "ongoing", "completed", "abandoned",
        "liked", "disliked", "available", "unavailable", "usual", "avoided", "skipped", "eaten",
    ] | None = None
    target: str | None = Field(None, max_length=60)
    deadline: str | None = Field(None, max_length=60)
    subject: str | None = Field(None, max_length=60)
    context: str | None = Field(None, max_length=40)
    location: str | None = Field(None, max_length=40)
    equipment: str | None = Field(None, max_length=60)


FACT_INSTRUCTIONS = (
    '伤病和目标可附 fact 对象。伤病字段为 part（具体部位）、side（left/right/both）、'
    'issue（原文明确说出的具体伤病）、state（injured/recovering/recovered）。'
    '目标字段为 metric（指标，如减脂、卧推）、state（ongoing/completed/abandoned）、target、deadline。'
    '训练偏好可提供 subject（原文中的动作或训练方式）、context（原文中的场景）、state（liked/disliked）。'
    '器械可提供 location、equipment（原文中的地点和器械）、state（available/unavailable）；地点不知道就保持未知。'
    '饮食习惯保留原文明确的场景、餐次和做法。'
    '不明确的字段用 null。每条内容只包含一项事实和一个场景。'
)

LOCATIONS = {
    "home": r"家里|在家|家中|家庭|\bhome\b",
    "gym": r"健身房|\bgym\b",
    "bodyweight": r"徒手训练场景|\bbodyweight setting\b",
    "custom": r"自定义场地|\bcustom(?: location)?\b",
    "travel": r"出差|旅行|酒店|\b(?:travel|hotel)\b",
}
EQUIPMENT_NAMES = {
    key: "|".join([rf"\b{re.escape(key)}s?\b", *(re.escape(name) for name in names if name not in {"器械", "其他", "无器械"})])
    for key, names in EQUIPMENT.items()
}
EQUIPMENT_NAMES.update({
    "dumbbell": r"哑铃|\bdumbbells?\b",
    "kettlebells": r"壶铃|\bkettlebells?\b",
})
PREFERENCE_CONTEXTS = {
    "outdoor": r"室外|户外|露天|\boutdoors?\b",
    "indoor": r"室内|\bindoors?\b",
    **{key: pattern for key, pattern in LOCATIONS.items() if key != "bodyweight"},
}
TRAINING_SUBJECTS = {
    "running": r"跑步|慢跑|\brunning\b",
    "treadmill": r"跑步机|\btreadmill\b",
    "squats": r"深蹲|\bsquats?\b",
    "deadlift": r"硬拉|\bdeadlifts?\b",
    "bench_press": r"卧推|\bbench press\b",
    "cycling": r"骑行|骑车|动感单车|\bcycling\b",
    "swimming": r"游泳|\bswimming\b",
    "yoga": r"瑜伽|\byoga\b",
    "pilates": r"普拉提|\bpilates\b",
    "strength": r"力量训练|\bstrength training\b",
    "cardio": r"有氧训练|\bcardio\b",
    "morning": r"早晨|早上|晨练|\bmorning\b",
    "evening": r"晚上|傍晚|晚间|\bevening\b",
    **EQUIPMENT_NAMES,
}
MEALS = {
    "breakfast": r"早餐|早饭|\bbreakfast\b",
    "lunch": r"午餐|午饭|中饭|\blunch\b",
    "dinner": r"晚餐|晚饭|\bdinner\b",
    "late_night": r"夜宵|宵夜|\blate.night snack\b",
}
DIET_CONTEXTS = {
    "workday": r"工作日|上班日|周一到周五|平日|\bweekdays?\b",
    "weekend": r"周末|双休日|\bweekends?\b",
    "travel": LOCATIONS["travel"],
}
MEAL_SOURCES = {
    "takeout": r"外卖|叫餐|\b(?:takeout|delivery)\b",
    "packed": r"带饭|带便当|便当|\bpacked (?:lunch|meal)\b",
    "home_cooked": r"自己做(?:饭|菜)?|在家做饭|自炊|\bhome.cooked\b",
    "restaurant": r"外食|在外面吃|下馆子|堂食|\beat(?:ing)? out\b",
    "canteen": r"食堂|\bcanteen\b",
}
ONE_OFF_MEAL = re.compile(r"今天|昨晚|昨天|明天|这顿|这一餐|这次|\b(?:today|yesterday|tomorrow|this meal)\b")
RECURRING_MEAL = re.compile(r"通常|常常|经常|总是|每天|每次|习惯|以后都|平时|改成|\b(?:usually|often|every|habit)\b")
TEMPORARY_TEXT = re.compile(r"这[一两二三]?(?:周|个月|几天)|本周|本月|暂时|接下来[一两二三\d]+(?:周|天)|\b(?:this week|temporarily)\b")


def normalize(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip().casefold()


def _matches(text: str, aliases: dict[str, str]) -> list[str]:
    return [key for key, pattern in aliases.items() if re.search(pattern, text)]


def _label(text: str, supplied: str | None, aliases: dict[str, str]) -> str | None:
    matches = _matches(text, aliases)
    if len(matches) == 1:
        return matches[0]
    if not matches and supplied:
        label = normalize(supplied)
        if len(label) >= 2 and "|" not in label and label in text:
            return label
    return None


def _injury_location(text: str, supplied: FactInput | None) -> tuple[str | None, str | None]:
    # Avoid matching the generic leg alias inside thigh/calf.
    parts = _matches(re.sub(r"[大小]腿", lambda m: {"大腿": "thigh", "小腿": "calf"}[m[0]] + " ", text), BODY_PARTS)
    sides = _matches(text, SIDES)
    part = parts[0] if len(parts) == 1 else None
    if not parts and supplied:
        part = _label(text, supplied.part, BODY_PARTS)
    side = sides[0] if len(sides) == 1 else None
    return part, side


def _injury_state(text: str) -> str | None:
    # A historical recovery followed by a recurrence describes a current injury.
    if re.search(r"(?:复发|又(?:开始)?(?:疼|痛|受伤)|(?:还|仍)(?:然|会)?(?:疼|痛))", text):
        return "injured"
    # Negated recovery and negated pain take precedence over their substrings.
    if re.search(INJURY_STATES["recovering"], text):
        return "recovering"
    if re.search(r"没(?:有)?(?:受伤|伤)|未受伤|从未(?:有伤|受伤)|\b(?:no injury|not injured)\b", text):
        return None
    if re.search(INJURY_STATES["recovered"], text):
        return "recovered"
    if re.search(INJURY_STATES["injured"], text):
        return "injured"
    return None


def parse_fact(kind: str, content: str, supplied: FactInput | None = None) -> dict | None:
    text = normalize(content)
    if kind in {"preference", "equipment", "dietary_habit"}:
        if kind == "preference":
            fact = _preference(text, supplied)
        elif kind == "equipment":
            fact = _equipment(text, supplied)
        else:
            fact = _dietary_habit(text)
        if fact and supplied and supplied.state and supplied.state != fact["state"]:
            return None
        return fact
    if kind == "injury":
        part, side = _injury_location(text, supplied)
        state = _injury_state(text)
        if not part or part == "leg" or not state:
            return None
        if len(_matches(text, SIDES)) > 1 or len(_matches(text, ISSUES)) > 1:
            return None
        if not side and part not in {"back", "neck"} and state == "recovered":
            return None
        issue = _label(text, supplied.issue if supplied else None, ISSUES)
        if supplied and supplied.state and supplied.state != state:
            return None
        return {"part": part, "side": side, "issue": issue, "state": state}
    if kind == "goal":
        metric = _label(text, supplied.metric if supplied else None, GOALS)
        if not metric:
            return None
        state_text = re.sub(r"(?:未|没(?:有)?)(?:达成|完成)|\bnot (?:completed|achieved)\b", "", text)
        states = _matches(state_text, GOAL_STATES)
        if len(states) > 1:
            return None
        state = states[0] if states else "ongoing"
        if supplied and supplied.state and supplied.state != state:
            return None
        target = _detail(text, TARGET, supplied.target if supplied else None)
        if target:
            target = re.sub(r"公斤|千克", "kg", target)
            target = re.sub(r"公里", "km", target)
        deadline = _detail(text, DEADLINE, supplied.deadline if supplied else None)
        return {"metric": metric, "state": state, "target": target, "deadline": deadline}
    return None


def one_off_meal(content: str) -> bool:
    text = normalize(content)
    return bool(ONE_OFF_MEAL.search(text) and not RECURRING_MEAL.search(text))


def _context(text: str, aliases: dict[str, str], supplied: str | None = None) -> str | None:
    matches = _matches(text, aliases)
    if len(matches) > 1:
        return None
    if matches:
        return matches[0]
    return _label(text, supplied, {}) if supplied else "usual"


def _preference(text: str, supplied: FactInput | None) -> dict | None:
    context = _context(text, PREFERENCE_CONTEXTS, supplied.context if supplied else None)
    subject_text = text.replace("跑步机", " treadmill ")
    subject = _label(subject_text, supplied.subject if supplied else None, TRAINING_SUBJECTS)
    if not context or not subject:
        return None
    negative = re.search(r"不(?:再|太)?(?:喜欢|爱|想|偏好)|讨厌|厌恶|不愿意|避免|\b(?:dislike|hate|avoid|don.t like)\b", text)
    positive = re.search(r"喜欢|偏好|更爱|更愿意|\b(?:like|prefer|enjoy)\b", text)
    if not (negative or positive):
        return None
    if negative and re.search(r"(?:但|而是|不过|也|和).{0,8}(?:喜欢|偏好|讨厌)", text):
        return None
    dimension = "time" if subject in {"morning", "evening"} else "activity"
    return {"dimension": dimension, "subject": subject, "context": context, "state": "disliked" if negative else "liked"}


def _equipment(text: str, supplied: FactInput | None) -> dict | None:
    location = _label(text, supplied.location if supplied else None, LOCATIONS)
    item = _label(text, supplied.equipment if supplied else None, EQUIPMENT_NAMES)
    if not location or not item:
        return None
    negative = re.search(r"没(?:有|了)|不再有|不(?:能|可)用|不可用|卖(?:掉|了)|坏了|缺(?:少)?|\b(?:unavailable|sold|broken|without|no)\b", text)
    positive = re.search(r"有|购入|买了|可用|能用|添置|恢复使用|\b(?:available|have|own|bought)\b", text)
    if not (negative or positive):
        return None
    if negative and re.search(r"但|不过|但是|后来|以前", text):
        return None
    return {"location": location, "equipment": item, "state": "unavailable" if negative else "available"}


def profile_equipment_fact(location: str, item: str, available: bool) -> tuple[str, dict]:
    name = EQUIPMENT[item][0]
    state = "available" if available else "unavailable"
    place = {
        "home": "家里", "gym": "健身房", "custom": "自定义场地", "bodyweight": "徒手训练场景",
        "unspecified": "画像中的常用训练场景",
    }[location]
    return f"{place}{'可用' if available else '不可用'}{name}", {
        "location": location, "equipment": item, "state": state,
    }


MEAL_TIME = re.compile(r"(?:早上|上午|中午|下午|晚上)?\s*\d{1,2}(?::\d{2}|点(?:半|\d{1,2}分)?)")


def _dietary_habit(text: str) -> dict | None:
    if one_off_meal(text):
        return None
    context = _context(text, DIET_CONTEXTS)
    meal = _context(text, MEALS)
    if not context or not meal:
        return None
    sources = _matches(text, MEAL_SOURCES)
    if len(sources) > 1:
        # Explicit replacement can mention the prior source before the new one.
        tail = re.split(r"改(?:成|为)|现在(?:通常|一般|常)?|而是", text)
        sources = _matches(tail[-1], MEAL_SOURCES) if len(tail) > 1 else sources
    time = MEAL_TIME.search(text)
    negative = re.search(r"不(?:再|常|怎么)?(?:吃|点|带|做)|跳过|\b(?:skip|don.t eat|don.t order)\b", text)
    if len(sources) == 1 and meal != "usual" and not time:
        dimension, value = "source", sources[0]
        last_clause = re.split(r"改(?:成|为)|而是|现在(?:通常|一般|常)?", text)[-1]
        state = "avoided" if negative and "不" in last_clause else "usual"
    elif not sources and time and meal != "usual":
        dimension, value, state = "time", re.sub(r"\s+", "", time[0]), "usual"
    elif not sources and not time and meal != "usual" and re.search(r"吃|用餐|跳过|\b(?:eat|skip)\b", text):
        dimension, value, state = "attendance", None, "skipped" if negative else "eaten"
    elif not sources and not time and re.search(r"备餐|提前做饭|\bmeal prep\b", text):
        dimension, value, state = "prep", "meal_prep", "avoided" if re.search(r"不(?:再)?备餐", text) else "usual"
    else:
        return None
    return {"context": context, "meal": meal, "dimension": dimension, "value": value, "state": state}


def _detail(text: str, pattern: re.Pattern, supplied: str | None) -> str | None:
    normalized = normalize(supplied) if supplied else ""
    if normalized and normalized in text:
        return re.sub(r"\s+", "", normalized)
    match = pattern.search(text)
    return re.sub(r"\s+", "", match[0]) if match else None


def conflict_key(fact: dict | None) -> str | None:
    if fact is None:
        return None
    if "metric" in fact:
        return fact["metric"]
    if "equipment" in fact:
        return "|".join((fact["location"], fact["equipment"]))
    if "subject" in fact:
        return "|".join((fact["dimension"], fact["subject"], fact["context"]))
    if "meal" in fact:
        if fact["dimension"] == "source" and fact["state"] == "avoided":
            # Avoiding takeout can coexist with a usual source such as packed meals.
            return "|".join((fact["context"], fact["meal"], "avoids", fact["value"]))
        return "|".join((fact["context"], fact["meal"], fact["dimension"]))
    return "|".join(fact[field] or "" for field in ("part", "side", "issue"))
