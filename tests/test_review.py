"""转载申报核查：片段级重复、编辑断言超界、核对状态落盘。"""
import json
import unittest
from pathlib import Path

from archive.review import (
    evaluate_reposts,
    fragment_duplication_report,
    load_decisions,
    save_decisions,
)
from archive.models import ReviewStatus
from tests.fixtures import base_records, build_project, opinion, write_jsonl


def repost_fixture() -> list[dict]:
    records = base_records()
    records += [
        opinion("U01", "第一站风栖湖排半小时，早场轮椅口没开；第二站沙洲厅预约很顺。",
                author="木杭", trip="K11", language="zh", visit="工作日"),
        opinion("U03",
                "想试湖口的预约船，后来没成行。听木杭说早场要等。"
                "沙洲厅是我上周去的，普通入口没排队。",
                author="元冬", trip="K23", visit="周末"),
        {"id": "R01", "kind": "转载申报",
         "body": "文旅简报转了木杭早场一句和元冬对沙洲厅的一句，标题写‘两地均排队’。",
         "refs": ["U01", "U03"],
         "attrs": {"publisher": "旅游简报", "at": "2026-06-06"}},
    ]
    return records


class RepostTest(unittest.TestCase):
    def setUp(self):
        self.project, self.directory = build_project(repost_fixture())
        self.addCleanup(self.directory.cleanup)
        self.graph = self.project.graph

    def test_repost_links_are_fragment_level(self):
        links = {(link.source_id): link.matched_claims
                 for link in self.graph.repost_links}
        # 木杭窗口只命中早场无障碍片段，不是整条 U01
        self.assertEqual(links["U01"], ("U01-C2",))
        # 元冬窗口命中沙洲厅亲历片段，转述句与计划句不混入
        matched = links["U03"]
        self.assertIn("U03-C5", matched)
        self.assertNotIn("U03-C3", matched)
        self.assertNotIn("U03-C1", matched)
        report = fragment_duplication_report(self.graph)
        self.assertTrue(all(row["重复级别"] == "片段级"
                            for row in report if "转载记录" in row))

    def test_editorial_claim_beyond_sources_is_unsupported(self):
        assertions = evaluate_reposts(self.graph)
        self.assertEqual(len(assertions), 1)
        assertion = assertions[0]
        self.assertFalse(assertion.supported)
        self.assertIn("S02", assertion.stations)
        self.assertIn("S01", assertion.stations)
        # 沙洲厅源片段是“没排队”，与“均排队”的负面断言冲突
        self.assertIn("S02", assertion.reason)

    def test_supported_editorial_claim_when_sources_align(self):
        records = base_records()
        records += [
            opinion("U01", "早场风栖湖轮椅口没开，排队很久。",
                    author="木杭", trip="K11", visit="工作日"),
            opinion("U03", "沙洲厅普通入口排了很久。",
                    author="元冬", trip="K23", visit="周末"),
            {"id": "R01", "kind": "转载申报",
             "body": "文旅简报转了木杭早场一句和元冬对沙洲厅的一句，标题写‘两地均排队’。",
             "refs": ["U01", "U03"], "attrs": {}},
        ]
        aligned, directory = build_project(records)
        self.addCleanup(directory.cleanup)
        assertions = evaluate_reposts(aligned.graph)
        self.assertEqual(len(assertions), 1)
        self.assertTrue(assertions[0].supported)


class ReviewStateTest(unittest.TestCase):
    def _bilingual_path(self) -> Path:
        records = base_records()
        records += [
            opinion("U01", "第一站风栖湖排半小时，第二站沙洲厅预约很顺。",
                    author="木杭", trip="K11", language="zh",
                    visit="工作日", at="2026-06-03"),
            opinion("U02", "At Sandbar Hall the booking worked well. "
                           "At Windrest Lake I waited half an hour.",
                    author="Hang", language="en",
                    visit="工作日", at="2026-06-03"),
        ]
        return write_jsonl(records)

    def test_decisions_round_trip_through_state_file(self):
        from archive.project import ArchiveProject
        path = self._bilingual_path()
        fresh = ArchiveProject(path)
        item = next(i for i in fresh.graph.review_items)
        fresh.graph.decide(item.item_id, True)
        state_path = path.parent / "state.json"
        save_decisions(fresh.graph, state_path)

        reloaded = ArchiveProject(path)
        applied = load_decisions(reloaded.graph, state_path)
        self.assertIn(item.item_id, applied)
        self.assertEqual(
            reloaded.graph.review_items[0].status, ReviewStatus.CONFIRMED
        )
        self.assertEqual(len(reloaded.graph.experiences()), 1)

    def test_correcting_one_relation_changes_independent_count(self):
        project, directory = build_project(repost_fixture())
        self.addCleanup(directory.cleanup)
        before = len(project.graph.experiences())
        from archive.models import LinkKind, ReviewItem
        item = ReviewItem(
            item_id="RV-X", kind=LinkKind.SAME_EXPERIENCE,
            left="U01", right="U03", reason="测试合并",
        )
        project.graph.review_items.append(item)
        project.graph.decide("RV-X", True)
        self.assertEqual(len(project.graph.experiences()), before - 1)
        counts = project.graph.theme_independent_count()
        self.assertIn("排队", counts)


if __name__ == "__main__":
    unittest.main()
