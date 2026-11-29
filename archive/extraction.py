"""从意见正文中抽取可独立归档的观点。

设计原则：
* 先按句号、分号、逗号等把正文切成最小分句，转折前后各自成观点，
  一条总体情绪不会被贴给两个站点（U01/U05 场景）。
* 每个分句只绑定它真正谈论的站点；没有显式站名时沿用上文站点。
* 原作者切身体验、同伴转述、未成行计划、运营方声明在此分流。
* 保留原句文本与字符位置，输出可回指交换文件的定位坐标。
"""
from __future__ import annotations

import re

from .models import Claim, EvidenceKind, Polarity, Station

# 体验事项关键词 -> 规范事项 / 主题
ITEM_KEYWORDS: tuple[tuple[str, str, str], ...] = (
    ("轮椅", "轮椅入口", "无障碍"),
    ("无障碍", "无障碍入口", "无障碍"),
    ("accessible", "无障碍入口", "无障碍"),
    ("讲解", "讲解", "讲解"),
    ("guide", "讲解", "讲解"),
    ("约船", "预约船", "预约"),
    ("预约船", "预约船", "预约"),
    ("预约", "预约", "预约"),
    ("booking", "预约", "预约"),
    ("booked", "预约", "预约"),
    ("排队", "排队", "排队"),
    ("无等待", "排队", "排队"),
    ("排了", "排队", "排队"),
    ("等", "排队", "排队"),
    ("wait", "排队", "排队"),
    ("排", "排队", "排队"),
)

CONDITION_KEYWORDS: tuple[str, ...] = (
    "早场", "夜场", "下雨后", "普通入口", "周末", "工作日",
)

NEGATION_WAIT_RE = re.compile(r"(没|没有|无|no\s+)(排队|等待|等|wait)", re.IGNORECASE)
NEGATIVE_HINTS = (
    "没开", "暂停", "没找到", "排", "等", "取消", "关闭", "shut",
    "没成行", "改走", "路边",
)
POSITIVE_HINTS = (
    "很顺", "可用", "没排队", "无等待", "worked well", "开着", "顺利",
)

HEARSAY_RE = re.compile(r"听(.{1,8}?)说|听说")
PLAN_MARK_RE = re.compile(r"想试|想要|打算|计划|拟|没成行|未成行|wish|plan")
QUOTE_RE = re.compile(r"[‘'“\"]([^‘'’”\"]{2,40})[’'”\"]")
ORDINAL_RE = re.compile(r"第([一二三四五六七八九十])站")
ORDINAL_VALUE = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5}

_SENT_SPLIT_RE = re.compile(r"([。！？；;.!?])")
_SEG_SPLIT_ZH_RE = re.compile(r"[，、]")
_SEG_SPLIT_EN_RE = re.compile(r",\s+|\s+and\s+", flags=re.IGNORECASE)


def _split_clauses(body: str, english: bool) -> list[tuple[int, str, int, int]]:
    """切出最小分句，返回 (句序号, 文本, 起始偏移, 结束偏移)。

    句末标点（。！？；;.!?）作为句子边界并保留在前句；同句内再按
    逗号、顿号或英文 and 切到最小分句。
    """
    clauses: list[tuple[int, str, int, int]] = []
    sentences: list[tuple[str, int]] = []
    cursor = 0
    buffer = ""
    for part in _SENT_SPLIT_RE.split(body):
        if not part:
            continue
        if _SENT_SPLIT_RE.fullmatch(part):
            buffer += part
            sentences.append((buffer, cursor))
            cursor += len(buffer)
            buffer = ""
        else:
            buffer += part
    if buffer:
        sentences.append((buffer, cursor))

    for sentence_index, (sentence, sent_start) in enumerate(sentences):
        parts = _SEG_SPLIT_EN_RE.split(sentence) if english else _SEG_SPLIT_ZH_RE.split(sentence)
        sub_cursor = sent_start
        for part in parts:
            text = part.strip()
            if not text:
                sub_cursor += len(part)
                continue
            start = sentence.index(text, sub_cursor - sent_start) + sent_start
            end = start + len(text)
            sub_cursor = end
            clauses.append((sentence_index, text, start, end))
    return clauses


