"""
Visible Auto-Editor Choreography Engine.

Converts an editorial intent (Suspense/Twist, Character Glorification/Aura, or Exact Obey)
into an ordered list of atomic, reversible, visibly animated EditAction steps that:
  1. Move the virtual Ghost Cursor across Media Pool -> Timeline -> Inspector sliders.
  2. Drive smooth FLIP slide/swap timeline animations when clips reorder.
  3. Sync the live Playhead & Program Monitor preview as zoom/color/speed/J-cut sliders move.
  4. Display plain-language floating micro-labels explaining every decision.
  5. Export the final (or user-modified) timeline to real Gate 1 FCP7 XML + OTIO for Resolve 21.1.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from gate1_resolve_proof.timeline_interchange import (
    TimelineClipSpec,
    TimelineMarkerSpec,
    TimelineSpec,
    build_roundtrip_limitations_report,
    export_fcp7_xml,
    export_otio,
)


@dataclass
class DemoClip:
    id: str
    name: str
    source_path: str
    duration_sec: float
    fps: float = 24.0
    width: int = 1920
    height: int = 1080
    audio_channels: int = 2
    audio_channel_layout: str = "stereo"
    shot_type: str = "Medium"
    story_role: str = ""
    mood: str = ""
    intentional_blur: bool = False
    palette: List[str] = field(default_factory=list)
    prop_label: str = ""
    dialogue_snippet: str = ""
    is_demo_sample: bool = True


DEFAULT_SAMPLE_CLIPS: List[DemoClip] = [
    DemoClip(
        id="clip_01",
        name="Shot_01_Courtyard_Dawn.mov",
        source_path=r"G:\Karya_Samples\Episode_01\Shot_01_Courtyard_Dawn.mov",
        duration_sec=3.2,
        shot_type="Wide Establishing",
        story_role="Opening calm — Indian courtyard at dawn",
        mood="Quiet, slightly underexposed",
        palette=["#1d2b3a", "#3c526b", "#c58f5b"],
        prop_label="Brass lantern & misty steps",
        dialogue_snippet="(Subtle morning birds & distant temple bell)",
    ),
    DemoClip(
        id="clip_02",
        name="Shot_02_Chai_Steam_Table.mov",
        source_path=r"G:\Karya_Samples\Episode_01\Shot_02_Chai_Steam_Table.mov",
        duration_sec=2.8,
        shot_type="Symbolic Insert",
        story_role="Visual subtext — steaming kulhad chai in foreground",
        mood="Simmering domestic tension",
        palette=["#2e1e16", "#8c4f2b", "#f2b866"],
        prop_label="Steaming kulhad chai cup",
        dialogue_snippet="\"Tumne mujhse yeh baat chhupayi kyun?\"",
    ),
    DemoClip(
        id="clip_03",
        name="Shot_03_Heated_Exchange.mov",
        source_path=r"G:\Karya_Samples\Episode_01\Shot_03_Heated_Exchange.mov",
        duration_sec=3.6,
        shot_type="Medium Close-Up",
        story_role="Confrontation peak & facial reaction",
        mood="High emotional intensity",
        palette=["#1f1722", "#6d2932", "#e59866"],
        prop_label="Clenched letter on wooden desk",
        dialogue_snippet="\"Sach jaanna chahte ho? Toh pehle us raat ki baat suno...\"",
    ),
    DemoClip(
        id="clip_04",
        name="Shot_04_Monsoon_Street_Blur.mov",
        source_path=r"G:\Karya_Samples\Episode_01\Shot_04_Monsoon_Street_Blur.mov",
        duration_sec=3.0,
        shot_type="Handheld Tracking",
        story_role="Memory flashback in monsoon rain (intentional moody blur)",
        mood="Mysterious, cinematic bokeh",
        intentional_blur=True,
        palette=["#0e1f26", "#1d4e5f", "#4cc9f0"],
        prop_label="Neon rain reflections on wet asphalt",
        dialogue_snippet="(Rain ambience + low cello breath)",
    ),
    DemoClip(
        id="clip_05",
        name="Shot_05_The_Twist_Reveal.mov",
        source_path=r"G:\Karya_Samples\Episode_01\Shot_05_The_Twist_Reveal.mov",
        duration_sec=3.4,
        shot_type="Tight Close-Up",
        story_role="Climax twist reveal — strongest visual hook",
        mood="Shocking, razor-sharp golden rim light",
        palette=["#1a120b", "#7a3b12", "#f5a623"],
        prop_label="Unsealed photograph under warm lamp",
        dialogue_snippet="\"Kyunki us tasveer mein jo tha... woh main nahi tha.\"",
    ),
]


def get_sample_clips() -> List[Dict[str, Any]]:
    return [asdict(c) for c in DEFAULT_SAMPLE_CLIPS]


def generate_choreography_plan(
    mode: str = "suspense_twist",
    story_prompt: str = "",
    clips: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Build an ordered sequence of real atomic EditActions that the Karya Companion UI
    visibly executes with Ghost Cursor + FLIP clip swaps + live Playhead/Preview sync.
    """
    pool = clips if clips else get_sample_clips()
    if not pool:
        return {"ok": False, "error": "No clips available in Media Pool."}

    actions: List[Dict[str, Any]] = []
    step_id = 0

    def add(kind: str, micro_label: str, detail: str, **payload: Any) -> None:
        nonlocal step_id
        step_id += 1
        actions.append({
            "step": step_id,
            "kind": kind,
            "micro_label": micro_label,
            "detail": detail,
            **payload,
        })

    # Phase 1: Visibly drag & drop every clip from Media Pool onto V1 one by one
    for idx, clip in enumerate(pool):
        dur = float(clip.get("duration_sec", 3.0))
        add(
            "import_clip",
            f"Importing {clip['name']} → V1",
            f"Dragging clip #{idx + 1} from Media Pool onto timeline track V1 (zero-copy link).",
            clip_id=clip["id"],
            insert_index=idx,
            in_sec=0.0,
            out_sec=dur,
        )

    if mode == "exact_obey":
        add(
            "add_marker",
            "Exact Obey Mode: Strict 1→5 order preserved",
            "Zero creative reordering, trims, or unsolicited effects applied per Exact Instruction Mode.",
            clip_id=pool[0]["id"],
            marker_name="Exact Obey Verified",
            marker_color="GREEN",
            comment="Strict user clip ordering preserved with zero creative overrides.",
        )
        return {
            "ok": True,
            "mode": mode,
            "mode_label": "Exact Instruction Mode (Zero Creative Override)",
            "story_prompt": story_prompt,
            "action_count": len(actions),
            "actions": actions,
        }

    n = len(pool)
    if mode == "suspense_twist" and n >= 3:
        last_clip = pool[-1]
        first_clip = pool[0]

        # Step: Smoothly slide LAST clip -> FIRST position (Opening Hook!)
        add(
            "reorder_clip",
            f"Moving last clip ({last_clip['name']}) → Opening Hook",
            "Story twist lands stronger as a cold-open hook; smoothly gliding Shot 5 to position #1.",
            clip_id=last_clip["id"],
            from_index=n - 1,
            to_index=0,
            badge_tag=f"#{n} → #1 HOOK",
        )

        # Now original first clip sits at index 1 -> smoothly slide it to LAST position (Finale Callback!)
        add(
            "reorder_clip",
            f"Sliding first clip ({first_clip['name']}) → Finale Callback",
            "Moving the calm dawn establishing shot to the end to create a poignant circular ending.",
            clip_id=first_clip["id"],
            from_index=1,
            to_index=n - 1,
            badge_tag=f"#1 → #{n} FINALE",
        )

        # Kinetic title bridge right after cold-open hook
        add(
            "add_title",
            "Placing Title Card: 'THREE HOURS EARLIER'",
            "Adding narrative flashback title on V3 directly after the cold-open hook.",
            after_clip_id=last_clip["id"],
            title_text="THREE HOURS EARLIER",
            duration_sec=1.6,
        )

        # Tighten pacing on Shot 02 (symbolic insert)
        if n >= 2:
            c2 = pool[1]
            add(
                "trim_clip",
                f"Adjusting pacing: tightening {c2['name']} to 2.1s",
                "Trimming dead air so the steaming chai insert builds brisk suspense into dialogue.",
                clip_id=c2["id"],
                in_sec=0.35,
                out_sec=min(float(c2["duration_sec"]), 2.45),
            )

        # Zoom punch-in + checkerboarded J-cut audio lead on Shot 03 (confrontation)
        if n >= 3:
            c3 = pool[2]
            add(
                "apply_zoom",
                "Adding 1.22× zoom punch-in on emotional reaction",
                "Dragging Inspector Zoom slider from 1.00× to 1.22× on the dialogue peak.",
                clip_id=c3["id"],
                zoom=1.22,
                pan_y=-4,
            )
            add(
                "apply_jcut",
                "Checkerboarding 0.50s J-cut audio lead onto A2 (with 0.60s source handle)",
                "Setting 0.60s source head handle and pulling dialogue audio 12 frames ahead on A2 (zero A1 collision).",
                clip_id=c3["id"],
                ensure_min_in_sec=0.60,
                audio_lead_sec=0.50,
            )

        # Respect intentional moody blur on Shot 04
        blur_clip = next((c for c in pool if c.get("intentional_blur")), None)
        if blur_clip:
            add(
                "add_marker",
                "Keeping intentional moody blur (never auto-deleted)",
                "Flagged handheld bokeh/blur as cinematic texture; preserved for user review.",
                clip_id=blur_clip["id"],
                marker_name="Intentional Blur Preserved",
                marker_color="CYAN",
                comment="Moody handheld blur retained per Section 5.3 policy.",
            )

        # Need-based color exposure lift & warmth on underexposed Courtyard Dawn finale
        add(
            "apply_color",
            "Lifting shadows (+0.12 EV) & adding subtle halation",
            "Courtyard shot measured underexposed; lifting exposure gently & warming highlights without crushing skin tones.",
            clip_id=first_clip["id"],
            exposure=0.12,
            contrast=1.08,
            temperature=0.08,
            saturation=1.04,
            halation=0.16,
        )

    elif mode == "glorification_aura" and n >= 3:
        # Move atmospheric rain shot first & climax hero reveal second
        if n >= 4:
            add(
                "reorder_clip",
                f"Moving {pool[3]['name']} → Position #1 (Mood Build)",
                "Opening with moody rain tracking shot to build hero aura before the reveal.",
                clip_id=pool[3]["id"],
                from_index=3,
                to_index=0,
                badge_tag="#4 → #1 BUILD",
            )
        add(
            "reorder_clip",
            f"Sliding {pool[-1]['name']} → Position #2 (Hero Entry)",
            "Bringing the sharpest rim-lit close-up forward as the climax drop.",
            clip_id=pool[-1]["id"],
            from_index=n - 1,
            to_index=1,
            badge_tag=f"#{n} → #2 DROP",
        )
        add(
            "trim_clip",
            "Tightening beat cut to 1.8s energy arc",
            "Shortening build-up clip for rhythmic impact before the hero entry.",
            clip_id=pool[3]["id"] if n >= 4 else pool[0]["id"],
            in_sec=0.4,
            out_sec=2.2,
        )
        add(
            "apply_zoom",
            "Adding 1.28× impact zoom punch-in",
            "Sliding Zoom to 1.28× for dramatic character glorification framing.",
            clip_id=pool[-1]["id"],
            zoom=1.28,
            pan_y=-3,
        )
        add(
            "apply_speed",
            "Applying 0.50× slow-mo impact (optical-flow warning noted)",
            "Slowing climax reveal to 0.50×; flagged with source FPS warning for Resolve Retime review.",
            clip_id=pool[-1]["id"],
            speed=0.50,
        )
        add(
            "apply_jcut",
            "Adding 0.45s J-cut audio pre-lap on A2 (with 0.55s source handle)",
            "Setting source head handle and bringing climax sound in early on checkerboarded track A2.",
            clip_id=pool[-1]["id"],
            ensure_min_in_sec=0.55,
            audio_lead_sec=0.45,
        )
        add(
            "apply_color",
            "Applying high-contrast cinema grade (+1.18 contrast)",
            "Deepening contrast & golden warmth on hero close-up with subtle film halation.",
            clip_id=pool[-1]["id"],
            exposure=0.04,
            contrast=1.18,
            temperature=0.11,
            saturation=1.10,
            halation=0.20,
        )
        add(
            "add_title",
            "Adding Title Card: 'ENTER THE STORM'",
            "Placing bold kinetic chapter title on V3.",
            after_clip_id=pool[3]["id"] if n >= 4 else pool[0]["id"],
            title_text="ENTER THE STORM",
            duration_sec=1.4,
        )

    mode_titles = {
        "suspense_twist": "Suspense & Twist Restructuring (Last → Hook, First → Finale)",
        "glorification_aura": "Character Glorification / Aura Edit (Zoom + Slow-Mo + Beat Arc)",
        "exact_obey": "Exact Instruction Mode (Zero Creative Override)",
    }

    return {
        "ok": True,
        "mode": mode,
        "mode_label": mode_titles.get(mode, mode),
        "story_prompt": story_prompt,
        "action_count": len(actions),
        "actions": actions,
    }


