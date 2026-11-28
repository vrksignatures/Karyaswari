# Gate 0 — Read-Only Audit of `Karyas_Studio_v10_Windows_Suite.zip`

**Audit date:** 2026-11-28  
**Audit scope:** Read-only static inspection of the Google Drive archive `Karyas_Studio_v10_Windows_Suite.zip` (Drive file ID `1rfAIP_9vc2NTRUJhiRv1fzdrJWF672lE`, size `65,140` bytes, SHA-256 `f78512eff6a339de498152c07921444808236c000af1991c7e0223998526ac2a`).  
**Verification boundary:** All 19 files were extracted to an isolated temporary directory, syntax-checked (`py_compile` passed on all 10 Python modules), and inspected line by line. Runtime execution on the target Windows 11 PC (RTX 3060 12 GB, Resolve Studio 21.1, FFmpeg 9.1 NVENC, Ollama, ComfyUI GGUF, Whisper) has **not yet been verified**.

---

## 1. Executive Summary

`Karyas_Studio_v10_Windows_Suite.zip` is a **small source-code prototype (19 files, ~202 KB uncompressed)** built around a FastAPI + vanilla HTML/JS + `pywebview` shell. It is **not** a complete offline Windows installer and **not** a DaVinci Resolve host integration.

The single largest architectural gap against the Master Build Prompt is:

- **Zero DaVinci Resolve integration code exists.** Instead of using DaVinci Resolve Studio 21.1 as the authoritative NLE host (scripting API, verified round-trip timeline handoff, Resolve color/audio/playback), v10 attempts to operate as a standalone mini-NLE using HTML `<video>` playback and destructive per-segment FFmpeg re-encode/concat.

Beyond that architectural mismatch, the audit identified **29 concrete defects** across timeline interchange, ComfyUI/FLUX workflow execution, VRAM scheduling, audio mastering, color filtering, security, and packaging—several of which will fail immediately on the user's confirmed local stack (for example, hardcoding `t5xxl-Q4_K.gguf` when the user's machine has `t5xxl-Q4_0.gguf`, and using SD1.5 `EmptyLatentImage` instead of FLUX `EmptySD3LatentImage`).

---

## 2. Complete Archive Inventory

| File | Uncompressed Size | Lines | Role in v10 Prototype |
| --- | ---: | ---: | --- |
| `app.py` | 18,902 B | 551 | FastAPI server + `pywebview` launcher + global `PROJECT_STATE` |
| `core/__init__.py` | 127 B | 3 | Package version metadata (`10.0.0`) |
| `core/config.py` | 7,595 B | 257 | Paths, default settings, autosave JSON, cancel token map |
| `core/media_engine.py` | 17,511 B | 475 | SQLite vault indexer, `ffprobe`, thumbnails, raw clips, reset |
| `core/ai_brain.py` | 18,829 B | 437 | Ollama JSON chat, Qwen-VL 1-frame scan, Whisper, Creative Guru, FFmpeg render |
| `core/sound_engine.py` | 14,854 B | 344 | `librosa` BPM/key scan, BGM layer planner, FFmpeg/Pedalboard mix, `loudnorm` |
| `core/storyboard_engine.py` | 15,988 B | 333 | Story breakdown via Ollama, ComfyUI GGUF API workflow, ReportLab PDF |
| `core/cutter_engine.py` | 9,579 B | 266 | PySceneDetect/FFmpeg shot detection, black stripping, MP4/XML export |
| `core/color_engine.py` | 7,015 B | 172 | OpenCV luma/cast check, reference still stats, FFmpeg color filter string |
| `core/xml_exporter.py` | 6,894 B | 178 | Basic FCP7 XML (`xmeml` v5), partial OTIO export, naive XML style parser |
| `ui/index.html` | 28,284 B | 476 | 6-tab Resolve-inspired SPA (`EDIT`, `CUTTER`, `STORYBOARD`, `COLOR`, `SOUND`, `DELIVER`) |
| `ui/app.js` | 35,330 B | 818 | Frontend controller, timeline HTML rendering, BroadcastChannel sync, mic upload |
| `ui/styles.css` | 13,075 B | 271 | Dark studio CSS theme |
| `ui/popout.html` | 2,310 B | 59 | Second-monitor / Wi-Fi popout HTML `<video>` player |
| `README_SETUP.txt` | 2,340 B | 42 | Quick start guide (claims several unimplemented capabilities) |
| `Build_USB_Master_Packager.bat` | 2,291 B | 41 | Copies `.py`/`.ui` and runs `pip download`/`pip install` into global Python |
| `Create_Desktop_Shortcut.vbs` | 742 B | 12 | Windows WSH desktop shortcut creator |
| `Launch_Karyas_Studio.vbs` | 429 B | 7 | Launches `pythonw.exe app.py` without console window |
| `Launch_Debug.bat` | 124 B | 6 | Launches `python app.py` in console |

