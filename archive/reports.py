"""运营方改进说明与研究员联络清单。

运营方看到的每条观点都标明：来自独立经历的切身体验，还是尚待核实的
转述/计划/运营方自我声明，并给出原话定位与适用场景、条件。
"""
from __future__ import annotations

from .graph import IdentityGraph
from .models import Claim, EvidenceKind
from .review import EditorialAssertion
from .sampling import SamplingPlan, scene_bucket

PROVENANCE_LABEL = {
    EvidenceKind.FIRSTHAND: "独立经历·切身体验",
    EvidenceKind.HEARSAY: "尚待核实·同伴转述",
    EvidenceKind.PLAN: "尚待核实·未成行计划",
    EvidenceKind.OPERATOR: "运营方声明",
    EvidenceKind.EDITORIAL: "编辑断言",
}


def _claim_row(graph: IdentityGraph, claim: Claim) -> dict:
    root = graph.experience_id(claim.record_id) if claim.record_id in graph.uf.parent else None
    record = graph.records.get(claim.record_id, {})
    return {
        "原话": claim.text,
        "定位": claim.locator(),
        "站点": list(claim.stations),
        "体验事项": claim.item,
        "主题": claim.theme,
        "条件": list(claim.conditions),
        "场景": record.get("attrs", {}).get("visit"),
        "情绪": claim.polarity.中文,
        "证据身份": PROVENANCE_LABEL[claim.kind],
        "独立经历": root,
        "作者显示名": claim.author,
        "语言": claim.language,
    }


def improvement_report(
    graph: IdentityGraph,
    unsupported: list[EditorialAssertion],
) -> dict:
    """按站点输出改进说明，转述与编辑断言单独隔离，不得充当改进证据。"""
    report: dict[str, dict] = {}
    for station_id, station in graph.stations.items():
        rows = [
            _claim_row(graph, claim)
            for claim in graph.claims.values()
            if station_id in claim.stations
        ]
        firsthand = [row for row in rows if row["证据身份"] == PROVENANCE_LABEL[EvidenceKind.FIRSTHAND]]
        pending = [row for row in rows if row["证据身份"] != PROVENANCE_LABEL[EvidenceKind.FIRSTHAND]]
        independent_experiences = sorted({
            row["独立经历"] for row in firsthand if row["独立经历"]
        })
        report[station_id] = {
            "站点名称": station.name,
            "独立经历证据数": len(independent_experiences),
            "独立经历列表": independent_experiences,
            "可用改进证据": firsthand,
            "尚待核实或不可作证据": pending,
        }
    report["转载断言核查"] = [
        {
            "转载": assertion.repost_id,
            "断言": assertion.text,
            "涉及站点": list(assertion.stations),
            "是否被源意见支持": assertion.supported,
            "说明": assertion.reason,
        }
        for assertion in unsupported
    ]
    return report


def contact_list(plan: SamplingPlan) -> dict:
    """研究员下一轮联络对象：新邀请、锁定邀请、缺口与说明。"""
    def invite_row(invite) -> dict:
        return {
            "独立经历": invite.experience_id,
            "关联意见": list(invite.opinion_ids),
            "场景": invite.scene,
            "计入场景覆盖": invite.fills_scene,
            "该经历证实主题": list(invite.themes),
            "状态": invite.status,
            "预约编号": invite.appointment_id,
            "同意联络时间": invite.contact_consented_at,
            "选样理由": invite.reason,
        }

    return {
        "名额上限": plan.rule.budget,
        "主题优先序": list(plan.rule.theme_priority),
        "目标场景": list(plan.rule.targets),
        "本轮新邀请": [invite_row(invite) for invite in plan.invitations],
        "锁定邀请（不重发）": [invite_row(invite) for invite in plan.locked],
        "缺口": plan.gaps,
        "口径说明": plan.notes,
    }


def scene_coverage(graph: IdentityGraph, plan: SamplingPlan) -> dict:
    """按实际证实的场景与主题计算覆盖，不把另一类游客算成达标。"""
    covered_scenes: dict[str, list[str]] = {}
    for root in graph.experiences():
        bucket = scene_bucket(graph.scene_of_experience(root))
        if bucket:
            covered_scenes.setdefault(bucket, []).append(root)
    target_status = {}
    held = {invite.scene for invite in plan.locked + plan.invitations}
    for target in plan.rule.targets:
        target_status[target] = {
            "有证据的经历": covered_scenes.get(target, []),
            "本轮是否达标": target in held,
        }
    return {
        "场景覆盖": target_status,
        "主题独立经历数": graph.theme_independent_count(),
    }