def apply_choreography_plan_headless(
    plan: Dict[str, Any],
    clips: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Deterministic Python executor mirroring the frontend choreography state machine.
    Used for testing, verification, and headless Resolve XML/OTIO export.
    """
    pool_by_id = {c["id"]: dict(c) for c in (clips or get_sample_clips())}
    v1: List[Dict[str, Any]] = []
    v3_titles: List[Dict[str, Any]] = []
    markers: List[Dict[str, Any]] = []

    def _recompute_starts() -> None:
        cur = 0.0
        for item in v1:
            dur = max(0.2, float(item["out_sec"]) - float(item["in_sec"]))
            item["duration_sec"] = round(dur, 3)
            item["timeline_start_sec"] = round(cur, 3)
            cur += dur

    for act in plan.get("actions") or []:
        kind = act["kind"]
        if kind == "import_clip":
            src = pool_by_id.get(act["clip_id"])
            if not src:
                continue
            v1.append({
                "clip_id": src["id"],
                "name": src["name"],
                "source_path": src["source_path"],
                "source_duration_sec": float(src.get("duration_sec", 3.0)),
                "in_sec": float(act.get("in_sec", 0.0)),
                "out_sec": float(act.get("out_sec", src.get("duration_sec", 3.0))),
                "zoom": 1.0,
                "pan_y": 0.0,
                "speed": 1.0,
                "audio_lead_sec": 0.0,
                "exposure": 0.0,
                "contrast": 1.0,
                "temperature": 0.0,
                "saturation": 1.0,
                "halation": 0.0,
                "fps": float(src.get("fps", 24.0)),
                "width": int(src.get("width", 1920)),
                "height": int(src.get("height", 1080)),
                "audio_channels": int(src.get("audio_channels", 2)),
                "audio_channel_layout": src.get("audio_channel_layout", "stereo"),
                "note": act.get("micro_label", ""),
            })
            _recompute_starts()
        elif kind == "reorder_clip":
            idx = next((i for i, c in enumerate(v1) if c["clip_id"] == act["clip_id"]), None)
            if idx is not None:
                item = v1.pop(idx)
                target = max(0, min(len(v1), int(act["to_index"])))
                v1.insert(target, item)
                _recompute_starts()
        elif kind == "trim_clip":
            item = next((c for c in v1 if c["clip_id"] == act["clip_id"]), None)
            if item:
                item["in_sec"] = float(act["in_sec"])
                item["out_sec"] = float(act["out_sec"])
                _recompute_starts()
        elif kind == "apply_zoom":
            item = next((c for c in v1 if c["clip_id"] == act["clip_id"]), None)
            if item:
                item["zoom"] = float(act["zoom"])
                item["pan_y"] = float(act.get("pan_y", 0.0))
        elif kind == "apply_speed":
            item = next((c for c in v1 if c["clip_id"] == act["clip_id"]), None)
            if item:
                item["speed"] = float(act["speed"])
        elif kind == "apply_jcut":
            item = next((c for c in v1 if c["clip_id"] == act["clip_id"]), None)
            if item:
                min_in = float(act.get("ensure_min_in_sec", 0.0))
                if min_in > float(item.get("in_sec", 0.0)):
                    item["in_sec"] = min(min_in, max(0.0, float(item["out_sec"]) - 0.5))
                    _recompute_starts()
                item["audio_lead_sec"] = float(act["audio_lead_sec"])
        elif kind == "apply_color":
            item = next((c for c in v1 if c["clip_id"] == act["clip_id"]), None)
            if item:
                for k in ("exposure", "contrast", "temperature", "saturation", "halation"):
                    if k in act:
                        item[k] = float(act[k])
        elif kind == "add_title":
            anchor = next((c for c in v1 if c["clip_id"] == act.get("after_clip_id")), None)
            start_s = (anchor["timeline_start_sec"] + anchor["duration_sec"]) if anchor else 0.0
            v3_titles.append({
                "start_sec": round(start_s, 3),
                "duration_sec": float(act.get("duration_sec", 1.5)),
                "text": act.get("title_text", ""),
            })
        elif kind == "add_marker":
            anchor = next((c for c in v1 if c["clip_id"] == act.get("clip_id")), None)
            start_s = anchor["timeline_start_sec"] if anchor else 0.0
            markers.append({
                "time_sec": round(start_s, 3),
                "name": act.get("marker_name", "Marker"),
                "comment": act.get("comment", ""),
                "color": act.get("marker_color", "BLUE"),
            })

    return {
        "name": f"Karya_VisibleEdit_{plan.get('mode', 'custom')}",
        "fps": 24,
        "v1": v1,
        "v3_titles": v3_titles,
        "markers": markers,
    }


def export_timeline_for_resolve(
    timeline_state: Dict[str, Any],
    out_dir: Path,
) -> Dict[str, Any]:
    """
    Convert the live Visible Choreography timeline directly into a verified Gate 1
    FCP7 XML (xmeml v5) + OpenTimelineIO (.otio) bundle for DaVinci Resolve Studio 21.1.
    """
    v1 = timeline_state.get("v1") or []
    if not v1:
        return {"ok": False, "error": "Timeline is empty; run Auto-Edit or import clips first."}

    fps = int(round(float(timeline_state.get("fps", 24))))
    seq_name = str(timeline_state.get("name") or "Karya_Visible_Edit")
    clips_spec: List[TimelineClipSpec] = []
    markers_spec: List[TimelineMarkerSpec] = []

    cursor_f = 0
    for idx, c in enumerate(v1, start=1):
        in_f = max(0, int(round(float(c.get("in_sec", 0.0)) * fps)))
        out_f = max(in_f + 1, int(round(float(c.get("out_sec", 2.0)) * fps)))
        src_dur_f = max(out_f, int(round(float(c.get("source_duration_sec", float(c.get("out_sec", 3.0)))) * fps)))
        lead_f = max(0, int(round(float(c.get("audio_lead_sec", 0.0)) * fps)))

        # If clip has a J-cut requested but in_f is 0, keep handle-safe clamping inside TimelineSpec
        note_parts = []
        if float(c.get("zoom", 1.0)) != 1.0:
            note_parts.append(f"Zoom {float(c['zoom']):.2f}x (apply/confirm in Resolve Transform)")
        if float(c.get("speed", 1.0)) != 1.0:
            note_parts.append(f"Speed {float(c['speed']):.2f}x (verify optical flow in Resolve Retime)")
        if abs(float(c.get("exposure", 0.0))) > 0.01 or abs(float(c.get("contrast", 1.0)) - 1.0) > 0.01:
            note_parts.append(
                f"Color suggestion: exp {float(c.get('exposure', 0)):+.2f}, con {float(c.get('contrast', 1)):.2f}"
            )
        if lead_f > 0:
            note_parts.append(f"J-cut audio lead {lead_f}f on A2")

        note_str = " | ".join(note_parts)
        clips_spec.append(
            TimelineClipSpec(
                clip_id=str(c.get("clip_id", f"clip_{idx}")),
                name=str(c.get("name", f"Clip_{idx}")),
                source_path=str(c.get("source_path", f"G:\\Karya_Samples\\Clip_{idx}.mov")),
                source_in_frame=in_f,
                source_out_frame=out_f,
                timeline_start_frame=cursor_f,
                audio_lead_frames=lead_f,
                source_duration_frames=src_dur_f,
                source_timebase=fps,
                source_ntsc=False,
                source_exact_fps=f"{fps}/1",
                width=int(c.get("width", 1920)),
                height=int(c.get("height", 1080)),
                has_video=True,
                has_audio=int(c.get("audio_channels", 2)) > 0,
                audio_channels=int(c.get("audio_channels", 2)),
                audio_channel_layout=str(c.get("audio_channel_layout", "stereo")),
                note=note_str,
            )
        )

        if note_str:
            markers_spec.append(
                TimelineMarkerSpec(
                    name=f"Karya Note: {c.get('name', f'Clip {idx}')}",
                    comment=note_str,
                    start_frame=cursor_f,
                    color="CYAN" if lead_f > 0 else "BLUE",
                )
            )
        cursor_f += out_f - in_f

    for mk in timeline_state.get("markers") or []:
        markers_spec.append(
            TimelineMarkerSpec(
                name=str(mk.get("name", "Karya Marker")),
                comment=str(mk.get("comment", "")),
                start_frame=max(0, int(round(float(mk.get("time_sec", 0.0)) * fps))),
                color=str(mk.get("color", "GREEN")),
            )
        )

    for tit in timeline_state.get("v3_titles") or []:
        markers_spec.append(
            TimelineMarkerSpec(
                name=f"Title Card: {tit.get('text', '')}",
                comment="Add Resolve Text+ title card here (FCP7 XML carries title cue as marker).",
                start_frame=max(0, int(round(float(tit.get("start_sec", 0.0)) * fps))),
                color="YELLOW",
            )
        )

    spec = TimelineSpec(
        name=seq_name,
        timebase=fps,
        ntsc=False,
        exact_rational_fps=f"{fps}/1",
        width=1920,
        height=1080,
        start_timecode="01:00:00:00",
        start_tc_frames=3600 * fps,
        audio_channels=2,
        audio_channel_layout="stereo",
        clips=clips_spec,
        markers=markers_spec,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    xml_path = export_fcp7_xml(spec, out_dir / f"{seq_name}.xml")
    otio_res = export_otio(spec, out_dir / f"{seq_name}.otio")
    limitations = build_roundtrip_limitations_report(spec)

    return {
        "ok": True,
        "sequence_name": seq_name,
        "xml_path": str(xml_path),
        "xml_preview": xml_path.read_text(encoding="utf-8"),
        "otio": otio_res,
        "limitations": limitations,
    }
