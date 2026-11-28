# Karya Creative Suite (`Karyaswari`)

Offline-first filmmaking and post-production suite built around **DaVinci Resolve Studio 21.1** as the authoritative editing, playback, color, and audio host, complemented by focused workspaces for **Karya's Studio**, **Storyboard Studio**, and **Timeline Cutter**.

## Current Gate Status

| Gate | Scope | Status |
| --- | --- | --- |
| **Gate 0** | Read-only audit of `Karyas_Studio_v10_Windows_Suite.zip`, licensing register, isolated venv specs, Windows environment verifier | **Audit & scripts ready** (target Windows 11 verification runs once Resolve Studio 21.1 finishes installing) |
| **Gate 1** | DaVinci Resolve Studio 21.1 media probe, FCP7 XML + OTIO 4-cut J-cut/multichannel round-trip proof & scripting API check | **Toolkit built & unit-tested** (live Resolve 21.1 verification pending installation) |
| **Gate 2** | Karya's Studio editing workflow core + serialized 12 GB VRAM scheduler | Planned |
| **Gate 3** | Sound design pool, surgical song editing, isolated Demucs/DeepFilterNet, color guidance | Planned |
| **Gate 4** | Storyboard Studio (FLUX GGUF + Indian context) & Timeline Cutter (reviewable black-frame policy) | Planned |
| **Gate 5** | Licensing clearance, clean-machine offline verification, signed Windows installer | Planned |

## Key Documentation

- [Gate 0 — Read-Only Audit of `Karyas_Studio_v10_Windows_Suite.zip`](docs/GATE_0_AUDIT.md)
- [Master Feature Status Matrix](docs/FEATURE_STATUS_MATRIX.md)
- [Component & Licensing Inventory (Section 9)](docs/LICENSING_INVENTORY.md)
- [Gate 1 — DaVinci Resolve Studio 21.1 Round-Trip Proof Runbook](docs/GATE_1_RESOLVE_RUNBOOK.md)
- [Visible On-Screen Auto-Editor Choreography Spec](docs/VISIBLE_AUTOMATION_SPEC.md)
- [Always-on-Top Floating Widget, Two-Tier Zero-Copy Linker & Autonomous Director Spec](docs/AUTONOMOUS_LINKING_AND_DOCK_SPEC.md)
- [6-Stage Specialized Offline Pipeline Spec (12 GB VRAM Serialized)](docs/SPECIALIZED_PIPELINE_SPEC.md)

## Quick Start on Windows 11 (After DaVinci Resolve Studio 21.1 Installs)

1. **Run read-only environment verification** (modifies nothing):
   ```powershell
   python scripts/verify_environment.py --test-nvenc --out gate1_output/env_report.json
   ```
2. **Create isolated core virtual environment** (leaves global Python 3.11 / NumPy 2.4.6 untouched):
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/setup_envs.ps1 -CoreOnly
   ```
3. **Run the Gate 1 DaVinci Resolve Studio 21.1 round-trip proof**:
   ```powershell
   .venv_core\Scripts\python.exe -m gate1_resolve_proof.run_gate1_proof --sample "G:\Path\To\TinySample.mp4" --out-dir gate1_output --verify-resolve
   ```
   *(Or pass `--generate-sample --fps 24 --channels 2` to generate a local 12-second SMPTE test clip via FFmpeg with zero downloads.)*
4. **Launch Karya's Always-on-Top Floating Desktop Widget + Live Companion Studio** (sits beside File Explorer for Permanent/Temporary zero-copy linking + 30s/1m/2m Autonomous Editing):
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/launch_floating_dock.ps1
   ```
