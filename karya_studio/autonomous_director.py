"""
Karya's Studio — Autonomous Discovery & Duration-Budgeted Director (100% Offline).

Handles the open-ended workflow where the user links raw footage folders + optional audio
(Temporary Links) alongside Permanent Vault links (LUTs, Transitions, SFX, Primary Music),
picks a Target Duration (30s / 60s / 120s / custom), and lets Karya decide what meaningful
edit can be built — then outputs atomic Visible Choreography actions AND a verified
DaVinci Resolve Studio 21.1 XML/OTIO handoff package.

Offline-First Guarantee:
  - Zero cloud APIs (no Gemini / OpenAI / Anthropic calls).
  - Probes real files locally via ffprobe when available; honestly flags 'file_inventory_only'
    when ffprobe is absent instead of fabricating technical specs.
  - Designed to hook into local Ollama (qwen2.5vl:7b + qwen2.5:14b) and faster-whisper in Gate 2;
    reports 'deterministic_offline_planner' candidly when Ollama is not running.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from gate1_resolve_proof.media_probe import probe_media_file
from karya_studio.choreography import (
    apply_choreography_plan_headless,
    export_timeline_for_resolve,
    get_sample_clips,
)
from karya_studio.link_manager import LinkManager

DURATION_PRESETS: Dict[int, Dict[str, Any]] = {
    30: {
        "label": "30s Punchy Hook / Reel",
        "target_shot_sec": 2.4,
        "hook_sec": 2.6,
        "pacing": "brisk",
        "title_text": "30-SECOND CUT",
    },
    60: {
        "label": "1-Minute Story Cut",
        "target_shot_sec": 3.0,
        "hook_sec": 3.0,
        "pacing": "balanced_narrative",
        "title_text": "THREE HOURS EARLIER",
    },
    120: {
        "label": "2-Minute Extended Cinema Cut",
        "target_shot_sec": 3.4,
        "hook_sec": 3.4,
        "pacing": "atmospheric_cinema",
        "title_text": "CHAPTER I — MONSOON",
    },
}


def _preset_for_duration(target_duration_sec: int) -> Dict[str, Any]:
    clamped = max(10, min(600, int(target_duration_sec)))
    if clamped <= 40:
        base = dict(DURATION_PRESETS[30])
    elif clamped <= 85:
        base = dict(DURATION_PRESETS[60])
    else:
        base = dict(DURATION_PRESETS[120])
    base["target_duration_sec"] = clamped
    return base


def _build_clip_candidates_from_disk(
    video_entries: List[Dict[str, Any]],
    max_clips: int = 16,
) -> Dict[str, Any]:
    """
    Convert real on-disk video files from Temporary Links into clip candidates.
    Uses real ffprobe when present; falls back cleanly with honest probe_mode reporting.
    """
    has_ffprobe = shutil.which("ffprobe") is not None
    clips: List[Dict[str, Any]] = []
    warnings: List[str] = []

    palettes = [
        ["#1d2b3a", "#3c526b", "#c58f5b"],
        ["#2e1e16", "#8c4f2b", "#f2b866"],
        ["#1f1722", "#6d2932", "#e59866"],
        ["#0e1f26", "#1d4e5f", "#4cc9f0"],
        ["#1a120b", "#7a3b12", "#f5a623"],
    ]

    for idx, entry in enumerate(video_entries[:max_clips], start=1):
        fpath = entry["path"]
        dur = 4.0
        fps = 24.0
        width = 1920
        height = 1080
        audio_ch = 2
        audio_layout = "stereo"
        probed = False

        if has_ffprobe:
            try:
                meta = probe_media_file(fpath)
                dur = max(0.5, float(meta.duration_sec or 4.0))
                fps = float(meta.video_fps_float or 24.0)
                width = int(meta.width or 1920)
                height = int(meta.height or 1080)
                audio_ch = int(meta.audio_channels or 0)
                audio_layout = meta.audio_channel_layout or ("stereo" if audio_ch == 2 else "none")
                probed = True
                for w in meta.warnings:
                    warnings.append(f"{entry['name']}: {w}")
            except Exception as exc:
                warnings.append(f"{entry['name']}: ffprobe failed ({exc}); using conservative metadata.")

        clips.append({
            "id": f"disk_clip_{idx:02d}",
            "name": entry["name"],
            "source_path": fpath,
            "duration_sec": round(dur, 3),
            "fps": round(fps, 3),
            "width": width,
            "height": height,
            "audio_channels": audio_ch,
            "audio_channel_layout": audio_layout,
            "shot_type": "Linked Disk Footage",
            "story_role": f"Discovered from {entry.get('link_label', 'Temporary Folder')}",
            "mood": "Real linked footage",
            "intentional_blur": False,
            "palette": palettes[(idx - 1) % len(palettes)],
            "prop_label": entry["name"],
            "dialogue_snippet": "(Local Whisper transcript runs in Gate 2 on GPU)",
            "is_demo_sample": False,
            "ffprobe_verified": probed,
        })

    return {
        "clips": clips,
        "probe_mode": "ffprobe_verified" if has_ffprobe else "file_inventory_only",
        "warnings": warnings,
    }


def _select_supporting_assets(scan: Dict[str, Any]) -> Dict[str, Any]:
    """
    Resolve which Temporary and Permanent linked assets are used to fulfill the edit:
      - Audio bed: Temporary Session Audio first, else Permanent Primary Music Vault.
      - LUT, Transition, SFX: pulled automatically from Permanent Links.
    """
    inv = scan["inventory"]
    links = scan["links"]
    perm_links = links["permanent"]
    temp_links = links["temporary"]

    def _first_asset_or_virtual(real_list: List[Dict[str, Any]], link_pool: List[Dict[str, Any]], cat: str, virtual_name: str) -> Optional[Dict[str, Any]]:
        if real_list:
            top = real_list[0]
            return {
                "name": top["name"],
                "path": top["path"],
                "tier": top["tier"],
                "source_link": top.get("link_label", ""),
                "is_virtual_demo": False,
            }
        vlink = next((lk for lk in link_pool if lk["category"] == cat), None)
        if vlink:
            return {
                "name": virtual_name if not vlink["is_file"] else vlink["label"],
                "path": vlink["path"],
                "tier": vlink["tier"],
                "source_link": vlink["label"],
                "is_virtual_demo": bool(vlink["is_demo_virtual"] or not vlink["exists_on_disk"]),
            }
        return None

    # Prefer temporary session audio; fall back to permanent primary music vault
    temp_audio = _first_asset_or_virtual(inv["temp_audios"], temp_links, "session_audio", "Session_Audio_Bed.wav")
    perm_music = _first_asset_or_virtual(inv["perm_music_vault"], perm_links, "music_vault", "Primary_Vault_Cinema_Underscore.wav")
    chosen_audio = temp_audio or perm_music

    chosen_lut = _first_asset_or_virtual(inv["perm_luts"], perm_links, "luts", "Karya_Monsoon_Cinema_Rec709.cube")
    chosen_transition = _first_asset_or_virtual(inv["perm_transitions"], perm_links, "transitions", "Subtle_Film_Dissolve.drfx")
    chosen_sfx = _first_asset_or_virtual(inv["perm_sfx"], perm_links, "sfx", "Low_Sub_Riser_Transition.wav")

    return {
        "audio_bed": chosen_audio,
        "audio_bed_origin": (
            "temporary_session_audio" if temp_audio else ("permanent_music_vault" if perm_music else "none_linked")
        ),
        "primary_vault_music_available": perm_music is not None,
        "lut": chosen_lut,
        "transition": chosen_transition,
        "sfx": chosen_sfx,
    }


def plan_autonomous_edit(
    link_manager: LinkManager,
    target_duration_sec: int = 60,
    creative_mode: str = "auto_discover",
    story_prompt: str = "",
) -> Dict[str, Any]:
    """
    Scan Permanent + Temporary links, discover available raw clips + supporting audio/LUTs/SFX,
    compute an honest duration-budgeted editorial plan, and emit Visible Choreography EditActions.
    """
    preset = _preset_for_duration(target_duration_sec)
    target_sec = int(preset["target_duration_sec"])
    scan = link_manager.scan_all_linked_resources()
    support = _select_supporting_assets(scan)

    real_videos = scan["inventory"]["temp_videos"]
    using_demo_footage = False
    probe_mode = "demo_sample_clips"
    warnings: List[str] = []

    if real_videos:
        built = _build_clip_candidates_from_disk(real_videos)
        clips = built["clips"]
        probe_mode = built["probe_mode"]
        warnings.extend(built["warnings"])
    else:
        using_demo_footage = True
        clips = get_sample_clips()
        if scan["links"]["temporary_count"] == 0:
            warnings.append(
                "No Temporary Raw Footage folder is linked yet; previewing Autonomous Director with Karya's 5 sample cinema clips."
            )
        else:
            warnings.append(
                "Temporary links currently point to virtual demo paths (or folders not mounted on this OS); using sample cinema clips for live choreography preview."
            )

    raw_total_sec = round(sum(float(c.get("duration_sec", 3.0)) for c in clips), 2)
    if raw_total_sec < target_sec:
        warnings.append(
            f"Available source footage totals {raw_total_sec:.1f}s vs requested {target_sec}s target. "
            "Karya will never silently loop clips; building the strongest non-repeating cut within real source handles."
        )

    # Choose effective editorial strategy when user selects "auto_discover"
    effective_mode = creative_mode
    discovery_rationale = ""
    if creative_mode == "auto_discover":
        if target_sec <= 40:
            effective_mode = "glorification_aura"
            discovery_rationale = (
                f"Auto-Discovered for {target_sec}s: High-impact opening hook + punchy rhythmic cuts + 1.28x hero framing "
                "designed to hold viewer retention in a short 30s runtime."
            )
        else:
            effective_mode = "suspense_twist"
            discovery_rationale = (
                f"Auto-Discovered for {target_sec}s: Cold-open narrative hook (last clip → #1), circular finale callback "
                "(first clip → last), checkerboarded A2 J-cut dialogue lead, and gentle exposure finishing."
            )
    else:
        discovery_rationale = f"User selected '{creative_mode}' mode budgeted toward a {target_sec}s runtime target."

    # Build atomic Visible Choreography EditActions budgeted to target_duration_sec
    actions: List[Dict[str, Any]] = []
    step = 0

    def add(kind: str, micro_label: str, detail: str, **payload: Any) -> None:
        nonlocal step
        step += 1
        actions.append({
            "step": step,
            "kind": kind,
            "micro_label": micro_label,
            "detail": detail,
            **payload,
        })

    # Respect duration budget by selecting enough clips to fit target_sec (never silently dropping below 3 if available)
    selected_clips: List[Dict[str, Any]] = []
    budget_used = 0.0
    for c in clips:
        dur = float(c.get("duration_sec", 3.0))
        if len(selected_clips) >= 3 and budget_used + min(dur, preset["target_shot_sec"]) > target_sec:
            break
        selected_clips.append(c)
        budget_used += dur

    # Phase 1: Visibly link & import clips from Temporary Folder onto V1
    for idx, c in enumerate(selected_clips):
        dur = float(c.get("duration_sec", 3.0))
        # For tight 30s cuts with long clips, trim smartly toward target_shot_sec while leaving head handles
        planned_in = 0.0
        planned_out = dur
        if dur > preset["target_shot_sec"] + 1.2 and effective_mode != "exact_obey":
            planned_in = round(min(0.6, dur * 0.15), 2)
            planned_out = round(min(dur, planned_in + preset["target_shot_sec"]), 2)

        add(
            "import_clip",
            f"Linking {c['name']} → V1 ({target_sec}s plan)",
            f"Pulling clip #{idx + 1} zero-copy from Temporary Linked Folder onto V1.",
            clip_id=c["id"],
            insert_index=idx,
            in_sec=planned_in,
            out_sec=planned_out,
        )

    n = len(selected_clips)
    if effective_mode == "exact_obey":
        add(
            "add_marker",
            f"Exact Obey Mode ({target_sec}s): Zero reordering applied",
            "Preserving exact folder order with zero creative overrides.",
            clip_id=selected_clips[0]["id"],
            marker_name="Exact Obey Verified",
            marker_color="GREEN",
            comment="Autonomous discovery respected Exact Obey mode.",
        )
    elif effective_mode == "suspense_twist" and n >= 3:
        last_clip = selected_clips[-1]
        first_clip = selected_clips[0]
        add(
            "reorder_clip",
            f"Autonomous Story Arc: Moving {last_clip['name']} → Opening Hook",
            f"Strongest visual climax moved to #1 to anchor the {target_sec}s cut.",
            clip_id=last_clip["id"],
            from_index=n - 1,
            to_index=0,
            badge_tag=f"#{n} → #1 HOOK",
        )
        add(
            "reorder_clip",
            f"Autonomous Story Arc: Sliding {first_clip['name']} → Finale Callback",
            "Establishing calm shot becomes a circular ending.",
            clip_id=first_clip["id"],
            from_index=1,
            to_index=n - 1,
            badge_tag=f"#1 → #{n} FINALE",
        )
        add(
            "add_title",
            f"Placing Title Card: '{preset['title_text']}'",
            f"Adding narrative title card on V3 tailored for {preset['label']}.",
            after_clip_id=last_clip["id"],
            title_text=preset["title_text"],
            duration_sec=1.5,
        )
        c2 = selected_clips[1]
        c2_dur = float(c2.get("duration_sec", 2.8))
        if c2_dur > 2.2:
            add(
                "trim_clip",
                f"Pacing trim on {c2['name']} for {target_sec}s cadence",
                "Tightening insert shot to sharpen rhythmic tension before dialogue.",
                clip_id=c2["id"],
                in_sec=0.35,
                out_sec=round(min(c2_dur, 2.35), 2),
            )
        c3 = selected_clips[2]
        add(
            "apply_zoom",
            "Adding 1.22× emotional zoom punch-in",
            "Animating Inspector Zoom slider live on the peak confrontation shot.",
            clip_id=c3["id"],
            zoom=1.22,
            pan_y=-4,
        )
        add(
            "apply_jcut",
            "Checkerboarding 0.50s J-cut audio lead onto A2",
            "Creating a real 0.60s source head handle and placing audio pre-lap on track A2 (zero A1 overlap).",
            clip_id=c3["id"],
            ensure_min_in_sec=0.60,
            audio_lead_sec=0.50,
        )
        blur_clip = next((c for c in selected_clips if c.get("intentional_blur")), None)
        if blur_clip:
            add(
                "add_marker",
                "Preserving intentional moody blur (user review)",
                "Flagged cinematic blur as intentional texture; never auto-deleted.",
                clip_id=blur_clip["id"],
                marker_name="Intentional Blur Preserved",
                marker_color="CYAN",
                comment="Retained per Karya non-destructive creative policy.",
            )
        lut_note = f" + Permanent LUT ({support['lut']['name']})" if support["lut"] else ""
        add(
            "apply_color",
            f"Applying balanced shadow lift{lut_note}",
            "Lifting underexposed dawn shadows + referencing linked Permanent Vault LUT for Resolve Color page.",
            clip_id=first_clip["id"],
            exposure=0.12,
            contrast=1.08,
            temperature=0.08,
            saturation=1.04,
            halation=0.16,
        )
    elif n >= 3:
        # glorification_aura (default for brisk 30s cuts)
        lead_idx = 3 if n >= 4 else 1
        add(
            "reorder_clip",
            f"30s Rhythm Build: Moving {selected_clips[lead_idx]['name']} → #1",
            "Opening on high-energy motion beat for immediate retention.",
            clip_id=selected_clips[lead_idx]["id"],
            from_index=lead_idx,
            to_index=0,
            badge_tag=f"#{lead_idx + 1} → #1 BUILD",
        )
        add(
            "reorder_clip",
            f"30s Drop: Sliding {selected_clips[-1]['name']} → #2 Hero Entry",
            "Bringing the strongest close-up into beat #2 for rapid impact.",
            clip_id=selected_clips[-1]["id"],
            from_index=n - 1,
            to_index=1,
            badge_tag=f"#{n} → #2 DROP",
        )
        add(
            "apply_zoom",
            "Adding 1.28× impact zoom punch-in",
            "Framing hero entry tighter for 30s energy arc.",
            clip_id=selected_clips[-1]["id"],
            zoom=1.28,
            pan_y=-3,
        )
        add(
            "apply_speed",
            "Applying 0.50× slow-mo impact (optical-flow review marker)",
            "Slowing climax reveal to 0.50× for dramatic contrast.",
            clip_id=selected_clips[-1]["id"],
            speed=0.50,
        )
        add(
            "apply_jcut",
            "Adding 0.45s J-cut audio pre-lap on A2",
            "Setting real source head handle and leading climax audio on checkerboarded A2.",
            clip_id=selected_clips[-1]["id"],
            ensure_min_in_sec=0.55,
            audio_lead_sec=0.45,
        )
        lut_note = f" + Permanent LUT ({support['lut']['name']})" if support["lut"] else ""
        add(
            "apply_color",
            f"Applying high-contrast cinema grade{lut_note}",
            "Deepening contrast & warmth on climax shot + referencing Permanent LUT.",
            clip_id=selected_clips[-1]["id"],
            exposure=0.04,
            contrast=1.18,
            temperature=0.11,
            saturation=1.10,
            halation=0.20,
        )
        add(
            "add_title",
            f"Adding Title Card: '{preset['title_text']}'",
            "Adding bold kinetic title cue on V3.",
            after_clip_id=selected_clips[lead_idx]["id"],
            title_text=preset["title_text"],
            duration_sec=1.3,
        )

    # Record explicit markers for linked Temporary Audio / Permanent Vault Assets used!
    asset_summary_parts = []
    if support["audio_bed"]:
        asset_summary_parts.append(f"Audio ({support['audio_bed']['tier']}): {support['audio_bed']['name']}")
    if support["lut"]:
        asset_summary_parts.append(f"LUT (permanent): {support['lut']['name']}")
    if support["transition"]:
        asset_summary_parts.append(f"Transition (permanent): {support['transition']['name']}")
    if support["sfx"]:
        asset_summary_parts.append(f"SFX (permanent): {support['sfx']['name']}")

    if asset_summary_parts and selected_clips:
        add(
            "add_marker",
            f"Linked Vault Applied: {support['audio_bed']['name'] if support['audio_bed'] else 'Permanent Assets'}",
            "Combining Temporary session resources with Permanent Vault links: " + " | ".join(asset_summary_parts),
            clip_id=selected_clips[0]["id"],
            marker_name="Linked Assets Applied",
            marker_color="PURPLE",
            comment=" | ".join(asset_summary_parts),
        )

    plan = {
        "ok": True,
        "mode": effective_mode,
        "requested_mode": creative_mode,
        "mode_label": f"Autonomous Director — {preset['label']}",
        "story_prompt": story_prompt,
        "target_duration_sec": target_sec,
        "action_count": len(actions),
        "actions": actions,
    }

    headless_tl = apply_choreography_plan_headless(plan, clips=selected_clips)
    achieved_sec = round(sum(float(c["duration_sec"]) for c in headless_tl["v1"]), 2)
    headless_tl["name"] = f"Karya_Auto_{target_sec}s_{effective_mode}"

    return {
        "ok": True,
        "autonomous_blueprint": {
            "target_duration_sec": target_sec,
            "preset_label": preset["label"],
            "raw_source_total_sec": raw_total_sec,
            "achieved_timeline_sec": achieved_sec,
            "effective_mode": effective_mode,
            "rationale": discovery_rationale,
            "using_demo_footage": using_demo_footage,
            "probe_mode": probe_mode,
            "reasoning_engine": "deterministic_offline_planner (local Ollama qwen2.5vl:7b / qwen2.5:14b hook ready for Gate 2; zero cloud APIs)",
            "linked_assets_used": support,
            "warnings": warnings,
        },
        "clips": selected_clips,
        "plan": plan,
        "timeline_preview": headless_tl,
    }


def export_autonomous_edit_for_resolve(
    link_manager: LinkManager,
    out_dir: Path,
    target_duration_sec: int = 60,
    creative_mode: str = "auto_discover",
    story_prompt: str = "",
) -> Dict[str, Any]:
    """Convenience runner: plan autonomously and export real Gate 1 FCP7 XML + OTIO bundle."""
    planned = plan_autonomous_edit(
        link_manager=link_manager,
        target_duration_sec=target_duration_sec,
        creative_mode=creative_mode,
        story_prompt=story_prompt,
    )
    export_res = export_timeline_for_resolve(planned["timeline_preview"], out_dir)
    lut = planned["autonomous_blueprint"]["linked_assets_used"].get("lut")
    audio_bed = planned["autonomous_blueprint"]["linked_assets_used"].get("audio_bed")

    media_paths = [c["source_path"] for c in planned["clips"]]
    if audio_bed and audio_bed.get("path"):
        media_paths.append(audio_bed["path"])

    return {
        "ok": bool(export_res.get("ok")),
        "autonomous_blueprint": planned["autonomous_blueprint"],
        "export": export_res,
        "media_paths": media_paths,
        "lut_hint_path": lut["path"] if lut else None,
    }
