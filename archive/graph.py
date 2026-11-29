"""身份与独立经历归并图。

两个不同发帖人用了相同活动文案，不能据此认成同一访客；只有经历澄清
（C01 类记录）或研究员核对通过的关系，才把意见并入同一独立经历。
并集以意见记录编号为单位，名额去重与独立观测都以并集根为口径。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .extraction import CONDITION_KEYWORDS, extract_boilerplate_mentions
from .models import Claim, EvidenceKind, LinkKind, ReviewItem, ReviewStatus, Station


class UnionFind:
    def __init__(self, elements: list[str]):
        self.parent = {element: element for element in elements}

    def find(self, element: str) -> str:
        root = element
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[element] != root:
            self.parent[element], element = root, self.parent[element]
        return root

    def union(self, left: str, right: str) -> str:
        root_left, root_right = self.find(left), self.find(right)
        if root_left != root_right:
            # 字典序小者为根，保证输出稳定
            root, other = sorted((root_left, root_right))
            self.parent[other] = root
        return self.find(root_left)

    def groups(self) -> dict[str, list[str]]:
        grouped: dict[str, list[str]] = {}
        for element in self.parent:
            grouped.setdefault(self.find(element), []).append(element)
        return grouped


@dataclass
class RepostLink:
    """转载申报对源意见的片段级引用。"""

    repost_id: str
    source_id: str
    matched_claims: tuple[str, ...]
    reason: str


@dataclass
class BoilerplateGroup:
    """共用同一段活动文案的记录——文本复用，不指向同一访客。"""

    text: str
    record_ids: tuple[str, ...]
    note: str


@dataclass
class IdentityGraph:
    records: dict[str, dict]
    stations: dict[str, Station]
    claims: dict[str, Claim]
    review_items: list[ReviewItem] = field(default_factory=list)
    repost_links: list[RepostLink] = field(default_factory=list)
    boilerplate_groups: list[BoilerplateGroup] = field(default_factory=list)
    uf: UnionFind = field(init=False)

    def __post_init__(self) -> None:
        opinion_ids = sorted(
            record_id
            for record_id, record in self.records.items()
            if record["kind"] == "意见"
        )
        self.uf = UnionFind(opinion_ids)
        self._build()

    # ------------------------------------------------------------------ 构建
    def _item(self, kind: LinkKind, left: str, right: str) -> ReviewItem | None:
        for item in self.review_items:
            if item.kind is kind and {item.left, item.right} == {left, right}:
                return item
        return None

    def _propose(
        self,
        kind: LinkKind,
        left: str,
        right: str,
        reason: str,
        origin: str | None = None,
    ) -> ReviewItem:
        existing = self._item(kind, left, right)
        if existing is not None:
            return existing
        item = ReviewItem(
            item_id=f"RV-{len(self.review_items) + 1:03d}",
            kind=kind,
            left=left,
            right=right,
            reason=reason,
            origin=origin,
        )
        self.review_items.append(item)
        return item

    def _build(self) -> None:
        self._merge_same_trip()
        self._build_translation_proposals()
        self._build_clarifications()
        self._build_reposts()
        self._build_boilerplate()
        self._apply_confirmed()

    def _merge_same_trip(self) -> None:
        """trip 是访客显式保留的经历编号：同 trip 的补报意见直接并为
        同一独立经历，无需文本推断或研究员核对（补报行程场景）。"""
        by_trip: dict[str, list[str]] = {}
        for record_id, record in self.records.items():
            if record["kind"] != "意见":
                continue
            trip = record.get("attrs", {}).get("trip")
            if trip:
                by_trip.setdefault(trip, []).append(record_id)
        for opinion_ids in by_trip.values():
            anchor = sorted(opinion_ids)[0]
            for opinion_id in opinion_ids[1:]:
                self.uf.union(anchor, opinion_id)

    def _opinion_pairs(self) -> list[tuple[str, dict, str, dict]]:
        opinions = [
            (record_id, record)
            for record_id, record in self.records.items()
            if record["kind"] == "意见"
        ]
        pairs = []
        for index, (left_id, left) in enumerate(opinions):
            for right_id, right in opinions[index + 1:]:
                pairs.append((left_id, left, right_id, right))
        return pairs

    def _build_translation_proposals(self) -> None:
        """双语稿候选：同站点集的跨语言意见，或同日/同 trip 的跨语言意见。

        注意：仅提出待核关系，不直接并经历；两个发帖人共用活动文案
        不会进入这里，文本复用由文案分组单独呈现。
        """
        for left_id, left, right_id, right in self._opinion_pairs():
            left_attrs, right_attrs = left.get("attrs", {}), right.get("attrs", {})
            languages = {left_attrs.get("language"), right_attrs.get("language")}
            if "zh" not in languages or "en" not in languages:
                continue
            same_day = left_attrs.get("at") == right_attrs.get("at")
            same_trip = (
                left_attrs.get("trip") is not None
                and left_attrs.get("trip") == right_attrs.get("trip")
            )
            same_stations = (
                set(left.get("refs", [])) == set(right.get("refs", []))
                and bool(left.get("refs"))
            )
            same_scene = (
                left_attrs.get("visit") is not None
                and left_attrs.get("visit") == right_attrs.get("visit")
            )
            if same_trip or (same_stations and same_scene and same_day):
                self._propose(
                    LinkKind.TRANSLATION,
                    left_id,
                    right_id,
                    "同日同站点同场景的中英文双稿，疑似同一经历的两种语言版本，待研究员核对",
                )

    def _build_clarifications(self) -> None:
        for record_id, record in self.records.items():
            if record["kind"] != "经历澄清":
                continue
            opinion_refs = [
                ref for ref in record.get("refs", [])
                if self.records.get(ref, {}).get("kind") == "意见"
            ]
            speakers = {
                self.records[ref].get("attrs", {}).get("author")
                for ref in opinion_refs
            }
            speakers.discard(None)
            speaker_names = sorted(name for name in speakers if name)
            for index, name in enumerate(speaker_names):
                for other in speaker_names[index + 1:]:
                    self._propose(
                        LinkKind.SAME_PERSON, name, other,
                        f"经历澄清 {record_id} 声明两个显示名属同一访客",
                        origin=record_id,
                    )
            for index, left in enumerate(opinion_refs):
                for right in opinion_refs[index + 1:]:
                    self._propose(
                        LinkKind.SAME_EXPERIENCE, left, right,
                        f"经历澄清 {record_id} 声明属同一次独立行程",
                        origin=record_id,
                    )

    def _build_reposts(self) -> None:
        for record_id, record in self.records.items():
            if record["kind"] != "转载申报":
                continue
            for source_id in record.get("refs", []):
                source = self.records.get(source_id)
                if source is None or source["kind"] != "意见":
                    continue
                author = source.get("attrs", {}).get("author", "")
                window = self._author_window(record["body"], author)
                source_claims = [
                    claim.claim_id
                    for claim in self.claims.values()
                    if claim.record_id == source_id
                ]
                matched = tuple(
                    claim_id
                    for claim_id in source_claims
                    if self._fragment_overlaps(window, self.claims[claim_id])
                )
                self.repost_links.append(
                    RepostLink(
                        repost_id=record_id,
                        source_id=source_id,
                        matched_claims=matched,
                        reason="仅转载正文中出现的源意见片段，未复用整条意见",
                    )
                )

    def _author_window(self, repost_body: str, author: str) -> str:
        """转载正文里某位被引作者对应的文字窗口。

        简报常把两位游客拼成一段（R01 场景），按“和/与/，”切窗后，
        只在提到该作者的窗口内匹配，避免张冠李戴式的片段归属。
        """
        if not author:
            return repost_body
        windows = re.split(r"[和与，,]", repost_body)
        for window in windows:
            if author in window:
                return window
        return repost_body

    def _fragment_overlaps(self, repost_window: str, claim: Claim) -> bool:
        text = claim.text.rstrip("。；;，、 ")
        if claim.language == "en":
            tokens = [word.strip(".,") for word in text.split() if len(word) >= 4]
            return any(token and token in repost_window for token in tokens)
        # 条件词（早场/夜场…）与事项词本身就是最具区分度的片段
        distinctive = [
            keyword for keyword in CONDITION_KEYWORDS if keyword in text
        ]
        if claim.item:
            distinctive.append(claim.item)
        for token in distinctive:
            if token in repost_window:
                return True
        # 窗口只写站点时（“元冬对沙洲厅的一句”）：该站点下作者本人的
        # 切身体验观点即被引用的片段；转述与计划不算可引用的体验片段。
        window_stations = {
            station_id
            for station_id, station in self.stations.items()
            if any(alias in repost_window for alias in station.aliases)
        }
        if (
            window_stations
            and set(claim.stations) <= window_stations
            and claim.kind is EvidenceKind.FIRSTHAND
        ):
            return True
        # 兜底：剔除站点别名后取 3~5 字 n-gram，防止站名导致跨作者误命中
        for station in self.stations.values():
            for alias in station.aliases:
                text = text.replace(alias, "")
        for size in (5, 4, 3):
            for index in range(0, len(text) - size + 1):
                if text[index:index + size] in repost_window:
                    return True
        return False

    def _build_boilerplate(self) -> None:
        mentions: dict[str, list[str]] = {}
        for record_id, record in self.records.items():
            for text in extract_boilerplate_mentions(record["body"]):
                mentions.setdefault(text, []).append(record_id)
            if record["kind"] == "宣传":
                # 宣传首句本身就是可被传单/游记复用的活动文案
                first = re.split(r"[，。；]", record["body"])[0]
                if len(first) >= 4:
                    mentions.setdefault(first, []).append(record_id)
                for sentence in re.split(r"[，。；]", record["body"])[1:]:
                    if len(sentence) >= 6:
                        mentions.setdefault(sentence, []).append(record_id)
        for text, record_ids in mentions.items():
            unique = sorted(set(record_ids))
            is_promo = any(
                self.records.get(record_id, {}).get("kind") == "宣传"
                for record_id in unique
            )
            # 普通共用至少两条记录；宣传首句先建组，等站点传单沿用时并入
            if len(unique) < 2 and not is_promo:
                continue
            self.boilerplate_groups.append(
                BoilerplateGroup(
                    text=text,
                    record_ids=tuple(unique),
                    note="共用活动文案只到文本级别，不能据此认定同一访客或同一经历",
                )
            )
        # 站点传单沿用宣传标题（S02 场景）：正文以“沿用…活动标题”明示复用
        promo_groups = [
            group for group in self.boilerplate_groups
            if any(
                self.records.get(record_id, {}).get("kind") == "宣传"
                for record_id in group.record_ids
            )
        ]
        for record_id, record in self.records.items():
            if record["kind"] != "站点":
                continue
            for group in promo_groups:
                title = group.text
                if title in record["body"] or (
                    "沿用" in record["body"] and "活动标题" in record["body"]
                ):
                    group.record_ids = tuple(
                        sorted({*group.record_ids, record_id})
                    )

    # ------------------------------------------------------------------ 核对
    def _apply_confirmed(self) -> None:
        for item in self.review_items:
            if item.status is ReviewStatus.CONFIRMED:
                self._union_item(item)

    def _union_item(self, item: ReviewItem) -> None:
        if item.kind in (LinkKind.SAME_EXPERIENCE, LinkKind.TRANSLATION):
            if item.left in self.uf.parent and item.right in self.uf.parent:
                self.uf.union(item.left, item.right)
        elif item.kind is LinkKind.SAME_PERSON:
            # 人合并：把两位显示名各自名下的意见全部并入同一经历集合
            left_opinions = self._opinions_by_author(item.left)
            right_opinions = self._opinions_by_author(item.right)
            if left_opinions and right_opinions:
                anchor = left_opinions[0]
                for opinion_id in left_opinions[1:] + right_opinions:
                    self.uf.union(anchor, opinion_id)

    def _opinions_by_author(self, name: str) -> list[str]:
        return sorted(
            record_id
            for record_id, record in self.records.items()
            if record["kind"] == "意见"
            and record.get("attrs", {}).get("author") == name
        )

    def decide(self, item_id: str, confirm: bool) -> ReviewItem:
        """研究员核对一条关系；修正后独立观测口径随之变化。"""
        item = next((candidate for candidate in self.review_items
                     if candidate.item_id == item_id), None)
        if item is None:
            raise KeyError(f"没有编号为 {item_id} 的核对项")
        item.status = ReviewStatus.CONFIRMED if confirm else ReviewStatus.REJECTED
        if confirm:
            self._union_item(item)
            if item.kind is LinkKind.SAME_PERSON:
                self._cascade_translations(item)
        return item

    def _cascade_translations(self, person_item: ReviewItem) -> None:
        """同一人的双语稿自动确认翻译关系（C01 场景）。"""
        names = {person_item.left, person_item.right}
        for item in self.review_items:
            if item.kind is not LinkKind.TRANSLATION or item.status is not ReviewStatus.PROPOSED:
                continue
            authors = {
                self.records[item.left].get("attrs", {}).get("author"),
                self.records[item.right].get("attrs", {}).get("author"),
            }
            if authors <= names:
                item.status = ReviewStatus.CONFIRMED
                self._union_item(item)

    def apply_all_clarifications(self) -> list[str]:
        """一次性确认所有经历澄清衍生的待核关系，返回处理过的编号。"""
        decided = []
        for item in list(self.review_items):
            if item.origin is not None and item.status is ReviewStatus.PROPOSED:
                self.decide(item.item_id, True)
                decided.append(item.item_id)
        return decided

    # ------------------------------------------------------------------ 口径
    def experience_id(self, opinion_id: str) -> str:
        return self.uf.find(opinion_id)

    def experiences(self) -> dict[str, list[str]]:
        """独立经历 -> 该经历下全部意见编号。"""
        return self.uf.groups()

    def experience_records(self) -> dict[str, list[dict]]:
        grouped: dict[str, list[dict]] = {}
        for root, opinion_ids in self.experiences().items():
            grouped[root] = [self.records[opinion_id] for opinion_id in opinion_ids]
        return grouped

    def claims_of_experience(self, root: str) -> list[Claim]:
        opinion_ids = set(self.experiences()[root])
        return [
            claim for claim in self.claims.values()
            if claim.record_id in opinion_ids
        ]

    def independent_firsthand_themes(self) -> dict[str, set[str]]:
        """每个独立经历实际支持的主题（只计切身体验，不含转述/计划）。"""
        result: dict[str, set[str]] = {}
        for root, opinion_ids in self.experiences().items():
            themes = {
                claim.theme
                for claim in self.claims.values()
                if claim.record_id in opinion_ids
                and claim.kind is EvidenceKind.FIRSTHAND
                and claim.theme is not None
            }
            result[root] = themes
        return result

    def theme_independent_count(self) -> dict[str, int]:
        """各主题拥有多少个独立经历的切身体验证据。"""
        counts: dict[str, int] = {}
        for themes in self.independent_firsthand_themes().values():
            for theme in themes:
                counts[theme] = counts.get(theme, 0) + 1
        return counts

    def scene_of_experience(self, root: str) -> str | None:
        visits = {
            self.records[opinion_id].get("attrs", {}).get("visit")
            for opinion_id in self.experiences()[root]
        }
        visits.discard(None)
        if not visits:
            return None
        return sorted(visits)[0]

    def is_translation_duplicate(self, left: str, right: str) -> bool:
        item = self._item(LinkKind.TRANSLATION, left, right)
        return bool(item and item.status is ReviewStatus.CONFIRMED)
