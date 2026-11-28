# Karya's Studio — Specialized Multi-Stage Offline Pipeline Architecture (12 GB VRAM Serialized)

**Architectural Decision:** Rather than relying on one monolithic small model to guess edits directly from raw footage, Karya runs a **6-stage Specialized Offline Pipeline** where each stage uses the strongest deterministic or local specialist engine for its exact sub-problem, exchanging strict structured JSON and real frame/timecode metadata.

**Target Hardware Constraint:** RTX 3060 **12 GB VRAM** / Ryzen 9 3900X / 32 GB RAM.
- **Strict GPU Serialization (`gpu_scheduler.py`):** Only **one** GPU-heavy specialist may hold VRAM at any instant (`faster-whisper`, `qwen2.5vl:7b`, `qwen2.5:14b`, `demucs`, or `flux`).
- **Explicit VRAM Handoff:** Isolated subprocess stages exit cleanly before the next GPU stage begins; Ollama stages pass `keep_alive: 0` after completion so VRAM is released before loading the next specialist model.
- **Zero Hardware Tampering:** Never modifies GPU clocks, fan curves, or voltages.
- **100% Offline:** Connects only to local tools and local Ollama (`http://127.0.0.1:11434`). Never calls external cloud APIs.

---

## The 6 Specialized Stages

| # | Stage | Specialist Tool / Model | Compute Slot | Output Contract & Honesty Policy |
| --- | --- | --- | --- | --- |
| **1** | **Technical Media & Shot Telemetry** | `ffprobe` (`gate1_resolve_proof.media_probe`) | CPU | Exact rational FPS, NTSC/VFR flags, timecode, rotation, audio channels, source handles. Never fakes metadata when `ffprobe` is absent (`file_inventory_only`). |
| **2** | **Dialogue & Speech Timing** | `faster-whisper` (isolated `.venv_whisper` subprocess) | **GPU Slot (Exclusive)** | Word/segment timestamps (Hindi/Hinglish/English) + low-confidence spans for clean J/L-cuts. Process exits immediately to free 100% VRAM. Skips honestly if `.venv_whisper` is not installed yet. |
| **3** | **Audio Rhythm, Beats & Energy Peaks** | Stdlib WAV PCM envelope + FFmpeg decode fallback | CPU | Real RMS energy peaks, onset beat timestamps (seconds), and silence windows from Temporary Session Audio or Permanent Music Vault. |
| **4** | **Multi-Frame Visual Understanding** | FFmpeg multi-keyframe sampling (15% / 50% / 85%) → local **Ollama `qwen2.5vl:7b`** (`keep_alive: 0`) | **GPU Slot (Exclusive)** | Fixes v10's single-frame defect. Extracts framing, props, lighting, emotional intensity, and intentional blur/mood notes per clip. Skips honestly if Ollama or `qwen2.5vl:7b` is offline. |
| **5** | **Editorial Director & Cut Reasoning** | Local **Ollama `qwen2.5:14b`** (`format: json`, `keep_alive: 0`) + strict handle validator | **GPU Slot (Exclusive)** | Plans opening hook, story sequence, target-duration pacing (`30s`/`60s`/`120s`), handle-safe J-cuts, LUT/SFX pairing, and rationale markers. Validates every clip ID and trim bound against Stage 1 telemetry; falls back transparently to deterministic offline planner when Ollama is offline. |
| **6** | **Visible Choreography & Resolve 21.1 Assembly** | `karya_studio/choreography.py` + `timeline_interchange.py` + `resolve_bridge.py` | Local UI + Resolve Studio 21.1 | Animates every decision visibly (Ghost Cursor, FLIP swaps, live Playhead/Preview, micro-labels), exports verified FCP7 XML + OTIO, and hands off to DaVinci Resolve Studio 21.1. |

---

## Current Verification Status

- **Implemented & Unit-Tested (Sandbox):** `gpu_scheduler.py` (concurrency lock + queue + cancel), `stages.py` (real WAV RMS beat detector, ffprobe integration, isolated Whisper runner interface, local Ollama `qwen2.5vl:7b` & `qwen2.5:14b` HTTP adapters with `keep_alive: 0` & strict JSON validation), and `orchestrator.py` (6-stage runner wired into Companion UI & HTTP APIs).
- **Pending Real Windows 11 GPU Verification:** Live end-to-end timing and VRAM measurement with actual `faster-whisper`, `qwen2.5vl:7b`, `qwen2.5:14b`, and DaVinci Resolve Studio 21.1 on the user's RTX 3060 12 GB machine.
