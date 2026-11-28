"""Automated tests for Karya's 6-Stage Specialized Offline Pipeline & 12 GB VRAM Serialized Scheduler."""
from __future__ import annotations

import json
import math
import struct
import threading
import time
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from karya_studio.link_manager import LinkManager
from karya_studio.pipeline.gpu_scheduler import PipelineCancelledError, SerializedGpuScheduler
from karya_studio.pipeline.orchestrator import run_specialized_pipeline
from karya_studio.pipeline.stages import analyze_wav_rhythm, validate_and_clamp_director_decision
from karya_studio.server import create_server


def _write_rhythmic_wav(wav_path: Path, duration_sec: float = 4.0, bpm: float = 120.0, sr: int = 16000) -> None:
    """Synthesize a genuine 16-bit PCM WAV with crisp rhythmic hits every 60/bpm seconds."""
    beat_interval = 60.0 / bpm
    total_frames = int(duration_sec * sr)
    frames = bytearray()
    for i in range(total_frames):
        t = i / float(sr)
        # Quiet pause from 2.6s to 3.4s, otherwise rhythmic pulse every beat_interval
        if 2.6 <= t <= 3.4:
            sample = 0.0
        else:
            phase = t % beat_interval
            env = math.exp(-phase * 38.0) if phase < 0.09 else 0.03
            sample = env * math.sin(2.0 * math.pi * 220.0 * t)
        val = max(-32767, min(32767, int(sample * 28000)))
        frames.extend(struct.pack("<h", val))

    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))


