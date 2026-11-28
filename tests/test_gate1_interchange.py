"""Automated tests for Gate 1 — Media Probe, FCP7 XML, OpenTimelineIO, and Resolve Bridge."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import pytest

from gate1_resolve_proof.media_probe import (
    classify_frame_rate,
    frames_to_timecode,
    parse_ffprobe_json,
    timecode_to_frames,
)
from gate1_resolve_proof.resolve_bridge import (
    connect_resolve,
    verify_timeline_import_in_resolve,
)
from gate1_resolve_proof.timeline_interchange import (
    assign_audio_tracks,
    build_file_uri,
    build_gate1_proof_timeline,
    build_roundtrip_limitations_report,
    export_fcp7_xml,
    export_otio,
)


def _sample_ffprobe_payload(
    r_fps: str = "24000/1001",
    avg_fps: str = "24000/1001",
    duration: str = "12.012",
    nb_frames: str = "288",
    channels: int = 2,
    channel_layout: str = "stereo",
    sample_rate: str = "48000",
    timecode: str = "01:00:00:00",
    rotation: int | None = None,
) -> dict:
    v_stream = {
        "index": 0,
        "codec_type": "video",
        "codec_name": "h264",
        "width": 1920,
        "height": 1080,
        "sample_aspect_ratio": "1:1",
        "display_aspect_ratio": "16:9",
        "pix_fmt": "yuv420p",
        "color_space": "bt709",
        "color_transfer": "bt709",
        "color_primaries": "bt709",
        "r_frame_rate": r_fps,
        "avg_frame_rate": avg_fps,
        "nb_frames": nb_frames,
        "tags": {"timecode": timecode} if timecode else {},
    }
    if rotation is not None:
        v_stream["side_data_list"] = [{"side_data_type": "Display Matrix", "rotation": rotation}]

    streams = [v_stream]
    if channels > 0:
        streams.append({
            "index": 1,
            "codec_type": "audio",
            "codec_name": "pcm_s24le",
            "sample_rate": sample_rate,
            "channels": channels,
            "channel_layout": channel_layout,
            "bits_per_sample": 24,
            "sample_fmt": "s32",
        })
    return {
        "format": {
            "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
            "duration": duration,
            "size": "4194304",
        },
        "streams": streams,
    }


def test_frame_rate_classification_ntsc_and_vfr():
    r23976 = classify_frame_rate("24000/1001", "24000/1001")
    assert r23976["timebase"] == 24
    assert r23976["ntsc"] is True
    assert r23976["exact_rational"] == "24000/1001"
    assert r23976["is_vfr"] is False

    r24 = classify_frame_rate("24/1", "24/1")
    assert r24["timebase"] == 24
    assert r24["ntsc"] is False
    assert r24["exact_rational"] == "24/1"

    r25 = classify_frame_rate("25/1", "25/1")
    assert r25["timebase"] == 25
    assert r25["ntsc"] is False

    r2997 = classify_frame_rate("30000/1001", "30000/1001")
    assert r2997["timebase"] == 30
    assert r2997["ntsc"] is True

    r30 = classify_frame_rate("30/1", "30/1")
    assert r30["timebase"] == 30
    assert r30["ntsc"] is False

    r5994 = classify_frame_rate("60000/1001", "60000/1001")
    assert r5994["timebase"] == 60
    assert r5994["ntsc"] is True

    r60 = classify_frame_rate("60/1", "60/1")
    assert r60["timebase"] == 60
    assert r60["ntsc"] is False

    vfr = classify_frame_rate("30/1", "27200/1000")
    assert vfr["is_vfr"] is True


def test_timecode_drop_and_non_drop_roundtrip():
    assert timecode_to_frames("01:00:00:00", 24, drop_frame=False) == 86400
    assert frames_to_timecode(86400, 24, drop_frame=False) == "01:00:00:00"

    # 29.97 Drop-Frame: frame 1800 is 00:01:00;02 (frames 00 and 01 dropped at minute 1)
    assert frames_to_timecode(1800, 30, drop_frame=True) == "00:01:00;02"
    assert timecode_to_frames("00:01:00;02", 30, drop_frame=True) == 1800


def test_windows_and_unc_file_uri_formatting():
    # Drive colon MUST remain unescaped for Windows Resolve/Premiere relinking
    assert build_file_uri(r"G:\Test Footage\Shot 01.mp4") == "file://localhost/G:/Test%20Footage/Shot%2001.mp4"
    assert build_file_uri("C:/Media/Clip_A.mov") == "file://localhost/C:/Media/Clip_A.mov"
    assert build_file_uri(r"\\StudioNAS\Projects\Take 01.mov") == "file://StudioNAS/Projects/Take%2001.mov"


def test_probe_preserves_multichannel_rotation_and_warnings():
    payload = _sample_ffprobe_payload(
        r_fps="30/1",
        avg_fps="26/1",
        channels=6,
        channel_layout="5.1(side)",
        timecode="",
        rotation=-90,
    )
    probe = parse_ffprobe_json(r"G:\Footage\PhoneClip.mov", payload)
    assert probe.ok is True
    assert probe.is_vfr is True
    assert probe.rotation_deg == 270
    assert probe.audio_channels == 6
    assert probe.audio_channel_layout == "5.1(side)"
    assert probe.timecode_source == "defaulted"
    assert any("Variable Frame Rate" in w for w in probe.warnings)
    assert any("rotation" in w.lower() for w in probe.warnings)


def test_fcp7_xml_export_ntsc_windows_uri_checkerboard_jcut_and_multichannel(tmp_path: Path):
    payload = _sample_ffprobe_payload(
        r_fps="24000/1001",
        avg_fps="24000/1001",
        duration="12.012",
        nb_frames="288",
        channels=6,
        channel_layout="5.1",
        timecode="01:00:00:00",
    )
    probe = parse_ffprobe_json(r"G:\Karya Samples\Scene 01.mov", payload)
    spec = build_gate1_proof_timeline(probe, cut_count=4)

    # Confirm Cut #3 actually received a J-cut lead and triggered track 2 assignment
    assert len(spec.clips) == 4
    assert spec.clips[2].audio_lead_frames > 0
    assignments = assign_audio_tracks(spec.clips)
    tracks_used = {t_idx for t_idx, _, _ in assignments}
    assert tracks_used == {1, 2}, "J-cut overlap must checkerboard onto A1 and A2"

    # Export FCP7 XML and inspect XML structure strictly
    xml_out = export_fcp7_xml(spec, tmp_path / "gate1_fcp7.xml")
    tree = ET.parse(xml_out)
    root = tree.getroot()
    assert root.tag == "xmeml" and root.attrib.get("version") == "5"

    seq = root.find("sequence")
    assert seq is not None
    assert seq.findtext("rate/timebase") == "24"
    assert seq.findtext("rate/ntsc") == "TRUE"
    assert seq.findtext("timecode/string") == "01:00:00:00"
    assert len(seq.findall("marker")) >= 2

    # Check Windows file URI and full <file><media> characteristics (preserving 6ch 5.1)
    file_el = root.find(".//video/track/clipitem[1]/file")
    assert file_el is not None
    assert file_el.findtext("pathurl") == "file://localhost/G:/Karya%20Samples/Scene%2001.mov"
    assert file_el.findtext("media/audio/channelcount") == "6"
    assert file_el.findtext("media/video/samplecharacteristics/width") == "1920"
    assert root.findtext(".//media/audio/numOutputChannels") == "6"

    # Verify ZERO overlapping audio clipitems on any single audio track!
    audio_tracks = root.findall(".//media/audio/track")
    assert len(audio_tracks) == 2
    for trk in audio_tracks:
        spans = []
        for aci in trk.findall("clipitem"):
            s = int(aci.findtext("start") or "0")
            e = int(aci.findtext("end") or "0")
            assert e > s
            spans.append((s, e))
        spans.sort()
        for prev, curr in zip(spans, spans[1:]):
            assert prev[1] <= curr[0], f"Audio overlap collision detected on same track: {prev} vs {curr}"

    # Verify video-audio <link> integrity
    vclips = root.findall(".//media/video/track/clipitem")
    assert len(vclips) == 4
    for vc in vclips:
        links = vc.findall("link")
        assert len(links) == 2


def test_video_only_clip_omits_audio_tracks_cleanly(tmp_path: Path):
    payload = _sample_ffprobe_payload(channels=0, channel_layout="")
    probe = parse_ffprobe_json(r"G:\Footage\SilentDrone.mp4", payload)
    spec = build_gate1_proof_timeline(probe, cut_count=3)
    xml_out = export_fcp7_xml(spec, tmp_path / "silent.xml")
    root = ET.parse(xml_out).getroot()
    assert root.find(".//media/audio") is None
    assert len(root.findall(".//media/video/track/clipitem")) == 3
    assert root.find(".//media/video/track/clipitem/link") is None


def test_otio_export_and_readback_roundtrip(tmp_path: Path):
    otio = pytest.importorskip("opentimelineio")

    payload = _sample_ffprobe_payload(
        r_fps="24000/1001",
        avg_fps="24000/1001",
        duration="12.012",
        nb_frames="288",
        channels=2,
        channel_layout="stereo",
        timecode="01:00:00:00",
    )
    probe = parse_ffprobe_json(r"G:\Karya Samples\Scene 01.mov", payload)
    spec = build_gate1_proof_timeline(probe, cut_count=4)
    otio_path = tmp_path / "gate1_timeline.otio"

    res = export_otio(spec, otio_path)
    assert res["ok"] is True
    assert otio_path.exists()

    # Read back with official opentimelineio adapter to prove valid schema & timing
    tl = otio.adapters.read_from_file(str(otio_path))
    assert tl.name == spec.name
    assert len(tl.video_tracks()) == 1
    assert len(tl.audio_tracks()) == 2  # A1 and A2 (J-cut checkerboarded!)

    v1 = tl.video_tracks()[0]
    v_clips = [it for it in v1 if isinstance(it, otio.schema.Clip)]
    assert len(v_clips) == 4
    assert len(v1.markers) == len(spec.markers)

    # Confirm A2 has leading Gap matching Cut #3's J-cut start frame!
    a2 = tl.audio_tracks()[1]
    assert isinstance(a2[0], otio.schema.Gap)
    cut3 = spec.clips[2]
    expected_a2_start = cut3.timeline_start_frame - cut3.audio_lead_frames
    assert int(round(a2[0].source_range.duration.value)) == expected_a2_start
    assert isinstance(a2[1], otio.schema.Clip)
    assert a2[1].media_reference.target_url == "file://localhost/G:/Karya%20Samples/Scene%2001.mov"

    lim = build_roundtrip_limitations_report(spec)
    assert lim["verification_status"] == "not_yet_verified_in_resolve_21_1"
    assert lim["audio_channel_layout"] == "stereo"


def test_resolve_bridge_degrades_honestly_when_not_installed(tmp_path: Path):
    xml_dummy = tmp_path / "test.xml"
    xml_dummy.write_text("<xmeml version='5'/>", encoding="utf-8")
    res = verify_timeline_import_in_resolve(str(tmp_path / "sample.mov"), xml_dummy)
    assert res["verified_in_resolve"] is False
    assert res["manual_steps_required"] is True
    assert len(res["manual_instructions"]) >= 4


def test_resolve_bridge_automated_verification_with_mock_resolve(tmp_path: Path):
    sample = tmp_path / "sample.mov"
    sample.write_bytes(b"fake")
    xml_f = tmp_path / "gate1.xml"
    xml_f.write_text("<xmeml version='5'/>", encoding="utf-8")
    otio_f = tmp_path / "gate1.otio"
    otio_f.write_text("{}", encoding="utf-8")

    class FakeMPI:
        def GetClipProperty(self):
            return {"File Path": str(sample), "FPS": "24.000", "Audio Ch": "2", "Audio Sample Rate": "48000", "Start TC": "01:00:00:00", "Resolution": "1920x1080"}

    class FakeItem:
        def __init__(self, name, start, end):
            self._n, self._s, self._e = name, start, end
        def GetName(self): return self._n
        def GetStart(self): return self._s
        def GetEnd(self): return self._e
        def GetDuration(self): return self._e - self._s
        def GetLeftOffset(self): return 0
        def GetMediaPoolItem(self): return FakeMPI()

    class FakeTimeline:
        def __init__(self, name): self._name = name
        def GetName(self): return self._name
        def GetSetting(self, k): return "24"
        def GetStartTimecode(self): return "01:00:00:00"
        def GetStartFrame(self): return 86400
        def GetEndFrame(self): return 86592
        def GetTrackCount(self, kind): return 1 if kind == "video" else 2
        def GetItemListInTrack(self, kind, idx):
            if kind == "video":
                return [FakeItem(f"Cut{i}", 86400 + (i - 1) * 48, 86400 + i * 48) for i in range(1, 5)]
            return [FakeItem(f"A{idx}_Clip", 86400, 86448)]
        def GetMarkers(self): return {0: {"name": "Karya Gate 1 Start"}}

    class FakeMediaPool:
        def ImportMedia(self, paths): return [FakeMPI()]
        def ImportTimelineFromFile(self, path, opts): return FakeTimeline(opts["timelineName"])

    class FakeProject:
        def GetName(self): return "Karya_Gate1_Proof"
        def GetMediaPool(self): return FakeMediaPool()
        def SetCurrentTimeline(self, tl): return True

    class FakePM:
        def GetCurrentProject(self): return FakeProject()
        def LoadProject(self, name): return FakeProject()

    class FakeResolve:
        def GetProductName(self): return "DaVinci Resolve Studio"
        def GetVersionString(self): return "21.1.0.0001"
        def GetCurrentPage(self): return "edit"
        def GetProjectManager(self): return FakePM()
        def OpenPage(self, page): return True

    fake_conn = {
        "connected": True,
        "discovery": {"installed_detected": True},
        "product_name": "DaVinci Resolve Studio",
        "version_string": "21.1.0.0001",
        "current_page": "edit",
        "scripting_surface": {"MediaPool.ImportTimelineFromFile": True},
        "error": None,
        "guidance": [],
        "_resolve_obj": FakeResolve(),
    }

    with mock.patch("gate1_resolve_proof.resolve_bridge.connect_resolve", return_value=fake_conn):
        report = verify_timeline_import_in_resolve(str(sample), xml_f, otio_f)

    assert report["verified_in_resolve"] is True
    assert report["xml_import"]["ok"] is True
    assert len(report["xml_import"]["timeline"]["video_items"]) == 4
    assert report["xml_import"]["timeline"]["audio_track_count"] == 2
    assert report["otio_import"]["ok"] is True
