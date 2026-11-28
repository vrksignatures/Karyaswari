"""Accurate FFprobe-based media inspection preserving frame rate, timecode, orientation, and audio channel layout."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# Standard cinema & broadcast rates mapped to (nominal_timebase, ntsc_flag, exact_fraction)
_STANDARD_RATES: List[Tuple[int, bool, Fraction]] = [
    (24, True, Fraction(24000, 1001)),
    (24, False, Fraction(24, 1)),
    (25, False, Fraction(25, 1)),
    (30, True, Fraction(30000, 1001)),
    (30, False, Fraction(30, 1)),
    (48, False, Fraction(48, 1)),
    (50, False, Fraction(50, 1)),
    (60, True, Fraction(60000, 1001)),
    (60, False, Fraction(60, 1)),
]

_DEFAULT_CHANNEL_LAYOUTS: Dict[int, str] = {
    1: "mono",
    2: "stereo",
    3: "2.1",
    4: "quad",
    6: "5.1",
    8: "7.1",
}


def parse_rational(rate_str: Optional[str]) -> Optional[Fraction]:
    """Parse an ffprobe rational string like '24000/1001' or '25/1' safely."""
    if not rate_str:
        return None
    text = str(rate_str).strip()
    if not text or text in ("0/0", "N/A"):
        return None
    try:
        if "/" in text:
            num_s, den_s = text.split("/", 1)
            num, den = int(num_s), int(den_s)
            if den <= 0 or num <= 0:
                return None
            return Fraction(num, den)
        val = float(text)
        if val <= 0:
            return None
        return Fraction(val).limit_denominator(10000)
    except Exception:
        return None


def classify_frame_rate(
    r_frame_rate: Optional[str],
    avg_frame_rate: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Determine exact rational FPS, FCP7 nominal integer timebase, NTSC flag, and VFR status.

    Examples:
      '24000/1001' -> timebase=24, ntsc=True, exact_fps=23.976024
      '24/1'       -> timebase=24, ntsc=False, exact_fps=24.0
      '30000/1001' -> timebase=30, ntsc=True, exact_fps=29.970030
    """
    r_frac = parse_rational(r_frame_rate)
    avg_frac = parse_rational(avg_frame_rate)

    # Prefer avg_frame_rate when r_frame_rate is absurdly high (common in MP4 timebase headers)
    chosen = r_frac or avg_frac or Fraction(24, 1)
    if r_frac and avg_frac and float(r_frac) > 240.0 and 1.0 <= float(avg_frac) <= 240.0:
        chosen = avg_frac

    is_vfr = False
    if r_frac and avg_frac and float(r_frac) <= 240.0 and float(avg_frac) <= 240.0:
        rel_diff = abs(float(r_frac) - float(avg_frac)) / max(float(avg_frac), 1e-6)
        if rel_diff > 0.015:
            is_vfr = True
            # For VFR footage, avg_frame_rate reflects actual average cadence
            chosen = avg_frac

    # Snap to nearest standard cinema/broadcast rational (tight tolerance so 24.0 never aliases 23.976)
    chosen_f = float(chosen)
    timebase = max(1, int(round(chosen_f)))
    ntsc = False
    snapped_frac = chosen

    best_match = min(
        _STANDARD_RATES,
        key=lambda item: abs(chosen_f - float(item[2])),
    )
    if abs(chosen_f - float(best_match[2])) < 0.005:
        timebase, ntsc, snapped_frac = best_match

    return {
        "r_frame_rate": r_frame_rate or f"{snapped_frac.numerator}/{snapped_frac.denominator}",
        "avg_frame_rate": avg_frame_rate or f"{snapped_frac.numerator}/{snapped_frac.denominator}",
        "exact_rational": f"{snapped_frac.numerator}/{snapped_frac.denominator}",
        "fps": round(float(snapped_frac), 6),
        "timebase": timebase,
        "ntsc": ntsc,
        "is_vfr": is_vfr,
    }


