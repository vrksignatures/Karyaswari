#!/usr/bin/env python3
"""
Karya Creative Suite — Gate 0 Read-Only Environment & Stack Verifier.

Strictly read-only:
  - Never modifies global Python packages, system settings, GPU clocks/voltage, or user media.
  - Verifies every item in Master Build Prompt Section 4 and separates CONFIRMED vs UNVERIFIED facts.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from gate1_resolve_proof.resolve_bridge import connect_resolve, discover_resolve_installation


EXPECTED_OLLAMA_MODELS = ["qwen2.5:7b", "qwen2.5:14b", "qwen2.5vl:7b"]
EXPECTED_FFMPEG_FILTERS = ["rubberband", "minterpolate", "loudnorm", "sidechaincompress", "lut3d"]
EXPECTED_COMFY_MODELS = {
    "unet": ["flux1-dev-Q5_0.gguf", "flux1-schnell-Q4_K_M.gguf"],
    "clip": ["clip_l.safetensors", "t5xxl-Q4_0.gguf"],
    "vae": ["ae.safetensors"],
    "loras": ["Storyboard_sketch--FLUX.safetensors"],
}
CORE_PYTHON_MODULES = [
    ("fastapi", "FastAPI"),
    ("uvicorn", "Uvicorn"),
    ("webview", "pywebview"),
    ("cv2", "OpenCV"),
    ("scenedetect", "PySceneDetect"),
    ("faster_whisper", "faster-whisper"),
    ("librosa", "librosa"),
    ("soundfile", "soundfile"),
    ("pedalboard", "Pedalboard (GPLv3 — review license)"),
    ("opentimelineio", "OpenTimelineIO"),
    ("reportlab", "ReportLab"),
    ("PIL", "Pillow"),
    ("requests", "Requests"),
    ("demucs", "Demucs"),
    ("df", "DeepFilterNet"),
]


def _http_get_json(url: str, timeout: float = 2.0) -> Optional[Dict[str, Any]]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None
    return None


def check_system_and_gpu() -> Dict[str, Any]:
    disk = shutil.disk_usage(str(REPO_ROOT))
    gpu_info: Dict[str, Any] = {"detected": False, "devices": [], "error": None}
    nvsmi = shutil.which("nvidia-smi")
    if nvsmi:
        try:
            proc = subprocess.run(
                [
                    nvsmi,
                    "--query-gpu=name,memory.total,memory.free,driver_version",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                text=True,
                timeout=8,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                gpu_info["detected"] = True
                for line in proc.stdout.strip().splitlines():
                    parts = [p.strip() for p in line.split(",")]
                    if len(parts) >= 4:
                        gpu_info["devices"].append({
                            "name": parts[0],
                            "vram_total_mb": int(parts[1]),
                            "vram_free_mb": int(parts[2]),
                            "driver_version": parts[3],
                        })
            else:
                gpu_info["error"] = proc.stderr.strip() or "nvidia-smi returned empty output"
        except Exception as exc:
            gpu_info["error"] = str(exc)
    else:
        gpu_info["error"] = "nvidia-smi not found on PATH"

    return {
        "os": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "cpu_logical_cores": os.cpu_count(),
        "repo_drive_free_gb": round(disk.free / (1024 ** 3), 2),
        "repo_drive_total_gb": round(disk.total / (1024 ** 3), 2),
        "gpu": gpu_info,
    }


def check_python_and_conflicts() -> Dict[str, Any]:
    modules: Dict[str, Any] = {}
    for mod_name, label in CORE_PYTHON_MODULES:
        spec = importlib.util.find_spec(mod_name)
        modules[mod_name] = {"label": label, "spec_found": spec is not None}

    numpy_version = None
    deepfilternet_numpy_conflict = False
    if importlib.util.find_spec("numpy") is not None:
        try:
            import numpy as np  # type: ignore

            numpy_version = getattr(np, "__version__", None)
            if numpy_version and int(numpy_version.split(".")[0]) >= 2:
                deepfilternet_numpy_conflict = True
        except Exception as exc:
            numpy_version = f"import_error: {exc}"

    warnings = []
    if deepfilternet_numpy_conflict:
        warnings.append(
            f"Active Python has NumPy {numpy_version} (>=2.0). DeepFilterNet typically requires numpy<2.0; "
            "run DeepFilterNet exclusively inside isolated .venv_deepfilternet (env/requirements-deepfilternet.txt)."
        )
    if modules["pedalboard"]["spec_found"]:
        warnings.append(
            "Pedalboard is discoverable in this environment. Remember Section 9: Pedalboard is GPLv3 and requires licensing review before proprietary distribution."
        )

    return {
        "executable": sys.executable,
        "version": platform.python_version(),
        "architecture": platform.architecture()[0],
        "in_virtualenv": sys.prefix != sys.base_prefix,
        "numpy_version": numpy_version,
        "deepfilternet_numpy_conflict": deepfilternet_numpy_conflict,
        "modules": modules,
        "warnings": warnings,
    }


def check_ffmpeg(test_nvenc: bool = False) -> Dict[str, Any]:
    ffmpeg_exe = shutil.which("ffmpeg")
    ffprobe_exe = shutil.which("ffprobe")
    out: Dict[str, Any] = {
        "ffmpeg_path": ffmpeg_exe,
        "ffprobe_path": ffprobe_exe,
        "version_line": None,
        "gpl_enabled": None,
        "filters": {},
        "nvenc_listed": False,
        "nvenc_live_test": "not_run",
        "warnings": [],
    }
    if not ffmpeg_exe:
        out["warnings"].append("ffmpeg not found on PATH.")
        return out

    try:
        v = subprocess.run([ffmpeg_exe, "-version"], capture_output=True, text=True, timeout=10)
        lines = v.stdout.splitlines()
        out["version_line"] = lines[0] if lines else ""
        out["gpl_enabled"] = "--enable-gpl" in v.stdout
        if out["gpl_enabled"]:
            out["warnings"].append("FFmpeg build includes --enable-gpl (review GPL obligations before bundling in Gate 5).")
    except Exception as exc:
        out["warnings"].append(f"ffmpeg -version failed: {exc}")

    try:
        flt = subprocess.run([ffmpeg_exe, "-hide_banner", "-filters"], capture_output=True, text=True, timeout=10)
        for fname in EXPECTED_FFMPEG_FILTERS:
            out["filters"][fname] = f" {fname} " in flt.stdout
    except Exception as exc:
        out["warnings"].append(f"ffmpeg -filters failed: {exc}")

    try:
        enc = subprocess.run([ffmpeg_exe, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=10)
        out["nvenc_listed"] = "h264_nvenc" in enc.stdout
    except Exception:
        pass

    if test_nvenc and out["nvenc_listed"]:
        try:
            proc = subprocess.run(
                [
                    ffmpeg_exe, "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "testsrc=duration=1:size=1280x720:rate=24",
                    "-c:v", "h264_nvenc", "-f", "null", "-",
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )
            if proc.returncode == 0:
                out["nvenc_live_test"] = "passed"
            else:
                out["nvenc_live_test"] = f"failed: {proc.stderr.strip()[:220]}"
        except Exception as exc:
            out["nvenc_live_test"] = f"error: {exc}"

    return out


def check_ollama(ollama_url: str = "http://127.0.0.1:11434") -> Dict[str, Any]:
    tags = _http_get_json(f"{ollama_url.rstrip('/')}/api/tags", timeout=2.5)
    if not tags:
        return {
            "online": False,
            "url": ollama_url,
            "installed_models": [],
            "expected_present": {m: False for m in EXPECTED_OLLAMA_MODELS},
            "note": "Ollama service unreachable; start Ollama locally to verify models.",
        }
    installed = [m.get("name", "") for m in tags.get("models") or []]
    return {
        "online": True,
        "url": ollama_url,
        "installed_models": installed,
        "expected_present": {m: (m in installed) for m in EXPECTED_OLLAMA_MODELS},
    }


def check_comfyui(comfy_dir: Optional[str] = None, comfy_url: str = "http://127.0.0.1:8188") -> Dict[str, Any]:
    candidates: List[Path] = []
    if comfy_dir:
        candidates.append(Path(comfy_dir))
    home = Path.home()
    candidates.extend([
        home / "Downloads" / "Compressed" / "ComfyUI_windows_portable_nvidia" / "ComfyUI_windows_portable",
        home / "Downloads" / "ComfyUI_windows_portable",
        Path("G:/ComfyUI_windows_portable"),
        Path("F:/ComfyUI_windows_portable"),
        Path("D:/ComfyUI_windows_portable"),
        Path("C:/ComfyUI_windows_portable"),
    ])
    found_dir = next((c for c in candidates if (c / "ComfyUI" / "main.py").exists() or (c / "models").exists()), None)

    result: Dict[str, Any] = {
        "comfy_dir": str(found_dir) if found_dir else None,
        "found_on_disk": found_dir is not None,
        "models_found": {},
        "gguf_custom_node_folder": False,
        "server_online": False,
        "gguf_nodes_loaded": {},
        "warnings": [],
    }

    if found_dir:
        models_root = (found_dir / "ComfyUI" / "models") if (found_dir / "ComfyUI" / "models").exists() else (found_dir / "models")
        custom_nodes_root = (found_dir / "ComfyUI" / "custom_nodes") if (found_dir / "ComfyUI" / "custom_nodes").exists() else (found_dir / "custom_nodes")

        search_dirs = {
            "unet": [models_root / "unet", models_root / "diffusion_models"],
            "clip": [models_root / "clip", models_root / "text_encoders"],
            "vae": [models_root / "vae"],
            "loras": [models_root / "loras"],
        }
        for group, expected_files in EXPECTED_COMFY_MODELS.items():
            group_hits = {}
            for fname in expected_files:
                hit = next((str(d / fname) for d in search_dirs[group] if (d / fname).exists()), None)
                group_hits[fname] = hit
            result["models_found"][group] = group_hits

        # Explicitly flag v10's t5xxl-Q4_K vs t5xxl-Q4_0 mismatch
        if result["models_found"].get("clip", {}).get("t5xxl-Q4_0.gguf"):
            result["warnings"].append(
                "Confirmed t5xxl-Q4_0.gguf on disk (note: audited v10 prototype erroneously defaulted to t5xxl-Q4_K.gguf)."
            )

        if custom_nodes_root.exists():
            gguf_dirs = [p.name for p in custom_nodes_root.iterdir() if p.is_dir() and "gguf" in p.name.lower()]
            result["gguf_custom_node_folder"] = bool(gguf_dirs)
            result["gguf_custom_node_names"] = gguf_dirs

    stats = _http_get_json(f"{comfy_url.rstrip('/')}/system_stats", timeout=2.0)
    if stats:
        result["server_online"] = True
        obj_info = _http_get_json(f"{comfy_url.rstrip('/')}/object_info", timeout=4.0) or {}
        for node_cls in ("UnetLoaderGGUF", "DualCLIPLoaderGGUF", "EmptySD3LatentImage", "FluxGuidance", "LoraLoaderModelOnly"):
            result["gguf_nodes_loaded"][node_cls] = node_cls in obj_info
    else:
        result["warnings"].append("ComfyUI HTTP server is not running; start ComfyUI to verify GGUF custom nodes actually load.")

    return result


def check_whisper_dir(whisper_dir: Optional[str] = None) -> Dict[str, Any]:
    candidates: List[Path] = []
    if whisper_dir:
        candidates.append(Path(whisper_dir))
    candidates.extend([
        Path("G:/Studio_Assets/Whisper_Medium"),
        Path("F:/Studio_Assets/Whisper_Medium"),
        Path("D:/Studio_Assets/Whisper_Medium"),
        Path("C:/Studio_Assets/Whisper_Medium"),
        Path.home() / "Studio_Assets" / "Whisper_Medium",
    ])
    found = next((c for c in candidates if (c / "model.bin").exists()), None)
    if not found:
        return {
            "found": False,
            "path": None,
            "files": [],
            "note": "Local CTranslate2 Whisper directory (containing model.bin) not auto-detected. Pass --whisper-dir.",
        }
    files = sorted(p.name for p in found.iterdir() if p.is_file())
    return {
        "found": True,
        "path": str(found),
        "has_model_bin": (found / "model.bin").exists(),
        "has_config_json": (found / "config.json").exists(),
        "files": files,
    }


def run_all_checks(
    test_nvenc: bool = False,
    ollama_url: str = "http://127.0.0.1:11434",
    comfy_dir: Optional[str] = None,
    comfy_url: str = "http://127.0.0.1:8188",
    whisper_dir: Optional[str] = None,
) -> Dict[str, Any]:
    resolve_disc = discover_resolve_installation()
    resolve_conn = connect_resolve(resolve_disc)
    resolve_conn.pop("_resolve_obj", None)

    return {
        "read_only_guarantee": "No global packages, system settings, GPU clocks, or user media were modified.",
        "system_and_gpu": check_system_and_gpu(),
        "python": check_python_and_conflicts(),
        "ffmpeg": check_ffmpeg(test_nvenc=test_nvenc),
        "ollama": check_ollama(ollama_url=ollama_url),
        "comfyui": check_comfyui(comfy_dir=comfy_dir, comfy_url=comfy_url),
        "whisper": check_whisper_dir(whisper_dir=whisper_dir),
        "davinci_resolve": resolve_conn,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Karya Gate 0 — Read-Only Environment & Stack Verifier")
    parser.add_argument("--test-nvenc", action="store_true", help="Run a 1-second synthetic null FFmpeg h264_nvenc encode test.")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--comfy-dir", default=None, help="Path to ComfyUI_windows_portable folder.")
    parser.add_argument("--comfy-url", default="http://127.0.0.1:8188")
    parser.add_argument("--whisper-dir", default=None, help="Path to local faster-whisper model folder.")
    parser.add_argument("--out", default="", help="Optional JSON output report path.")
    args = parser.parse_args(argv)

    report = run_all_checks(
        test_nvenc=args.test_nvenc,
        ollama_url=args.ollama_url,
        comfy_dir=args.comfy_dir,
        comfy_url=args.comfy_url,
        whisper_dir=args.whisper_dir,
    )

    text = json.dumps(report, indent=2)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text, encoding="utf-8")
        print(f"Environment report written to: {out_p.resolve()}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
