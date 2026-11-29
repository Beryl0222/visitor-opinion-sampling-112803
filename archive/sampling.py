"""访谈选样：名额按独立经历去重，覆盖按实际证实的主题与场景计。

抽样原则（来自资料中的选样口径记录）：
1. 一轮邀请有名额上限；同一次独立经历的多条意见只占一个配额。
2. 目标场景的最低覆盖优先于主题优先：剩余名额无法兼得时，
   先保住低覆盖场景，再按主题优先序选样，覆不满的范围单列缺口。
3. 已完成/已确认的访谈是锁定邀请，不重发、不被新到的相似意见替换；
   已撤回的预约腾出名额，并让对应场景的缺口显式可见。
4. 同优先级按同意联络时间在前者优先。
"""
from __future__ import annotations

import re

from .graph import IdentityGraph
from .models import (
    Appointment,
    EvidenceKind,
    SampledInvite,
    SamplingPlan,
    SamplingRule,
)

THEME_ORDER_RE = re.compile(r"优先(.+?)。")
TARGET_SCENE_GROUPS = {
    "周末": {"周末"},
    "非周末": {"工作日", "夜场"},
}


def parse_rule(record: dict) -> SamplingRule:
    attrs = record.get("attrs", {})
    body = record["body"]
    match = THEME_ORDER_RE.search(body)
    if match:
        # “同类主题优先无障碍、再预约、再排队与讲解”
        raw = match.group(1).replace("再", "")
        priority = tuple(
            part.strip()
            for part in re.split(r"[、，与]", raw)
            if part.strip()
        )
    else:
        priority = ()
    return SamplingRule(
        record_id=record["id"],
        budget=int(attrs.get("budget", 0)),
        targets=tuple(attrs.get("targets", [])),
        theme_priority=priority,
        body=body,
    )


def parse_appointments(records: dict[str, dict]) -> list[Appointment]:
    appointments: list[Appointment] = []
    for record_id, record in records.items():
        if record["kind"] not in ("访谈回执", "访谈记录"):
            continue
        attrs = record.get("attrs", {})
        if "appointment" not in attrs:
            continue
        appointments.append(
            Appointment(
                record_id=record_id,
                appointment_id=attrs["appointment"],
                status=attrs.get("status", ""),
                opinion_ids=tuple(
                    ref for ref in record.get("refs", [])
                    if records.get(ref, {}).get("kind") == "意见"
                ),
                at=attrs.get("at"),
            )
        )
    return appointments


def scene_bucket(visit: str | None) -> str | None:
    """把资料里的访问场景归到选样口径的目标桶。"""
    if visit is None:
        return None
    for bucket, members in TARGET_SCENE_GROUPS.items():
        if visit in members:
            return bucket
    return visit


def _invite_from_experience(
    graph: IdentityGraph,
    root: str,
    status: str,
    appointment_id: str | None,
    consented_at: str | None,
    fills_scene: bool,
    reason: str,
) -> SampledInvite:
    opinion_ids = tuple(graph.experiences()[root])
    scene = scene_bucket(graph.scene_of_experience(root)) or "未标注"
    themes = tuple(sorted(graph.independent_firsthand_themes().get(root, set())))
    return SampledInvite(
        experience_id=root,
        opinion_ids=opinion_ids,
        scene=scene,
        fills_scene=fills_scene,
        themes=themes,
        reason=reason,
        status=status,
        appointment_id=appointment_id,
        contact_consented_at=consented_at,
    )


def _consent_time(graph: IdentityGraph, root: str) -> str:
    times = [
        graph.records[opinion_id].get("attrs", {}).get("contact_consented_at")
        for opinion_id in graph.experiences()[root]
    ]
    times = [time for time in times if time]
    return min(times) if times else "9999"


def _theme_rank(graph: IdentityGraph, root: str, rule: SamplingRule) -> tuple[int, int]:
    """主题优先序：先看该经历能否补优先主题，再看该主题的独立证据多少。"""
    counts = graph.theme_independent_count()
    themes = graph.independent_firsthand_themes().get(root, set())
    best_rank = len(rule.theme_priority)
    weakest_count = 10**9
    for index, theme in enumerate(rule.theme_priority):
        if theme in themes:
            best_rank = min(best_rank, index)
            weakest_count = min(weakest_count, counts.get(theme, 0))
    return best_rank, weakest_count


