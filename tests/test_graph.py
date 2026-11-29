"""身份与独立经历归并：双语稿、经历澄清、文案复用的边界。"""
import unittest

from archive.models import LinkKind, ReviewStatus
from tests.fixtures import base_records, build_project, opinion


def bilingual_pair() -> list[dict]:
    records = base_records()
    records += [
        opinion("U01", "第一站风栖湖排半小时，第二站沙洲厅预约很顺。",
                author="木杭", trip="K11", language="zh",
                visit="工作日", at="2026-06-03"),
        opinion("U02",
                "At Sandbar Hall the booking worked well. "
                "At Windrest Lake I waited half an hour.",
                author="Hang", language="en",
                visit="工作日", at="2026-06-03"),
    ]
    return records


class IdentityGraphTest(unittest.TestCase):
    def test_bilingual_pair_is_only_a_proposal_until_reviewed(self):
        project, directory = build_project(bilingual_pair())
        self.addCleanup(directory.cleanup)
        graph = project.graph
        item = next(i for i in graph.review_items if i.kind is LinkKind.TRANSLATION)
        self.assertEqual(item.status, ReviewStatus.PROPOSED)
        # 未核对前是两个独立经历，独立观测数不能提前合并
        self.assertEqual(len(graph.experiences()), 2)

    def test_confirming_translation_merges_independent_observation(self):
        project, directory = build_project(bilingual_pair())
        self.addCleanup(directory.cleanup)
        graph = project.graph
        item = next(i for i in graph.review_items if i.kind is LinkKind.TRANSLATION)
        graph.decide(item.item_id, True)
        self.assertEqual(len(graph.experiences()), 1)
        root = graph.experience_id("U01")
        self.assertEqual(graph.experience_id("U02"), root)
        # 同一经历的双语稿只给主题贡献一次独立观测
        themes = graph.independent_firsthand_themes()[root]
        self.assertEqual(themes, {"排队", "预约"})

    def test_shared_boilerplate_does_not_identify_one_visitor(self):
        records = base_records()
        records += [
            {"id": "N01", "kind": "宣传",
             "body": "预约畅游两处，普通入口无等待。",
             "refs": ["S01", "S02"], "attrs": {"author": "营销号"}},
            opinion("U10", "夜场讲解暂停。‘预约畅游两处’是公告标题。",
                    author="甲", trip="K1", visit="夜场"),
            opinion("U11", "‘预约畅游两处’写得好，我周末没排队。",
                    author="乙", trip="K2", visit="周末"),
        ]
        project, directory = build_project(records)
        self.addCleanup(directory.cleanup)
        group = next(g for g in project.graph.boilerplate_groups
                     if g.text == "预约畅游两处")
        self.assertIn("U10", group.record_ids)
        self.assertIn("U11", group.record_ids)
        # 共用文案不产生任何身份/经历关系
        self.assertFalse(any(
            i.kind in (LinkKind.SAME_PERSON, LinkKind.SAME_EXPERIENCE,
                       LinkKind.TRANSLATION)
            and {i.left, i.right} == {"U10", "U11"}
            for i in project.graph.review_items
        ))
        self.assertEqual(len(project.graph.experiences()), 2)

    def test_clarification_merges_person_and_cascades_translation(self):
        records = bilingual_pair()
        records.append({
            "id": "C01", "kind": "经历澄清",
            "body": "我是木杭和 Hang，两份反馈均是同一次行程 K11。",
            "refs": ["U01", "U02"], "attrs": {"speaker": "木杭"},
        })
        project, directory = build_project(records)
        self.addCleanup(directory.cleanup)
        decided = project.graph.apply_all_clarifications()
        self.assertEqual(len(decided), 2)
        self.assertEqual(len(project.graph.experiences()), 1)
        translation = next(
            i for i in project.graph.review_items if i.kind is LinkKind.TRANSLATION
        )
        self.assertEqual(translation.status, ReviewStatus.CONFIRMED)

    def test_rejecting_relation_keeps_observations_separate(self):
        project, directory = build_project(bilingual_pair())
        self.addCleanup(directory.cleanup)
        graph = project.graph
        item = next(i for i in graph.review_items if i.kind is LinkKind.TRANSLATION)
        graph.decide(item.item_id, False)
        self.assertEqual(item.status, ReviewStatus.REJECTED)
        self.assertEqual(len(graph.experiences()), 2)

    def test_different_day_same_scene_bilingual_not_auto_proposed(self):
        records = base_records()
        records += [
            opinion("U01", "风栖湖排半小时。", author="甲", language="zh",
                    visit="工作日", at="2026-06-03"),
            opinion("U02", "At Windrest Lake I waited.", author="B", language="en",
                    visit="工作日", at="2026-06-08"),
        ]
        project, directory = build_project(records)
        self.addCleanup(directory.cleanup)
        self.assertFalse([
            i for i in project.graph.review_items if i.kind is LinkKind.TRANSLATION
        ])

    def test_flyer_reuse_is_text_level_only(self):
        records = base_records()
        records.append({
            "id": "N01", "kind": "宣传",
            "body": "预约畅游两处，普通入口无等待。",
            "refs": ["S01", "S02"], "attrs": {"author": "营销号"},
        })
        project, directory = build_project(records)
        self.addCleanup(directory.cleanup)
        group = next(g for g in project.graph.boilerplate_groups
                     if "S02" in g.record_ids)
        self.assertIn("N01", group.record_ids)
        self.assertIn("S02", group.record_ids)


if __name__ == "__main__":
    unittest.main()
