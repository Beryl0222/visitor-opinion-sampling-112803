"""观点抽取规则：转折分句、站点绑定、证据身份与原话定位。"""
import unittest

from archive.extraction import extract_claims
from archive.models import EvidenceKind, Polarity
from tests.fixtures import STATION_A, STATION_B, base_records, build_project, opinion


class ExtractionTest(unittest.TestCase):
    def setUp(self):
        self.project, self.directory = build_project(base_records())
        self.stations = self.project.stations
        self.addCleanup(self.directory.cleanup)

    def _claims(self, record):
        return extract_claims(record, self.stations)

    def test_turning_point_keeps_separate_views_per_station(self):
        # “第一站等久了，第二站预约很顺”不能合成一条总体情绪
        record = opinion(
            "U", "第一站风栖湖排半小时，早场轮椅口没开；第二站沙洲厅预约很顺。",
            author="甲", trip="K1", language="zh", visit="工作日",
        )
        claims = self._claims(record)
        self.assertEqual([claim.stations for claim in claims],
                         [("S01",), ("S01",), ("S02",)])
        self.assertEqual(claims[0].polarity, Polarity.NEGATIVE)
        self.assertEqual(claims[2].polarity, Polarity.POSITIVE)
        self.assertNotEqual(claims[0].stations, claims[2].stations)

    def test_but_clause_does_not_borrow_overall_sentiment(self):
        record = opinion(
            "U", "周末湖口无障碍入口开着，但下雨后排队转到没有棚的路边。",
            author="乙", trip="K2", visit="周末",
        )
        claims = self._claims(record)
        positive, negative = claims
        self.assertEqual(positive.polarity, Polarity.POSITIVE)
        self.assertEqual(negative.polarity, Polarity.NEGATIVE)
        self.assertEqual(negative.conditions, ("下雨后",))
        self.assertTrue(all(claim.stations == ("S01",) for claim in claims))

    def test_hearsay_plan_and_firsthand_distinguished(self):
        record = opinion(
            "U", "想试湖口的预约船，后来没成行。听甲说早场要等。"
                 "沙洲厅是我上周去的，普通入口没排队。",
            author="丙", trip="K3", visit="周末",
        )
        kinds = [claim.kind for claim in self._claims(record)]
        self.assertIn(EvidenceKind.PLAN, kinds)
        self.assertIn(EvidenceKind.HEARSAY, kinds)
        self.assertIn(EvidenceKind.FIRSTHAND, kinds)
        hearsay = next(c for c in self._claims(record) if c.kind is EvidenceKind.HEARSAY)
        # 转述句承接上句站点 S01
        self.assertEqual(hearsay.stations, ("S01",))
        plan = next(c for c in self._claims(record) if c.theme == "预约")
        self.assertEqual(plan.kind, EvidenceKind.PLAN)
        firsthand = next(c for c in self._claims(record)
                         if c.text == "普通入口没排队。")
        self.assertEqual(firsthand.kind, EvidenceKind.FIRSTHAND)
        self.assertEqual(firsthand.stations, ("S02",))

    def test_plan_marker_does_not_poison_neighbor_clause(self):
        record = opinion(
            "U", "周末去沙洲厅听讲解，轮椅入口可用，约船在另一站没成行。",
            author="丁", trip="K4", visit="周末",
        )
        claims = self._claims(record)
        self.assertEqual(claims[0].kind, EvidenceKind.FIRSTHAND)
        self.assertEqual(claims[1].kind, EvidenceKind.FIRSTHAND)
        self.assertEqual(claims[2].kind, EvidenceKind.PLAN)

    def test_english_clauses_split_and_translate_locations(self):
        record = opinion(
            "U",
            "At Sandbar Hall the booking worked well. "
            "At Windrest Lake the morning accessible gate was shut "
            "and I waited half an hour.",
            author="Ding", language="en", visit="工作日",
        )
        claims = self._claims(record)
        self.assertEqual(claims[0].stations, ("S02",))
        self.assertTrue(all(claim.stations == ("S01",) for claim in claims[1:]))
        self.assertEqual(claims[1].theme, "无障碍")

    def test_quoted_boilerplate_is_not_a_claim(self):
        record = opinion(
            "U", "夜场讲解暂停。‘预约畅游两处’是公告标题，我到湖口仍改走步道。",
            author="戊", trip="K5", visit="夜场",
        )
        texts = [claim.text for claim in self._claims(record)]
        self.assertNotIn("预约畅游两处", texts)
        guide = next(claim for claim in self._claims(record) if claim.theme == "讲解")
        self.assertEqual(guide.conditions, ("夜场",))

    def test_operator_record_is_its_own_evidence_kind(self):
        promo = {
            "id": "N", "kind": "宣传",
            "body": "预约畅游两处，普通入口无等待。",
            "refs": ["S01", "S02"], "attrs": {"author": "营销号"},
        }
        claims = self._claims(promo)
        self.assertTrue(claims)
        self.assertTrue(all(claim.kind is EvidenceKind.OPERATOR for claim in claims))

    def test_locator_offsets_point_to_original_text(self):
        body = "第一站风栖湖排半小时，第二站沙洲厅预约很顺。"
        record = opinion("U", body, author="甲", visit="工作日")
        first = self._claims(record)[0]
        self.assertEqual(body[first.start:first.end], first.text)
        self.assertEqual(first.locator(), "U#分句1")

    def test_station_aliases_resolve_to_canonical_id(self):
        record = opinion("U", "湖口排半小时，沙洲厅预约很顺。", author="甲")
        claims = self._claims(record)
        self.assertEqual(claims[0].stations, ("S01",))
        self.assertEqual(claims[1].stations, ("S02",))

    def test_transition_sentence_does_not_pin_two_stations_on_later_views(self):
        record = opinion(
            "U", "从沙洲厅回湖口，夜场讲解暂停。我到湖口仍改走步道。",
            author="己", trip="K6", visit="夜场",
        )
        claims = self._claims(record)
        guide = next(claim for claim in claims if claim.theme == "讲解")
        self.assertEqual(guide.stations, ("S02",))
        walk = next(claim for claim in claims if "改走步道" in claim.text)
        self.assertEqual(walk.stations, ("S01",))


if __name__ == "__main__":
    unittest.main()
