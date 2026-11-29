"""把交换文件装配成可查询的归档项目。"""
from __future__ import annotations

from pathlib import Path

from records import read_records

from .extraction import extract_claims
from .graph import IdentityGraph
from .models import Claim, SamplingRule, Station
from .sampling import parse_rule
from .review import load_decisions


class ArchiveProject:
    """一次完整归档的门面：记录、站点、观点、身份图、选样口径。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.records = read_records(self.path)
        self.stations = self._build_stations()
        self.claims = self._build_claims()
        self.graph = IdentityGraph(self.records, self.stations, self.claims)
        self.rule = self._build_rule()

    def _build_stations(self) -> dict[str, Station]:
        stations = {}
        for record_id, record in self.records.items():
            if record["kind"] != "站点":
                continue
            attrs = record.get("attrs", {})
            stations[record_id] = Station(
                record_id=record_id,
                name=attrs.get("aliases", [record_id])[0],
                aliases=tuple(attrs.get("aliases", [])),
                themes=tuple(attrs.get("themes", [])),
                body=record["body"],
            )
        return stations

    def _build_claims(self) -> dict[str, Claim]:
        claims: dict[str, Claim] = {}
        for record in self.records.values():
            for claim in extract_claims(record, self.stations):
                claims[claim.claim_id] = claim
        return claims

    def _build_rule(self) -> SamplingRule:
        for record in self.records.values():
            if record["kind"] == "选样口径":
                return parse_rule(record)
        raise ValueError("资料中缺少选样口径记录")

    def load_review_state(self, state_path: str | Path) -> list[str]:
        return load_decisions(self.graph, Path(state_path))

    def claims_by_station(self, station_id: str) -> list[Claim]:
        return [
            claim for claim in self.claims.values()
            if station_id in claim.stations
        ]

    def evidence_summary(self) -> dict:
        """资料层面的证据分布速览。"""
        kind_counts: dict[str, int] = {}
        for claim in self.claims.values():
            label = claim.kind.中文
            kind_counts[label] = kind_counts.get(label, 0) + 1
        return {
            "记录数": len(self.records),
            "观点数": len(self.claims),
            "证据身份分布": kind_counts,
            "独立经历数": len(self.graph.experiences()),
            "待核对关系": sum(
                1 for item in self.graph.review_items
                if item.status.value == "proposed"
            ),
        }
