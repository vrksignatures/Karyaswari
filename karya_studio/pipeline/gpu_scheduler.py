"""
Strict Single-Slot 12 GB VRAM GPU Scheduler & Unified Pipeline Status Tracker.

Guarantees (Master Build Prompt Sections 3, 5.1, 5.7):
  - At most ONE GPU-heavy specialist runs at any time (never concurrent Whisper + Vision + LLM + Demucs + FLUX).
  - Supports cooperative cancellation (`cancel_current()`).
  - Tracks real stage progress, elapsed time, active model, and honest engine status for the UI status bar.
  - NEVER touches GPU clocks, voltage, power limits, or hardware overclocking settings.
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, TypeVar

T = TypeVar("T")


@dataclass
class StageRecord:
    stage_id: str
    name: str
    specialist: str
    uses_gpu: bool
    status: str = "pending"  # pending | running | completed | fallback | skipped | cancelled | error
    engine_used: str = ""
    detail: str = ""
    elapsed_ms: int = 0
    vram_released: bool = False


@dataclass
class PipelineJobSnapshot:
    job_id: str
    state: str = "idle"  # idle | running | completed | cancelled | error
    vram_budget_gb: float = 12.0
    gpu_locked: bool = False
    active_stage_id: Optional[str] = None
    active_specialist: Optional[str] = None
    stages: List[StageRecord] = field(default_factory=list)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "job_id": self.job_id,
            "state": self.state,
            "vram_budget_gb": self.vram_budget_gb,
            "gpu_locked": self.gpu_locked,
            "active_stage_id": self.active_stage_id,
            "active_specialist": self.active_specialist,
            "stages": [asdict(s) for s in self.stages],
            "elapsed_ms": int(((self.finished_at or time.monotonic()) - self.started_at) * 1000)
            if self.started_at
            else 0,
            "error": self.error,
        }


class PipelineCancelledError(RuntimeError):
    """Raised cleanly when the user cancels a queued or running pipeline job."""


class SerializedGpuScheduler:
    """
    Single-slot GPU mutex + thread-safe status registry for RTX 3060 12 GB VRAM discipline.
    """

    def __init__(self, vram_budget_gb: float = 12.0) -> None:
        self.vram_budget_gb = float(vram_budget_gb)
        self._gpu_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._current_job: PipelineJobSnapshot = PipelineJobSnapshot(
            job_id="none",
            state="idle",
            vram_budget_gb=self.vram_budget_gb,
        )
        self._max_observed_concurrent_gpu = 0
        self._active_gpu_workers = 0

    def start_job(self, stage_defs: List[Dict[str, Any]]) -> str:
        job_id = f"karya-pipe-{uuid.uuid4().hex[:8]}"
        self._cancel_event.clear()
        stages = [
            StageRecord(
                stage_id=sd["stage_id"],
                name=sd["name"],
                specialist=sd["specialist"],
                uses_gpu=bool(sd.get("uses_gpu", False)),
            )
            for sd in stage_defs
        ]
        with self._state_lock:
            self._current_job = PipelineJobSnapshot(
                job_id=job_id,
                state="running",
                vram_budget_gb=self.vram_budget_gb,
                gpu_locked=False,
                stages=stages,
                started_at=time.monotonic(),
            )
        return job_id

    def cancel_current(self) -> Dict[str, Any]:
        self._cancel_event.set()
        with self._state_lock:
            if self._current_job.state == "running":
                self._current_job.state = "cancelled"
                self._current_job.finished_at = time.monotonic()
            return self._current_job.to_dict()

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def run_stage(
        self,
        stage_id: str,
        fn: Callable[[], Dict[str, Any]],
        uses_gpu: bool = False,
        specialist_label: str = "",
    ) -> Dict[str, Any]:
        """
        Execute one specialist stage. If uses_gpu=True, acquires the exclusive single-slot
        GPU lock so no two GPU models ever share the 12 GB VRAM budget concurrently.
        """
        if self._cancel_event.is_set():
            self._mark_stage(stage_id, status="cancelled", detail="Cancelled by user before start.")
            raise PipelineCancelledError(f"Pipeline cancelled before stage {stage_id}")

        t0 = time.monotonic()
        if uses_gpu:
            with self._gpu_lock:
                if self._cancel_event.is_set():
                    self._mark_stage(stage_id, status="cancelled", detail="Cancelled while waiting for GPU slot.")
                    raise PipelineCancelledError(f"Pipeline cancelled before GPU stage {stage_id}")
                with self._state_lock:
                    self._active_gpu_workers += 1
                    if self._active_gpu_workers > self._max_observed_concurrent_gpu:
                        self._max_observed_concurrent_gpu = self._active_gpu_workers
                    self._current_job.gpu_locked = True
                    self._current_job.active_stage_id = stage_id
                    self._current_job.active_specialist = specialist_label
                self._mark_stage(stage_id, status="running", detail=f"Holding exclusive 12 GB VRAM slot ({specialist_label})...")
                try:
                    out = fn()
                finally:
                    with self._state_lock:
                        self._active_gpu_workers -= 1
                        self._current_job.gpu_locked = False
                        self._current_job.active_stage_id = None
                        self._current_job.active_specialist = None
        else:
            with self._state_lock:
                self._current_job.active_stage_id = stage_id
                self._current_job.active_specialist = specialist_label
            self._mark_stage(stage_id, status="running", detail=f"Running on CPU ({specialist_label})...")
            try:
                out = fn()
            finally:
                with self._state_lock:
                    self._current_job.active_stage_id = None
                    self._current_job.active_specialist = None

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        self._mark_stage(
            stage_id,
            status=str(out.get("stage_status") or "completed"),
            engine_used=str(out.get("engine_used") or specialist_label),
            detail=str(out.get("summary") or ""),
            elapsed_ms=elapsed_ms,
            vram_released=bool(uses_gpu and out.get("vram_released", True)),
        )
        return out

    def finish_job(self, state: str = "completed", error: Optional[str] = None) -> Dict[str, Any]:
        with self._state_lock:
            self._current_job.state = state
            self._current_job.finished_at = time.monotonic()
            self._current_job.active_stage_id = None
            self._current_job.active_specialist = None
            self._current_job.gpu_locked = False
            if error:
                self._current_job.error = error
            snap = self._current_job.to_dict()
            snap["max_observed_concurrent_gpu"] = self._max_observed_concurrent_gpu
            return snap

    def _mark_stage(
        self,
        stage_id: str,
        status: Optional[str] = None,
        engine_used: Optional[str] = None,
        detail: Optional[str] = None,
        elapsed_ms: Optional[int] = None,
        vram_released: Optional[bool] = None,
    ) -> None:
        with self._state_lock:
            for st in self._current_job.stages:
                if st.stage_id == stage_id:
                    if status is not None:
                        st.status = status
                    if engine_used is not None:
                        st.engine_used = engine_used
                    if detail is not None:
                        st.detail = detail
                    if elapsed_ms is not None:
                        st.elapsed_ms = elapsed_ms
                    if vram_released is not None:
                        st.vram_released = vram_released
                    break

    def get_status(self) -> Dict[str, Any]:
        with self._state_lock:
            snap = self._current_job.to_dict()
            snap["max_observed_concurrent_gpu"] = self._max_observed_concurrent_gpu
            return snap


_GLOBAL_SCHEDULER = SerializedGpuScheduler(vram_budget_gb=12.0)


def get_global_gpu_scheduler() -> SerializedGpuScheduler:
    return _GLOBAL_SCHEDULER
