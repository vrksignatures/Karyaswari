# Gate 1 — DaVinci Resolve Studio 21.1 Round-Trip Proof Runbook

**Goal:** Prove frame-accurate media probing, 4-cut timeline interchange (including a checkerboarded J-cut audio overlap and timeline markers), source relinking, and audio channel mapping into **DaVinci Resolve Studio 21.1** on the target Windows 11 PC—without pretending any unsupported Resolve API exists.

---

## 1. Prerequisites on Your Windows 11 PC

1. **No new AI model downloads are needed.**
2. Finish installing and launching **DaVinci Resolve Studio 21.1** at least once so it initializes its project database and Developer Scripting directory.
3. *(Optional, for automated Python verification inside Resolve)* Enable local external scripting in Resolve Studio:
   - Open **DaVinci Resolve Studio** → **Preferences** (`Ctrl+,`) → **System** → **General**
   - Set **External scripting using** to **Local**
   - Click **Save** and restart DaVinci Resolve Studio.
   *(If you prefer not to enable external scripting yet, Gate 1 still runs cleanly and produces the FCP7 XML + OTIO files for manual import below.)*

---

## 2. Step A — Run Read-Only Environment Verification (Gate 0 Closure)

From PowerShell in the `Karyaswari` repository root (does **not** install or modify global Python packages):

```powershell
python scripts/verify_environment.py --test-nvenc --out gate1_output/env_report.json
```

This checks and reports:
- DaVinci Resolve Studio 21.1 install path, `fusionscript.dll`, `DaVinciResolveScript.py`, Workflow Integration Plugins folder, and live scripting handshake (if Resolve is open).
- FFmpeg 9.1 version, GPL flags, required filters (`rubberband`, `minterpolate`, `loudnorm`, `sidechaincompress`, `lut3d`), and an actual 1-second RTX 3060 `h264_nvenc` test encode.
- Ollama (`qwen2.5:7b`, `qwen2.5:14b`, `qwen2.5vl:7b`), ComfyUI Portable model filenames (catching `t5xxl-Q4_0.gguf` vs `t5xxl-Q4_K.gguf`), ComfyUI GGUF custom-node registration (if ComfyUI is running), Whisper model directory, Python/NumPy 2.4.6 DeepFilterNet compatibility, GPU VRAM, and disk space.

---

## 3. Step B — Create Isolated Core Environment (Optional Before Gate 1, Required for `.otio`)

