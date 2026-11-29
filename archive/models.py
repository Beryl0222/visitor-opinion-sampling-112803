"""归档领域的核心数据模型。

所有模型都以资料记录编号为锚点，保留回指原文所需的定位信息，
使运营方报告可以逐条追溯到交换文件中的原话。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class EvidenceKind(str, Enum):
    """证据来源的四种身份。"""

    FIRSTHAND = "firsthand"      # 原作者切身体验
    HEARSAY = "hearsay"          # 同伴/他人转述
    PLAN = "plan"                # 未成行的计划
    OPERATOR = "operator"        # 运营方声明
    EDITORIAL = "editorial"      # 转载编辑自行拼出的断言

    @property
    def 中文(self) -> str:
        return {
            EvidenceKind.FIRSTHAND: "原作者切身体验",
            EvidenceKind.HEARSAY: "同伴转述",
            EvidenceKind.PLAN: "未成行计划",
            EvidenceKind.OPERATOR: "运营方声明",
            EvidenceKind.EDITORIAL: "编辑断言",
        }[self]


class Polarity(str, Enum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    NEUTRAL = "neutral"

    @property
    def 中文(self) -> str:
        return {
            Polarity.POSITIVE: "正面",
            Polarity.NEGATIVE: "负面",
            Polarity.NEUTRAL: "中性",
        }[self]


class LinkKind(str, Enum):
    """记录之间可能存在的待核关系。"""

    SAME_EXPERIENCE = "same_experience"   # 两份意见来自同一独立经历
    SAME_PERSON = "same_person"           # 两个显示名是同一访客
    TRANSLATION = "translation"           # 双语稿互译
    REPOST_FRAGMENT = "repost_fragment"   # 转载只复用了片段
    BOILERPLATE = "boilerplate"           # 共用活动文案，不指向同一人
    CLARIFICATION = "clarification"       # 经历澄清申报


class ReviewStatus(str, Enum):
    PROPOSED = "proposed"     # 待研究员核对
    CONFIRMED = "confirmed"   # 核对确认
    REJECTED = "rejected"     # 核对否定


@dataclass(frozen=True)
class Station:
    """行程站点（资料 kind=站点）。"""

    record_id: str
    name: str
    aliases: tuple[str, ...]
    themes: tuple[str, ...]
    body: str


@dataclass(frozen=True)
class Claim:
    """一条意见里由一个分句承载的观点。

    一条总体情绪不能贴给两个站点：分句后每个 Claim 只绑定它真正
    谈论的站点、体验事项与条件，并保留原句文本和字符位置。
    """

    claim_id: str
    record_id: str            # 来源意见记录编号
    clause_index: int         # 分句序号，用于原话定位
    text: str                 # 原句片段（UTF-8 字符级，不做转写）
    start: int
    end: int
    stations: tuple[str, ...]      # 适用站点编号
    item: str | None               # 体验事项
    theme: str | None              # 归并后的主题
    conditions: tuple[str, ...]    # 适用条件（早场/夜场/下雨后…）
    kind: EvidenceKind
    polarity: Polarity
    author: str
    trip: str | None
    visit: str | None
    language: str | None

    def locator(self) -> str:
        """返回可在交换文件中定位原话的坐标。"""
        return f"{self.record_id}#分句{self.clause_index + 1}"


@dataclass
class ReviewItem:
    """研究员核对单上的一条可疑关系。"""

    item_id: str
    kind: LinkKind
    left: str
    right: str
    reason: str
    status: ReviewStatus = ReviewStatus.PROPOSED
    origin: str | None = None        # 触发该核对项的记录编号


@dataclass
class Appointment:
    """访谈办理事实。一次预约与一次独立旅游经历是不同概念。"""

    record_id: str
    appointment_id: str
    status: str
    opinion_ids: tuple[str, ...]
    at: str | None


@dataclass
class SamplingRule:
    """资料中选样口径记录的结构化形式。"""

    record_id: str
    budget: int
    targets: tuple[str, ...]
    theme_priority: tuple[str, ...]
    body: str


@dataclass
class SamplingPlan:
    """一轮邀请的选样结果。"""

    rule: SamplingRule
    invitations: list[SampledInvite] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    locked: list[SampledInvite] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class SampledInvite:
    experience_id: str
    opinion_ids: tuple[str, ...]
    scene: str
    fills_scene: bool
    themes: tuple[str, ...]
    reason: str
    status: str                    # new / confirmed / completed / withdrawn
    appointment_id: str | None
    contact_consented_at: str | None
