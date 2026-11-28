"""Automated tests for Two-Tier Zero-Copy Link Manager, Autonomous Director (30s/1m/2m), and Resolve Auto-Launch Bridge."""
from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path
from unittest import mock

from gate1_resolve_proof.resolve_bridge import launch_resolve_and_import
from karya_studio.autonomous_director import (
    export_autonomous_edit_for_resolve,
    plan_autonomous_edit,
)
from karya_studio.link_manager import LinkManager
from karya_studio.server import create_server


def _create_sample_asset_tree(tmp_path: Path) -> dict[str, Path]:
    """Create real lightweight dummy asset files on disk to verify zero-copy scanning & safe reset."""
    perm_luts = tmp_path / "Vault" / "LUTs"
    perm_trans = tmp_path / "Vault" / "Transitions"
    perm_sfx = tmp_path / "Vault" / "SFX"
    perm_bgm = tmp_path / "Vault" / "Primary_BGM"
    temp_raw = tmp_path / "TodayShoot" / "Raw"
    temp_audio_dir = tmp_path / "TodayShoot" / "Audio"

    for d in (perm_luts, perm_trans, perm_sfx, perm_bgm, temp_raw, temp_audio_dir):
        d.mkdir(parents=True, exist_ok=True)

    (perm_luts / "Monsoon_Teal_Gold.cube").write_text("TITLE \"Monsoon\"\n", encoding="utf-8")
    (perm_trans / "Whip_Dissolve.drfx").write_bytes(b"DRFX")
    (perm_sfx / "Sub_Riser_01.wav").write_bytes(b"RIFF")
    (perm_bgm / "Primary_Cinema_Score.wav").write_bytes(b"RIFF")

    for i in range(1, 5):
        (temp_raw / f"Clip_0{i}_Scene.mov").write_bytes(b"MOVDATA")
    temp_track = temp_audio_dir / "Today_Hero_Track.wav"
    temp_track.write_bytes(b"RIFF")

    return {
        "perm_luts": perm_luts,
        "perm_trans": perm_trans,
        "perm_sfx": perm_sfx,
        "perm_bgm": perm_bgm,
        "temp_raw": temp_raw,
        "temp_track": temp_track,
    }


def test_two_tier_link_manager_zero_copy_and_safe_reset(tmp_path: Path):
    tree = _create_sample_asset_tree(tmp_path)
    lm = LinkManager(db_path=tmp_path / "links.db")

    assert lm.add_link("permanent", "luts", str(tree["perm_luts"]))["ok"] is True
    assert lm.add_link("permanent", "transitions", str(tree["perm_trans"]))["ok"] is True
    assert lm.add_link("permanent", "sfx", str(tree["perm_sfx"]))["ok"] is True
    assert lm.add_link("permanent", "music_vault", str(tree["perm_bgm"]))["ok"] is True
    assert lm.add_link("temporary", "raw_footage", str(tree["temp_raw"]))["ok"] is True
    assert lm.add_link("temporary", "session_audio", str(tree["temp_track"]))["ok"] is True

    scan = lm.scan_all_linked_resources()
    assert scan["summary"]["temp_videos"] == 4
    assert scan["summary"]["temp_audios"] == 1
    assert scan["summary"]["perm_luts"] == 1
    assert scan["summary"]["perm_transitions"] == 1
    assert scan["summary"]["perm_sfx"] == 1
    assert scan["summary"]["perm_music_vault"] == 1

    # Safe Reset clears ONLY temporary links and deletes ZERO files on disk
    reset_res = lm.reset_temporary_links()
    assert reset_res["ok"] is True
    assert reset_res["removed_temporary_links"] == 2
    assert reset_res["permanent_links_preserved"] == 4
    assert reset_res["disk_files_deleted"] == 0

    listing = lm.list_links()
    assert listing["temporary_count"] == 0
    assert listing["permanent_count"] == 4
    # Confirm physical files on disk are completely untouched
    assert tree["temp_track"].exists()
    assert (tree["temp_raw"] / "Clip_01_Scene.mov").exists()