If your global Python already has `opentimelineio` installed, Gate 1 can run directly in read-only mode; otherwise create the isolated `.venv_core` (leaves global Python untouched):

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup_envs.ps1 -CoreOnly
```

---

## 4. Step C — Run the Gate 1 Resolve Round-Trip Proof

### Option 1: Use your own tiny authorized sample video (recommended, e.g., 10–30 s clip)

```powershell
python -m gate1_resolve_proof.run_gate1_proof --sample "G:\Path\To\YourSample.mp4" --out-dir gate1_output --verify-resolve
```

### Option 2: Generate a tiny synthetic 12-second SMPTE test clip locally via FFmpeg (no external download)

```powershell
python -m gate1_resolve_proof.run_gate1_proof --generate-sample --fps 24 --channels 2 --out-dir gate1_output --verify-resolve
```

*(You can also test 23.976 fps with `--fps 23.976` or 5.1 surround channel mapping with `--channels 6`!)*

### What Gate 1 Produces in `gate1_output/`

| File | Purpose |
| --- | --- |
| `gate1_probe.json` | Exact `ffprobe` metadata (rational FPS, VFR check, source timecode, rotation, color tags, audio sample rate & channel layout) |
| `gate1_fcp7.xml` | Frame-accurate FCP7 XML (`xmeml` v5) with 4 cuts, checkerboarded J-cut audio on A1/A2, `<link>` pairs, NTSC-aware `<rate>`, source `<timecode>`, `<media>` characteristics, and timeline markers |
| `gate1_timeline.otio` | OpenTimelineIO timeline (same 4 cuts, V1 + Gap-aligned A1/A2 tracks, source `available_range`, markers, channel metadata) — written when `opentimelineio` is available |
| `gate1_limitations.json` | Explicit machine-readable list of metadata/effects that do and do not round-trip via FCP7 XML / OTIO |
| `gate1_proof_report.json` | Combined probe + export + Resolve Studio 21.1 automated verification result (or exact manual verification checklist) |

---

## 5. Manual Import Verification Steps in DaVinci Resolve Studio 21.1

If automated scripting is disabled or if you want to visually inspect the import yourself:

1. Open **DaVinci Resolve Studio 21.1** and create/open a clean test project (e.g. `Karya_Gate1_Proof`).
2. **Test FCP7 XML (`gate1_fcp7.xml`):**
   - Menu: **File → Import → Timeline...** (`Ctrl+Shift+I`)
   - Select `gate1_output\gate1_fcp7.xml`.
   - In the **Load XML** dialog:
     - Confirm **Timeline frame rate** matches `gate1_probe.json` (e.g., `24` or `23.976`).
     - Ensure **Automatically import source clips into media pool** is checked (or import the sample clip into the Media Pool first to test explicit relinking).
   - Click **OK** and verify on the **Edit** page:
     - [ ] Clip is **online** (no red "Media Offline" graphic).
     - [ ] Exactly **4 video cuts** appear on **V1** with clean edit points (no gaps or flash frames).
     - [ ] **Audio track A1 and A2** display the checkerboarded J-cut overlap on Cut #3 with **zero clip overwrite/truncation**.
     - [ ] **Audio channel mapping** in **Clip Attributes → Audio** matches the source clip (`Mono`, `Stereo`, or `5.1` — never fake upmixed).
     - [ ] **Timeline markers** appear at expected positions with Karya rationale notes.
     - [ ] Playback syncs cleanly (check burned-in frame counter / audio beep alignment if using `--generate-sample`).
3. **Test OpenTimelineIO (`gate1_timeline.otio`):**
   - Repeat **File → Import → Timeline...** selecting `gate1_output\gate1_timeline.otio`.
   - Compare frame accuracy, audio track alignment, markers, and relinking against the FCP7 XML import and note any Resolve 21.1 differences in `gate1_proof_report.json`.

---

## 6. Known Round-Trip Limitations (Candid Engineering Boundary)

| Feature | FCP7 XML (`xmeml` v5) | OpenTimelineIO (`.otio`) | Resolve Workflow Note |
| --- | --- | --- | --- |
| Hard cuts, in/out source ranges, source timecode, relinked file URLs | Supported (test NTSC rates) | Supported | Primary verified interchange layer |
| J-cut / L-cut audio overlaps | Supported when checkerboarded onto A1/A2 | Supported via Gap-padded A1/A2 tracks | Never place overlapping clips on one track |
| Timeline & clip markers with notes | Supported | Supported | Ideal for Karya AI edit rationale markers |
| Multichannel source audio counts (mono/stereo/5.1/7.1) | Source `<channelcount>` preserved; complex bus routing may require Resolve Clip Attributes / Fairlight verification | Stored in clip/track metadata; Resolve track-type auto-assignment varies by version | Always verify Fairlight track type after import |
| Variable Frame Rate (VFR) phone/screen recordings | **Can drift** | **Can drift** | `media_probe.py` flags VFR; conform to CFR before frame-accurate XML handoff |
| Resolve color grades, OpenFX, Magic Mask, Fairlight plugins, sidechain ducking | **Does NOT round-trip** | **Does NOT round-trip** | Apply color/Fairlight finishing natively in Resolve or hand off rendered/stem WAVs |
| Speed ramps / optical flow (`minterpolate`) | Basic constant speed partial; variable ramps unreliable across hosts | Linear time effects partial; Resolve import varies | Treat speed ramps as markers/suggestions to confirm in Resolve Retime Controls |
| Subtitles / captions | **Not native in FCP7 XML** | Not universally imported as Resolve subtitle tracks | Hand off separately as `.SRT` alongside the timeline |
