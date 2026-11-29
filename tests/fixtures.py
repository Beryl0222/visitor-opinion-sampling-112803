"""测试共用夹具：在临时目录构造合成交换文件。

每个用例拿到的都是独立目录，符合“不可信资料单独存放”的约定；
测试本身只通过路径参数访问它。
"""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from archive.project import ArchiveProject

STATION_A = {
    "id": "S01", "kind": "站点",
    "body": "风栖湖，访客会说湖口、Windrest Lake。有步道、预约船。",
    "attrs": {"aliases": ["风栖湖", "湖口", "Windrest Lake"],
              "themes": ["排队", "无障碍", "预约"]},
}
STATION_B = {
    "id": "S02", "kind": "站点",
    "body": "沙洲厅，另一处景点，入口宣传页沿用风栖湖活动标题。",
    "attrs": {"aliases": ["沙洲厅", "Sandbar Hall"],
              "themes": ["预约", "讲解"]},
}
RULE = {
    "id": "RULE", "kind": "选样口径",
    "body": "一轮至多两份邀请。同类主题优先无障碍、再预约、再排队与讲解。"
            "目标至少有一个周末和一个非周末经历；已覆盖的场景不重复占新邀请。"
            "择同优先级时以同意联络的时间在前者优先。",
    "attrs": {"budget": 2, "targets": ["周末", "非周末"]},
}


_LIVE_TEMP_DIRS: list[TemporaryDirectory] = []


def write_jsonl(records: list[dict]) -> Path:
    directory = TemporaryDirectory()
    _LIVE_TEMP_DIRS.append(directory)  # 保活，避免临时目录被提前回收
    path = Path(directory.name) / "desk.jsonl"
    with path.open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def build_project(records: list[dict]) -> tuple[ArchiveProject, TemporaryDirectory]:
    directory = TemporaryDirectory()
    path = Path(directory.name) / "desk.jsonl"
    with path.open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    return ArchiveProject(path), directory


def base_records() -> list[dict]:
    return [dict(STATION_A), dict(STATION_B), dict(RULE)]


def opinion(record_id: str, body: str, **attrs) -> dict:
    record = {
        "id": record_id, "kind": "意见", "body": body,
        "refs": ["S01", "S02"], "attrs": attrs,
    }
    return record
