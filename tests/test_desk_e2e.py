"""用随附合成资料 desk.jsonl 锁定端到端口径。"""
import unittest
from pathlib import Path

from archive.project import ArchiveProject
from archive.reports import contact_list, improvement_report, scene_coverage
from archive.review import evaluate_reposts, fragment_duplication_report
from archive.sampling import build_plan, verified_themes_from_interviews

MATERIAL = Path(__file__).resolve().parents[1] / "materials" / "desk.jsonl"


class DeskEndToEndTest(unittest.TestCase):
    def setUp(self):
        self.project = ArchiveProject(MATERIAL)
        self.graph = self.project.graph

    def test_turning_point_opinion_splits_across_two_stations(self):
        u01 = [claim for claim in self.graph.claims.values()
               if claim.record_id == "U01"]
        stations_by_claim = [claim.stations for claim in u01]
        self.assertIn(("S01",), stations_by_claim)
        self.assertIn(("S02",), stations_by_claim)
        negative_s01 = next(c for c in u01 if c.stations == ("S01",)
                            and c.theme == "无障碍")
        positive_s02 = next(c for c in u01 if c.stations == ("S02",))
        self.assertEqual(negative_s01.polarity.value, "negative")
        self.assertEqual(positive_s02.polarity.value, "positive")

    def test_hearsay_plan_firsthand_separated_in_one_opinion(self):
        kinds = {
            claim.kind.value
            for claim in self.graph.claims.values()
            if claim.record_id == "U03"
        }
        self.assertEqual(
            kinds, {"firsthand", "hearsay", "plan"}
        )

    def test_clarification_merges_bilingual_pair_into_one_experience(self):
        self.graph.apply_all_clarifications()
        root = self.graph.experience_id("U01")
        self.assertEqual(self.graph.experience_id("U02"), root)
        self.assertEqual(len(self.graph.experiences()), 6)
        # 合并后独立观测数减少，但两条意见仍各自保留、可定位原话
        self.assertEqual(
            {claim.record_id for claim in self.graph.claims_of_experience(root)},
            {"U01", "U02"},
        )

    def test_boilerplate_never_identifies_visitors(self):
        groups = {
            group.text: group.record_ids
            for group in self.graph.boilerplate_groups
        }
        self.assertIn("预约畅游两处", groups)
        self.assertIn("S02", groups["预约畅游两处"])
        # 没有任何关系项把 N01 的营销号与访客并为同一人
        self.assertFalse(any(
            "N01" in (item.left, item.right) for item in self.graph.review_items
        ))

    def test_repost_is_fragment_level_and_editorial_title_unsupported(self):
        links = {link.source_id: link.matched_claims
                 for link in self.graph.repost_links if link.repost_id == "R01"}
        self.assertIn("U01-C2", links["U01"])
        self.assertIn("U03-C5", links["U03"])
        # 元冬被转的只是沙洲厅片段，她转述木杭的话不算她的被引亲历
        self.assertNotIn("U03-C3", links["U03"])
        assertions = evaluate_reposts(self.graph)
        self.assertEqual(len(assertions), 1)
        self.assertFalse(assertions[0].supported)

    def test_sampling_locks_completed_and_confirmed(self):
        self.graph.apply_all_clarifications()
        plan = build_plan(self.graph, self.project.rule)
        locked = {invite.experience_id: invite for invite in plan.locked}
        # 木杭/Hang 同一经历只有一个锁定邀请，但 F11、F12 两次办理事实都保留
        self.assertIn("U01", locked)
        self.assertEqual(locked["U01"].opinion_ids, ("U01", "U02"))
        self.assertIn("U05", locked)
        # 撤回的 U04 不锁定、不重发
        self.assertNotIn("U04", locked)
        self.assertTrue(any("U04" in note for note in plan.notes))

    def test_new_invitations_deduplicate_by_experience_and_cover_scenes(self):
        self.graph.apply_all_clarifications()
        plan = build_plan(self.graph, self.project.rule)
        roots = [invite.experience_id for invite in plan.invitations]
        self.assertEqual(len(roots), len(set(roots)))
        scenes = {invite.scene for invite in plan.invitations}
        self.assertEqual(scenes, {"周末", "非周末"})
        # 已确认参加的井木不会被新到的相似周末意见替换
        self.assertTrue(all(invite.experience_id != "U05"
                            for invite in plan.invitations))

    def test_verified_themes_from_interview_record(self):
        self.graph.apply_all_clarifications()
        plan = build_plan(self.graph, self.project.rule)
        verified = verified_themes_from_interviews(self.graph, plan)
        # I05 在访谈中实际核实 K11 同时含无障碍与预约两个目标主题
        self.assertEqual(verified["U01"], {"无障碍", "排队", "预约"})

    def test_report_marks_provenance_and_locators(self):
        self.graph.apply_all_clarifications()
        unsupported = evaluate_reposts(self.graph)
        report = improvement_report(self.graph, unsupported)
        s01 = report["S01"]
        firsthand = s01["独立经历列表"]
        self.assertIn("U01", firsthand)
        pending_texts = [row["原话"] for row in s01["尚待核实或不可作证据"]]
        self.assertTrue(any("听木杭说" in text for text in pending_texts))
        # 每条可用证据都能定位原话
        self.assertTrue(all(row["定位"].startswith("U")
                            for row in s01["可用改进证据"]))
        contact = contact_list(build_plan(self.graph, self.project.rule))
        self.assertEqual(contact["名额上限"], 2)
        coverage = scene_coverage(
            self.graph, build_plan(self.graph, self.project.rule)
        )
        self.assertTrue(
            all(status["本轮是否达标"]
                for status in coverage["场景覆盖"].values())
        )

    def test_duplication_report_lists_levels(self):
        report = fragment_duplication_report(self.graph)
        levels = {row["重复级别"] for row in report}
        self.assertEqual(levels, {"片段级", "文案级"})


if __name__ == "__main__":
    unittest.main()
