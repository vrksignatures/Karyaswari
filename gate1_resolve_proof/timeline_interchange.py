"""Frame-accurate FCP7 XML (xmeml v5) and OpenTimelineIO (.otio) interchange for DaVinci Resolve Studio 21.1."""
from __future__ import annotations

import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .media_probe import MediaProbeResult, frames_to_timecode, parse_rational

_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_WIN_UNC_RE = re.compile(r"^\\\\([^\\]+)\\(.+)$")


def build_file_uri(path_str: str) -> str:
    """
    Convert a Windows drive path, UNC path, or POSIX path into a Resolve-compatible file:// URI.

    Fixes v10 bug where urllib.parse.quote turned 'G:/...' into 'G%3A/...', and avoids
    corrupting Windows paths when generating/testing XML on Linux.
    """
    raw = str(path_str).strip()
    unc_match = _WIN_UNC_RE.match(raw)
    if unc_match:
        host = unc_match.group(1)
        rest = unc_match.group(2).replace("\\", "/")
        return f"file://{host}/{urllib.parse.quote(rest, safe='/')}"

    if _WIN_DRIVE_RE.match(raw):
        posix = raw.replace("\\", "/")
        return "file://localhost/" + urllib.parse.quote(posix, safe="/:")

    p = Path(raw)
    try:
        resolved = p.resolve().as_posix()
    except Exception:
        resolved = raw.replace("\\", "/")
    if not resolved.startswith("/"):
        resolved = "/" + resolved
    return "file://localhost" + urllib.parse.quote(resolved, safe="/:")


@dataclass
class TimelineClipSpec:
    """Frame-exact clip placement on a sequence."""

    clip_id: str
    name: str
    source_path: str
    source_in_frame: int
    source_out_frame: int
    timeline_start_frame: int
    audio_lead_frames: int = 0  # Positive = J-cut (audio enters early); negative = L-cut trim
    audio_tail_frames: int = 0  # Positive = L-cut (audio extends past video out)
    note: str = ""
    # Source media metadata preserved directly from MediaProbeResult
    source_duration_frames: int = 0
    source_timebase: int = 24
    source_ntsc: bool = False
    source_exact_fps: str = "24/1"
    source_start_timecode: str = "00:00:00:00"
    source_start_tc_frames: int = 0
    source_drop_frame: bool = False
    width: int = 1920
    height: int = 1080
    has_video: bool = True
    has_audio: bool = True
    audio_channels: int = 2
    audio_channel_layout: str = "stereo"
    audio_sample_rate: int = 48000
    audio_bit_depth: int = 16

    @property
    def duration_frames(self) -> int:
        return max(1, self.source_out_frame - self.source_in_frame)

    @property
    def timeline_end_frame(self) -> int:
        return self.timeline_start_frame + self.duration_frames


@dataclass
class TimelineMarkerSpec:
    name: str
    comment: str
    start_frame: int
    duration_frames: int = 1
    color: str = "BLUE"


@dataclass
class TimelineSpec:
    name: str
    timebase: int
    ntsc: bool
    exact_rational_fps: str
    width: int
    height: int
    start_timecode: str = "01:00:00:00"
    start_tc_frames: int = 86400
    drop_frame: bool = False
    audio_channels: int = 2
    audio_channel_layout: str = "stereo"
    audio_sample_rate: int = 48000
    audio_bit_depth: int = 16
    clips: List[TimelineClipSpec] = field(default_factory=list)
    markers: List[TimelineMarkerSpec] = field(default_factory=list)
    source_warnings: List[str] = field(default_factory=list)

    @property
    def total_frames(self) -> int:
        if not self.clips:
            return 0
        return max(c.timeline_end_frame for c in self.clips)

    @property
    def exact_fps_float(self) -> float:
        frac = parse_rational(self.exact_rational_fps) or Fraction(self.timebase, 1)
        return float(frac)


