"""Automated tests for Learning Vault, Multi-Editor Style Library, Editable Creative Brief, and SQLite Clip Cache."""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from pathlib import Path

from karya_studio.choreography import (
    apply_choreography_plan_headless,
    export_timeline_for_resolve,
    generate_choreography_plan,
)
from karya_studio.clip_cache import ClipAnalysisCache
from karya_studio.creative_brief import generate_creative_brief
from karya_studio.learning_vault import LearningVault
from karya_studio.link_manager import LinkManager
from karya_studio.pipeline.orchestrator import run_specialized_pipeline
from karya_studio.server import create_server


def test_learning_vault_strict_bucket_isolation_and_offline_url_guard(tmp_path: Path):
    vault = LearningVault(db_path=tmp_path / "vault.db")

    # Online URL must be rejected cleanly in offline mode
    url_res = vault.add_entry(
        bucket="editor_style_patterns",
        title="YouTube Ref",
        principle_text="Watch this edit",
        source_path="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    )
    assert url_res["ok"] is False
    assert url_res.get("offline_url_rejected") is True

    g1 = vault.add_entry(
        bucket="general_principles",
        title="Hold Reaction Shots",
        principle_text="Hold emotional reactions slightly past dialogue ends for suspense.",
        source_label="Editing Craft Book",
        source_locator="Page 84",
        tags=["suspense", "reaction", "reel"],
    )
    assert g1["ok"] is True

    u1 = vault.add_entry(
        bucket="user_preferences",
        title="Keep Moody Blur",
        principle_text="Never remove moody handheld blur automatically.",
        source_label="User Review",
        tags=["blur", "suspense"],
    )
    assert u1["ok"] is True

    # Project B plot must NEVER leak into Project A or global search!
    p_b = vault.add_entry(
        bucket="project_context",
        title="Project B Secret Villain Twist",
        principle_text="In Project B the detective is secretly the brother.",
        project_id="project_beta",
        tags=["suspense", "twist", "reel"],
    )
    assert p_b["ok"] is True

    p_a = vault.add_entry(
        bucket="project_context",
        title="Project A Monsoon Courtyard",
        principle_text="Project A unfolds in a monsoon courtyard at dawn.",
        project_id="project_alpha",
        tags=["suspense", "monsoon"],
    )
    assert p_a["ok"] is True

    hits_alpha = vault.search_relevant_principles("suspense twist reel monsoon", include_project_id="project_alpha")
    hit_titles = [h["title"] for h in hits_alpha]
    assert "Hold Reaction Shots" in hit_titles
    assert "Project A Monsoon Courtyard" in hit_titles
    assert "Project B Secret Villain Twist" not in hit_titles

    # Explicit user promotion moves an entry cleanly into general_principles
    promoted = vault.update_entry(p_a["entry"]["id"], bucket="general_principles", title="Dawn Pacing Note")
    assert promoted["ok"] is True
    assert promoted["entry"]["bucket"] == "general_principles"
    assert promoted["entry"]["project_id"] == ""

    # Removal works cleanly
    rm = vault.remove_entry(p_b["entry"]["id"])
    assert rm["ok"] is True


def test_learning_vault_real_xml_otio_edl_import_and_style_blend(tmp_path: Path):
    vault = LearningVault(db_path=tmp_path / "styles.db")

    # Export a real Gate 1 FCP7 XML + OTIO timeline with J-cut and import as Editor A
    plan = generate_choreography_plan("suspense_twist")
    tl = apply_choreography_plan_headless(plan)
    exp = export_timeline_for_resolve(tl, tmp_path / "ref_exports")
    assert exp["ok"] is True

    imp_xml = vault.import_reference_timeline(exp["xml_path"], editor_name="Editor A (Suspense XML)")
    assert imp_xml["ok"] is True
    m_xml = imp_xml["entry"]["observable_metrics"]
    assert m_xml["shot_count"] == 5
    assert m_xml["jcut_or_overlap_count"] >= 1
    assert m_xml["avg_shot_sec"] > 0

    # Create a real CMX 3600 EDL with brisk cuts and import as Editor B
    edl_path = tmp_path / "brisk_reel.edl"
    edl_path.write_text(
        "\n".join([
            "TITLE: BRISK_REEL",
            "FCM: NON-DROP FRAME",
            "001  AX       V     C        01:00:00:00 01:00:01:12 01:00:00:00 01:00:01:12",
            "002  AX       V     C        01:00:02:00 01:00:03:06 01:00:01:12 01:00:02:18",
            "003  AX       V     C        01:00:04:00 01:00:05:12 01:00:02:18 01:00:04:06",
        ]),
        encoding="utf-8",
    )
    imp_edl = vault.import_reference_timeline(str(edl_path), editor_name="Editor B (Fast EDL)")
    assert imp_edl["ok"] is True
    assert imp_edl["entry"]["observable_metrics"]["shot_count"] == 3
    assert imp_edl["entry"]["observable_metrics"]["observable_pacing_class"] == "fast_kinetic"

    # Blend both editors' observable tendencies
    blended = vault.blend_editor_styles([imp_xml["entry"]["id"], imp_edl["entry"]["id"]])
    assert blended["ok"] is True
    assert len(blended["blended_from_editors"]) == 2
    assert blended["composite_tendencies"]["prefers_jcut_bridges"] is True
    assert blended["composite_tendencies"]["target_avg_shot_sec"] > 0


def test_creative_brief_exact_prompt_example_and_glorification_distinction(tmp_path: Path):
    vault = LearningVault(db_path=tmp_path / "brief_vault.db")
    vault.seed_starter_examples()

    # Exact Section 5 example prompt
    res = generate_creative_brief(
        mode="prompt_reference",
        behavior="suggest_improvements",
        prompt="I filmed a man speaking to camera. I want a powerful 45-second reel for my channel, but I don't know what kind of edit suits it.",
        learning_vault=vault,
    )
    assert res["ok"] is True
    bf = res["editable_brief"]
    assert bf["proposed_duration_sec"] == 45
    assert bf["duration_was_explicit"] is True
    assert "reel" in bf["inferred_format"].lower()
    assert bf["clarifying_question"] is not None
    assert len(bf["clarifying_question"]["choices"]) >= 2
    assert len(bf["influenced_by_vault_entries"]) >= 1

    # Mode 2 distinction: product vs idea vs character/person
    b_prod = generate_creative_brief(mode="intent_glorification", prompt="glorify this product launch watch")["editable_brief"]
    assert b_prod["glorification_target_type"] == "product"
    b_idea = generate_creative_brief(mode="intent_glorification", prompt="make this idea feel inspiring")["editable_brief"]
    assert b_idea["glorification_target_type"] == "idea"
    b_char = generate_creative_brief(mode="intent_glorification", prompt="make this person look powerful")["editable_brief"]
    assert b_char["glorification_target_type"] == "character/person"

    # Offline URL warning + missing coverage detection
    b_url = generate_creative_brief(
        mode="story_suspense",
        prompt="Match feel of https://youtu.be/abc123 and cut to a bustling crowd market reaction.",
        clips=[{"id": "c1", "name": "Courtyard.mov", "duration_sec": 3.0, "story_role": "Quiet courtyard"}],
    )["editable_brief"]
    assert b_url["offline_url_warning"] is True
    assert len(b_url["missing_coverage_notes"]) >= 1


def test_clip_cache_fingerprint_invalidation_and_no_16_clip_cap(tmp_path: Path):
    cache = ClipAnalysisCache(db_path=tmp_path / "cache.db")
    clip_file = tmp_path / "raw_clip.mov"
    clip_file.write_bytes(b"ORIGINAL_CLIP_BYTES")

    assert cache.get(str(clip_file)) is None
    assert cache.put(str(clip_file), probe={"duration_sec": 5.5, "fps": 24.0}) is True
    hit = cache.get(str(clip_file))
    assert hit is not None
    assert hit["probe"]["duration_sec"] == 5.5

    # Replacing/modifying the clip must automatically invalidate stale cache!
    time.sleep(0.02)
    clip_file.write_bytes(b"REPLACED_LONGER_CLIP_BYTES_V2")
    os.utime(clip_file, None)
    assert cache.get(str(clip_file)) is None

    # Clear all never touches original file on disk
    cache.put(str(clip_file), probe={"duration_sec": 7.0})
    clr = cache.clear_all()
    assert clr["disk_files_deleted"] == 0
    assert clip_file.exists()

    # No artificial 16-clip cap: create 22 clips in a linked folder and verify all 22 are indexed
    big_dir = tmp_path / "BigShoot"
    big_dir.mkdir()
    for i in range(1, 23):
        (big_dir / f"Take_{i:02d}.mov").write_bytes(b"MOV")

    lm = LinkManager(db_path=tmp_path / "lm.db")
    lm.add_link("temporary", "raw_footage", str(big_dir))
    vault = LearningVault(db_path=tmp_path / "v.db")
    vault.seed_starter_examples()

    out = run_specialized_pipeline(
        link_manager=lm,
        target_duration_sec=60,
        creative_mode="auto_discover",
        clip_cache=cache,
        learning_vault=vault,
    )
    assert out["ok"] is True
    assert out["autonomous_blueprint"]["indexed_clip_count"] == 22
    assert len(out["autonomous_blueprint"]["influenced_by_vault_entries"]) >= 1


def test_http_vault_brief_and_cache_routes(tmp_path: Path):
    lm = LinkManager(db_path=tmp_path / "lm.db")
    vault = LearningVault(db_path=tmp_path / "v.db")
    cache = ClipAnalysisCache(db_path=tmp_path / "c.db")
    srv = create_server(host="127.0.0.1", port=0, link_manager=lm, exports_dir=tmp_path / "exp", learning_vault=vault, clip_cache=cache)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"

        def post(path: str, obj: dict) -> dict:
            req = urllib.request.Request(
                f"{base}{path}",
                data=json.dumps(obj).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as r:
                assert r.status == 200
                return json.loads(r.read().decode("utf-8"))

        seeded = post("/api/vault/seed-examples", {})
        assert seeded["total_entries"] >= 4

        style_ids = [e["id"] for e in seeded["buckets"]["editor_style_patterns"]]
        blended = post("/api/vault/blend-styles", {"entry_ids": style_ids})
        assert blended["ok"] is True

        brief = post("/api/brief/generate", {
            "mode": "prompt_reference",
            "behavior": "suggest_improvements",
            "prompt": "Make a powerful 45-second reel of a man speaking to camera, I don't know what edit suits it.",
        })
        assert brief["ok"] is True
        assert brief["editable_brief"]["proposed_duration_sec"] == 45
        assert len(brief["editable_brief"]["influenced_by_vault_entries"]) >= 1

        with urllib.request.urlopen(f"{base}/api/cache/stats") as r:
            st = json.loads(r.read().decode("utf-8"))
            assert st["ok"] is True
    finally:
        srv.shutdown()
        srv.server_close()