def test_gpu_scheduler_strict_single_slot_serialization_and_cancel():
    sched = SerializedGpuScheduler(vram_budget_gb=12.0)
    sched.start_job([
        {"stage_id": "g1", "name": "GPU 1", "specialist": "Whisper", "uses_gpu": True},
        {"stage_id": "g2", "name": "GPU 2", "specialist": "Vision", "uses_gpu": True},
        {"stage_id": "g3", "name": "GPU 3", "specialist": "Director", "uses_gpu": True},
    ])

    overlap_detected = False
    in_gpu = 0
    guard = threading.Lock()

    def worker(sid: str) -> None:
        nonlocal overlap_detected, in_gpu

        def body() -> dict:
            nonlocal overlap_detected, in_gpu
            with guard:
                in_gpu += 1
                if in_gpu > 1:
                    overlap_detected = True
            time.sleep(0.04)
            with guard:
                in_gpu -= 1
            return {"stage_status": "completed", "engine_used": sid, "summary": "ok"}

        sched.run_stage(sid, body, uses_gpu=True, specialist_label=sid)

    threads = [threading.Thread(target=worker, args=(sid,)) for sid in ("g1", "g2", "g3")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert overlap_detected is False
    snap = sched.get_status()
    assert snap["max_observed_concurrent_gpu"] == 1
    assert all(s["status"] == "completed" for s in snap["stages"])

    # Cooperative cancel test
    sched.start_job([{"stage_id": "g_cancel", "name": "Cancel Me", "specialist": "LLM", "uses_gpu": True}])
    sched.cancel_current()
    with pytest.raises(PipelineCancelledError):
        sched.run_stage("g_cancel", lambda: {"stage_status": "completed"}, uses_gpu=True, specialist_label="LLM")


def test_stage3_real_wav_pcm_beat_detection(tmp_path: Path):
    wav_file = tmp_path / "Pulse_120BPM.wav"
    _write_rhythmic_wav(wav_file, duration_sec=4.0, bpm=120.0)

    analysis = analyze_wav_rhythm(wav_file)
    assert analysis["duration_sec"] == 4.0
    assert analysis["sample_rate"] == 16000
    assert analysis["channels"] == 1
    assert len(analysis["beat_peaks_sec"]) >= 4
    assert analysis["estimated_bpm"] is not None
    assert 100.0 <= analysis["estimated_bpm"] <= 140.0
    assert len(analysis["silence_windows_sec"]) >= 1


def test_stage5_validator_rejects_hallucinated_clip_ids():
    clips = [{"id": "clip_01"}, {"id": "clip_02"}, {"id": "clip_03"}]
    # Completely hallucinated IDs must be rejected safely
    assert validate_and_clamp_director_decision({"ordered_clip_ids": ["fake_99", "fake_88"]}, clips) is None

    # Mixed valid + hallucinated IDs strips hallucinated ones & clamps mode safely
    res = validate_and_clamp_director_decision(
        {
            "ordered_clip_ids": ["clip_03", "hallucinated_x", "clip_01", "clip_03"],
            "recommended_mode": "unknown_magic_mode",
            "hero_zoom_clip_id": "nonexistent",
            "jcut_clip_id": "clip_01",
            "title_text": "TWIST",
            "rationale": "Hook with clip 3.",
        },
        clips,
    )
    assert res is not None
    assert res["ordered_clip_ids"] == ["clip_03", "clip_01"]
    assert res["recommended_mode"] == "suspense_twist"
    assert res["hero_zoom_clip_id"] in ("clip_03", "clip_01")
    assert res["jcut_clip_id"] == "clip_01"


def test_full_6_stage_specialized_pipeline_with_local_mock_ollama(tmp_path: Path):
    captured_requests: list[dict] = []

    class MockOllamaHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            return

        def do_GET(self):  # noqa: N802
            if self.path == "/api/tags":
                body = json.dumps({
                    "models": [{"name": "qwen2.5vl:7b"}, {"name": "qwen2.5:14b"}]
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_error(404)

        def do_POST(self):  # noqa: N802
            if self.path == "/api/generate":
                length = int(self.headers.get("Content-Length") or "0")
                req_json = json.loads(self.rfile.read(length).decode("utf-8"))
                captured_requests.append(req_json)
                decision = {
                    "ordered_clip_ids": ["clip_05", "clip_03", "clip_02", "clip_04", "clip_01"],
                    "recommended_mode": "suspense_twist",
                    "title_text": "LOCAL QWEN CUT",
                    "hero_zoom_clip_id": "clip_03",
                    "jcut_clip_id": "clip_02",
                    "rationale": "Open with twist reveal (clip_05), cut straight to peak confrontation (clip_03), end on dawn calm.",
                }
                body = json.dumps({"response": json.dumps(decision)}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_error(404)

    mock_srv = HTTPServer(("127.0.0.1", 0), MockOllamaHandler)
    mock_port = mock_srv.server_address[1]
    t = threading.Thread(target=mock_srv.serve_forever, daemon=True)
    t.start()

    try:
        lm = LinkManager(db_path=tmp_path / "pipe.db")
        wav_file = tmp_path / "Tension_120BPM.wav"
        _write_rhythmic_wav(wav_file, duration_sec=4.0, bpm=120.0)
        lm.add_link("temporary", "session_audio", str(wav_file))

        sched = SerializedGpuScheduler(vram_budget_gb=12.0)
        out = run_specialized_pipeline(
            link_manager=lm,
            target_duration_sec=60,
            creative_mode="auto_discover",
            scheduler=sched,
            ollama_base_url=f"http://127.0.0.1:{mock_port}",
        )

        assert out["ok"] is True
        stages = {s["stage_id"]: s for s in out["pipeline_run"]["stages"]}
        assert stages["s3_audio"]["status"] == "completed"
        assert stages["s5_director"]["status"] == "completed"
        assert "qwen2.5:14b" in stages["s5_director"]["engine_used"]
        assert stages["s6_assembly"]["status"] == "completed"
        assert out["pipeline_run"]["max_observed_concurrent_gpu"] == 1

        # Verify VRAM flush discipline: keep_alive=0 sent to local Ollama
        assert len(captured_requests) == 1
        assert captured_requests[0]["keep_alive"] == 0
        assert captured_requests[0]["model"] == "qwen2.5:14b"

        # Verify Stage 6 applied Qwen2.5-14B's validated clip order faithfully
        ordered = [c["clip_id"] for c in out["timeline_preview"]["v1"]]
        assert ordered == ["clip_05", "clip_03", "clip_02", "clip_04", "clip_01"]
    finally:
        mock_srv.shutdown()
        mock_srv.server_close()


def test_specialized_pipeline_honest_offline_fallback_and_http_routes(tmp_path: Path):
    lm = LinkManager(db_path=tmp_path / "srv_pipe.db")
    srv = create_server(host="127.0.0.1", port=0, link_manager=lm, exports_dir=tmp_path / "exp")
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        req = urllib.request.Request(
            f"{base}/api/autonomous/plan",
            data=json.dumps({"target_duration_sec": 60, "creative_mode": "auto_discover"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as r:
            res = json.loads(r.read().decode("utf-8"))
        assert res["ok"] is True
        stages = {s["stage_id"]: s for s in res["pipeline_run"]["stages"]}
        # In sandbox without Ollama, must report skipped/fallback honestly
        assert stages["s4_vision"]["status"] == "skipped"
        assert stages["s5_director"]["status"] == "fallback"
        assert stages["s6_assembly"]["status"] == "completed"

        with urllib.request.urlopen(f"{base}/api/pipeline/status") as r:
            st = json.loads(r.read().decode("utf-8"))
            assert st["ok"] is True
            assert st["pipeline"]["vram_budget_gb"] == 12.0
            assert len(st["pipeline"]["stages"]) == 6
    finally:
        srv.shutdown()
        srv.server_close()
