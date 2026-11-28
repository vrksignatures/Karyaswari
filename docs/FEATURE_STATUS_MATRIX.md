# Karya Creative Suite — Master Feature Status Matrix

**Source of Truth:** `Karya_Master_Build_Prompt.md`  
**Legend:**
- `Implemented & Verified` — Built and verified end-to-end on target workflow/environment.
- `Implemented (Sandbox-Tested; Windows/Resolve Pending)` — Built and unit-tested here; awaits execution on user's Windows 11 PC with DaVinci Resolve Studio 21.1.
- `Prototype (v10 Audit Only)` — Exists in audited `Karyas_Studio_v10_Windows_Suite.zip` with documented defects; not yet rebuilt into Karya core.
- `Not Yet Implemented` — Planned for its assigned Gate; full requirement preserved.

---

## Gate 0 — Audit, Environment Isolation & Diagnostics

| Requirement | Status | Artifact / Notes |
| --- | --- | --- |
| Read-only audit of `Karyas_Studio_v10_Windows_Suite.zip` | `Implemented & Verified` | `docs/GATE_0_AUDIT.md` (19 files inspected, 29 defects documented with line numbers) |
| Initial licensing & commercialization register | `Implemented & Verified` | `docs/LICENSING_INVENTORY.md` |
| Isolated Python environment specs (never touching global Python / NumPy 2.4.6) | `Implemented (Sandbox-Tested; Windows/Resolve Pending)` | `env/requirements-core.txt`, `env/requirements-whisper.txt`, `env/requirements-demucs.txt`, `env/requirements-deepfilternet.txt`, `scripts/setup_envs.ps1` |
| Read-only Windows stack verifier (Resolve 21.1, FFmpeg NVENC, Ollama, ComfyUI GGUF, Whisper, VRAM, NumPy conflict) | `Implemented (Sandbox-Tested; Windows/Resolve Pending)` | `scripts/verify_environment.py` |

## Gate 1 — DaVinci Resolve Studio 21.1 Integration Proof

| Requirement | Status | Artifact / Notes |
| --- | --- | --- |
| Accurate media probe (rational FPS, VFR detection, timecode, rotation, color tags, explicit audio channel layout) | `Implemented (Sandbox-Tested; Windows/Resolve Pending)` | `gate1_resolve_proof/media_probe.py` |
| Frame-accurate FCP7 XML (`xmeml` v5) with NTSC flags, Windows `file://` URIs, checkerboarded J/L-cut tracks, V↔A `<link>`, multichannel metadata, markers | `Implemented (Sandbox-Tested; Windows/Resolve Pending)` | `gate1_resolve_proof/timeline_interchange.py` |
| OpenTimelineIO (`.otio`) export with video + aligned audio tracks (Gap-padded J/L-cut tracks) + markers + channel metadata | `Implemented (Sandbox-Tested; Windows/Resolve Pending)` | `gate1_resolve_proof/timeline_interchange.py` (verified against `opentimelineio 0.18.1`) |
| DaVinci Resolve Studio 21.1 Scripting API probe & automated round-trip verification | `Implemented (Sandbox-Tested; Windows/Resolve Pending)` | `gate1_resolve_proof/resolve_bridge.py`, `gate1_resolve_proof/run_gate1_proof.py` — live test blocked until Resolve Studio 21.1 finishes installing |
| Documented XML/OTIO round-trip limitations & manual Resolve import runbook | `Implemented & Verified` | `docs/GATE_1_RESOLVE_RUNBOOK.md` |

## Gate 2 — Karya's Studio Editing Workflow Core (Sections 5.1, 5.2, 5.3, 5.6, 5.7)

