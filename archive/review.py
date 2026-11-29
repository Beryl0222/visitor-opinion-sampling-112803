"""研究员核对层：决定持久化与转载断言核查。

有疑问的转载、翻译与身份关联都以核对项形式保留；修正一处关系后，
独立观测数与主题可用证据由 IdentityGraph 重新计算，本模块只负责
把核对决定落盘，以及指出转载中哪些说法在源意见里得不到支持。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .graph import IdentityGraph, RepostLink
from .models import EvidenceKind, Polarity, ReviewStatus


@dataclass
class EditorialAssertion:
    """转载/宣传中编辑自行写出的断言。"""

    repost_id: str
    text: str
    stations: tuple[str, ...]
    theme: str | None
    polarity: Polarity
    supported: bool
    reason: str


# 编辑断言模板：短语 -> (主题, 情绪)
EDITORIAL_PATTERNS: tuple[tuple[str, str, Polarity], ...] = (
    ("均排队", "排队", Polarity.NEGATIVE),
    ("排队", "排队", Polarity.NEGATIVE),
    ("无等待", "排队", Polarity.POSITIVE),
)


def save_decisions(graph: IdentityGraph, path: Path) -> None:
    """把研究员的核对结论写入本地状态文件。"""
    payload = {
        item.item_id: {
            "kind": item.kind.value,
            "left": item.left,
            "right": item.right,
            "status": item.status.value,
        }
        for item in graph.review_items
    }
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def load_decisions(graph: IdentityGraph, path: Path) -> list[str]:
    """读回状态文件并重放核对决定，返回已应用的核对项编号。"""
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    applied: list[str] = []
    for item_id, data in payload.items():
        item = next(
            (candidate for candidate in graph.review_items
             if candidate.item_id == item_id
             and candidate.kind.value == data["kind"]
             and {candidate.left, candidate.right} == {data["left"], data["right"]}),
            None,
        )
        if item is None or item.status is not ReviewStatus.PROPOSED:
            continue
        graph.decide(item.item_id, data["status"] == ReviewStatus.CONFIRMED.value)
        applied.append(item_id)
    return applied


def _find_station_ids(text: str, graph: IdentityGraph, record: dict | None = None) -> tuple[str, ...]:
    found = []
    for station_id, station in graph.stations.items():
        if any(alias in text for alias in station.aliases):
            found.append(station_id)
    # “两地/两处”这类泛指没有别名可匹配：沿 refs 找到被引意见实际
    # 谈论的站点并集，避免把多站点断言只挂在字面出现的那一个上。
    if record is not None:
        for ref in record.get("refs", []):
            source = graph.records.get(ref, {})
            if source.get("kind") == "意见":
                for claim in graph.claims.values():
                    if claim.record_id == ref:
                        for station_id in claim.stations:
                            if station_id not in found:
                                found.append(station_id)
    return tuple(found)


def evaluate_reposts(graph: IdentityGraph) -> list[EditorialAssertion]:
    """逐条核查转载申报：片段引用之外的编辑断言是否被源意见支持。

    R01 场景：标题“两地均排队”在沙洲厅没有任何排队类源观点，
    该断言标记为 unsupported，而片段级引用仍单独保留。
    """
    assertions: list[EditorialAssertion] = []
    for record_id, record in graph.records.items():
        if record["kind"] != "转载申报":
            continue
        body = record["body"]
        link_by_source = {
            link.source_id: link for link in graph.repost_links
            if link.repost_id == record_id
        }
        matched_claim_ids = {
            claim_id
            for link in link_by_source.values()
            for claim_id in link.matched_claims
        }
        stations = _find_station_ids(body, graph, record)
        for phrase, theme, polarity in EDITORIAL_PATTERNS:
            if phrase not in body:
                continue
            supported, reason = _support_lookup(
                graph, stations, theme, polarity, matched_claim_ids
            )
            assertions.append(
                EditorialAssertion(
                    repost_id=record_id,
                    text=phrase,
                    stations=stations,
                    theme=theme,
                    polarity=polarity,
                    supported=supported,
                    reason=reason,
                )
            )
            break  # 一条转载只取首个命中的编辑断言模板
    return assertions


def _support_lookup(
    graph: IdentityGraph,
    stations: tuple[str, ...],
    theme: str,
    polarity: Polarity,
    matched_claim_ids: set[str],
) -> tuple[bool, str]:
    # 被转载申报引用过的源意见集合（片段级匹配结果用于报告，断言核查
    # 看源意见整体是否支持，避免把摘录范围误当成作者的全部观点）。
    referenced_sources = {
        graph.claims[claim_id].record_id for claim_id in matched_claim_ids
    }
    targets = stations or tuple(graph.stations)
    for station_id in targets:
        supporting = [
            claim for claim in graph.claims.values()
            if claim.kind is EvidenceKind.FIRSTHAND
            and station_id in claim.stations
            and claim.theme == theme
            and claim.record_id in referenced_sources
        ]
        if not supporting:
            return False, (
                f"站点 {station_id} 的被引源意见中没有{theme}类切身体验观点，"
                "编辑断言超出了源意见支持的范围"
            )
        if not any(claim.polarity is polarity for claim in supporting):
            return False, (
                f"站点 {station_id} 的源意见情绪与“{phrase_text(polarity)}”不一致"
            )
    return True, "每个涉及站点都能在被引源意见中找到对应切身体验"


def phrase_text(polarity: Polarity) -> str:
    return "负面" if polarity is Polarity.NEGATIVE else "正面"


def fragment_duplication_report(graph: IdentityGraph) -> list[dict]:
    """片段级重复清单：指出哪些重复只到片段级别。"""
    report = []
    for link in graph.repost_links:
        report.append({
            "转载记录": link.repost_id,
            "源意见": link.source_id,
            "复用片段": list(link.matched_claims),
            "重复级别": "片段级",
            "说明": link.reason,
        })
    for group in graph.boilerplate_groups:
        report.append({
            "共用文案": group.text,
            "涉及记录": list(group.record_ids),
            "重复级别": "文案级",
            "说明": group.note,
        })
    return report


def repost_links_for(graph: IdentityGraph) -> list[RepostLink]:
    return graph.repost_links
