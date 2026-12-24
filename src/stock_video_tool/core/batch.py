"""Run the describe -> titles -> tags steps over many clips.

Only empty fields are generated, so text the user wrote or already paid for is
never replaced. BatchRunner decides what runs next; the caller supplies the
function that actually starts a step, which keeps this module free of Qt and
network code.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from .config import Settings
from .models import VideoItem
from .stats import Stats

# In dependency order: titles are written from the description, tags from both.
FIELD_BY_STEP = {"description": "description", "titles": "title", "tags": "tags"}
STEP_LABELS = {
    "description": "description(s)", "titles": "title(s)", "tags": "keyword set(s)",
}
# Kept low because free OpenRouter models are heavily rate limited.
BATCH_CONCURRENCY = 3


def missing_steps(item: VideoItem) -> list[str]:
    return [step for step, name in FIELD_BY_STEP.items() if not getattr(item, name)]


@dataclass
class BatchPlan:
    items: list[VideoItem] = field(default_factory=list)
    complete: int = 0   # skipped: nothing left to generate
    not_ready: int = 0  # skipped: busy, or no thumbnails to describe

    def step_counts(self) -> dict[str, int]:
        """How many clips need each step, omitting steps nobody needs."""
        needed = [step for item in self.items for step in missing_steps(item)]
        return {step: needed.count(step) for step in FIELD_BY_STEP if step in needed}


def plan_batch(items: list[VideoItem]) -> BatchPlan:
    plan = BatchPlan()
    for item in items:
        steps = missing_steps(item)
        if not steps:
            plan.complete += 1
        elif item.running or ("description" in steps and not item.thumbnails):
            plan.not_ready += 1
        else:
            plan.items.append(item)
    return plan


@dataclass
class CostEstimate:
    total: float = 0.0
    unknown_steps: list[str] = field(default_factory=list)


def estimate_cost(plan: BatchPlan, settings: Settings, stats: Stats) -> CostEstimate:
    """Price a plan from the average past cost of each step's chosen model."""
    estimate = CostEstimate()
    for step, count in plan.step_counts().items():
        model = getattr(settings, step).model.strip()
        summary = stats.summary(model, step)
        if not summary or not summary["count"]:
            estimate.unknown_steps.append(step)
            continue
        estimate.total += count * summary["avg_cost"]
        if step == "tags":  # the tags step also asks the model for a category
            category = stats.summary(model, "category")
            estimate.total += count * (category["avg_cost"] if category else 0.0)
    return estimate


def confirmation_text(
    plan: BatchPlan, estimate: CostEstimate, settings: Settings
) -> str:
    """What the user is agreeing to: the work, the models, and the likely cost."""
    lines = [f"Generate missing AI metadata for {len(plan.items)} clip(s)?", ""]
    for step, count in plan.step_counts().items():
        config = getattr(settings, step)
        lines.append(
            f"  • {count} {STEP_LABELS[step]}: {config.model} ({config.key_choice} key)"
        )
    lines += ["", f"Estimated cost: ${estimate.total:.4f}, based on your past usage."]
    if estimate.unknown_steps:
        lines.append(
            "Not included, because these models have no usage history yet: "
            + ", ".join(estimate.unknown_steps)
        )
    lines += ["", "Existing text is kept; only empty fields are filled."]
    if plan.complete:
        lines.append(f"Skipping {plan.complete} clip(s) that are already complete.")
    if plan.not_ready:
        lines.append(f"Skipping {plan.not_ready} clip(s) that are busy or not analyzed.")
    return "\n".join(lines)


@dataclass
class BatchResult:
    total: int = 0
    done: int = 0
    failures: list[tuple[VideoItem, str]] = field(default_factory=list)
    is_cancelled: bool = False


class BatchRunner:
    """Moves each clip through its missing steps, a few clips at a time.

    start_step(step, item) must begin the step without blocking and cause
    step_finished to be called when it ends.
    """

    def __init__(
        self,
        start_step: Callable[[str, VideoItem], None],
        on_progress: Callable[[BatchResult], None],
        on_finished: Callable[[BatchResult], None],
        concurrency: int = BATCH_CONCURRENCY,
    ) -> None:
        self._start_step = start_step
        self._on_progress = on_progress
        self._on_finished = on_finished
        self._concurrency = concurrency
        self._pending: deque[VideoItem] = deque()
        self._active: dict[VideoItem, str] = {}
        self._result = BatchResult()

    @property
    def is_running(self) -> bool:
        return bool(self._active)

    def is_active(self, item: VideoItem | None) -> bool:
        """True while one of the clip's steps is in flight."""
        return item in self._active

    def owns(self, item: VideoItem) -> bool:
        return item in self._active or item in self._pending

    def start(self, items: list[VideoItem]) -> None:
        self._result = BatchResult(total=len(items))
        self._pending.extend(items)
        self._fill()

    def cancel(self) -> None:
        """Start nothing further; steps already sent finish and are kept."""
        self._result.is_cancelled = True
        self._pending.clear()

    def step_finished(
        self, step: str, item: VideoItem, error: str | None = None
    ) -> None:
        if self._active.get(item) != step:
            return  # a step the user started by hand
        remaining = missing_steps(item)
        if error is None and step in remaining:
            # Asking again could repeat, and charge, forever.
            error = f"the model returned no {step}"
        if error is not None:
            self._result.failures.append((item, error))
        elif not remaining:
            self._result.done += 1
        elif not self._result.is_cancelled:
            self._begin(item, remaining[0])
            return
        del self._active[item]
        self._on_progress(self._result)
        self._fill()
        if not self._active:
            self._on_finished(self._result)

    def _fill(self) -> None:
        while self._pending and len(self._active) < self._concurrency:
            item = self._pending.popleft()
            steps = missing_steps(item)
            if steps:
                self._begin(item, steps[0])
            else:  # completed by hand while it waited
                self._result.done += 1

    def _begin(self, item: VideoItem, step: str) -> None:
        self._active[item] = step
        self._start_step(step, item)
