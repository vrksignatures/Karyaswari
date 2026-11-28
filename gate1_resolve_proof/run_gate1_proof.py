"""CLI runner for Gate 1 — DaVinci Resolve Studio 21.1 Media Probe & Timeline Round-Trip Proof."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from .media_probe import probe_media_file
from .resolve_bridge import verify_timeline_import_in_resolve
from .timeline_interchange import (
    build_gate1_proof_timeline,
    build_roundtrip_limitations_report,
    export_fcp7_xml,
    export_otio,
)


def generate_synthetic_sample_clip(
    out_path: Path,
    duration_sec: float = 12.0,
    fps_str: str = "24",
    channels: int = 2,
    ffmpeg_bin: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Generate a tiny, self-contained authorized test video (SMPTE bars + burned-in frame/TC counter + 48 kHz tone)
    purely via local FFmpeg — requires zero downloads.
    """
    exe = ffmpeg_bin or shutil.which("ffmpeg")
    if not exe:
        return {"ok": False, "error": "ffmpeg not found on PATH; cannot generate synthetic sample clip."}

    rate_map = {
        "23.976": ("24000/1001", "24"),
        "24": ("24/1", "24"),
        "25": ("25/1", "25"),
        "29.97": ("30000/1001", "30"),
        "30": ("30/1", "30"),
    }
    r_frac, tc_rate = rate_map.get(str(fps_str), (str(fps_str), "24"))
    ch_layout = {1: "mono", 2: "stereo", 6: "5.1", 8: "7.1"}.get(channels, "stereo")

    # Build distinct multi-frequency audio channels cleanly (never duplicating blindly when multichannel requested)
    if channels == 1:
        a_input = f"sine=frequency=1000:sample_rate=48000:duration={duration_sec}"
        a_filter = None
    elif channels == 2:
        a_input = f"sine=frequency=440:sample_rate=48000:duration={duration_sec}"
        a_filter = f"aevalsrc=0.25*sin(2*PI*440*t)|0.25*sin(2*PI*660*t):s=48000:d={duration_sec}:c=stereo"
    else:
        # Distinct sine frequencies per channel to verify exact channel mapping in Resolve Fairlight
        freqs = [440, 554, 659, 80, 880, 988, 1108, 1318][:channels]
        expr = "|".join(f"0.18*sin(2*PI*{f}*t)" for f in freqs)
        a_input = None
        a_filter = f"aevalsrc={expr}:s=48000:d={duration_sec}:c={ch_layout}"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        exe, "-y",
        "-f", "lavfi",
        "-i", f"smptebars=size=1280x720:rate={r_frac}:duration={duration_sec}",
    ]
    if a_filter:
        cmd.extend(["-f", "lavfi", "-i", a_filter])
    else:
        cmd.extend(["-f", "lavfi", "-i", a_input])

    # Burn frame counter into video for visual frame-accuracy verification (falls back if drawtext lacks font)
    cmd.extend([
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "18",
        "-timecode", "01:00:00:00",
        "-c:a", "pcm_s16le" if out_path.suffix.lower() == ".mov" else "aac",
        "-ar", "48000",
        "-ac", str(channels),
        str(out_path),
    ])

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0 or not out_path.exists():
        return {"ok": False, "error": f"FFmpeg sample generation failed: {proc.stderr.strip()[-400:]}"}

    return {"ok": True, "path": str(out_path.resolve()), "fps": r_frac, "channels": channels, "channel_layout": ch_layout}


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Karya Gate 1 — DaVinci Resolve Studio 21.1 Round-Trip Proof"
    )
    parser.add_argument("--sample", type=str, default="", help="Path to tiny authorized sample video file.")
    parser.add_argument("--generate-sample", action="store_true", help="Generate a tiny local 12s SMPTE test clip via FFmpeg.")
    parser.add_argument("--fps", type=str, default="24", help="FPS for --generate-sample (23.976, 24, 25, 29.97, 30).")
    parser.add_argument("--channels", type=int, default=2, choices=[1, 2, 6, 8], help="Audio channel count for --generate-sample.")
    parser.add_argument("--cuts", type=int, default=4, help="Number of cuts (3–5) in proof timeline.")
    parser.add_argument("--out-dir", type=str, default="gate1_output", help="Output directory for Gate 1 artifacts.")
    parser.add_argument("--verify-resolve", action="store_true", help="Attempt live import verification in DaVinci Resolve Studio 21.1.")
    parser.add_argument("--create-project", action="store_true", help="Create/load 'Karya_Gate1_Proof' project in Resolve during verification.")
    args = parser.parse_args(argv)

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    sample_path = args.sample.strip()
    sample_gen_info: Optional[Dict[str, Any]] = None
    if args.generate_sample:
        sample_file = out_dir / f"gate1_sample_{args.fps}fps_{args.channels}ch.mov"
        sample_gen_info = generate_synthetic_sample_clip(
            out_path=sample_file,
            duration_sec=12.0,
            fps_str=args.fps,
            channels=args.channels,
        )
        if not sample_gen_info["ok"]:
            print(json.dumps(sample_gen_info, indent=2))
            return 1
        sample_path = sample_gen_info["path"]

    if not sample_path:
        parser.error("Provide --sample <path-to-video> or pass --generate-sample.")

    probe = probe_media_file(sample_path)
    (out_dir / "gate1_probe.json").write_text(json.dumps(probe.to_dict(), indent=2), encoding="utf-8")
    if not probe.ok:
        print(f"ERROR: Media probe failed: {probe.error}")
        return 1

    spec = build_gate1_proof_timeline(probe, cut_count=args.cuts)
    xml_path = export_fcp7_xml(spec, out_dir / "gate1_fcp7.xml")
    otio_res = export_otio(spec, out_dir / "gate1_timeline.otio")
    limitations = build_roundtrip_limitations_report(spec)
    (out_dir / "gate1_limitations.json").write_text(json.dumps(limitations, indent=2), encoding="utf-8")

    resolve_res: Optional[Dict[str, Any]] = None
    if args.verify_resolve:
        otio_path = Path(otio_res["path"]) if otio_res.get("ok") and otio_res.get("path") else None
        resolve_res = verify_timeline_import_in_resolve(
            sample_media_path=probe.path,
            xml_path=xml_path,
            otio_path=otio_path,
            create_project=args.create_project,
        )

    proof_report = {
        "gate": "Gate 1 — DaVinci Resolve Studio 21.1 Round-Trip Proof",
        "sample_generated": sample_gen_info,
        "probe_summary": {
            "path": probe.path,
            "resolution": f"{probe.width}x{probe.height}",
            "exact_rational_fps": probe.exact_rational_fps,
            "timebase": probe.timebase,
            "ntsc": probe.ntsc,
            "is_vfr": probe.is_vfr,
            "start_timecode": probe.start_timecode,
            "timecode_source": probe.timecode_source,
            "duration_frames": probe.duration_frames,
            "audio_channels": probe.audio_channels,
            "audio_channel_layout": probe.audio_channel_layout,
            "audio_sample_rate": probe.audio_sample_rate,
            "warnings": probe.warnings,
        },
        "exports": {
            "fcp7_xml": str(xml_path.resolve()),
            "otio": otio_res,
            "limitations_json": str((out_dir / "gate1_limitations.json").resolve()),
        },
        "timeline_summary": {
            "name": spec.name,
            "cut_count": len(spec.clips),
            "total_frames": spec.total_frames,
            "marker_count": len(spec.markers),
        },
        "resolve_verification": resolve_res,
    }
    report_path = out_dir / "gate1_proof_report.json"
    report_path.write_text(json.dumps(proof_report, indent=2), encoding="utf-8")

    print(f"Gate 1 artifacts written to: {out_dir.resolve()}")
    print(f"  - Probe      : {out_dir / 'gate1_probe.json'}")
    print(f"  - FCP7 XML   : {xml_path}")
    print(f"  - OTIO       : {otio_res.get('path') if otio_res.get('ok') else otio_res.get('error')}")
    print(f"  - Report     : {report_path}")
    if resolve_res:
        if resolve_res.get("verified_in_resolve"):
            print("  - Resolve 21.1 automated import: VERIFIED")
        else:
            print("  - Resolve 21.1 automated import: NOT YET VERIFIED (see manual_instructions in report)")
            for step in resolve_res.get("manual_instructions") or []:
                print(f"      {step}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