---

## 3. Reality Assessment: Real Code vs. Prototype vs. Placeholder/Missing

| Capability | Status in v10 | Evidence |
| --- | --- | --- |
| Zero-copy folder linking & SQLite asset table | **Prototype (unverified)** | `core/media_engine.py` indexes paths without copying files, detects missing roots on list, parses basic filename key/BPM tokens. No background queue, progress, resumable batches, or disk-space guard. |
| Raw clip probing & thumbnail generation | **Prototype (unverified)** | `probe_media()` reads duration, W/H, `r_frame_rate`, audio channels/layout. **Omits** source timecode, `avg_frame_rate`/VFR detection, rotation/orientation, color space, and corrupt-media reporting. |
| DaVinci Resolve Studio 21.1 integration | **Missing (0%)** | Zero imports or references to `DaVinciResolveScript`, `fusionscript.dll`, Resolve project/timeline API, or Workflow Integration plugins anywhere in the ZIP. |
| FCP7 XML & OTIO interchange | **Broken / Partial** | `core/xml_exporter.py` outputs basic V1+A1 XML and V1-only OTIO, but has multiple frame-accuracy, Windows URI, J-cut collision, and metadata defects (see Section 4). |
| Creative Guru edit planning (5 modes) | **Prototype (LLM wrapper)** | Sends clip list + mode name string to Ollama JSON chat with a deterministic length fallback. No multi-proposal compare, no gameplay/facecam or audio excitement analysis, no reference video analysis, and `exact_obey` is not enforced deterministically. |
| Vision footage analysis (Qwen2.5-VL) | **Prototype (severely limited)** | Extracts only **1 single frame at `00:00:01.0`** (`core/ai_brain.py:74`). Cannot analyze clips `<1s`, motion, action beats, or multi-shot clips. |
| Offline Hindi/Hinglish Whisper transcription | **Prototype (major defects)** | Calls `faster_whisper.WhisperModel` (`core/ai_brain.py:125`), but reloads model per clip, silently falls back to online `"medium"` download if path missing, does not serialize VRAM with Ollama, and lacks editable confidence spans. |
| Multi-track NLE rendering | **Partial / Misleading** | `render_timeline_versioned_take()` only performs hard-cut scale/crop/color concat on `v1_video`. **Silently ignores** `speed`, `transition`, `silence_before_sec`, `v3_titles`, `audio_lead_sec` (J/L cuts), `v2_fx`, `a1_dialogue`, `a3_sfx`, and captions. |
| Cross-library BGM assembly | **Prototype (incomplete)** | Picks up to 5 stems by SQLite metadata and overlays via FFmpeg `amix` + optional GPLv3 Pedalboard. **Never** tempo- or pitch-matches via Rubber Band, loops risers/downers via `-stream_loop -1`, and has zero surgical song-editing tools. |
| Broadcast mastering & channel layouts | **Broken / Violates spec** | Runs 1-pass `loudnorm` (despite claiming 2-pass), only runs when `a2_bgm` is non-empty, ignores `enable_room_tone`, and **fabricates fake 5.1/7.1 surround** by duplicating stereo channels (`core/sound_engine.py:291`). |
| Demucs & DeepFilterNet | **Missing (0%)** | Neither Demucs stem separation nor DeepFilterNet isolated speech denoising exists in v10. |
| Color analysis & grading | **Prototype (partial)** | Measures global luma/contrast/R-B diff via OpenCV and builds FFmpeg `eq`/`colorbalance` filters. `highlights`, `shadows`, `skin_protect` are unused; `halation` only adds `noise`; Windows `.cube` path escaping is broken; only analyzes `clips[0]`. |
| Storyboard Studio & ComfyUI FLUX | **Broken on user's stack** | Hardcodes wrong T5 model (`t5xxl-Q4_K.gguf` vs confirmed `t5xxl-Q4_0.gguf`), uses `EmptyLatentImage` instead of `EmptySD3LatentImage`, omits `FluxGuidance` for FLUX Dev, forgets to unload `vision_model`, hides ComfyUI logs to `DEVNULL`, and overwrites user character sheets. |
| Timeline Cutter | **Prototype (unsafe default)** | Uses PySceneDetect (with FFmpeg scene fallback), but **auto-deletes dark/black shots by default (`remove_blacks=True`) without review**, re-opens `cv2.VideoCapture` twice per shot, exports lossy 192k stereo AAC without a manifest, and lacks UI boundary editing. |
| Multi-editor XML style learning | **Placeholder / Dead code** | Stores only `avg_cut_sec` into SQLite (`j_cut_ratio` is hardcoded `0.35` in `xml_exporter.py:155`), and **nothing in the codebase ever reads `editor_styles`**. |
| Packaging / Offline installer | **Placeholder / Unsafe** | `Build_USB_Master_Packager.bat` installs directly into global Python, includes GPLv3 `pedalboard`, and bundles neither Python, FFmpeg, Ollama, ComfyUI, nor models. |

