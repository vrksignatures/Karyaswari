"""Unit tests for scripts/verify_environment.py (Gate 0 read-only diagnostics)."""
from __future__ import annotations

from pathlib import Path

from scripts.verify_environment import check_comfyui, check_whisper_dir, run_all_checks


def test_comfyui_check_detects_t5xxl_q4_0_and_flags_v10_mismatch(tmp_path: Path):
    comfy_root = tmp_path / "ComfyUI_windows_portable"
    (comfy_root / "ComfyUI").mkdir(parents=True)
    (comfy_root / "ComfyUI" / "main.py").write_text("# stub", encoding="utf-8")

    models = comfy_root / "ComfyUI" / "models"
    (models / "unet").mkdir(parents=True)
    (models / "clip").mkdir(parents=True)
    (models / "vae").mkdir(parents=True)
    (models / "loras").mkdir(parents=True)
    (comfy_root / "ComfyUI" / "custom_nodes" / "ComfyUI-GGUF-main").mkdir(parents=True)

    (models / "unet" / "flux1-dev-Q5_0.gguf").write_bytes(b"0")
    (models / "unet" / "flux1-schnell-Q4_K_M.gguf").write_bytes(b"0")
    (models / "clip" / "clip_l.safetensors").write_bytes(b"0")
    (models / "clip" / "t5xxl-Q4_0.gguf").write_bytes(b"0")
    (models / "vae" / "ae.safetensors").write_bytes(b"0")
    (models / "loras" / "Storyboard_sketch--FLUX.safetensors").write_bytes(b"0")

    res = check_comfyui(comfy_dir=str(comfy_root), comfy_url="http://127.0.0.1:1")
    assert res["found_on_disk"] is True
    assert res["gguf_custom_node_folder"] is True
    assert res["models_found"]["clip"]["t5xxl-Q4_0.gguf"] is not None
    assert any("t5xxl-Q4_K.gguf" in w for w in res["warnings"])


def test_whisper_dir_check_offline(tmp_path: Path):
    wdir = tmp_path / "Whisper_Medium"
    wdir.mkdir()
    (wdir / "model.bin").write_bytes(b"0")
    (wdir / "config.json").write_text("{}", encoding="utf-8")

    res = check_whisper_dir(whisper_dir=str(wdir))
    assert res["found"] is True
    assert res["has_model_bin"] is True
    assert res["has_config_json"] is True


def test_run_all_checks_executes_read_only_cleanly():
    report = run_all_checks(
        test_nvenc=False,
        ollama_url="http://127.0.0.1:1",
        comfy_url="http://127.0.0.1:1",
    )
    assert "system_and_gpu" in report
    assert "python" in report
    assert "ffmpeg" in report
    assert "davinci_resolve" in report
    assert report["davinci_resolve"]["connected"] is False