def build_plan(graph: IdentityGraph, rule: SamplingRule) -> SamplingPlan:
    appointments = parse_appointments(graph.records)
    plan = SamplingPlan(rule=rule)

    # 1. 办理事实归并到独立经历；同一经历的两次访谈都保留为事实
    facts_by_experience: dict[str, list[Appointment]] = {}
    for appointment in appointments:
        for opinion_id in appointment.opinion_ids:
            root = graph.experience_id(opinion_id)
            facts_by_experience.setdefault(root, []).append(appointment)

    locked_scenes: set[str] = set()
    locked_roots: set[str] = set()
    withdrawn_roots: set[str] = set()

    for root, facts in facts_by_experience.items():
        statuses = {fact.status for fact in facts}
        scene = scene_bucket(graph.scene_of_experience(root)) or "未标注"
        if "withdrawn" in statuses and not ({"completed", "confirmed"} & statuses):
            withdrawn_roots.add(root)
            plan.notes.append(
                f"经历 {root} 的访谈预约已撤回，名额释放；其 {scene} 场景需重新核算覆盖"
            )
            continue
        if {"completed", "confirmed"} & statuses:
            locked_roots.add(root)
            active = next(
                fact for fact in facts
                if fact.status in ("completed", "confirmed")
            )
            plan.locked.append(
                _invite_from_experience(
                    graph, root, active.status, active.appointment_id,
                    _consent_time(graph, root), fills_scene=True,
                    reason="访谈已办理或已确认，锁定不重发、不可被相似新意见替换",
                )
            )
            locked_scenes.add(scene)

    # 2. 候选池：同意联络、未锁定、未撤回的独立经历
    candidates: list[str] = []
    for root in graph.experiences():
        if root in locked_roots or root in withdrawn_roots:
            continue
        if _consent_time(graph, root) == "9999":
            continue
        candidates.append(root)

    covered_targets = {
        scene for scene in locked_scenes if scene in rule.targets
    }
    remaining = rule.budget
    selected: list[str] = []

    # 阶段 A：先补未覆盖的目标场景（最低覆盖要求）
    for target in rule.targets:
        if target in covered_targets:
            continue
        pool = [
            root for root in candidates
            if root not in selected
            and scene_bucket(graph.scene_of_experience(root)) == target
        ]
        if not pool:
            plan.gaps.append(
                f"目标场景「{target}」没有可联络的独立经历，剩余名额无法补足该最低覆盖"
            )
            continue
        if remaining <= 0:
            plan.gaps.append(
                f"目标场景「{target}」仍缺至少 1 个经历，但名额已用尽"
            )
            continue
        pool.sort(key=lambda root: _consent_time(graph, root))
        chosen = pool[0]
        selected.append(chosen)
        remaining -= 1
        covered_targets.add(target)

    # 阶段 B：剩余名额按主题优先序（缺证主题在前），同序按同意时间
    if remaining > 0:
        rest = [root for root in candidates if root not in selected]
        rest.sort(
            key=lambda root: (
                *_theme_rank(graph, root, rule),
                _consent_time(graph, root),
                graph.experience_id(root),
            )
        )
        for root in rest[:remaining]:
            selected.append(root)

    for root in selected:
        scene = scene_bucket(graph.scene_of_experience(root)) or "未标注"
        plan.invitations.append(
            _invite_from_experience(
                graph, root, "new", None, _consent_time(graph, root),
                fills_scene=scene in rule.targets,
                reason=_selection_reason(graph, root, rule, scene),
            )
        )

    # 3. 场景缺口复核：只看真正计入覆盖的邀请，不能拿另一类游客补成达标
    held = {
        invite.scene
        for invite in plan.locked + plan.invitations
        if invite.fills_scene
    }
    for target in rule.targets:
        if target not in held and not any(target in gap for gap in plan.gaps):
            plan.gaps.append(f"场景「{target}」最终仍未覆盖，需在下一轮资料中补样")
    plan.gaps = list(dict.fromkeys(plan.gaps))

    # 4. 主题缺口（重要主题缺证提示）
    counts = graph.theme_independent_count()
    for theme in rule.theme_priority:
        if counts.get(theme, 0) == 0:
            plan.gaps.append(f"优先主题「{theme}」没有任何独立经历的切身体验证据")
    return plan


def _selection_reason(
    graph: IdentityGraph, root: str, rule: SamplingRule, scene: str
) -> str:
    themes = graph.independent_firsthand_themes().get(root, set())
    for index, theme in enumerate(rule.theme_priority):
        if theme in themes:
            count = graph.theme_independent_count().get(theme, 0)
            return (
                f"覆盖{scene}场景，并补充优先序第{index + 1}位主题「{theme}」"
                f"（当前仅 {count} 个独立经历证据）"
            )
    return f"覆盖{scene}场景的可联络独立经历"


def verified_themes_from_interviews(
    graph: IdentityGraph, plan: SamplingPlan
) -> dict[str, set[str]]:
    """访谈记录实际核实的主题（I05 场景），可能多于报名主题。"""
    verified: dict[str, set[str]] = {}
    for record in graph.records.values():
        if record["kind"] != "访谈记录":
            continue
        for ref in record.get("refs", []):
            source = graph.records.get(ref)
            if not source or source["kind"] != "意见":
                continue
            root = graph.experience_id(ref)
            themes = {
                claim.theme
                for claim in graph.claims.values()
                if claim.record_id in graph.experiences()[root]
                and claim.kind is EvidenceKind.FIRSTHAND
            }
            verified.setdefault(root, set()).update(
                theme for theme in themes if theme
            )
    return verified