---

## 4. Detailed Defect Register (Verified Line Numbers)

### Critical Defects (Immediate Failure, Data/Sync Corruption, Security, or Spec Violation)

1. **Wrong T5 GGUF filename (`core/config.py:136`, `core/storyboard_engine.py:133`)**  
   Defaults to `"t5xxl-Q4_K.gguf"`, while the user's confirmed ComfyUI folder contains **`t5xxl-Q4_0.gguf`**. The Settings UI (`ui/index.html`) does not expose `t5_model`, causing immediate ComfyUI workflow rejection.
2. **FLUX ComfyUI graph defects (`core/storyboard_engine.py:145-160`)**  
   Uses `EmptyLatentImage` (4-channel SD latent) instead of `EmptySD3LatentImage` (16-channel FLUX latent) and omits `FluxGuidance` for FLUX.1-dev (`cfg: 1.0`), causing tensor mismatch crashes or severely degraded FLUX Dev output.
3. **Windows `pathurl` drive colon encoding in FCP7 XML (`core/xml_exporter.py:16`)**  
   `urllib.parse.quote(posix)` turns `G:/...` into `file://localhost/G%3A/...`, breaking or destabilizing Resolve/Premiere media relinking on Windows. Also calls `Path(path_str).resolve()` unconditionally.
4. **Integer-only FPS & hardcoded `ntsc=FALSE` (`core/xml_exporter.py:42-44`)**  
   Breaks 23.976 (`24000/1001`), 29.97 (`30000/1001`), and 59.94 (`60000/1001`) timelines, introducing audio/video drift (~3.6 s/hour) and frame misalignment in Resolve.
5. **J-cut / L-cut audio overlap corruption on single track (`core/xml_exporter.py:94-106`)**  
   When `audio_lead_sec > 0`, `aclip-N` overlaps `aclip-(N-1)` on the exact same `<audio><track>` instead of checkerboarding onto A1/A2, causing Resolve/Premiere import collisions or truncation.
6. **Missing `<file><media>`, `<timecode>`, `<link>`, and real duration in FCP7 XML (`core/xml_exporter.py:80-107`)**  
   Omits source video/audio characteristics, channel counts, source timecode, and V↔A `<link>` elements; fabricates `<duration>` as `max(out_f + fps * 10, dur_f)`.
7. **Fake surround upmixing (`core/sound_engine.py:291-292`)**  
   Downmixes all inputs to stereo (`channel_layouts=stereo`), then duplicates L/R into `2.1`, `5.1`, and `7.1` via `pan=...`, directly violating Section 5.4 ("Do not create fake surround by duplicating stereo").
8. **Unauthenticated `0.0.0.0` server with CORS `*` (`app.py:76, 515`)**  
   Always binds `0.0.0.0:8765` with unrestricted CORS and zero authentication/opt-in, allowing any LAN device to scan arbitrary local directories, modify settings, or reset projects. Violates Section 5.7 ("Local Wi-Fi preview is optional and must be clearly opt-in and secured").
9. **No GPU / VRAM job serializer (`app.py`, `core/ai_brain.py`, `core/storyboard_engine.py`)**  
   Concurrent FastAPI requests can launch Ollama (`qwen2.5vl:7b`), Whisper, and ComfyUI FLUX simultaneously on the 12 GB RTX 3060. Furthermore, `generate_storyboard_frame_image()` (`storyboard_engine.py:179-180`) unloads `llm_fast_model` and `llm_deep_model` but forgets to unload `vision_model`.
10. **Auto-deletion of dark/black shots without user review (`core/cutter_engine.py:84, 135-142`)**  
    `remove_blacks=True` silently deletes any shot with average luma `< 16` (risking dark night scenes and intentional black breaths) without presenting removed segments for user review.

### High-Severity Functional Defects

11. **Timeline render silently discards almost all editorial features (`core/ai_brain.py:310-385`)**  
    `speed`, `transition`, `silence_before_sec`, `v3_titles`, `audio_lead_sec`, and captions are never rendered. `export_fcp7_xml()` also drops `v3_titles`, `a2_bgm`, `silence_before_sec`, `speed`, and `markers`.
12. **Mixed silent/audio clips break FFmpeg `concat -c copy` (`core/ai_brain.py:345-384`)**  
    A clip without an audio stream produces a video-only segment; concatenating it with video+audio segments via `-f concat -c copy` corrupts timestamps/audio.
13. **LUFS mastering & channel mapping skipped whenever `a2_bgm` is empty (`core/ai_brain.py:386-408`)**  
    If no BGM layer is present, `master_audio_with_ducking_and_lufs()` is never called at all.