| Requirement | Status | Target Gate / Notes |
| --- | --- | --- |
| Zero-copy media intake, drag/drop, background proxy/thumbnail queue, pause/cancel, disk checks, corrupt-file reports | `Not Yet Implemented` | Gate 2 (v10 had basic path paste only) |
| Move/drive detection, incremental re-index, separate Replace Footage vs Full Reset (cache invalidation) | `Not Yet Implemented` | Gate 2 |
| Versioned takes, crash recovery, full undo/redo snapshots | `Not Yet Implemented` | Gate 2 |
| Serialized 12 GB VRAM GPU job scheduler + unified status/queue bar (no concurrent Vision/LLM/Whisper/Demucs/FLUX) | `Implemented (Sandbox-Tested; Live RTX 3060 VRAM Benchmark Pending Windows Run)` | `karya_studio/pipeline/gpu_scheduler.py`, `karya_studio/pipeline/orchestrator.py`, `/api/pipeline/status`, `/api/pipeline/cancel`, `docs/SPECIALIZED_PIPELINE_SPEC.md` |
| **6-Stage Specialized Offline Pipeline** (S1 `ffprobe` telemetry → S2 isolated `.venv_whisper` dialogue → S3 PCM WAV/FFmpeg beat/rhythm → S4 multi-frame `qwen2.5vl:7b` `keep_alive=0` → S5 validated `qwen2.5:14b` `keep_alive=0` + deterministic fallback → S6 Visible Choreography + Resolve 21.1 XML/OTIO) | `Implemented (Sandbox & Mock-Ollama Tested; Live Windows GPU Footage Test Pending Gate 2)` | `karya_studio/pipeline/stages.py`, `karya_studio/pipeline/orchestrator.py`, `tests/test_specialized_pipeline.py` |
| Creative input modes: Raw Clip Dump, Intent-First, Rough Narrative, Literary Script, Exact Obey (deterministic), Improvise-with-consent, Reference Feeling (local clip + XML/EDL/OTIO/AAF), Gaming/Reaction | `Not Yet Implemented` | Gate 2 (v10 had partial LLM prompt wrapper for 5 modes) |
| Multi-frame keyframe/motion analysis (FFmpeg + `qwen2.5vl:7b`) + uncertainty markers | `Not Yet Implemented` | Gate 2 (v10 sampled only 1 frame at 1.0s) |
| Offline Hindi/Hinglish/English `faster-whisper` transcription with editable transcript & confidence/uncertain spans | `Not Yet Implemented` | Gate 2 (v10 reloaded model per clip, lacked confidence spans) |
| Intentional blur/shake/darkness/silence protection (never auto-delete without review/policy) | `Not Yet Implemented` | Gate 2 |
| Beat-aware / energy-arc / reaction / continuity / match-on-action edit proposals + rationale markers + voice/text timeline revisions | `Not Yet Implemented` | Gate 2 |
| **Visible On-Screen Auto-Editor Choreography** (Ghost Cursor / Auto-Pointer, smooth FLIP animated clip slide/swap reordering, live Playhead & Program Monitor preview sync, floating status micro-labels, Pause/Step/Speed/Manual Takeover controls, wired to Gate 1 FCP7 XML + OTIO export) | `Implemented (Sandbox Preview Verified; Real Footage & Resolve 21.1 Handoff Pending Gate 1/2)` | `karya_studio/choreography.py`, `karya_studio/server.py`, `karya_studio/ui/*`, `docs/VISIBLE_AUTOMATION_SPEC.md` |
| **Always-on-Top Floating Desktop Widget + Two-Tier Zero-Copy Link Manager + Autonomous Director (30s/1m/2m)** (Media Pool / Direct-to-Timeline / Resolve-Bound Floating Dock that **appears ONLY when DaVinci Resolve is open, stays visible over desktop/File Explorer even when Resolve is minimized, and auto-hides when Resolve exits**; SQLite Permanent Primary Links [LUTs/Transitions/SFX/Music Vault] vs Temporary Session Links [Raw Footage/Session Audio] + Safe Reset; Autonomous Duration-Budgeted Story Discovery + Resolve Studio 21.1 Auto-Launch Bridge) | `Implemented (Sandbox-Tested; Live Windows Explorer / Resolve 21.1 / Ollama Runtime Verification Pending)` | `karya_studio/link_manager.py`, `karya_studio/autonomous_director.py`, `karya_studio/floating_dock.py`, `scripts/launch_floating_dock.ps1`, `docs/AUTONOMOUS_LINKING_AND_DOCK_SPEC.md`, `tests/test_floating_dock_lifecycle.py` |
| Resolve Studio 21.1 live timeline handoff + revision sync + companion UI + opt-in secured local Wi-Fi preview | `Partially Implemented (Auto-Launch + XML/OTIO Handoff Built; Live Resolve 21.1 Verification Pending Gate 1)` | `gate1_resolve_proof/resolve_bridge.py` (`launch_resolve_and_import`) |

