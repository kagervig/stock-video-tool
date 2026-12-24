"""Tests for core.batch — planning, pricing, and running AI steps over many clips."""

from __future__ import annotations

from pathlib import Path

import pytest

from stock_video_tool.core import batch
from stock_video_tool.core.config import SectionConfig, Settings
from stock_video_tool.core.models import VideoItem
from stock_video_tool.core.stats import Stats

THUMBS = [Path("/cache/thumb0.png")]


def _clip(name="a.mp4", **fields) -> VideoItem:
    return VideoItem(path=Path("/videos") / name, **{"thumbnails": THUMBS, **fields})


def _complete_clip() -> VideoItem:
    return _clip(description="d", title="t", tags="k")


# ---- planning ------------------------------------------------------------

def test_missing_steps_lists_only_empty_fields_in_order():
    assert batch.missing_steps(_clip(title="Mine")) == ["description", "tags"]


def test_plan_skips_complete_clips():
    plan = batch.plan_batch([_complete_clip()])
    assert (plan.items, plan.complete) == ([], 1)


def test_plan_skips_clips_without_thumbnails_to_describe():
    plan = batch.plan_batch([_clip(thumbnails=[])])
    assert (plan.items, plan.not_ready) == ([], 1)


def test_plan_keeps_a_described_clip_without_thumbnails():
    clip = _clip(thumbnails=[], description="d")
    assert batch.plan_batch([clip]).items == [clip]


def test_plan_skips_clips_with_a_step_already_running():
    plan = batch.plan_batch([_clip(running={"titles"})])
    assert (plan.items, plan.not_ready) == ([], 1)


def test_step_counts_total_each_step_across_clips():
    plan = batch.plan_batch([_clip(), _clip(description="d")])
    assert plan.step_counts() == {"description": 1, "titles": 2, "tags": 2}


# ---- cost ----------------------------------------------------------------

@pytest.fixture
def settings() -> Settings:
    section = SectionConfig(model="m", key_choice="paid")
    return Settings(description=section, titles=section, tags=section)


def test_estimate_multiplies_average_cost_by_clip_count(settings, tmp_path):
    stats = Stats(tmp_path / "stats.json")
    stats.record("m", "titles", 0.02, 1.0)
    clips = [_clip(description="d", tags="k") for _ in range(3)]
    estimate = batch.estimate_cost(batch.plan_batch(clips), settings, stats)
    assert estimate.total == pytest.approx(0.06)


def test_estimate_includes_the_category_request_with_tags(settings, tmp_path):
    stats = Stats(tmp_path / "stats.json")
    stats.record("m", "tags", 0.02, 1.0)
    stats.record("m", "category", 0.01, 1.0)
    plan = batch.plan_batch([_clip(description="d", title="t")])
    assert batch.estimate_cost(plan, settings, stats).total == pytest.approx(0.03)


def test_estimate_names_steps_without_usage_history(settings, tmp_path):
    plan = batch.plan_batch([_clip(description="d", tags="k")])
    estimate = batch.estimate_cost(plan, settings, Stats(tmp_path / "stats.json"))
    assert estimate.unknown_steps == ["titles"]


def test_confirmation_says_when_the_estimate_is_incomplete(settings):
    plan = batch.plan_batch([_clip()])
    estimate = batch.CostEstimate(unknown_steps=["titles"])
    assert "no usage history yet: titles" in batch.confirmation_text(
        plan, estimate, settings
    )


# ---- running -------------------------------------------------------------

class Harness:
    """Drives a BatchRunner by hand, recording what it starts."""

    def __init__(self, concurrency=1):
        self.started: list[tuple[str, VideoItem]] = []
        self.results: list[batch.BatchResult] = []
        self.runner = batch.BatchRunner(
            start_step=lambda step, item: self.started.append((step, item)),
            on_progress=lambda result: None,
            on_finished=self.results.append,
            concurrency=concurrency,
        )

    def finish(self, step, item, value="text"):
        setattr(item, batch.FIELD_BY_STEP[step], value)
        self.runner.step_finished(step, item)


def test_runner_takes_a_clip_through_every_step():
    harness, clip = Harness(), _clip()
    harness.runner.start([clip])
    for step in batch.FIELD_BY_STEP:
        harness.finish(step, clip)
    assert [step for step, _ in harness.started] == ["description", "titles", "tags"]


def test_runner_reports_completed_clips():
    harness, clip = Harness(), _clip(description="d", title="t")
    harness.runner.start([clip])
    harness.finish("tags", clip)
    assert harness.results[0].done == 1


def test_runner_limits_how_many_clips_run_at_once():
    harness = Harness(concurrency=2)
    harness.runner.start([_clip() for _ in range(5)])
    assert len(harness.started) == 2


def test_runner_continues_with_other_clips_after_a_failure():
    harness, bad, good = Harness(), _clip("bad.mp4"), _clip("good.mp4")
    harness.runner.start([bad, good])
    harness.runner.step_finished("description", bad, error="rate limited")
    assert harness.started[-1] == ("description", good)


def test_runner_does_not_repeat_a_step_that_returned_nothing():
    harness, clip = Harness(), _clip()
    harness.runner.start([clip])
    harness.finish("description", clip, value=None)
    assert len(harness.started) == 1


def test_cancel_starts_no_further_steps():
    harness, clip = Harness(), _clip()
    harness.runner.start([clip, _clip("b.mp4")])
    harness.runner.cancel()
    harness.finish("description", clip)
    assert len(harness.started) == 1


def test_cancelled_batch_still_reports_that_it_ended():
    harness, clip = Harness(), _clip()
    harness.runner.start([clip])
    harness.runner.cancel()
    harness.finish("description", clip)
    assert harness.results[0].is_cancelled


def test_runner_ignores_steps_it_did_not_start():
    harness, clip = Harness(), _clip()
    harness.runner.start([clip])
    harness.runner.step_finished("titles", clip)
    assert harness.runner.is_running