def _compute_audio_span(clip: TimelineClipSpec) -> Tuple[int, int, int, int]:
    """
    Compute safe audio (tl_start, tl_end, src_in, src_out) clamped to available source handles.
    Never produces negative timeline starts or out-of-range source frames.
    """
    lead = max(0, min(clip.audio_lead_frames, clip.source_in_frame, clip.timeline_start_frame))
    max_tail = max(0, clip.source_duration_frames - clip.source_out_frame) if clip.source_duration_frames > 0 else 0
    tail = max(0, min(clip.audio_tail_frames, max_tail))

    a_start = clip.timeline_start_frame - lead
    a_end = clip.timeline_end_frame + tail
    a_in = clip.source_in_frame - lead
    a_out = clip.source_out_frame + tail
    return a_start, a_end, a_in, a_out


def assign_audio_tracks(clips: List[TimelineClipSpec]) -> List[Tuple[int, TimelineClipSpec, Tuple[int, int, int, int]]]:
    """
    Assign each clip's audio item to the lowest non-overlapping audio track (1-based: A1, A2, ...).
    Prevents the v10 bug where J-cuts/L-cuts collided on a single track.
    """
    track_end_frames: List[int] = []
    assignments: List[Tuple[int, TimelineClipSpec, Tuple[int, int, int, int]]] = []

    for clip in clips:
        if not clip.has_audio or clip.audio_channels <= 0:
            continue
        span = _compute_audio_span(clip)
        a_start, a_end, _, _ = span
        chosen_track = None
        for idx, end_f in enumerate(track_end_frames):
            if end_f <= a_start:
                chosen_track = idx
                track_end_frames[idx] = a_end
                break
        if chosen_track is None:
            chosen_track = len(track_end_frames)
            track_end_frames.append(a_end)
        assignments.append((chosen_track + 1, clip, span))

    return assignments