def test_autonomous_director_combines_temp_and_permanent_across_durations(tmp_path: Path):
    tree = _create_sample_asset_tree(tmp_path)
    lm = LinkManager(db_path=tmp_path / "links.db")
    lm.add_link("permanent", "luts", str(tree["perm_luts"]))
    lm.add_link("permanent", "transitions", str(tree["perm_trans"]))
    lm.add_link("permanent", "sfx", str(tree["perm_sfx"]))
    lm.add_link("permanent", "music_vault", str(tree["perm_bgm"]))
    lm.add_link("temporary", "raw_footage", str(tree["temp_raw"]))
    lm.add_link("temporary", "session_audio", str(tree["temp_track"]))

    # 30s auto-discover chooses brisk aura pacing & temporary session audio first
    plan_30 = plan_autonomous_edit(lm, target_duration_sec=30, creative_mode="auto_discover")
    bp30 = plan_30["autonomous_blueprint"]
    assert bp30["target_duration_sec"] == 30
    assert bp30["effective_mode"] == "glorification_aura"
    assert bp30["using_demo_footage"] is False
    assert bp30["linked_assets_used"]["audio_bed"]["name"] == "Today_Hero_Track.wav"
    assert bp30["linked_assets_used"]["audio_bed_origin"] == "temporary_session_audio"
    assert bp30["linked_assets_used"]["lut"]["name"] == "Monsoon_Teal_Gold.cube"
    assert bp30["linked_assets_used"]["sfx"]["name"] == "Sub_Riser_01.wav"
    assert bp30["linked_assets_used"]["transition"]["name"] == "Whip_Dissolve.drfx"

    # 60s & 120s auto-discover choose narrative suspense_twist arc
    plan_60 = plan_autonomous_edit(lm, target_duration_sec=60, creative_mode="auto_discover")
    assert plan_60["autonomous_blueprint"]["effective_mode"] == "suspense_twist"
    plan_120 = plan_autonomous_edit(lm, target_duration_sec=120, creative_mode="auto_discover")
    assert plan_120["autonomous_blueprint"]["effective_mode"] == "suspense_twist"

    # When temporary session audio is absent, automatically falls back to Permanent Primary Music Vault
    lm.reset_temporary_links()
    lm.add_link("temporary", "raw_footage", str(tree["temp_raw"]))
    plan_fallback = plan_autonomous_edit(lm, target_duration_sec=60, creative_mode="auto_discover")
    assets_fb = plan_fallback["autonomous_blueprint"]["linked_assets_used"]
    assert assets_fb["audio_bed_origin"] == "permanent_music_vault"
    assert assets_fb["audio_bed"]["name"] == "Primary_Cinema_Score.wav"

    # Full export produces real Gate 1 XML + OTIO bundle
    exp = export_autonomous_edit_for_resolve(lm, tmp_path / "exports", target_duration_sec=60)
    assert exp["ok"] is True
    assert Path(exp["export"]["xml_path"]).exists()
    assert exp["export"]["otio"]["ok"] is True
    assert exp["lut_hint_path"].endswith("Monsoon_Teal_Gold.cube")


def test_resolve_launch_and_import_honest_absent_and_mocked_success(tmp_path: Path):
    xml_f = tmp_path / "Test_Auto.xml"
    xml_f.write_text("<xmeml version=\"5\"/>", encoding="utf-8")

    # 1. Absent Resolve degrades honestly without faking launch or connection
    res_absent = launch_resolve_and_import(xml_f, auto_launch=True, wait_timeout_sec=0)
    assert res_absent["ok"] is False
    assert res_absent["status"] == "export_ready_awaiting_resolve_21_1"
    assert res_absent["resolve_launched"] is False
    assert len(res_absent["manual_instructions"]) >= 3

    # 2. Connected mocked Resolve Studio imports timeline & switches to edit page
    fake_tl = mock.MagicMock()
    fake_tl.GetName.return_value = "Test_Auto"
    fake_tl.GetSetting.return_value = "24"
    fake_tl.GetStartTimecode.return_value = "01:00:00:00"
    fake_tl.GetStartFrame.return_value = 86400
    fake_tl.GetEndFrame.return_value = 86760
    fake_tl.GetTrackCount.side_effect = lambda kind: 1 if kind == "video" else 2
    fake_tl.GetItemListInTrack.return_value = []
    fake_tl.GetMarkers.return_value = {}

    fake_mp = mock.MagicMock()
    fake_mp.ImportTimelineFromFile.return_value = fake_tl
    fake_proj = mock.MagicMock()
    fake_proj.GetName.return_value = "Karya_AutoEdit_Session"
    fake_proj.GetMediaPool.return_value = fake_mp
    fake_pm = mock.MagicMock()
    fake_pm.GetCurrentProject.return_value = fake_proj
    fake_resolve = mock.MagicMock()
    fake_resolve.GetProjectManager.return_value = fake_pm

    with mock.patch(
        "gate1_resolve_proof.resolve_bridge.discover_resolve_installation",
        return_value={"installed_detected": True, "resolve_executable": r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe"},
    ), mock.patch(
        "gate1_resolve_proof.resolve_bridge.connect_resolve",
        return_value={"connected": True, "_resolve_obj": fake_resolve},
    ):
        res_ok = launch_resolve_and_import(xml_f, auto_launch=False, lut_hint_path=r"D:\Vault\LUTs\Look.cube")
        assert res_ok["ok"] is True
        assert res_ok["status"] == "assembled_in_resolve"
        assert res_ok["timeline_imported"] is True
        fake_resolve.OpenPage.assert_called_once_with("edit")


def test_http_server_links_autonomous_and_resolve_handoff_endpoints(tmp_path: Path):
    lm = LinkManager(db_path=tmp_path / "srv_links.db")
    srv = create_server(host="127.0.0.1", port=0, link_manager=lm, exports_dir=tmp_path / "exports")
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"

        def post_json(path: str, payload: dict) -> dict:
            req = urllib.request.Request(
                f"{base}{path}",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as r:
                assert r.status == 200
                return json.loads(r.read().decode("utf-8"))

        seeded = post_json("/api/links/seed-demo", {})
        assert seeded["permanent_count"] == 4
        assert seeded["temporary_count"] == 2

        auto = post_json("/api/autonomous/plan", {"target_duration_sec": 30, "creative_mode": "auto_discover"})
        assert auto["ok"] is True
        assert auto["plan"]["action_count"] >= 10
        assert auto["autonomous_blueprint"]["target_duration_sec"] == 30

        handoff = post_json("/api/resolve/handoff", {"timeline": auto["timeline_preview"], "auto_launch": False})
        assert handoff["ok"] is True
        assert handoff["export"]["ok"] is True
        assert handoff["resolve_handoff"]["status"] == "export_ready_awaiting_resolve_21_1"

        reset = post_json("/api/links/reset-temp", {})
        assert reset["removed_temporary_links"] == 2
        assert reset["permanent_links_preserved"] == 4
    finally:
        srv.shutdown()
        srv.server_close()
