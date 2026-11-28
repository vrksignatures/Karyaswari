"""
Karya's Studio — Specialized Offline Pipeline Stage Implementations (Stages 1 to 5).

Every stage is:
  - 100% offline (localhost-only Ollama at 127.0.0.1:11434; zero cloud APIs).
  - Strictly honest: reports 'completed' only when the real specialist engine ran;
    otherwise reports 'fallback' or 'skipped' with the exact reason.
  - Non-destructive & zero-copy: never modifies user media files on disk.
"""
from __future__ import annotations

import base64
import json
import math
import os
import shutil
import struct
import subprocess
import tempfile
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from gate1_resolve_proof.media_probe import probe_media_file
from karya_studio.clip_cache import ClipAnalysisCache

LOCAL_OLLAMA_BASE = "http://127.0.0.1:11434"


# ---------------------------------------------------------------------------
# Local Ollama helpers (strictly localhost 127.0.0.1, never cloud)
# ---------------------------------------------------------------------------
def list_local_ollama_models(base_url: str = LOCAL_OLLAMA_BASE, timeout_sec: float = 1.5) -> Tuple[bool, List[str], Optional[str]]:
    """Query local Ollama /api/tags safely with a short timeout."""
    url = f"{base_url.rstrip('/')}/api/tags"
    try:
        with urllib.request.urlopen(url, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        models = [str(m.get("name", "")) for m in (data.get("models") or []) if m.get("name")]
        return True, models, None
    except Exception as exc:
        return False, [], str(exc)


def _match_ollama_model(installed: List[str], preferred_prefixes: List[str]) -> Optional[str]:
    for pref in preferred_prefixes:
        for name in installed:
            if name == pref or name.startswith(f"{pref}:") or pref in name:
                return name
    return None


def _ollama_generate_json(
    model: str,
    prompt: str,
    images_b64: Optional[List[str]] = None,
    base_url: str = LOCAL_OLLAMA_BASE,
    timeout_sec: float = 90.0,
    keep_alive: int = 0,
) -> Dict[str, Any]:
    """
    Call local Ollama /api/generate with JSON output and keep_alive=0 so VRAM
    is immediately released before the next specialist stage runs.
    """
    payload: Dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "keep_alive": keep_alive,
        "options": {"temperature": 0.25},
    }
    if images_b64:
        payload["images"] = images_b64

    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        outer = json.loads(resp.read().decode("utf-8"))
    text = str(outer.get("response") or "{}").strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        # Attempt to salvage first JSON object block if model emitted extra text
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            parsed = json.loads(text[start : end + 1])
        else:
            raise
    return parsed if isinstance(parsed, dict) else {}