def build_gate1_proof_timeline(
    probe: MediaProbeResult,
    sequence_name: Optional[str] = None,
    cut_count: int = 4,
) -> TimelineSpec:
    """
    Build a deterministic 3-to-5 cut round-trip proof timeline from a single probed clip.
    Includes:
      - Non-zero source in/out ranges (verifies source timecode & offset fidelity)
      - Checkerboarded J-cut audio overlap on Cut #3 when sufficient handle exists
      - Timeline rationale markers
      - Preserved source audio channel layout (never fake upmixing)
    """
    if not probe.ok or not probe.has_video:
        raise ValueError(f"Cannot build Gate 1 video timeline from invalid probe: {probe.error or 'no video stream'}")

    n_cuts = max(3, min(5, int(cut_count)))
    tb = max(1, probe.timebase)
    total_src = max(n_cuts * 2, probe.duration_frames)
    seq_start_frames = 3600 * tb  # Standard 01:00:00:00 sequence start

    # Slice the clip into n_cuts distinct ranges across the source clip duration
    slot_len = total_src // n_cuts
    cut_len = max(1, min(slot_len, int(round(probe.fps * 2.0))))
    if total_src < n_cuts * cut_len:
        cut_len = max(1, total_src // n_cuts)

    # Pick non-adjacent / offset source windows so source in/out accuracy is clearly testable
    clips: List[TimelineClipSpec] = []
    markers: List[TimelineMarkerSpec] = []
    cursor = 0

    for i in range(n_cuts):
        # Spread cuts across the clip; nudge Cut #2/#3 off frame 0 so handles exist for J-cut
        base_in = min(total_src - cut_len, i * slot_len)
        if i == 2 and slot_len > cut_len + 6:
            base_in = min(total_src - cut_len, base_in + min(12, slot_len - cut_len))
        in_f = max(0, base_in)
        out_f = min(total_src, in_f + cut_len)
        if out_f <= in_f:
            out_f = min(total_src, in_f + 1)

        # Apply a J-cut lead on Cut #3 if audio exists and handles permit
        j_lead = 0
        if i == 2 and probe.has_audio and in_f >= 6 and cursor >= 6:
            j_lead = min(int(round(probe.fps * 0.5)), in_f, cursor)

        note = f"Gate 1 Cut #{i + 1} (src {in_f}..{out_f})"
        if j_lead > 0:
            note += f" — J-cut audio lead {j_lead}f on A2"

        clips.append(
            TimelineClipSpec(
                clip_id=f"cut_{i + 1:02d}",
                name=f"{Path(probe.name).stem}_Cut{i + 1:02d}",
                source_path=probe.path,
                source_in_frame=in_f,
                source_out_frame=out_f,
                timeline_start_frame=cursor,
                audio_lead_frames=j_lead,
                audio_tail_frames=0,
                note=note,
                source_duration_frames=total_src,
                source_timebase=tb,
                source_ntsc=probe.ntsc,
                source_exact_fps=probe.exact_rational_fps,
                source_start_timecode=probe.start_timecode,
                source_start_tc_frames=probe.start_tc_frames,
                source_drop_frame=probe.drop_frame,
                width=probe.width or 1920,
                height=probe.height or 1080,
                has_video=probe.has_video,
                has_audio=probe.has_audio,
                audio_channels=probe.audio_channels,
                audio_channel_layout=probe.audio_channel_layout,
                audio_sample_rate=probe.audio_sample_rate or 48000,
                audio_bit_depth=probe.audio_bit_depth or 16,
            )
        )

        if i == 0:
            markers.append(
                TimelineMarkerSpec(
                    name="Karya Gate 1 Start",
                    comment=(
                        f"Source: {probe.name} | {probe.width}x{probe.height} @ {probe.exact_rational_fps} fps "
                        f"| Audio: {probe.audio_channel_layout or 'none'} ({probe.audio_channels}ch)"
                    ),
                    start_frame=cursor,
                    color="GREEN",
                )
            )
        elif j_lead > 0:
            markers.append(
                TimelineMarkerSpec(
                    name="J-Cut Overlap Proof",
                    comment=f"Audio leads Cut #{i + 1} by {j_lead} frames on checkerboarded track A2 (no A1 collision).",
                    start_frame=max(0, cursor - j_lead),
                    color="CYAN",
                )
            )
        elif i == n_cuts - 1:
            markers.append(
                TimelineMarkerSpec(
                    name="Final Cut Boundary",
                    comment=f"Verify frame-exact tail edit at source frames {in_f}..{out_f}.",
                    start_frame=cursor,
                    color="BLUE",
                )
            )

        cursor += out_f - in_f

    seq_tc = frames_to_timecode(seq_start_frames, tb, probe.drop_frame)
    return TimelineSpec(
        name=sequence_name or f"Karya_Gate1_Proof_{Path(probe.name).stem}",
        timebase=tb,
        ntsc=probe.ntsc,
        exact_rational_fps=probe.exact_rational_fps,
        width=probe.width or 1920,
        height=probe.height or 1080,
        start_timecode=seq_tc,
        start_tc_frames=seq_start_frames,
        drop_frame=probe.drop_frame,
        audio_channels=probe.audio_channels if probe.has_audio else 0,
        audio_channel_layout=probe.audio_channel_layout if probe.has_audio else "none",
        audio_sample_rate=probe.audio_sample_rate if probe.has_audio else 48000,
        audio_bit_depth=probe.audio_bit_depth if probe.has_audio else 16,
        clips=clips,
        markers=markers,
        source_warnings=list(probe.warnings),
    )


def _add_rate_el(parent: ET.Element, timebase: int, ntsc: bool) -> ET.Element:
    r = ET.SubElement(parent, "rate")
    ET.SubElement(r, "timebase").text = str(int(timebase))
    ET.SubElement(r, "ntsc").text = "TRUE" if ntsc else "FALSE"
    return r


def _add_timecode_el(
    parent: ET.Element,
    timebase: int,
    ntsc: bool,
    tc_string: str,
    tc_frame: int,
    drop_frame: bool,
) -> ET.Element:
    tc = ET.SubElement(parent, "timecode")
    _add_rate_el(tc, timebase, ntsc)
    ET.SubElement(tc, "string").text = tc_string
    ET.SubElement(tc, "frame").text = str(int(tc_frame))
    ET.SubElement(tc, "displayformat").text = "DF" if drop_frame else "NDF"
    return tc


def export_fcp7_xml(spec: TimelineSpec, out_path: Path) -> Path:
    """
    Export a DaVinci Resolve Studio 21.1-ready FCP7 XML (xmeml v5) timeline.

    Preserves:
      - Exact NTSC/non-NTSC rate metadata
      - Sequence & source file SMPTE timecode
      - Windows-safe file://localhost/X:/... pathurl encoding
      - Full <file><media> video & audio characteristics (channelcount, samplerate, depth)
      - Checkerboarded non-overlapping audio tracks for J/L cuts
      - Video <-> Audio <link> pairs
      - Sequence markers
    """
    xmeml = ET.Element("xmeml", version="5")
    seq = ET.SubElement(xmeml, "sequence", id="sequence-1")
    ET.SubElement(seq, "name").text = spec.name
    ET.SubElement(seq, "duration").text = str(spec.total_frames)
    _add_rate_el(seq, spec.timebase, spec.ntsc)
    _add_timecode_el(seq, spec.timebase, spec.ntsc, spec.start_timecode, spec.start_tc_frames, spec.drop_frame)

    for mk in spec.markers:
        m_el = ET.SubElement(seq, "marker")
        ET.SubElement(m_el, "name").text = mk.name
        ET.SubElement(m_el, "comment").text = mk.comment
        ET.SubElement(m_el, "in").text = str(int(mk.start_frame))
        ET.SubElement(m_el, "out").text = str(int(mk.start_frame + max(1, mk.duration_frames)))

    media = ET.SubElement(seq, "media")

    # Video section
    video = ET.SubElement(media, "video")
    vfmt = ET.SubElement(video, "format")
    vsc = ET.SubElement(vfmt, "samplecharacteristics")
    _add_rate_el(vsc, spec.timebase, spec.ntsc)
    ET.SubElement(vsc, "width").text = str(spec.width)
    ET.SubElement(vsc, "height").text = str(spec.height)
    ET.SubElement(vsc, "anamorphic").text = "FALSE"
    ET.SubElement(vsc, "pixelaspectratio").text = "square"
    ET.SubElement(vsc, "fielddominance").text = "none"
    vtrack = ET.SubElement(video, "track")

    # Pre-assign audio tracks so <link> references know exact track & clip indices
    audio_assignments = assign_audio_tracks(spec.clips)
    audio_by_clip_id: Dict[str, Tuple[int, int, Tuple[int, int, int, int]]] = {}
    per_track_counts: Dict[int, int] = {}
    for track_idx, clip, span in audio_assignments:
        per_track_counts[track_idx] = per_track_counts.get(track_idx, 0) + 1
        audio_by_clip_id[clip.clip_id] = (track_idx, per_track_counts[track_idx], span)

    seen_files: Dict[str, str] = {}

    for v_idx, clip in enumerate(spec.clips, start=1):
        vclip_id = f"vclip-{v_idx}"
        ci = ET.SubElement(vtrack, "clipitem", id=vclip_id)
        ET.SubElement(ci, "name").text = clip.name
        ET.SubElement(ci, "enabled").text = "TRUE"
        ET.SubElement(ci, "duration").text = str(clip.source_duration_frames or clip.duration_frames)
        _add_rate_el(ci, clip.source_timebase, clip.source_ntsc)
        ET.SubElement(ci, "start").text = str(clip.timeline_start_frame)
        ET.SubElement(ci, "end").text = str(clip.timeline_end_frame)
        ET.SubElement(ci, "in").text = str(clip.source_in_frame)
        ET.SubElement(ci, "out").text = str(clip.source_out_frame)

        file_id = seen_files.get(clip.source_path)
        if not file_id:
            file_id = f"file-{len(seen_files) + 1}"
            seen_files[clip.source_path] = file_id
            fe = ET.SubElement(ci, "file", id=file_id)
            ET.SubElement(fe, "name").text = Path(clip.source_path.replace("\\", "/")).name
            ET.SubElement(fe, "pathurl").text = build_file_uri(clip.source_path)
            _add_rate_el(fe, clip.source_timebase, clip.source_ntsc)
            ET.SubElement(fe, "duration").text = str(clip.source_duration_frames or clip.source_out_frame)
            _add_timecode_el(
                fe,
                clip.source_timebase,
                clip.source_ntsc,
                clip.source_start_timecode,
                clip.source_start_tc_frames,
                clip.source_drop_frame,
            )
            fmedia = ET.SubElement(fe, "media")
            if clip.has_video:
                fvid = ET.SubElement(fmedia, "video")
                fvsc = ET.SubElement(fvid, "samplecharacteristics")
                _add_rate_el(fvsc, clip.source_timebase, clip.source_ntsc)
                ET.SubElement(fvsc, "width").text = str(clip.width)
                ET.SubElement(fvsc, "height").text = str(clip.height)
                ET.SubElement(fvsc, "anamorphic").text = "FALSE"
                ET.SubElement(fvsc, "pixelaspectratio").text = "square"
                ET.SubElement(fvsc, "fielddominance").text = "none"
            if clip.has_audio and clip.audio_channels > 0:
                faud = ET.SubElement(fmedia, "audio")
                fasc = ET.SubElement(faud, "samplecharacteristics")
                ET.SubElement(fasc, "depth").text = str(clip.audio_bit_depth)
                ET.SubElement(fasc, "samplerate").text = str(clip.audio_sample_rate)
                ET.SubElement(faud, "channelcount").text = str(clip.audio_channels)
        else:
            ET.SubElement(ci, "file", id=file_id)

        if clip.clip_id in audio_by_clip_id:
            a_track_idx, a_clip_idx, _ = audio_by_clip_id[clip.clip_id]
            aclip_id = f"aclip-{v_idx}"
            lk_v = ET.SubElement(ci, "link")
            ET.SubElement(lk_v, "linkclipref").text = vclip_id
            ET.SubElement(lk_v, "mediatype").text = "video"
            ET.SubElement(lk_v, "trackindex").text = "1"
            ET.SubElement(lk_v, "clipindex").text = str(v_idx)

            lk_a = ET.SubElement(ci, "link")
            ET.SubElement(lk_a, "linkclipref").text = aclip_id
            ET.SubElement(lk_a, "mediatype").text = "audio"
            ET.SubElement(lk_a, "trackindex").text = str(a_track_idx)
            ET.SubElement(lk_a, "clipindex").text = str(a_clip_idx)

    # Audio section (only when source clips have audio; preserves native channel count!)
    if audio_assignments:
        audio = ET.SubElement(media, "audio")
        ET.SubElement(audio, "numOutputChannels").text = str(max(1, spec.audio_channels))
        afmt = ET.SubElement(audio, "format")
        asc = ET.SubElement(afmt, "samplecharacteristics")
        ET.SubElement(asc, "depth").text = str(spec.audio_bit_depth)
        ET.SubElement(asc, "samplerate").text = str(spec.audio_sample_rate)

        max_track = max(t_idx for t_idx, _, _ in audio_assignments)
        track_els = {t: ET.SubElement(audio, "track") for t in range(1, max_track + 1)}

        clip_index_map = {c.clip_id: idx for idx, c in enumerate(spec.clips, start=1)}
        for track_idx, clip, (a_start, a_end, a_in, a_out) in audio_assignments:
            v_idx = clip_index_map[clip.clip_id]
            aclip_id = f"aclip-{v_idx}"
            vclip_id = f"vclip-{v_idx}"
            _, a_clip_idx, _ = audio_by_clip_id[clip.clip_id]
            atrack = track_els[track_idx]

            aci = ET.SubElement(atrack, "clipitem", id=aclip_id)
            ET.SubElement(aci, "name").text = clip.name
            ET.SubElement(aci, "enabled").text = "TRUE"
            ET.SubElement(aci, "duration").text = str(clip.source_duration_frames or (a_out - a_in))
            _add_rate_el(aci, clip.source_timebase, clip.source_ntsc)
            ET.SubElement(aci, "start").text = str(a_start)
            ET.SubElement(aci, "end").text = str(a_end)
            ET.SubElement(aci, "in").text = str(a_in)
            ET.SubElement(aci, "out").text = str(a_out)
            ET.SubElement(aci, "file", id=seen_files[clip.source_path])

            st = ET.SubElement(aci, "sourcetrack")
            ET.SubElement(st, "mediatype").text = "audio"
            ET.SubElement(st, "trackindex").text = "1"

            lk_v = ET.SubElement(aci, "link")
            ET.SubElement(lk_v, "linkclipref").text = vclip_id
            ET.SubElement(lk_v, "mediatype").text = "video"
            ET.SubElement(lk_v, "trackindex").text = "1"
            ET.SubElement(lk_v, "clipindex").text = str(v_idx)

            lk_a = ET.SubElement(aci, "link")
            ET.SubElement(lk_a, "linkclipref").text = aclip_id
            ET.SubElement(lk_a, "mediatype").text = "audio"
            ET.SubElement(lk_a, "trackindex").text = str(track_idx)
            ET.SubElement(lk_a, "clipindex").text = str(a_clip_idx)

    tree = ET.ElementTree(xmeml)
    ET.indent(tree, space="  ")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(out_path), encoding="utf-8", xml_declaration=True)
    return out_path


