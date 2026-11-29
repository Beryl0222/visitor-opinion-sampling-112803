"""访谈选样规则：名额按经历去重、场景最低覆盖优先、锁定与撤回。"""
import unittest

from archive.sampling import build_plan, parse_appointments, scene_bucket
from tests.fixtures import RULE, base_records, build_project, opinion


def consent(record_id: str, body: str, visit: str, when: str, **attrs) -> dict:
    payload = dict(attrs)
    payload.update(author=record_id, visit=visit, contact_consented_at=when)
    return opinion(record_id, body, **payload)


def receipt(record_id: str, appointment: str, status: str, opinion_ref: str, at: str) -> dict:
    return {
        "id": record_id, "kind": "访谈回执",
        "body": f"{appointment} {status}", "refs": [opinion_ref],
        "attrs": {"appointment": appointment, "status": status, "at": at},
    }


class SceneBucketTest(unittest.TestCase):
    def test_weekday_and_night_map_to_non_weekend(self):
        self.assertEqual(scene_bucket("工作日"), "非周末")
        self.assertEqual(scene_bucket("夜场"), "非周末")
        self.assertEqual(scene_bucket("周末"), "周末")


class SamplingTest(unittest.TestCase):
    def _plan(self, extra: list[dict], budget: int | None = None):
        records = base_records()
        if budget is not None:
            rule = dict(RULE)
            rule["attrs"] = {"budget": budget, "targets": ["周末", "非周末"]}
            records[-1] = rule
        records += extra
        project, directory = build_project(records)
        self.addCleanup(directory.cleanup)
        return project, build_plan(project.graph, project.rule)

    def test_quota_deduplicates_by_experience_not_opinion(self):
        # 同一经历的两条意见只能占一个配额
        extra = [
            opinion("U01", "风栖湖排半小时。", author="甲", trip="K1",
                    visit="工作日", contact_consented_at="2026-06-09T09:00"),
            opinion("U02", "沙洲厅预约很顺。", author="甲", trip="K1",
                    visit="工作日", contact_consented_at="2026-06-09T09:05"),
            consent("U03", "沙洲厅讲解没找到。", "周末", "2026-06-09T09:10"),
        ]
        project, plan = self._plan(extra)
        project.graph.uf.union("U01", "U02")
        plan = build_plan(project.graph, project.rule)
        roots = [invite.experience_id for invite in plan.invitations]
        self.assertEqual(len(roots), len(set(roots)))
        self.assertNotIn(2, [len(invite.opinion_ids) for invite in plan.invitations
                             if invite.experience_id != "U01"])
        merged = next(invite for invite in plan.invitations
                      if set(invite.opinion_ids) == {"U01", "U02"})
        self.assertEqual(merged.scene, "非周末")

    def test_locked_interview_is_not_resent_or_replaced(self):
        extra = [
            opinion("U01", "风栖湖轮椅口没开。", author="甲", trip="K1", visit="工作日"),
            receipt("I01", "F11", "completed", "U01", "2026-06-07"),
            consent("U02", "沙洲厅讲解没找到。", "周末", "2026-06-09T09:00"),
            consent("U03", "湖口预约了船。", "工作日", "2026-06-09T09:10"),
        ]
        _, plan = self._plan(extra)
        self.assertEqual(len(plan.locked), 1)
        self.assertEqual(plan.locked[0].appointment_id, "F11")
        new_roots = [invite.experience_id for invite in plan.invitations]
        self.assertNotIn("U01", new_roots)

    def test_confirmed_participant_survives_new_similar_opinion(self):
        extra = [
            opinion("U01", "风栖湖排队很久。", author="甲", trip="K1", visit="周末"),
            receipt("I01", "F14", "confirmed", "U01", "2026-06-08"),
            # 之后又来一条相似意见，不能自动替换已确认的人
            consent("U02", "周末湖口也排了很久。", "周末", "2026-06-09T09:00"),
            consent("U03", "工作日沙洲厅讲解没找到。", "工作日", "2026-06-09T09:10"),
        ]
        _, plan = self._plan(extra)
        self.assertEqual(plan.locked[0].experience_id, "U01")
        self.assertTrue(all(invite.experience_id != "U01"
                            for invite in plan.invitations))

    def test_withdrawal_frees_slot_and_exposes_scene_gap(self):
        extra = [
            opinion("U01", "夜场讲解暂停。", author="甲", trip="K1", visit="夜场"),
            receipt("I01", "F13", "withdrawn", "U01", "2026-06-08"),
            # 只有周末候选，非周末场景无人可联络
            consent("U02", "周末沙洲厅轮椅入口可用。", "周末", "2026-06-09T09:00"),
        ]
        _, plan = self._plan(extra)
        self.assertTrue(any("U01" in note for note in plan.notes))
        self.assertTrue(any("非周末" in gap for gap in plan.gaps))
        # 不能拿周末的 U02 冒充非周末达标
        self.assertTrue(all(invite.scene != "非周末" for invite in plan.invitations))

    def test_scene_minimum_outranks_theme_priority(self):
        # 名额 1 的定制口径：主题再缺，也要先补未覆盖场景
        records = base_records()
        rule = dict(RULE)
        rule["attrs"] = {"budget": 1, "targets": ["周末", "非周末"]}
        records[-1] = rule
        records += [
            # 已锁定一个非周末，缺周末
            opinion("U01", "湖口预约很顺。", author="甲", trip="K1", visit="工作日"),
            receipt("I01", "F11", "completed", "U01", "2026-06-07"),
            consent("U02", "周末讲解不错。", "周末", "2026-06-09T09:00"),
            consent("U03", "工作日排队严重，无障碍入口也没开。", "工作日",
                    "2026-06-09T09:05"),
        ]
        project, directory = build_project(records)
        self.addCleanup(directory.cleanup)
        plan = build_plan(project.graph, project.rule)
        self.assertEqual(len(plan.invitations), 1)
        self.assertEqual(plan.invitations[0].scene, "周末")

    def test_theme_priority_and_consent_time_tiebreak(self):
        # 两个目标场景已被锁定邀请覆盖，新名额进入阶段 B：
        # 此时按主题优先序（无障碍优先）选人，而不是同意时间先后。
        extra = [
            opinion("L1", "工作日湖口预约很顺。", author="锁甲",
                    trip="KL1", visit="工作日"),
            receipt("IL1", "FL1", "completed", "L1", "2026-06-07"),
            opinion("L2", "周末沙洲厅讲解不错。", author="锁乙",
                    trip="KL2", visit="周末"),
            receipt("IL2", "FL2", "confirmed", "L2", "2026-06-08"),
            # 剩余候选：U01 补高优先的无障碍，但同意更晚；U02 只补低优先主题
            consent("U01", "周末沙洲厅轮椅入口可用。", "周末",
                    "2026-06-09T09:30"),
            consent("U02", "周末湖口预约了船。", "周末",
                    "2026-06-09T09:00"),
        ]
        _, plan = self._plan(extra, budget=1)
        self.assertEqual(len(plan.invitations), 1)
        self.assertEqual(plan.invitations[0].experience_id, "U01")
        self.assertIn("无障碍", plan.invitations[0].reason)

    def test_consent_time_breaks_tie_within_same_theme_priority(self):
        extra = [
            opinion("L1", "工作日湖口预约很顺。", author="锁甲",
                    trip="KL1", visit="工作日"),
            receipt("IL1", "FL1", "completed", "L1", "2026-06-07"),
            opinion("L2", "周末沙洲厅讲解不错。", author="锁乙",
                    trip="KL2", visit="周末"),
            receipt("IL2", "FL2", "confirmed", "L2", "2026-06-08"),
            # 同主题优先级的两个候选，同意时间在前者优先
            consent("U01", "周末湖口轮椅入口开着。", "周末",
                    "2026-06-09T09:30"),
            consent("U02", "周末沙洲厅轮椅入口可用。", "周末",
                    "2026-06-09T09:00"),
        ]
        _, plan = self._plan(extra, budget=1)
        self.assertEqual(plan.invitations[0].experience_id, "U02")

    def test_two_appointments_one_experience_keeps_both_facts(self):
        extra = [
            opinion("U01", "风栖湖轮椅口没开，预约船问了。", author="木杭",
                    trip="K11", visit="工作日"),
            opinion("U02", "At Windrest Lake the accessible gate was shut.",
                    author="Hang", trip="K11", language="en", visit="工作日"),
            receipt("I01", "F11", "completed", "U01", "2026-06-07"),
            receipt("I02", "F12", "completed", "U02", "2026-06-07"),
            consent("U03", "周末沙洲厅讲解没找到。", "周末", "2026-06-09T09:00"),
        ]
        project, plan = self._plan(extra)
        project.graph.uf.union("U01", "U02")
        facts = parse_appointments(project.records)
        self.assertEqual({fact.appointment_id for fact in facts}, {"F11", "F12"})
        plan = build_plan(project.graph, project.rule)
        # 同一经历只产生一个锁定邀请
        locked_roots = [invite.experience_id for invite in plan.locked]
        self.assertEqual(len(locked_roots), 1)
        self.assertEqual(plan.locked[0].opinion_ids, ("U01", "U02"))

    def test_unfilled_targets_listed_separately_when_budget_runs_out(self):
        records = base_records()
        rule = dict(RULE)
        rule["attrs"] = {"budget": 1, "targets": ["周末", "非周末"]}
        records[-1] = rule
        records += [
            consent("U01", "周末湖口排队。", "周末", "2026-06-09T09:00"),
            consent("U02", "工作日讲解没找到。", "工作日", "2026-06-09T09:10"),
        ]
        project, directory = build_project(records)
        self.addCleanup(directory.cleanup)
        plan = build_plan(project.graph, project.rule)
        self.assertEqual(len(plan.invitations), 1)
        self.assertTrue(plan.gaps)
        uncovered = [gap for gap in plan.gaps if "非周末" in gap]
        self.assertTrue(uncovered)

    def test_without_consent_not_selectable(self):
        extra = [
            opinion("U01", "周末湖口排队。", author="甲", visit="周末"),
            consent("U02", "工作日讲解没找到。", "工作日", "2026-06-09T09:00"),
        ]
        _, plan = self._plan(extra)
        self.assertTrue(all(invite.experience_id != "U01"
                            for invite in plan.invitations))
        self.assertTrue(any("周末" in gap for gap in plan.gaps))

    def test_supplement_report_same_trip_merges_without_review(self):
        extra = [
            opinion("U01", "风栖湖轮椅口没开。", author="甲", trip="K9",
                    visit="工作日", contact_consented_at="2026-06-09T09:00"),
            # 同一位游客后来补报同一次行程的另一条意见
            opinion("U02", "补报：当天沙洲厅预约很顺。", author="甲", trip="K9",
                    visit="工作日", contact_consented_at="2026-06-10T08:00"),
            consent("U03", "周末讲解没找到。", "周末", "2026-06-09T09:10"),
        ]
        project, plan = self._plan(extra)
        self.assertEqual(project.graph.experience_id("U01"),
                         project.graph.experience_id("U02"))
        # 同一经历只占一个邀请，且两条意见都挂在该邀请下
        invite = next(i for i in plan.invitations if i.experience_id == "U01")
        self.assertEqual(set(invite.opinion_ids), {"U01", "U02"})
        # 自动归并不产生待核关系
        self.assertFalse(project.graph.review_items)

    def test_unsent_invitation_can_change_with_new_material(self):
        extra = [
            consent("U01", "周末湖口排队。", "周末", "2026-06-09T09:00"),
            consent("U02", "工作日讲解没找到。", "工作日", "2026-06-09T09:10"),
        ]
        project, first_plan = self._plan(extra)
        first_roots = {i.experience_id for i in first_plan.invitations}
        self.assertEqual(first_roots, {"U01", "U02"})
        # 新资料到达：一位覆盖高优先主题的新可联络访客
        project.records["U08"] = consent(
            "U08", "工作日沙洲厅轮椅入口可用。", "工作日", "2026-06-09T08:30"
        )
        from archive.project import ArchiveProject
        import json as _json
        path = project.path
        with path.open("w", encoding="utf-8") as stream:
            for record in project.records.values():
                stream.write(_json.dumps(record, ensure_ascii=False) + "\n")
        rebuilt = ArchiveProject(path)
        second_plan = build_plan(rebuilt.graph, rebuilt.rule)
        # 还没发出的邀请可以改选：新访客进入，旧名单可被替换
        self.assertIn("U08", {i.experience_id for i in second_plan.invitations})

    def test_confirmed_invitation_not_replaced_by_late_similar_opinion(self):
        extra = [
            opinion("U01", "周末湖口排队。", author="甲", trip="K1", visit="周末"),
            receipt("I01", "F14", "confirmed", "U01", "2026-06-08"),
            consent("U02", "周末湖口也排队。", "周末", "2026-06-09T10:00"),
            consent("U03", "工作日讲解没找到。", "工作日", "2026-06-09T09:00"),
        ]
        # 只剩 1 个新名额：最低场景先给非周末 U03，周末的相似新意见
        # U02 无名额可用，也不能把已确认的 U01 挤掉。
        _, plan = self._plan(extra, budget=1)
        self.assertEqual({i.experience_id for i in plan.locked}, {"U01"})
        self.assertEqual(
            {i.experience_id for i in plan.invitations}, {"U03"}
        )


if __name__ == "__main__":
    unittest.main()
