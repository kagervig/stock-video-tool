"""Find problems a marketplace would reject, before the CSV is written."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import csv_export
from . import openrouter as orc
from .csv_export import ExportFormat
from .models import QueueOp, VideoItem

# https://help.author.envato.com/hc/en-us/articles/360000555746-Stock-Footage-Requirements
ENVATO_MIN_SECONDS = 5
ENVATO_SUFFIXES = (".mov", ".mp4")


@dataclass(frozen=True)
class Issue:
    item: VideoItem
    message: str
    is_blocking: bool = False


def check_clips(items: list[VideoItem], fmt: ExportFormat) -> list[Issue]:
    """Every problem found, in clip order."""
    names = Counter(fmt.build_row(item)["Filename"] for item in items)
    check_marketplace = (
        _shutterstock_problems if fmt is csv_export.SHUTTERSTOCK else _envato_problems
    )
    issues = []
    for item in items:
        excess = orc.tags_over_limit(len(orc.parse_tags(item.tags or "")))
        if excess:
            issues.append(Issue(
                item, f"remove {excess} keyword(s) (max {orc.TAG_LIMIT})", is_blocking=True
            ))
        problems = check_marketplace(item)
        name = fmt.build_row(item)["Filename"]
        if names[name] > 1:
            problems.append(f"{names[name]} clips would be exported as {name}")
        issues += [Issue(item, problem) for problem in problems]
    return issues


def _envato_problems(item: VideoItem) -> list[str]:
    problems = _missing(csv_export.missing_fields(item))
    if item.codec is None:
        problems.append("not analyzed, so the video itself can't be checked")
        return problems
    if item.output_path is None and item.planned_op is QueueOp.CONVERT:
        problems.append("still H265: run the convert queue first")
    if item.output_path is None and item.planned_op is QueueOp.STRIP_AUDIO:
        problems.append("still has audio: run the convert queue first")
    if item.duration is not None and item.duration < ENVATO_MIN_SECONDS:
        problems.append(
            f"only {item.duration:.1f}s long (Envato needs {ENVATO_MIN_SECONDS}s)"
        )
    suffix = Path(item.export_filename).suffix.lower()
    if suffix not in ENVATO_SUFFIXES:
        problems.append(f"{suffix} file (Envato takes .mov or .mp4)")
    return problems


def _shutterstock_problems(item: VideoItem) -> list[str]:
    row = csv_export.build_shutterstock_row(item)
    missing = [
        label for label, column in (
            ("Title", "Description"), ("Keywords", "Keywords"), ("Category", "Categories"),
        ) if not row[column]
    ]
    problems = _missing(missing)
    forbidden = csv_export.forbidden_shutterstock_chars(row["Description"])
    if forbidden:
        problems.append(f"title has characters Shutterstock rejects: {' '.join(forbidden)}")
    return problems


def _missing(fields: list[str]) -> list[str]:
    return [f"missing {', '.join(fields)}"] if fields else []