def export_otio(spec: TimelineSpec, out_path: Path) -> Dict[str, Any]:
    """
    Export an OpenTimelineIO (.otio) timeline with frame-snapped RationalTime,
    Video V1, Gap-padded checkerboarded Audio tracks (A1/A2...), source available_range,
    markers, and explicit channel metadata.
    """
    try:
        import opentimelineio as otio
    except ImportError as exc:
        return {
            "ok": False,
            "path": None,
            "error": f"opentimelineio is not installed in this environment ({exc}). Run scripts/setup_envs.ps1 -CoreOnly.",
        }

    rate = spec.exact_fps_float
    tl = otio.schema.Timeline(
        name=spec.name,
        global_start_time=otio.opentime.RationalTime(spec.start_tc_frames, rate),
        metadata={
            "karya": {
                "schema_version": "1.0",
                "exact_rational_fps": spec.exact_rational_fps,
                "timebase": spec.timebase,
                "ntsc": spec.ntsc,
                "width": spec.width,
                "height": spec.height,
                "audio_channels": spec.audio_channels,
                "audio_channel_layout": spec.audio_channel_layout,
                "audio_sample_rate": spec.audio_sample_rate,
            }
        },
    )

    # Video track V1 (insert Gap if timeline_start_frame > cursor)
    vtrack = otio.schema.Track(name="V1", kind=otio.schema.TrackKind.Video)
    v_cursor = 0
    for clip in spec.clips:
        if clip.timeline_start_frame > v_cursor:
            vtrack.append(
                otio.schema.Gap(
                    source_range=otio.opentime.TimeRange(
                        start_time=otio.opentime.RationalTime(0, rate),
                        duration=otio.opentime.RationalTime(clip.timeline_start_frame - v_cursor, rate),
                    )
                )
            )
            v_cursor = clip.timeline_start_frame

        ref = otio.schema.ExternalReference(
            target_url=build_file_uri(clip.source_path),
            available_range=otio.opentime.TimeRange(
                start_time=otio.opentime.RationalTime(clip.source_start_tc_frames, rate),
                duration=otio.opentime.RationalTime(clip.source_duration_frames or clip.source_out_frame, rate),
            ),
        )
        sr = otio.opentime.TimeRange(
            start_time=otio.opentime.RationalTime(clip.source_start_tc_frames + clip.source_in_frame, rate),
            duration=otio.opentime.RationalTime(clip.duration_frames, rate),
        )
        vclip = otio.schema.Clip(
            name=clip.name,
            media_reference=ref,
            source_range=sr,
            metadata={"karya": {"note": clip.note, "clip_id": clip.clip_id}},
        )
        vtrack.append(vclip)
        v_cursor += clip.duration_frames

    # Attach sequence markers to V1
    color_map = {
        "GREEN": otio.schema.MarkerColor.GREEN,
        "CYAN": otio.schema.MarkerColor.CYAN,
        "BLUE": otio.schema.MarkerColor.BLUE,
        "RED": otio.schema.MarkerColor.RED,
        "YELLOW": otio.schema.MarkerColor.YELLOW,
    }
    for mk in spec.markers:
        vtrack.markers.append(
            otio.schema.Marker(
                name=mk.name,
                color=color_map.get(mk.color.upper(), otio.schema.MarkerColor.BLUE),
                marked_range=otio.opentime.TimeRange(
                    start_time=otio.opentime.RationalTime(mk.start_frame, rate),
                    duration=otio.opentime.RationalTime(max(1, mk.duration_frames), rate),
                ),
                metadata={"karya": {"comment": mk.comment}},
            )
        )

    tl.tracks.append(vtrack)

    # Checkerboarded Audio tracks (Gap-padded so every audio clip starts on its exact timeline frame)
    audio_assignments = assign_audio_tracks(spec.clips)
    if audio_assignments:
        max_track = max(t_idx for t_idx, _, _ in audio_assignments)
        by_track: Dict[int, List[Tuple[TimelineClipSpec, Tuple[int, int, int, int]]]] = {
            t: [] for t in range(1, max_track + 1)
        }
        for t_idx, clip, span in audio_assignments:
            by_track[t_idx].append((clip, span))

        for t_idx in range(1, max_track + 1):
            atrack = otio.schema.Track(
                name=f"A{t_idx}",
                kind=otio.schema.TrackKind.Audio,
                metadata={
                    "karya": {
                        "channel_count": spec.audio_channels,
                        "channel_layout": spec.audio_channel_layout,
                        "sample_rate": spec.audio_sample_rate,
                    }
                },
            )
            a_cursor = 0
            for clip, (a_start, a_end, a_in, a_out) in sorted(by_track[t_idx], key=lambda item: item[1][0]):
                if a_start > a_cursor:
                    atrack.append(
                        otio.schema.Gap(
                            source_range=otio.opentime.TimeRange(
                                start_time=otio.opentime.RationalTime(0, rate),
                                duration=otio.opentime.RationalTime(a_start - a_cursor, rate),
                            )
                        )
                    )
                    a_cursor = a_start

                aref = otio.schema.ExternalReference(
                    target_url=build_file_uri(clip.source_path),
                    available_range=otio.opentime.TimeRange(
                        start_time=otio.opentime.RationalTime(clip.source_start_tc_frames, rate),
                        duration=otio.opentime.RationalTime(clip.source_duration_frames or a_out, rate),
                    ),
                )
                asr = otio.opentime.TimeRange(
                    start_time=otio.opentime.RationalTime(clip.source_start_tc_frames + a_in, rate),
                    duration=otio.opentime.RationalTime(max(1, a_out - a_in), rate),
                )
                aclip = otio.schema.Clip(
                    name=clip.name,
                    media_reference=aref,
                    source_range=asr,
                    metadata={
                        "karya": {
                            "clip_id": clip.clip_id,
                            "audio_channels": clip.audio_channels,
                            "audio_channel_layout": clip.audio_channel_layout,
                            "audio_lead_frames": clip.audio_lead_frames,
                        }
                    },
                )
                atrack.append(aclip)
                a_cursor = a_end

            tl.tracks.append(atrack)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    otio.adapters.write_to_file(tl, str(out_path))
    return {
        "ok": True,
        "path": str(out_path),
        "otio_version": getattr(otio, "__version__", "unknown"),
        "track_count": len(tl.tracks),
    }


