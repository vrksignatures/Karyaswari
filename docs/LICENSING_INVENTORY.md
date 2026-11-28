# Karya Creative Suite — Component & Licensing Inventory (Section 9)

**Status:** Initial Gate 0 inventory — **not legal advice**. Before any commercial sale, public distribution, or bundled installer release (Gate 5), every flagged item below must undergo formal licensing/legal review against exact installed versions and model weights.

---

## 1. Host & External Tools (Never Bundled or Redistributed Without License)

| Component | Expected Deployment | License / EULA Concern | Distribution Policy for Karya |
| --- | --- | --- | --- |
| **DaVinci Resolve Studio 21.1** | User-installed & licensed separately (host for Karya's Studio & Timeline Cutter) | Proprietary Blackmagic Design EULA | **Never bundle.** Karya connects via Resolve's documented scripting/interchange interfaces only. |
| **Krita 5.3+** | User-installed separately from `krita.org` (separate host for Storyboard Studio, decoupled from Resolve) | **GPLv3** (open-source; PyQt/Krita Python Docker plugins load in-process inside Krita) | **Never bundle Krita inside a proprietary installer.** Any thin Krita Python bridge plugin that runs inside Krita must be distributed under a GPLv3-compatible license and communicate strictly over localhost HTTP with the separate Karya Storyboard service (which drives local ComfyUI/Ollama/`faster-whisper`/ReportLab). |
| **User-purchased SFX / Music / LUTs / Transitions** (e.g., Cinetools packs) | Zero-copy user-linked folders | Commercial sample-pack EULAs forbid redistribution | **Never copy or bundle.** Store path references and metadata indices only. |

---

## 2. High-Attention Open-Source & AI Model Components

| Component | Role in Karya | Known Licensing Concern | Action Required Before Commercial Release (Gate 5) |
| --- | --- | --- | --- |
| **FFmpeg 9.1 Full Build** (currently on user's PATH) | Media probing, frame extraction, proxy/audio/video processing (`rubberband`, `loudnorm`, `sidechaincompress`, `lut3d`, `minterpolate`, NVENC) | Confirmed build enables **GPL** components (and possibly non-free codecs depending on exact flags). Bundling a GPL FFmpeg binary requires GPL compliance (source offer, notices, compatible distribution terms). | Decide between: (a) keeping FFmpeg as a user-installed external dependency, or (b) shipping a custom-built **LGPL-only** FFmpeg build (checking `rubberband` GPL status too!) with full attribution/source-offer compliance. Verify exact `ffmpeg -buildconf` output via `verify_environment.py`. |
| **Spotify `pedalboard`** | Optional audio mastering FX in v10 (`sound_engine.py`) | Reported **GPLv3**. Importing a GPLv3 Python library in-process inside a proprietary commercial app creates strong copyleft obligations. | **Removed from `env/requirements-core.txt`** and quarantined to `env/requirements-audio-fx-optional.txt`. Before Gate 5, either replace with permissive DSP / FFmpeg LGPL filters / Resolve Fairlight processing, or obtain legal review on strict out-of-process / licensing boundaries. |
| **FLUX.1-dev (`flux1-dev-Q5_0.gguf`)** | Storyboard Final Quality image generation | **Non-commercial license** by default (FLUX.1 [dev] Non-Commercial License from Black Forest Labs; commercial use requires a separate commercial license). Local GGUF quantization does **not** remove model license terms. | Do not bundle weights; verify commercial license terms with Black Forest Labs (or default commercial deployments to an appropriately licensed model) before selling/distributing. |
| **FLUX.1-schnell (`flux1-schnell-Q4_K_M.gguf`)** | Storyboard Fast Draft image generation | Upstream FLUX.1 [schnell] is Apache-2.0, **but** verify exact provenance/terms of the specific GGUF quant file, `t5xxl-Q4_0.gguf`, `clip_l.safetensors`, `ae.safetensors`, and `Storyboard_sketch--FLUX.safetensors` LoRA! | Record exact HuggingFace/Civitai source & license of every model and LoRA file (especially `Storyboard_sketch--FLUX.safetensors`, which may have creator-specific commercial restrictions). |
| **Demucs** | Music stem separation (isolated worker) | Code is MIT, **but** verify exact pretrained model checkpoint weights and training/usage notices for the specific Demucs v4 (`htdemucs`) weights used. | Document exact checkpoint name & license; run in isolated `.venv_demucs` worker process; do not bundle weights without verifying terms. |
| **DeepFilterNet** | Speech denoising (isolated worker) | Dual-licensed MIT / Apache-2.0 (verify exact version and pretrained weights). Also requires `numpy < 2` (incompatible with global NumPy 2.4.6). | Run exclusively in isolated `.venv_deepfilternet` worker process. |
| **faster-whisper / CTranslate2 / Whisper weights** | Local Hindi/Hinglish/English transcription | `faster-whisper` & `CTranslate2` & OpenAI Whisper weights are MIT (verify exact converted CTranslate2 model repo attribution). | Verify exact local model folder provenance (`Whisper_Medium`); retain MIT notices. |
| **Ollama & Qwen2.5 / Qwen2.5-VL models** | Local text + vision LLM inference | Ollama is MIT; Qwen2.5 7B/14B and Qwen2.5-VL 7B are Apache-2.0 (verify exact model card for `qwen2.5vl:7b` vs Qwen Research License variants!). | Confirm exact license for every pulled Ollama tag (`ollama show <model> --license`). Never bundle weights without attribution. |
| **ComfyUI & `ComfyUI-GGUF`** | Local image-generation backend | ComfyUI is **GPLv3**; `ComfyUI-GGUF` is **Apache-2.0** (uses `gguf`). | Treat ComfyUI as an external user-installed service communicated with strictly over local HTTP API (`127.0.0.1:8188`), not linked/embedded into Karya. Verify legal boundary before bundling. |

---

## 3. Core Python Packages (Isolated Core Environment)

| Package | Typical License | Notes |
| --- | --- | --- |
| `fastapi`, `pydantic`, `uvicorn` | MIT / BSD-3-Clause | Permissive; include license notices in Gate 5. |
| `opentimelineio` | Apache-2.0 | Permissive; ideal for Resolve/NLE timeline interchange. |
| `scenedetect` (PySceneDetect) | BSD-3-Clause | Permissive; verify OpenCV backend license. |
| `opencv-python` | Apache-2.0 (wrapper) / BSD (OpenCV) | Check headless vs GUI wheel and third-party codec builds inside bundled FFmpeg in OpenCV wheels! |
| `librosa`, `soundfile` | ISC / BSD-3-Clause | `soundfile` bundles `libsndfile` (LGPL-2.1) — preserve LGPL notices / dynamic linking terms. |
| `reportlab` | BSD | Permissive; include notice. |
| `Pillow` | HPND / MIT-CMU | Permissive; include notice. |
| `requests` | Apache-2.0 | Permissive; include notice. |
| `pywebview` | BSD-3-Clause | Permissive; uses Windows WebView2 runtime on Windows 11. |

---

## 4. Gate 5 Release Pre-Flight Rule

No commercial or external installer may be produced until:
1. Every runtime binary and model weight has an entry with exact version, SHA-256, and verified license text.
2. GPL/non-commercial items (`FFmpeg GPL build`, `Krita 5.3+ GPLv3` + thin Krita bridge plugin boundary, `Pedalboard GPLv3`, `ComfyUI GPLv3`, `FLUX.1-dev`, `Storyboard_sketch--FLUX` LoRA) have documented compliance or approved replacements.
3. All third-party notices are generated into a `THIRD_PARTY_LICENSES.txt` shipped alongside the build.