14. **1-pass `loudnorm` falsely labeled as 2-pass (`core/sound_engine.py:283, 331`)**  
    Only runs single-pass `loudnorm=I=...:TP=-1.5:LRA=9` without a measurement pass.
15. **Whisper reloads model on every clip & silently triggers online download (`core/ai_brain.py:124-126`, `app.py:301`)**  
    Re-instantiates `WhisperModel` inside the per-clip loop and falls back to `"medium"` (downloading from HuggingFace) if `whisper_model_dir` is missing.
16. **Vision scan extracts only one frame at `t=1.0s` (`core/ai_brain.py:74`)**  
    Fails on clips shorter than 1 second and misses action/motion elsewhere in the clip.
17. **Risers/downers looped indefinitely & zero tempo/pitch sync (`core/sound_engine.py:218`)**  
    Applies `-stream_loop -1` to all BGM layers including one-shot risers/downers, and never uses FFmpeg `rubberband` to conform tempo/pitch.
18. **Windows `.cube` LUT filter path escaping & pixel-format risk (`core/color_engine.py:164-170`)**  
    Escapes `:` to `\:` inside single quotes (`file='G\:/...'`), which breaks FFmpeg `lut3d` file lookup on Windows; also blends `yuv420p` `[orig]` with `lut3d` output without harmonizing pixel formats.
19. **Cancel tokens do not stop running FFmpeg/ComfyUI/Ollama processes & leak memory (`core/config.py:56-82`)**  
    `cancel_all_jobs()` only sets Python events checked between clips; an active subprocess continues until its 60–180 s timeout.
20. **Global `PROJECT_STATE` race condition (`app.py:336-338`)**  
    Releases `STATE_LOCK` before calling `render_timeline_versioned_take(state_ref)`, which mutates shared `PROJECT_STATE` concurrently.
21. **XSS / broken JS string escaping in `ui/app.js` (`ui/app.js:180, 284, 472, 660, 703`)**  
    Raw filenames, paths, and LLM text are interpolated into `innerHTML` and inline `onclick="..."` handlers (single quotes in filenames break `unlinkFolder()` and allow HTML injection).

### Medium-Severity Defects & Missing Safeguards

22. **Hardcoded green `FFmpeg 9.1` LED (`ui/index.html:23`)** — Never verifies FFmpeg presence or NVENC health.
23. **`Exact Obey` mode is not deterministic (`core/ai_brain.py:194-212`)** — Still calls Ollama at `temperature=0.45`, allowing clip reordering or hallucinated IDs.
24. **Unused color/audio parameters (`core/color_engine.py:130-161`, `core/sound_engine.py:276`)** — `highlights`, `shadows`, `skin_protect`, `enable_room_tone`, `beat_sync` are ignored; `halation` only injects `noise`.
25. **Cutter performance & missing manifest (`core/cutter_engine.py:21, 48, 146, 212`)** — Re-opens `cv2.VideoCapture` twice per shot, re-encodes audio to lossy 192k stereo AAC, exports no metadata manifest, and thumbnail names collide on identical 14-char prefixes.
26. **Storyboard PDF truncates text & drops shots > ~18 (`core/storyboard_engine.py:287-325`)** — Hard slices strings (`[:95]`) and breaks out of the DOP shot-list loop at `y < 20mm` without adding a new page.
27. **Silent autosave failure (`core/config.py:236-245`)** — Swallows all write/lock exceptions without surfacing a warning.
28. **Incomplete reset cleanup (`core/media_engine.py:456-464`)** — Deletes only `preview_*.mp4`, leaving orphaned `Take_*.mp4`, `bgm_preview_*.wav`, and stale thumbnails on disk.
29. **Incomplete state hydration & missing drag-and-drop (`ui/app.js:77-113`, `ui/index.html:392`)** — Deliver controls (`del-quality`, `del-lufs`, `del-channels`) are not hydrated on reload; all media intake requires pasting paths manually.

---

## 5. Gate 0 Recommendation

Do **not** patch v10 in place as a standalone FFmpeg mini-NLE. Instead:

1. Preserve the full product scope from the Master Build Prompt (`Karya's Studio` on top of DaVinci Resolve Studio 21.1, `Storyboard Studio`, and `Timeline Cutter`).
2. Establish isolated virtual environments (`env/requirements-*.txt` + `scripts/setup_envs.ps1`) so global Python 3.11 / NumPy 2.4.6 is never modified and DeepFilterNet (`numpy<2`) is cleanly isolated.
3. Run the read-only environment verifier (`scripts/verify_environment.py`) once DaVinci Resolve Studio 21.1 installation finishes.
4. Execute **Gate 1** (`gate1_resolve_proof/run_gate1_proof.py`) to validate real Resolve Studio 21.1 scripting API + FCP7 XML + OTIO round-trip before building Gate 2+.
