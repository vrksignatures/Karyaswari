"""Automated tests for Karya's Studio Visible Auto-Editor Choreography & Companion Server."""
from __future__ import annotations

import json
import threading
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from karya_studio.choreography import (
    apply_choreography_plan_headless,
    export_timeline_for_resolve,
    generate_choreography_plan,
)
from karya_studio.server import create_server


def test_suspense_twist_moves_last_first_and_first_last_with_jcut_resolve_export(tmp_path: Path):
    plan = generate_choreography_plan(mode="suspense_twist")
    assert plan["ok"] is True
    kinds = [a["kind"] for a in plan["actions"]]
    assert kinds.count("import_clip") == 5
    assert kinds.count("reorder_clip") == 2
    assert "apply_zoom" in kinds
    assert "apply_jcut" in kinds
    assert "apply_color" in kinds
    assert "add_title" in kinds

    tl = apply_choreography_plan_headless(plan)
    ordered_ids = [c["clip_id"] for c in tl["v1"]]
    # Last clip (clip_05) moved to Opening Hook (#1); First clip (clip_01) moved to Finale (#5)
    assert ordered_ids[0] == "clip_05"
    assert ordered_ids[-1] == "clip_01"
    assert "clip_04" in ordered_ids  # Intentional moody blur clip preserved

    clip3 = next(c for c in tl["v1"] if c["clip_id"] == "clip_03")
    assert clip3["zoom"] == 1.22
    assert clip3["audio_lead_sec"] == 0.50
    assert clip3["in_sec"] >= 0.50  # Real source handle preserved!

    # Export to real Gate 1 FCP7 XML + OTIO and confirm checkerboarded A1/A2 with zero collisions
    exp = export_timeline_for_resolve(tl, tmp_path)
    assert exp["ok"] is True
    xml_path = Path(exp["xml_path"])
    assert xml_path.exists()

    root = ET.parse(xml_path).getroot()
    audio_tracks = root.findall(".//media/audio/track")
    assert len(audio_tracks) == 2, "Real-handle J-cut must checkerboard onto A1 and A2"
    for trk in audio_tracks:
        spans = sorted(
            (int(ci.findtext("start") or "0"), int(ci.findtext("end") or "0"))
            for ci in trk.findall("clipitem")
        )
        for prev, curr in zip(spans, spans[1:]):
            assert prev[1] <= curr[0], f"Overlap detected on audio track: {prev} vs {curr}"

    assert exp["otio"]["ok"] is True
    assert Path(exp["otio"]["path"]).exists()


def test_glorification_aura_choreography_actions():
    plan = generate_choreography_plan(mode="glorification_aura")
    assert plan["ok"] is True
    tl = apply_choreography_plan_headless(plan)
    clip5 = next(c for c in tl["v1"] if c["clip_id"] == "clip_05")
    assert clip5["zoom"] == 1.28
    assert clip5["speed"] == 0.50
    assert clip5["audio_lead_sec"] == 0.45
    assert clip5["contrast"] == 1.18


def test_exact_obey_mode_performs_zero_creative_overrides():
    plan = generate_choreography_plan(mode="exact_obey")
    assert plan["ok"] is True
    kinds = {a["kind"] for a in plan["actions"]}
    assert "reorder_clip" not in kinds
    assert "trim_clip" not in kinds
    assert "apply_zoom" not in kinds
    assert "apply_color" not in kinds
    assert "apply_speed" not in kinds

    tl = apply_choreography_plan_headless(plan)
    assert [c["clip_id"] for c in tl["v1"]] == ["clip_01", "clip_02", "clip_03", "clip_04", "clip_05"]


def test_companion_http_server_endpoints():
    srv = create_server(host="127.0.0.1", port=0)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{base}/") as r:
            assert r.status == 200
            html = r.read().decode("utf-8")
            assert "ghost-cursor" in html
            assert "timeline-playhead" in html

        with urllib.request.urlopen(f"{base}/api/health") as r:
            health = json.loads(r.read().decode("utf-8"))
            assert health["ok"] is True
            assert health["visible_choreography"] == "active"

        with urllib.request.urlopen(f"{base}/api/demo-clips") as r:
            clips = json.loads(r.read().decode("utf-8"))
            assert clips["ok"] is True
            assert len(clips["clips"]) == 5

        req = urllib.request.Request(
            f"{base}/api/choreography/plan",
            data=json.dumps({"mode": "suspense_twist"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as r:
            plan = json.loads(r.read().decode("utf-8"))
            assert plan["ok"] is True
            assert plan["action_count"] >= 10
    finally:
        srv.shutdown()
        srv.server_close()
