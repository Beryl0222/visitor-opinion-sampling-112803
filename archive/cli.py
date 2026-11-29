"""意见归档与选样命令行。

示例：
  python3 -m archive.cli materials/desk.jsonl overview
  python3 -m archive.cli materials/desk.jsonl claims --station S01
  python3 -m archive.cli materials/desk.jsonl review --apply-clarifications --state state.json
  python3 -m archive.cli materials/desk.jsonl decide RV-001 --confirm --state state.json
  python3 -m archive.cli materials/desk.jsonl sample --state state.json
  python3 -m archive.cli materials/desk.jsonl report --state state.json
  python3 -m archive.cli materials/desk.jsonl duplicates
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .project import ArchiveProject
from .reports import contact_list, improvement_report, scene_coverage
from .review import evaluate_reposts, fragment_duplication_report, save_decisions
from .sampling import verified_themes_from_interviews


def _print(payload) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _load_state(project: ArchiveProject, state_path: str | None) -> None:
    if state_path:
        project.load_review_state(Path(state_path))


def _maybe_save(project: ArchiveProject, state_path: str | None) -> None:
    if state_path:
        save_decisions(project.graph, Path(state_path))


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--state", help="研究员核对状态文件（JSON）")

    parser = argparse.ArgumentParser(
        description="文旅意见归档与访谈选样", parents=[common]
    )
    parser.add_argument("file", type=Path, help="UTF-8 JSONL 资料交换文件")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("overview", parents=[common], help="资料分布与证据速览")

    claims = sub.add_parser("claims", parents=[common], help="列出观点，可按站点过滤")
    claims.add_argument("--station", help="站点编号，如 S01")
    claims.add_argument("--record", help="只看某条意见记录")

    sub.add_parser("duplicates", parents=[common],
                   help="片段级重复、共用文案与待核关系清单")

    review = sub.add_parser("review", parents=[common], help="查看待核对关系，可应用经历澄清")
    review.add_argument(
        "--apply-clarifications", action="store_true",
        help="确认所有经历澄清衍生的身份与同一经历关系",
    )

    decide = sub.add_parser("decide", parents=[common], help="研究员核对单条关系")
    decide.add_argument("item_id")
    decide.add_argument("--confirm", action="store_true", help="确认关系")
    decide.add_argument("--reject", action="store_true", help="否定关系")

    sub.add_parser("sample", parents=[common], help="按选样口径生成本轮邀请与缺口")
    sub.add_parser("coverage", parents=[common], help="场景与主题的实际覆盖口径")
    sub.add_parser("report", parents=[common],
                   help="运营方改进说明（含证据身份与原话定位）")
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    project = ArchiveProject(args.file)
    _load_state(project, args.state)

    if args.command == "overview":
        _print(project.evidence_summary())

    elif args.command == "claims":
        claims = list(project.claims.values())
        if args.station:
            claims = project.claims_by_station(args.station)
        if args.record:
            claims = [claim for claim in claims if claim.record_id == args.record]
        _print([
            {
                "观点编号": claim.claim_id,
                "原话": claim.text,
                "定位": claim.locator(),
                "站点": list(claim.stations),
                "事项": claim.item,
                "主题": claim.theme,
                "条件": list(claim.conditions),
                "证据身份": claim.kind.中文,
                "情绪": claim.polarity.中文,
                "独立经历": project.graph.experience_id(claim.record_id)
                if claim.record_id in project.graph.uf.parent else None,
            }
            for claim in claims
        ])

    elif args.command == "duplicates":
        _print({
            "片段与文案重复": fragment_duplication_report(project.graph),
            "待核关系": [
                {
                    "编号": item.item_id,
                    "类型": item.kind.value,
                    "双方": [item.left, item.right],
                    "状态": item.status.value,
                    "理由": item.reason,
                }
                for item in project.graph.review_items
            ],
            "独立经历归并": {
                root: opinion_ids
                for root, opinion_ids in project.graph.experiences().items()
            },
        })

    elif args.command == "review":
        if args.apply_clarifications:
            decided = project.graph.apply_all_clarifications()
            _maybe_save(project, args.state)
            _print({"已应用澄清关系": decided})
        else:
            _print([
                {
                    "编号": item.item_id,
                    "类型": item.kind.value,
                    "双方": [item.left, item.right],
                    "状态": item.status.value,
                    "理由": item.reason,
                    "来源记录": item.origin,
                }
                for item in project.graph.review_items
            ])

    elif args.command == "decide":
        if args.confirm == args.reject:
            parser.error("decide 需要且仅需要 --confirm 或 --reject 之一")
        item = project.graph.decide(args.item_id, args.confirm)
        _maybe_save(project, args.state)
        _print({
            "编号": item.item_id,
            "状态": item.status.value,
            "独立经历归并": project.graph.experiences(),
            "主题独立经历数": project.graph.theme_independent_count(),
        })

    elif args.command == "sample":
        from .sampling import build_plan
        plan = build_plan(project.graph, project.rule)
        _print(contact_list(plan))

    elif args.command == "coverage":
        from .sampling import build_plan
        plan = build_plan(project.graph, project.rule)
        payload = scene_coverage(project.graph, plan)
        payload["访谈实际核实主题"] = {
            root: sorted(themes)
            for root, themes in verified_themes_from_interviews(project.graph, plan).items()
        }
        _print(payload)

    elif args.command == "report":
        from .sampling import build_plan
        plan = build_plan(project.graph, project.rule)
        unsupported = evaluate_reposts(project.graph)
        payload = improvement_report(project.graph, unsupported)
        payload["联络清单"] = contact_list(plan)
        _print(payload)


if __name__ == "__main__":
    main()