def timecode_to_frames(tc: str, timebase: int, drop_frame: bool = False) -> int:
    """Convert SMPTE HH:MM:SS:FF (or HH:MM:SS;FF drop-frame) to integer frame count."""
    cleaned = tc.strip()
    is_df = drop_frame or (";" in cleaned)
    parts = cleaned.replace(";", ":").split(":")
    if len(parts) != 4:
        return 0
    try:
        hh, mm, ss, ff = [int(p) for p in parts]
    except ValueError:
        return 0

    tb = max(1, int(timebase))
    total_minutes = hh * 60 + mm
    if is_df and tb in (30, 60):
        drop_frames = 2 if tb == 30 else 4
        dropped = drop_frames * (total_minutes - (total_minutes // 10))
        return ((hh * 3600 + mm * 60 + ss) * tb + ff) - dropped
    return (hh * 3600 + mm * 60 + ss) * tb + ff


def frames_to_timecode(frame_count: int, timebase: int, drop_frame: bool = False) -> str:
    """Convert integer frame count to SMPTE timecode string."""
    fc = max(0, int(frame_count))
    tb = max(1, int(timebase))

    if drop_frame and tb in (30, 60):
        drop = 2 if tb == 30 else 4
        frames_per_10min = tb * 600 - drop * 9
        frames_per_min = tb * 60 - drop
        d, m = divmod(fc, frames_per_10min)
        if m < drop:
            extra_drops = 0
        else:
            extra_drops = drop * ((m - drop) // frames_per_min)
        adj = fc + drop * 9 * d + extra_drops
        ff = adj % tb
        total_sec = adj // tb
        ss = total_sec % 60
        total_min = total_sec // 60
        mm = total_min % 60
        hh = total_min // 60
        return f"{hh:02d}:{mm:02d}:{ss:02d};{ff:02d}"

    ff = fc % tb
    total_sec = fc // tb
    ss = total_sec % 60
    total_min = total_sec // 60
    mm = total_min % 60
    hh = total_min // 60
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


@dataclass
class AudioStreamInfo:
    stream_index: int
    codec_name: str
    sample_rate: int
    channels: int
    channel_layout: str
    bit_depth: int
    sample_fmt: str = ""
    language: str = ""


@dataclass
class MediaProbeResult:
    ok: bool
    path: str
    name: str
    exists: bool = False
    file_size_bytes: int = 0
    container_format: str = ""
    duration_sec: float = 0.0
    duration_frames: int = 0
    has_video: bool = False
    video_codec: str = ""
    width: int = 0
    height: int = 0
    sample_aspect_ratio: str = "1:1"
    display_aspect_ratio: str = ""
    pix_fmt: str = ""
    color_space: str = ""
    color_transfer: str = ""
    color_primaries: str = ""
    rotation_deg: int = 0
    r_frame_rate: str = "24/1"
    avg_frame_rate: str = "24/1"
    exact_rational_fps: str = "24/1"
    fps: float = 24.0
    timebase: int = 24
    ntsc: bool = False
    is_vfr: bool = False
    start_timecode: str = "00:00:00:00"
    start_tc_frames: int = 0
    timecode_source: str = "defaulted"
    drop_frame: bool = False
    has_audio: bool = False
    audio_codec: str = ""
    audio_sample_rate: int = 48000
    audio_channels: int = 0
    audio_channel_layout: str = ""
    audio_bit_depth: int = 16
    audio_streams: List[AudioStreamInfo] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _extract_rotation(video_stream: Dict[str, Any]) -> int:
    tags = video_stream.get("tags") or {}
    if "rotate" in tags:
        try:
            return int(round(float(tags["rotate"]))) % 360
        except Exception:
            pass
    for sd in video_stream.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                return int(round(float(sd["rotation"]))) % 360
            except Exception:
                pass
    return 0


def _extract_timecode(data: Dict[str, Any]) -> Tuple[str, str, bool]:
    """Check video stream, tmcd data stream, and format tags for native SMPTE timecode."""
    streams = data.get("streams") or []
    for st in streams:
        if st.get("codec_type") == "video":
            tc = (st.get("tags") or {}).get("timecode")
            if tc:
                return str(tc).strip(), "video_stream", ";" in str(tc)

    for st in streams:
        if st.get("codec_type") == "data" and str(st.get("codec_tag_string", "")).lower() == "tmcd":
            tc = (st.get("tags") or {}).get("timecode")
            if tc:
                return str(tc).strip(), "tmcd_stream", ";" in str(tc)

    fmt_tc = (data.get("format") or {}).get("tags", {}).get("timecode")
    if fmt_tc:
        return str(fmt_tc).strip(), "format", ";" in str(fmt_tc)

    return "00:00:00:00", "defaulted", False


def _infer_bit_depth(audio_stream: Dict[str, Any]) -> int:
    for key in ("bits_per_raw_sample", "bits_per_sample"):
        raw = audio_stream.get(key)
        if raw:
            try:
                val = int(raw)
                if val > 0:
                    return val
            except Exception:
                pass
    sfmt = str(audio_stream.get("sample_fmt") or "").lower()
    if "32" in sfmt or "flt" in sfmt:
        return 32
    if "24" in sfmt:
        return 24
    return 16


def parse_ffprobe_json(file_path: str, data: Dict[str, Any], exists: bool = True, file_size: int = 0) -> MediaProbeResult:
    """Pure parser turning ffprobe JSON output into a MediaProbeResult (unit-testable offline)."""
    p_name = Path(file_path.replace("\\", "/")).name
    res = MediaProbeResult(
        ok=True,
        path=file_path,
        name=p_name,
        exists=exists,
        file_size_bytes=file_size,
    )

    fmt = data.get("format") or {}
    res.container_format = str(fmt.get("format_name") or "")
    if fmt.get("size") and res.file_size_bytes == 0:
        try:
            res.file_size_bytes = int(fmt["size"])
        except Exception:
            pass
    if fmt.get("duration"):
        try:
            res.duration_sec = round(float(fmt["duration"]), 6)
        except Exception:
            pass

    streams = data.get("streams") or []
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_streams_raw = [s for s in streams if s.get("codec_type") == "audio"]

    if video_stream:
        res.has_video = True
        res.video_codec = str(video_stream.get("codec_name") or "")
        res.width = int(video_stream.get("width") or 0)
        res.height = int(video_stream.get("height") or 0)
        res.sample_aspect_ratio = str(video_stream.get("sample_aspect_ratio") or "1:1")
        res.display_aspect_ratio = str(video_stream.get("display_aspect_ratio") or "")
        res.pix_fmt = str(video_stream.get("pix_fmt") or "")
        res.color_space = str(video_stream.get("color_space") or "")
        res.color_transfer = str(video_stream.get("color_transfer") or "")
        res.color_primaries = str(video_stream.get("color_primaries") or "")
        res.rotation_deg = _extract_rotation(video_stream)

        rate_info = classify_frame_rate(
            video_stream.get("r_frame_rate"),
            video_stream.get("avg_frame_rate"),
        )
        res.r_frame_rate = rate_info["r_frame_rate"]
        res.avg_frame_rate = rate_info["avg_frame_rate"]
        res.exact_rational_fps = rate_info["exact_rational"]
        res.fps = rate_info["fps"]
        res.timebase = rate_info["timebase"]
        res.ntsc = rate_info["ntsc"]
        res.is_vfr = rate_info["is_vfr"]

        if res.duration_sec <= 0 and video_stream.get("duration"):
            try:
                res.duration_sec = round(float(video_stream["duration"]), 6)
            except Exception:
                pass

        nb_frames_raw = video_stream.get("nb_frames")
        if nb_frames_raw and str(nb_frames_raw).isdigit() and int(nb_frames_raw) > 0:
            res.duration_frames = int(nb_frames_raw)
        elif res.duration_sec > 0:
            res.duration_frames = max(1, int(round(res.duration_sec * res.fps)))

        if res.is_vfr:
            res.warnings.append(
                f"Variable Frame Rate (VFR) detected: r_frame_rate={res.r_frame_rate} vs "
                f"avg_frame_rate={res.avg_frame_rate}. Conform to constant frame rate (CFR) "
                "before frame-critical Resolve XML/OTIO handoff."
            )
        if res.rotation_deg != 0:
            res.warnings.append(
                f"Source video carries rotation metadata ({res.rotation_deg} deg). "
                "Confirm Resolve Clip Attributes orientation after import."
            )

    for ast in audio_streams_raw:
        ch = int(ast.get("channels") or 0)
        layout = str(ast.get("channel_layout") or "").strip()
        if not layout and ch > 0:
            layout = _DEFAULT_CHANNEL_LAYOUTS.get(ch, f"{ch}ch")
        sr = int(ast.get("sample_rate") or 48000)
        info = AudioStreamInfo(
            stream_index=int(ast.get("index") or 0),
            codec_name=str(ast.get("codec_name") or ""),
            sample_rate=sr,
            channels=ch,
            channel_layout=layout,
            bit_depth=_infer_bit_depth(ast),
            sample_fmt=str(ast.get("sample_fmt") or ""),
            language=str((ast.get("tags") or {}).get("language") or ""),
        )
        res.audio_streams.append(info)

    if res.audio_streams:
        first_a = res.audio_streams[0]
        res.has_audio = True
        res.audio_codec = first_a.codec_name
        res.audio_sample_rate = first_a.sample_rate
        res.audio_channels = first_a.channels
        res.audio_channel_layout = first_a.channel_layout
        res.audio_bit_depth = first_a.bit_depth
        if first_a.sample_rate != 48000:
            res.warnings.append(
                f"Audio sample rate is {first_a.sample_rate} Hz (standard video timeline is 48000 Hz). "
                "Verify resampling behavior in Resolve."
            )
    else:
        res.warnings.append("Source clip has no audio stream; timeline export will omit audio clipitems.")

    tc_str, tc_src, drop_f = _extract_timecode(data)
    res.start_timecode = tc_str
    res.timecode_source = tc_src
    res.drop_frame = drop_f
    res.start_tc_frames = timecode_to_frames(tc_str, res.timebase, drop_f)
    if tc_src == "defaulted":
        res.warnings.append("No native SMPTE timecode found in container/streams; defaulted to 00:00:00:00.")

    if not res.has_video and not res.has_audio:
        res.ok = False
        res.error = "File contains neither video nor audio streams (unsupported or corrupt media)."

    if res.duration_frames <= 0 and res.duration_sec > 0:
        res.duration_frames = max(1, int(math.floor(res.duration_sec * res.fps)))

    return res


def probe_media_file(file_path: str, ffprobe_bin: Optional[str] = None) -> MediaProbeResult:
    """Run ffprobe on a local media file and return a structured MediaProbeResult."""
    p = Path(file_path).expanduser()
    if not p.exists():
        return MediaProbeResult(
            ok=False,
            path=str(file_path),
            name=p.name,
            exists=False,
            error=f"File not found: {file_path}",
        )

    probe_exe = ffprobe_bin or shutil.which("ffprobe")
    if not probe_exe:
        return MediaProbeResult(
            ok=False,
            path=str(p.resolve()),
            name=p.name,
            exists=True,
            file_size_bytes=p.stat().st_size,
            error="ffprobe not found on PATH. Install FFmpeg or pass --ffprobe.",
        )

    cmd = [
        probe_exe,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(p.resolve()),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
    except Exception as exc:
        return MediaProbeResult(
            ok=False,
            path=str(p.resolve()),
            name=p.name,
            exists=True,
            file_size_bytes=p.stat().st_size,
            error=f"ffprobe execution failed: {exc}",
        )

    if proc.returncode != 0 or not proc.stdout.strip():
        return MediaProbeResult(
            ok=False,
            path=str(p.resolve()),
            name=p.name,
            exists=True,
            file_size_bytes=p.stat().st_size,
            error=f"ffprobe rejected file (exit {proc.returncode}): {proc.stderr.strip()[:300]}",
        )

    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        return MediaProbeResult(
            ok=False,
            path=str(p.resolve()),
            name=p.name,
            exists=True,
            file_size_bytes=p.stat().st_size,
            error=f"ffprobe returned invalid JSON: {exc}",
        )

    return parse_ffprobe_json(
        file_path=str(p.resolve()),
        data=payload,
        exists=True,
        file_size=p.stat().st_size,
    )