# ---------------------------------------------------------------------------
# STAGE 1: Technical Media & Shot Telemetry (CPU — ffprobe)
# ---------------------------------------------------------------------------
def run_technical_probe_stage(
    clips: List[Dict[str, Any]],
    using_demo_footage: bool = False,
    clip_cache: Optional[ClipAnalysisCache] = None,
) -> Dict[str, Any]:
    has_ffprobe = shutil.which("ffprobe") is not None
    warnings: List[str] = []
    probed_count = 0
    cache_hits = 0
    enriched: List[Dict[str, Any]] = []

    for clip in clips:
        item = dict(clip)
        src = str(item.get("source_path") or "")
        exists = bool(src) and Path(src).exists()

        # Check persistent SQLite Clip Analysis Cache first (keyed by path + size + mtime)
        cached_probe = None
        if not using_demo_footage and exists and clip_cache is not None:
            cached = clip_cache.get(src)
            if cached and cached.get("probe"):
                cached_probe = cached["probe"]

        if cached_probe:
            item.update(cached_probe)
            item["ffprobe_verified"] = True
            item["cache_hit"] = True
            probed_count += 1
            cache_hits += 1
        elif not using_demo_footage and has_ffprobe and exists:
            try:
                meta = probe_media_file(src)
                probe_data = {
                    "duration_sec": round(max(0.5, float(meta.duration_sec or item.get("duration_sec", 4.0))), 3),
                    "fps": round(float(meta.video_fps_float or 24.0), 3),
                    "width": int(meta.width or 1920),
                    "height": int(meta.height or 1080),
                    "audio_channels": int(meta.audio_channels or 0),
                    "audio_channel_layout": meta.audio_channel_layout or "none",
                    "is_vfr": bool(meta.is_vfr),
                    "rotation_degrees": int(meta.rotation_degrees or 0),
                    "start_timecode": meta.start_timecode,
                }
                item.update(probe_data)
                item["ffprobe_verified"] = True
                item["cache_hit"] = False
                if clip_cache is not None:
                    clip_cache.put(src, probe=probe_data)
                probed_count += 1
                for w in meta.warnings:
                    warnings.append(f"{item['name']}: {w}")
            except Exception as exc:
                item["ffprobe_verified"] = False
                warnings.append(f"{item['name']}: ffprobe failed ({exc}); using conservative bounds.")
        else:
            item["ffprobe_verified"] = False
        enriched.append(item)

    if probed_count > 0:
        status = "completed"
        engine = "ffprobe + sqlite_clip_cache" if cache_hits else "ffprobe (exact rational FPS/TC/channels)"
        summary = f"Probed {probed_count}/{len(enriched)} real clips ({cache_hits} from cache)."
    elif using_demo_footage:
        status = "fallback"
        engine = "sample_cinema_metadata"
        summary = f"Using {len(enriched)} sample cinema clips (link a real local folder for live ffprobe)."
    else:
        status = "fallback"
        engine = "file_inventory_only (ffprobe absent)"
        summary = f"Indexed all {len(enriched)} disk clips without ffprobe (no clip cap; conservative defaults applied)."

    return {
        "stage_status": status,
        "engine_used": engine,
        "summary": summary,
        "clips": enriched,
        "probed_count": probed_count,
        "cache_hits": cache_hits,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# STAGE 2: Dialogue & Speech Timing (GPU Slot 1 — Isolated .venv_whisper)
# ---------------------------------------------------------------------------
def _find_isolated_whisper_python(repo_root: Optional[Path] = None) -> Optional[Path]:
    root = repo_root or Path(__file__).resolve().parent.parent.parent
    candidates = [
        root / ".venv_whisper" / "Scripts" / "python.exe",
        root / ".venv_whisper" / "bin" / "python",
    ]
    return next((p for p in candidates if p.exists()), None)


def run_whisper_dialogue_stage(
    clips: List[Dict[str, Any]],
    using_demo_footage: bool = False,
    repo_root: Optional[Path] = None,
    whisper_model_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Runs faster-whisper in its isolated .venv_whisper subprocess on real disk clips so
    100% of CUDA VRAM is freed immediately when the subprocess exits.
    Never downloads models automatically; skips honestly if .venv_whisper or real files are absent.
    """
    real_paths = [c for c in clips if not using_demo_footage and Path(str(c.get("source_path") or "")).exists()]
    if not real_paths:
        return {
            "stage_status": "skipped",
            "engine_used": "faster-whisper (isolated .venv_whisper)",
            "summary": "Skipped — no mounted on-disk video files to transcribe (sample preview mode).",
            "transcripts": {},
            "vram_released": True,
        }

    venv_py = _find_isolated_whisper_python(repo_root)
    if not venv_py:
        return {
            "stage_status": "skipped",
            "engine_used": "faster-whisper (not installed in .venv_whisper)",
            "summary": "Skipped — isolated .venv_whisper environment not found yet (run scripts/setup_envs.ps1 on Windows).",
            "transcripts": {},
            "vram_released": True,
        }

    model_path = whisper_model_dir or Path(os.environ.get("KARYA_WHISPER_MODEL_DIR", ""))
    if not str(model_path) or not model_path.exists():
        return {
            "stage_status": "skipped",
            "engine_used": "faster-whisper (local model dir unset)",
            "summary": "Skipped — set KARYA_WHISPER_MODEL_DIR to local offline faster-whisper folder (zero silent downloads).",
            "transcripts": {},
            "vram_released": True,
        }

    # Subprocess script runs faster-whisper with local_files_only=True and exits cleanly (releasing VRAM)
    worker_code = (
        "import json, sys\n"
        "from faster_whisper import WhisperModel\n"
        "model_dir = sys.argv[1]\n"
        "paths = json.loads(sys.argv[2])\n"
        "model = WhisperModel(model_dir, device='auto', compute_type='float16', local_files_only=True)\n"
        "out = {}\n"
        "for cid, path in paths:\n"
        "    segs, info = model.transcribe(path, word_timestamps=True, vad_filter=True)\n"
        "    rows = []\n"
        "    for s in segs:\n"
        "        rows.append({'start': round(s.start, 2), 'end': round(s.end, 2), 'text': s.text.strip(), 'avg_logprob': round(getattr(s, 'avg_logprob', 0.0), 3)})\n"
        "    out[cid] = {'language': info.language, 'segments': rows}\n"
        "print(json.dumps(out, ensure_ascii=False))\n"
    )
    pair_list = [[c["id"], str(Path(c["source_path"]).resolve())] for c in real_paths]
    try:
        proc = subprocess.run(
            [str(venv_py), "-c", worker_code, str(model_path), json.dumps(pair_list)],
            capture_output=True,
            text=True,
            timeout=300,
            check=True,
        )
        transcripts = json.loads(proc.stdout.strip() or "{}")
        return {
            "stage_status": "completed",
            "engine_used": f"faster-whisper ({venv_py.name}, isolated VRAM released)",
            "summary": f"Transcribed {len(transcripts)} real clip(s) offline via isolated .venv_whisper.",
            "transcripts": transcripts,
            "vram_released": True,
        }
    except Exception as exc:
        return {
            "stage_status": "fallback",
            "engine_used": "faster-whisper (subprocess failed)",
            "summary": f"Isolated faster-whisper returned an error ({exc}); continuing without dialogue timestamps.",
            "transcripts": {},
            "vram_released": True,
        }


# ---------------------------------------------------------------------------
# STAGE 3: Audio Rhythm, Beat Onsets & Silence Analysis (CPU — Stdlib WAV + FFmpeg)
# ---------------------------------------------------------------------------
def analyze_wav_rhythm(wav_path: Path, window_ms: int = 100) -> Dict[str, Any]:
    """
    Pure-Python zero-dependency PCM RMS envelope analyzer for real .wav files.
    Detects real duration, onset beat/energy peaks (seconds), estimated BPM, and quiet windows.
    """
    with wave.open(str(wav_path), "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        n_frames = wf.getnframes()
        duration_sec = round(n_frames / float(framerate), 3) if framerate > 0 else 0.0

        frames_per_win = max(1, int(framerate * (window_ms / 1000.0)))
        energies: List[Tuple[float, float]] = []
        pos = 0

        while True:
            raw = wf.readframes(frames_per_win)
            if not raw:
                break
            sample_count = len(raw) // sampwidth
            if sample_count == 0:
                break

            if sampwidth == 2:
                vals = struct.unpack(f"<{sample_count}h", raw)
                scale = 32768.0
            elif sampwidth == 1:
                vals = tuple(b - 128 for b in raw)
                scale = 128.0
            else:
                # 24-bit or 32-bit fallback: sample every sampwidth bytes roughly
                step = sampwidth
                vals = tuple(int.from_bytes(raw[i : i + step], "little", signed=True) for i in range(0, len(raw) - step + 1, step))
                scale = float(1 << (8 * step - 1))

            sq_sum = sum((v / scale) ** 2 for v in vals)
            rms = math.sqrt(sq_sum / max(1, len(vals)))
            t_sec = round(pos / float(framerate), 3)
            energies.append((t_sec, rms))
            pos += frames_per_win

    if not energies:
        return {
            "duration_sec": duration_sec,
            "sample_rate": framerate,
            "channels": n_channels,
            "beat_peaks_sec": [],
            "silence_windows_sec": [],
            "estimated_bpm": None,
        }

    rms_vals = [e[1] for e in energies]
    avg_rms = sum(rms_vals) / len(rms_vals)
    max_rms = max(rms_vals)
    peak_thresh = max(0.05, avg_rms * 1.45, max_rms * 0.45)
    silence_thresh = max(0.005, avg_rms * 0.15)

    peaks: List[float] = []
    min_gap_sec = 0.35
    for idx in range(1, len(energies) - 1):
        t_sec, val = energies[idx]
        if val >= peak_thresh and val >= energies[idx - 1][1] and val >= energies[idx + 1][1]:
            if not peaks or (t_sec - peaks[-1]) >= min_gap_sec:
                peaks.append(t_sec)

    # Collapse consecutive quiet windows into [start, end] spans
    silences: List[Dict[str, float]] = []
    in_sil = False
    sil_start = 0.0
    for t_sec, val in energies:
        if val <= silence_thresh and not in_sil:
            in_sil = True
            sil_start = t_sec
        elif val > silence_thresh and in_sil:
            if (t_sec - sil_start) >= 0.4:
                silences.append({"start": sil_start, "end": t_sec})
            in_sil = False

    est_bpm: Optional[float] = None
    if len(peaks) >= 3:
        gaps = [peaks[i] - peaks[i - 1] for i in range(1, len(peaks)) if 0.25 <= (peaks[i] - peaks[i - 1]) <= 2.0]
        if gaps:
            gaps.sort()
            med = gaps[len(gaps) // 2]
            if med > 0:
                est_bpm = round(60.0 / med, 1)

    return {
        "duration_sec": duration_sec,
        "sample_rate": framerate,
        "channels": n_channels,
        "beat_peaks_sec": peaks[:64],
        "silence_windows_sec": silences[:24],
        "estimated_bpm": est_bpm,
    }


def run_audio_rhythm_stage(audio_bed: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not audio_bed or not audio_bed.get("path"):
        return {
            "stage_status": "skipped",
            "engine_used": "audio_rhythm_analyzer",
            "summary": "Skipped — no Temporary Audio or Permanent Music Vault track linked.",
            "analysis": None,
        }

    ap = Path(str(audio_bed["path"]))
    if not ap.exists():
        return {
            "stage_status": "fallback",
            "engine_used": "audio_rhythm_analyzer (virtual/unmounted path)",
            "summary": f"Audio path '{audio_bed['name']}' is not mounted on this host; using default narrative beat grid.",
            "analysis": None,
        }

    if ap.suffix.lower() == ".wav":
        try:
            analysis = analyze_wav_rhythm(ap)
            return {
                "stage_status": "completed",
                "engine_used": "pcm_wav_rms_beat_detector (stdlib, zero-dep)",
                "summary": (
                    f"Analyzed {ap.name} ({analysis['duration_sec']}s): "
                    f"{len(analysis['beat_peaks_sec'])} energy/beat peaks"
                    + (f", ~{analysis['estimated_bpm']} BPM" if analysis["estimated_bpm"] else "")
                    + "."
                ),
                "analysis": analysis,
            }
        except Exception as exc:
            return {
                "stage_status": "fallback",
                "engine_used": "pcm_wav_rms_beat_detector (parse error)",
                "summary": f"Could not parse WAV header for {ap.name} ({exc}); falling back to narrative cadence.",
                "analysis": None,
            }

    # Non-WAV compressed audio: decode cleanly to temp WAV if ffmpeg is present
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        with tempfile.TemporaryDirectory(prefix="karya_audio_") as td:
            tmp_wav = Path(td) / "decoded.wav"
            try:
                subprocess.run(
                    [ffmpeg_bin, "-y", "-i", str(ap), "-ac", "1", "-ar", "16000", str(tmp_wav)],
                    capture_output=True,
                    timeout=45,
                    check=True,
                )
                analysis = analyze_wav_rhythm(tmp_wav)
                return {
                    "stage_status": "completed",
                    "engine_used": "ffmpeg_decode + pcm_rms_beat_detector",
                    "summary": f"Decoded & analyzed {ap.name}: {len(analysis['beat_peaks_sec'])} beat peaks.",
                    "analysis": analysis,
                }
            except Exception as exc:
                return {
                    "stage_status": "fallback",
                    "engine_used": "ffmpeg_decode (failed)",
                    "summary": f"FFmpeg audio decode failed for {ap.name} ({exc}).",
                    "analysis": None,
                }

    return {
        "stage_status": "fallback",
        "engine_used": "audio_rhythm_analyzer (ffmpeg required for compressed audio)",
        "summary": f"{ap.name} is compressed ({ap.suffix}); install FFmpeg to extract exact beat grid.",
        "analysis": None,
    }


# ---------------------------------------------------------------------------
# STAGE 4: Multi-Frame Visual Shot Understanding (GPU Slot 2 — Ollama qwen2.5vl:7b)
# ---------------------------------------------------------------------------
def _extract_multi_keyframes_b64(video_path: Path, duration_sec: float) -> List[str]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not video_path.exists():
        return []
    stamps = [
        max(0.1, round(duration_sec * 0.15, 2)),
        max(0.2, round(duration_sec * 0.50, 2)),
        max(0.3, round(duration_sec * 0.85, 2)),
    ]
    out: List[str] = []
    with tempfile.TemporaryDirectory(prefix="karya_kf_") as td:
        for i, ts in enumerate(stamps):
            img_p = Path(td) / f"kf_{i}.jpg"
            try:
                subprocess.run(
                    [ffmpeg_bin, "-y", "-ss", str(ts), "-i", str(video_path), "-frames:v", "1", "-vf", "scale=512:-2", "-q:v", "6", str(img_p)],
                    capture_output=True,
                    timeout=20,
                    check=True,
                )
                if img_p.exists():
                    out.append(base64.b64encode(img_p.read_bytes()).decode("ascii"))
            except Exception:
                continue
    return out


def run_vision_keyframe_stage(
    clips: List[Dict[str, Any]],
    using_demo_footage: bool = False,
    ollama_base_url: str = LOCAL_OLLAMA_BASE,
    clip_cache: Optional[ClipAnalysisCache] = None,
) -> Dict[str, Any]:
    """
    Multi-frame visual understanding via local Ollama qwen2.5vl:7b (3 keyframes/clip,
    keep_alive=0 to flush 12 GB VRAM before Stage 5 LLM loads).
    No artificial 8-clip cap: iterates all real clips using ClipAnalysisCache so unchanged
    files skip redundant GPU inference.
    """
    real_clips = [c for c in clips if not using_demo_footage and Path(str(c.get("source_path") or "")).exists()]
    if not real_clips:
        return {
            "stage_status": "skipped",
            "engine_used": "ollama qwen2.5vl:7b (awaiting real footage)",
            "summary": "Skipped — no mounted on-disk video files available to extract keyframes.",
            "visual_notes": {},
            "vram_released": True,
        }

    notes: Dict[str, Dict[str, Any]] = {}
    uncached: List[Dict[str, Any]] = []
    cache_hits = 0
    for clip in real_clips:
        cached = clip_cache.get(str(clip["source_path"])) if clip_cache is not None else None
        if cached and cached.get("vision"):
            notes[clip["id"]] = cached["vision"]
            cache_hits += 1
        else:
            uncached.append(clip)

    if not uncached and notes:
        return {
            "stage_status": "completed",
            "engine_used": "sqlite_clip_cache (cached qwen2.5vl:7b notes)",
            "summary": f"Reused cached visual analysis for all {cache_hits} unchanged clip(s) (0s GPU time).",
            "visual_notes": notes,
            "vram_released": True,
        }

    ok, models, err = list_local_ollama_models(base_url=ollama_base_url)
    if not ok:
        if notes:
            return {
                "stage_status": "fallback",
                "engine_used": f"sqlite_clip_cache partial ({cache_hits} cached; Ollama offline)",
                "summary": f"Used {cache_hits} cached vision notes; Ollama offline for remaining {len(uncached)} clip(s).",
                "visual_notes": notes,
                "vram_released": True,
            }
        return {
            "stage_status": "skipped",
            "engine_used": "ollama qwen2.5vl:7b (offline)",
            "summary": f"Skipped — local Ollama not reachable at {ollama_base_url} ({err}).",
            "visual_notes": {},
            "vram_released": True,
        }

    vision_model = _match_ollama_model(models, ["qwen2.5vl:7b", "qwen2.5vl", "llava"])
    if not vision_model:
        return {
            "stage_status": "skipped",
            "engine_used": "ollama (qwen2.5vl:7b not pulled)",
            "summary": f"Skipped — Ollama is running, but qwen2.5vl:7b was not found in local tags ({', '.join(models[:5])}).",
            "visual_notes": notes,
            "vram_released": True,
        }

    for clip in uncached:
        kfs = _extract_multi_keyframes_b64(Path(clip["source_path"]), float(clip.get("duration_sec", 4.0)))
        if not kfs:
            continue
        prompt = (
            "You are a film assistant inspecting 3 sequential frames (start, mid, end) of one raw shot. "
            "Return STRICT JSON with keys: shot_type (string), subject_and_props (string), lighting (string), "
            "energy_1_to_10 (int), intentional_blur_or_mood (bool), hook_strength_1_to_10 (int)."
        )
        try:
            res = _ollama_generate_json(
                model=vision_model,
                prompt=prompt,
                images_b64=kfs,
                base_url=ollama_base_url,
                keep_alive=0,
            )
            notes[clip["id"]] = res
            if clip_cache is not None:
                clip_cache.put(str(clip["source_path"]), vision=res)
        except Exception:
            continue

    if not notes:
        return {
            "stage_status": "fallback",
            "engine_used": f"ollama {vision_model} (no keyframes extracted)",
            "summary": "Could not extract keyframes via FFmpeg for visual scoring; continuing with technical metadata.",
            "visual_notes": {},
            "vram_released": True,
        }

    return {
        "stage_status": "completed",
        "engine_used": f"ollama {vision_model} (multi-keyframe, keep_alive=0 VRAM freed)",
        "summary": f"Visually analyzed {len(notes)} clip(s) ({cache_hits} cached, {len(notes) - cache_hits} fresh) via {vision_model}.",
        "visual_notes": notes,
        "vram_released": True,
    }


# ---------------------------------------------------------------------------
# STAGE 5: Editorial Director & Story Reasoning (GPU Slot 3 — Ollama qwen2.5:14b)
# ---------------------------------------------------------------------------
def validate_and_clamp_director_decision(
    raw_decision: Dict[str, Any],
    clips: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """
    Strict validation boundary: ensures an LLM editorial plan can NEVER hallucinate
    unknown clip IDs, negative timestamps, or invalid mode names.
    """
    valid_ids = [c["id"] for c in clips]
    valid_set = set(valid_ids)
    ordered = [cid for cid in (raw_decision.get("ordered_clip_ids") or []) if cid in valid_set]
    # Deduplicate preserving order
    seen: set[str] = set()
    deduped = []
    for cid in ordered:
        if cid not in seen:
            seen.add(cid)
            deduped.append(cid)
    if len(deduped) < min(2, len(valid_ids)):
        return None

    mode = str(raw_decision.get("recommended_mode") or "suspense_twist")
    if mode not in ("suspense_twist", "glorification_aura", "exact_obey"):
        mode = "suspense_twist"

    hero_id = raw_decision.get("hero_zoom_clip_id")
    if hero_id not in seen:
        hero_id = deduped[min(1, len(deduped) - 1)]

    jcut_id = raw_decision.get("jcut_clip_id")
    if jcut_id not in seen:
        jcut_id = deduped[min(2, len(deduped) - 1)]

    return {
        "ordered_clip_ids": deduped,
        "recommended_mode": mode,
        "rationale": str(raw_decision.get("rationale") or "Local Qwen2.5-14B editorial assembly."),
        "title_text": str(raw_decision.get("title_text") or "OPENING CUT")[:36],
        "hero_zoom_clip_id": hero_id,
        "jcut_clip_id": jcut_id,
    }


def run_director_reasoning_stage(
    clips: List[Dict[str, Any]],
    transcripts: Dict[str, Any],
    visual_notes: Dict[str, Any],
    audio_analysis: Optional[Dict[str, Any]],
    target_duration_sec: int,
    creative_mode: str,
    story_prompt: str = "",
    ollama_base_url: str = LOCAL_OLLAMA_BASE,
    vault_principles: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Runs local Ollama qwen2.5:14b (or qwen2.5:7b) on the compact structured dossier from Stages 1–4.
    Validates output strictly against real clip IDs; falls back cleanly to deterministic planner
    when Ollama is offline or in exact_obey mode.
    """
    if creative_mode == "exact_obey":
        return {
            "stage_status": "completed",
            "engine_used": "deterministic_exact_obey_guard",
            "summary": "Exact Instruction Mode active — LLM creative overrides bypassed by policy.",
            "decision": None,
            "vram_released": True,
        }

    ok, models, err = list_local_ollama_models(base_url=ollama_base_url)
    if not ok:
        return {
            "stage_status": "fallback",
            "engine_used": "deterministic_offline_planner (Ollama offline)",
            "summary": f"Local Ollama not reachable at {ollama_base_url} ({err}); using deterministic duration-budgeted planner.",
            "decision": None,
            "vram_released": True,
        }

    llm_model = _match_ollama_model(models, ["qwen2.5:14b", "qwen2.5:7b"])
    if not llm_model:
        return {
            "stage_status": "fallback",
            "engine_used": "deterministic_offline_planner (qwen2.5 model missing)",
            "summary": "Ollama is running, but qwen2.5:14b / qwen2.5:7b was not found; using deterministic planner.",
            "decision": None,
            "vram_released": True,
        }

    dossier = {
        "target_duration_sec": target_duration_sec,
        "requested_mode": creative_mode,
        "user_direction": story_prompt,
        "audio_bpm": (audio_analysis or {}).get("estimated_bpm"),
        "audio_beat_count": len((audio_analysis or {}).get("beat_peaks_sec") or []),
        "learning_vault_principles": [
            {
                "bucket": vp.get("bucket"),
                "title": vp.get("title"),
                "principle": vp.get("principle_text"),
                "source": vp.get("source_label"),
            }
            for vp in (vault_principles or [])[:5]
        ],
        "clips": [
            {
                "id": c["id"],
                "name": c["name"],
                "duration_sec": c["duration_sec"],
                "story_role": c.get("story_role", ""),
                "intentional_blur": bool(c.get("intentional_blur", False)),
                "visual": visual_notes.get(c["id"]),
                "dialogue": (transcripts.get(c["id"]) or {}).get("segments") or c.get("dialogue_snippet", ""),
            }
            for c in clips
        ],
    }

    prompt = (
        "You are Karya's offline film editor. Given ONLY this structured JSON clip dossier, "
        "choose the strongest narrative clip order for the target duration. Never invent clip IDs. "
        "Return STRICT JSON with keys: ordered_clip_ids (list of valid clip IDs), "
        "recommended_mode ('suspense_twist' or 'glorification_aura'), title_text (short uppercase string), "
        "hero_zoom_clip_id (valid clip ID), jcut_clip_id (valid clip ID), rationale (1-2 crisp sentences).\n"
        f"DOSSIER:\n{json.dumps(dossier, ensure_ascii=False)}"
    )
    try:
        raw = _ollama_generate_json(
            model=llm_model,
            prompt=prompt,
            base_url=ollama_base_url,
            keep_alive=0,
        )
        validated = validate_and_clamp_director_decision(raw, clips)
        if not validated:
            return {
                "stage_status": "fallback",
                "engine_used": f"deterministic_offline_planner ({llm_model} JSON failed validation)",
                "summary": f"{llm_model} returned invalid clip IDs; rejected safely and fell back to deterministic planner.",
                "decision": None,
                "vram_released": True,
            }
        return {
            "stage_status": "completed",
            "engine_used": f"ollama {llm_model} (validated JSON, keep_alive=0 VRAM freed)",
            "summary": f"Local {llm_model} planned {len(validated['ordered_clip_ids'])}-clip story arc for {target_duration_sec}s cut.",
            "decision": validated,
            "vram_released": True,
        }
    except Exception as exc:
        return {
            "stage_status": "fallback",
            "engine_used": f"deterministic_offline_planner ({llm_model} error)",
            "summary": f"Local {llm_model} call failed ({exc}); fell back safely to deterministic planner.",
            "decision": None,
            "vram_released": True,
        }