def build_roundtrip_limitations_report(spec: TimelineSpec) -> Dict[str, Any]:
    """Explicitly record what does and does not round-trip via FCP7 XML and OTIO."""
    return {
        "sequence_name": spec.name,
        "fps": spec.exact_rational_fps,
        "timebase": spec.timebase,
        "ntsc": spec.ntsc,
        "audio_channel_layout": spec.audio_channel_layout,
        "audio_channels": spec.audio_channels,
        "source_warnings": spec.source_warnings,
        "expected_to_roundtrip": [
            "Frame-aligned hard cuts (source in/out & timeline start/end)",
            "Source file pathurl relinking (Windows file://localhost/X:/... format)",
            "Checkerboarded J-cut / L-cut audio overlaps across A1/A2 tracks",
            "Video/Audio clip links (FCP7 XML)",
            "Timeline markers and Karya edit rationale notes",
            "Source audio channel count metadata (mono/stereo/5.1/7.1 — never fake surround)",
        ],
        "not_expected_to_roundtrip": [
            "DaVinci Resolve Color page grades, node trees, power windows, and OpenFX",
            "Fairlight mixer automation, sidechain compression ducking, and VST/AU plugins",
            "Variable speed ramps and optical flow (minterpolate) retiming",
            "Subtitle / caption tracks (deliver separately as .SRT)",
            "Variable Frame Rate (VFR) phone recordings without prior CFR conform",
        ],
        "verification_status": "not_yet_verified_in_resolve_21_1",
    }