## Gate 3 — Sound Design & Color Finishing Intelligence (Sections 5.4, 5.5)

| Requirement | Status | Target Gate / Notes |
| --- | --- | --- |
| Unified zero-copy asset pool across folders (duration, SR, channel layout, peak/RMS/LUFS, role, BPM/key with confidence + half/double-time ambiguity, loop boundaries, editable tags) | `Not Yet Implemented` | Gate 3 (v10 had basic SQLite + librosa without confidence/loudness) |
| Layered BGM arrangement/assembly (explicitly labeled arrangement, not generative) + verified FFmpeg `rubberband` modest tempo/pitch shift + float PCM intermediates | `Not Yet Implemented` | Gate 3 |
| Surgical song editing (strong sections, transitions, silence, room tone, diegetic sound, risers/downers/hits, mini-BGM bridges, return to song) | `Not Yet Implemented` | Gate 3 |
| J-cut/L-cut handle management + gentle dialogue-triggered sidechain ducking | `Not Yet Implemented` | Gate 3 |
| Queued Demucs music stem separation (`.venv_demucs`) & isolated DeepFilterNet speech denoising (`.venv_deepfilternet`, `numpy<2`) | `Not Yet Implemented` | Gate 3 |
| True 2-pass measured loudness/true-peak mastering profiles + explicit mono/stereo/2.1/5.1/7.1 mapping (warn before downmix, NO fake surround) | `Not Yet Implemented` | Gate 3 |
| Need-based color diagnostics + reviewable auto suggestion + Manual Color mode + per-shot reset + before/after + conservative LUT & skin-region guidance + reference still suggestion + Resolve grading handoff | `Not Yet Implemented` | Gate 3 |

## Gate 4 — Storyboard Studio & Timeline Cutter (Sections 6, 7)

| Requirement | Status | Target Gate / Notes |
| --- | --- | --- |
| Storyboard Studio: distraction-free literary editor, rough text, offline voice narration, optional idea expansion / strict no-expansion, original text preserved separately | `Not Yet Implemented` | Gate 4 |
| Scene/setting boundary accept/reject + visual subtext/prop proposals with rationale | `Not Yet Implemented` | Gate 4 |
| Configurable Indian visual context (region, era, community, attire, architecture, props, language, ritual sensitivity) — non-stereotyped | `Not Yet Implemented` | Gate 4 |
| Character/location reference sheets with honest identity-consistency notes + ComfyUI FLUX GGUF (`t5xxl-Q4_0.gguf`, `EmptySD3LatentImage`, `FluxGuidance` for Dev) + Fast Draft / Final Quality + VRAM serialization | `Not Yet Implemented` | Gate 4 (blocked on ComfyUI GGUF live check via `verify_environment.py`) |
| Frame editing, alternate angle/retry, drag reorder, continuity review, animatic preview, director presentation mode, PDF pitch deck + production/prop/shot-list sheet | `Not Yet Implemented` | Gate 4 |
| Timeline Cutter: PySceneDetect real shot segmentation, separate black-interval/fade detection with preserve/remove/review policy (NO silent default deletion), thumbnail review + boundary trim UI, lossless/quality-preserving individual clip export + metadata manifest + verified Resolve XML/OTIO timeline | `Not Yet Implemented` | Gate 4 |

## Gate 5 — Packaging, Licensing Review & Release (Sections 8, 9, 10)

| Requirement | Status | Target Gate / Notes |
| --- | --- | --- |
| Complete third-party licensing clearance (FFmpeg GPL, Pedalboard GPLv3, FLUX Dev/Schnell/LoRA, Demucs, ComfyUI) | `Not Yet Implemented` | Gate 5 (inventory started in `docs/LICENSING_INVENTORY.md`) |
| Offline first-run diagnostics, clean-machine test, crash recovery soak test, signed Windows installer | `Not Yet Implemented` | Gate 5 |