def _find_stations(
    text: str,
    stations: dict[str, Station],
    ref_order: list[str],
    current: tuple[str, ...],
    previous: tuple[str, ...],
) -> tuple[str, ...]:
    found: list[str] = []
    for match in ORDINAL_RE.finditer(text):
        ordinal = ORDINAL_VALUE.get(match.group(1))
        if ordinal and ordinal <= len(ref_order):
            sid = ref_order[ordinal - 1]
            if sid in stations and sid not in found:
                found.append(sid)
    for sid, station in stations.items():
        if any(alias and alias in text for alias in station.aliases):
            if sid not in found:
                found.append(sid)
    if found:
        # “从 A 回 B”这类同时提到两站的过渡句本身不承载观点；
        # 它只把流动上下文留给后续句，后续单站观点取最近提到的站点。
        if len(found) > 1 and ("从" in text or "回" in text):
            return tuple(found[-1:])
        return tuple(found)
    # 新句没有显式站名时沿用上文站点（“听木杭说早场要等”承接湖口）。
    return current or previous


def _detect_item(text: str) -> tuple[str | None, str | None]:
    lowered = text.lower()
    for keyword, item, theme in ITEM_KEYWORDS:
        if keyword in text or keyword in lowered:
            return item, theme
    return None, None


def _detect_conditions(text: str) -> tuple[str, ...]:
    return tuple(keyword for keyword in CONDITION_KEYWORDS if keyword in text)


def _detect_polarity(text: str, kind: EvidenceKind) -> Polarity:
    if kind is EvidenceKind.PLAN:
        return Polarity.NEUTRAL
    lowered = text.lower()
    if any(hint in text or hint in lowered for hint in POSITIVE_HINTS):
        return Polarity.POSITIVE
    # 否定词与排队/等待直接相邻（“没排队”“no wait”），语义是没有发生等待
    if NEGATION_WAIT_RE.search(text) or NEGATION_WAIT_RE.search(lowered):
        return Polarity.POSITIVE
    if any(hint in text or hint in lowered for hint in NEGATIVE_HINTS):
        return Polarity.NEGATIVE
    return Polarity.NEUTRAL


def extract_boilerplate_mentions(body: str) -> tuple[str, ...]:
    """抽出正文中带引号的活动文案，用于共用文案分组。"""
    return tuple(match.group(1) for match in QUOTE_RE.finditer(body))


def _classify(text: str) -> EvidenceKind:
    if HEARSAY_RE.search(text):
        return EvidenceKind.HEARSAY
    # “没成行”只作用于它所在的那个分句（约船在另一站没成行），
    # 同句其它分句（听讲解、入口可用）仍是切身体验。
    if PLAN_MARK_RE.search(text):
        return EvidenceKind.PLAN
    return EvidenceKind.FIRSTHAND


def extract_claims(
    record: dict,
    stations: dict[str, Station],
) -> list[Claim]:
    """把一条意见/宣传记录抽成观点列表；其它种类返回空表。"""
    kind = record["kind"]
    if kind not in ("意见", "宣传"):
        return []
    body = record["body"]
    attrs = record.get("attrs", {})
    english = attrs.get("language") == "en"
    ref_order = [ref for ref in record.get("refs", []) if ref in stations]
    claims: list[Claim] = []
    current_stations: tuple[str, ...] = ()
    previous_sentence_stations: tuple[str, ...] = ()
    current_sentence = -1
    for index, packed in enumerate(_split_clauses(body, english)):
        sentence_index, text, start, end = packed
        # 新句子开始：句内上下文清空，但保留上一句站点用于无站名分句的承接。
        if sentence_index != current_sentence:
            previous_sentence_stations = (
                current_stations if current_sentence >= 0 else ()
            )
            current_stations = ()
            current_sentence = sentence_index
        if QUOTE_RE.fullmatch(text):
            continue  # 纯引号文案是引用提及，不构成该作者的观点
        current_stations = _find_stations(
            text, stations, ref_order,
            current_stations, previous_sentence_stations,
        )
        item, theme = _detect_item(text)
        if kind == "宣传":
            evidence = EvidenceKind.OPERATOR
            bound = current_stations or tuple(ref_order)
        else:
            evidence = _classify(text)
            bound = current_stations
        # 纯文案引用句（“X 是公告标题”）不产出观点
        if kind == "意见" and "是公告标题" in text:
            continue
        claim = Claim(
            claim_id=f"{record['id']}-C{index + 1}",
            record_id=record["id"],
            clause_index=index,
            text=text,
            start=start,
            end=end,
            stations=bound,
            item=item,
            theme=theme,
            conditions=_detect_conditions(text),
            kind=evidence,
            polarity=_detect_polarity(text, evidence),
            author=attrs.get("author", ""),
            trip=attrs.get("trip"),
            visit=attrs.get("visit"),
            language=attrs.get("language"),
        )
        claims.append(claim)
    return claims
