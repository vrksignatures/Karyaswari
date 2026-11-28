"""
Karya's Studio — 6-Stage Specialized Offline Pipeline Orchestrator.

Coordinates all 6 specialist stages sequentially through SerializedGpuScheduler
(strict single-slot 12 GB VRAM mutex), producing:
  1. Honest per-stage execution & engine telemetry (real vs fallback vs skipped).
  2. Visible Choreography EditActions driven by either validated local Qwen2.5-14B
     story decisions or the deterministic duration-budgeted offline planner.
  3. Frame-accurate timeline preview ready for DaVinci Resolve Studio 21.1 handoff.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from karya_studio.choreography import (
    apply_choreography_plan_headless,
    get_sample_clips,
)
from karya_studio.clip_cache import ClipAnalysisCache
from karya_studio.learning_vault import LearningVault
from karya_studio.link_manager import LinkManager
from karya_studio.pipeline.gpu_scheduler import (
    PipelineCancelledError,
    SerializedGpuScheduler,
    get_global_gpu_scheduler,
)
from karya_studio.pipeline.stages import (
    LOCAL_OLLAMA_BASE,
    run_audio_rhythm_stage,
    run_director_reasoning_stage,
    run_technical_probe_stage,
    run_vision_keyframe_stage,
    run_whisper_dialogue_stage,
)

STAGE_DEFINITIONS: List[Dict[str, Any]] = [
    {"stage_id": "s1_probe", "name": "Technical Media & Shot Telemetry", "specialist": "ffprobe", "uses_gpu": False},
    {"stage_id": "s2_whisper", "name": "Dialogue & Speech Timing", "specialist": "faster-whisper (.venv_whisper)", "uses_gpu": True},
    {"stage_id": "s3_audio", "name": "Audio Rhythm, Beats & Silence", "specialist": "PCM WAV / FFmpeg Beat Detector", "uses_gpu": False},
    {"stage_id": "s4_vision", "name": "Multi-Frame Visual Understanding", "specialist": "Ollama qwen2.5vl:7b", "uses_gpu": True},
    {"stage_id": "s5_director", "name": "Editorial Director & Story Reasoning", "specialist": "Ollama qwen2.5:14b + Validator", "uses_gpu": True},
    {"stage_id": "s6_assembly", "name": "Visible Choreography & Resolve Prep", "specialist": "Karya Choreography + Gate 1 XML/OTIO", "uses_gpu": False},
]


def _build_actions_from_validated_llm_decision(
    selected_clips: List[Dict[str, Any]],
    decision: Dict[str, Any],
    support: Dict[str, Any],
    target_sec: int,
    target_shot_sec: float,
) -> List[Dict[str, Any]]:
    """
    Translate a strictly validated Qwen2.5-14B editorial decision into real atomic
    Visible Choreography EditActions (import -> FLIP reorder -> title -> zoom -> handle-safe J-cut -> color -> marker).
    """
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

    # Phase 1: Visibly import clips in initial folder order onto V1
    current_order = [c["id"] for c in selected_clips]
    by_id = {c["id"]: c for c in selected_clips}
    for idx, c in enumerate(selected_clips):
        dur = float(c.get("duration_sec", 3.0))
        planned_in = 0.0
        planned_out = dur
        if dur > target_shot_sec + 1.2:
            planned_in = round(min(0.6, dur * 0.15), 2)
            planned_out = round(min(dur, planned_in + target_shot_sec), 2)
        add(
            "import_clip",
            f"Linking {c['name']} → V1 ({target_sec}s LLM plan)",
            "Pulling clip zero-copy from Temporary Linked Folder onto V1.",
            clip_id=c["id"],
            insert_index=idx,
            in_sec=planned_in,
            out_sec=planned_out,
        )

    # Phase 2: Emit smooth FLIP reorder_clip steps to reach the validated LLM target order
    desired_order = list(decision["ordered_clip_ids"])
    for cid in current_order:
        if cid not in desired_order:
            desired_order.append(cid)

    sim_order = list(current_order)
    for target_idx, cid in enumerate(desired_order):
        cur_idx = sim_order.index(cid)
        if cur_idx != target_idx:
            clip = by_id[cid]
            sim_order.pop(cur_idx)
            sim_order.insert(target_idx, cid)
            tag = f"#{cur_idx + 1} → #{target_idx + 1} {'HOOK' if target_idx == 0 else ('FINALE' if target_idx == len(sim_order) - 1 else 'ARC')}"
            add(
                "reorder_clip",
                f"Qwen2.5-14B Story Arc: Moving {clip['name']} → Position #{target_idx + 1}",
                decision["rationale"],
                clip_id=cid,
                from_index=cur_idx,
                to_index=target_idx,
                badge_tag=tag,
            )

    # Phase 3: Title card, Hero zoom, Handle-safe A2 J-cut, and LUT-aware finishing
    hook_id = desired_order[0]
    add(
        "add_title",
        f"Placing Title Card: '{decision['title_text']}'",
        "Narrative bridge title placed on V3 per local Qwen2.5-14B plan.",
        after_clip_id=hook_id,
        title_text=decision["title_text"],
        duration_sec=1.5,
    )

    hero_id = decision["hero_zoom_clip_id"]
    add(
        "apply_zoom",
        f"Adding 1.24× emphasis zoom on {by_id[hero_id]['name']}",
        "Local Qwen2.5-14B selected this clip as the emotional emphasis peak.",
        clip_id=hero_id,
        zoom=1.24,
        pan_y=-4,
    )

    jcut_id = decision["jcut_clip_id"]
    add(
        "apply_jcut",
        "Checkerboarding 0.50s J-cut audio lead onto A2",
        "Setting 0.60s real source head handle and pulling audio lead onto A2 (zero A1 overlap).",
        clip_id=jcut_id,
        ensure_min_in_sec=0.60,
        audio_lead_sec=0.50,
    )

    lut_note = f" + Permanent LUT ({support['lut']['name']})" if support.get("lut") else ""
    add(
        "apply_color",
        f"Applying cinema shadow balance{lut_note}",
        "Balanced exposure & subtle film halation + Permanent Vault LUT reference for Resolve Color page.",
        clip_id=desired_order[-1],
        exposure=0.10,
        contrast=1.10,
        temperature=0.08,
        saturation=1.06,
        halation=0.15,
    )

    add(
        "add_marker",
        "Specialized Pipeline Complete (Qwen2.5-14B Verified)",
        decision["rationale"],
        clip_id=hook_id,
        marker_name="Specialized Pipeline Rationale",
        marker_color="PURPLE",
        comment=decision["rationale"],
    )
    return actions


def run_specialized_pipeline(
    link_manager: LinkManager,
    target_duration_sec: int = 60,
    creative_mode: str = "auto_discover",
    story_prompt: str = "",
    scheduler: Optional[SerializedGpuScheduler] = None,
    ollama_base_url: str = LOCAL_OLLAMA_BASE,
    repo_root: Optional[Path] = None,
    whisper_model_dir: Optional[Path] = None,
    clip_cache: Optional[ClipAnalysisCache] = None,
    learning_vault: Optional[LearningVault] = None,
    project_id: str = "default_project",
) -> Dict[str, Any]:
    """
    Execute the full 6-stage Specialized Offline Pipeline with strict 12 GB VRAM serialization.
    """
    # Deferred import avoids circular module dependency with autonomous_director helpers
    from karya_studio.autonomous_director import (
        _build_deterministic_actions,
        _preset_for_duration,
        _select_supporting_assets,
    )

    sched = scheduler or get_global_gpu_scheduler()
    job_id = sched.start_job(STAGE_DEFINITIONS)

    preset = _preset_for_duration(target_duration_sec)
    target_sec = int(preset["target_duration_sec"])
    scan = link_manager.scan_all_linked_resources()
    support = _select_supporting_assets(scan)

    real_videos = scan["inventory"]["temp_videos"]
    using_demo_footage = False
    warnings: List[str] = []

    palettes = [
        ["#1d2b3a", "#3c526b", "#c58f5b"],
        ["#2e1e16", "#8c4f2b", "#f2b866"],
        ["#1f1722", "#6d2932", "#e59866"],
        ["#0e1f26", "#1d4e5f", "#4cc9f0"],
        ["#1a120b", "#7a3b12", "#f5a623"],
    ]

    if real_videos:
        # No artificial clip-count cap: index all discovered videos from Temporary links
        seed_clips = [
            {
                "id": f"disk_clip_{idx:03d}",
                "name": entry["name"],
                "source_path": entry["path"],
                "duration_sec": 4.0,
                "fps": 24.0,
                "width": 1920,
                "height": 1080,
                "audio_channels": 2,
                "audio_channel_layout": "stereo",
                "shot_type": "Linked Disk Footage",
                "story_role": f"Discovered from {entry.get('link_label', 'Temporary Folder')}",
                "mood": "Real linked footage",
                "intentional_blur": False,
                "palette": palettes[(idx - 1) % len(palettes)],
                "prop_label": entry["name"],
                "dialogue_snippet": "",
                "is_demo_sample": False,
            }
            for idx, entry in enumerate(real_videos, start=1)
        ]
    else:
        using_demo_footage = True
        seed_clips = get_sample_clips()
        if scan["links"]["temporary_count"] == 0:
            warnings.append("No Temporary Raw Footage folder is linked yet; previewing Specialized Pipeline with 5 sample cinema clips.")
        else:
            warnings.append("Temporary links point to virtual demo/unmounted paths on this OS; running preview with sample cinema clips.")

    vault_hits: List[Dict[str, Any]] = []
    if learning_vault is not None:
        vault_hits = learning_vault.search_relevant_principles(
            f"{creative_mode} {story_prompt}",
            include_project_id=project_id,
            limit=5,
        )

    try:
        # STAGE 1 (CPU): Technical Probe (with persistent SQLite Clip Analysis Cache)
        s1 = sched.run_stage(
            "s1_probe",
            lambda: run_technical_probe_stage(seed_clips, using_demo_footage=using_demo_footage, clip_cache=clip_cache),
            uses_gpu=False,
            specialist_label="ffprobe + clip_cache",
        )
        clips = s1["clips"]
        warnings.extend(s1.get("warnings") or [])

        # STAGE 2 (GPU Slot 1): Isolated faster-whisper Dialogue Transcription
        s2 = sched.run_stage(
            "s2_whisper",
            lambda: run_whisper_dialogue_stage(
                clips,
                using_demo_footage=using_demo_footage,
                repo_root=repo_root,
                whisper_model_dir=whisper_model_dir,
            ),
            uses_gpu=True,
            specialist_label="faster-whisper (.venv_whisper)",
        )
        transcripts = s2.get("transcripts") or {}

        # STAGE 3 (CPU): Audio Rhythm, Beats & Silence Analysis
        s3 = sched.run_stage(
            "s3_audio",
            lambda: run_audio_rhythm_stage(support.get("audio_bed")),
            uses_gpu=False,
            specialist_label="PCM WAV / FFmpeg Beat Detector",
        )
        audio_analysis = s3.get("analysis")

        # STAGE 4 (GPU Slot 2): Multi-Frame Visual Understanding (Ollama qwen2.5vl:7b, keep_alive=0)
        s4 = sched.run_stage(
            "s4_vision",
            lambda: run_vision_keyframe_stage(
                clips,
                using_demo_footage=using_demo_footage,
                ollama_base_url=ollama_base_url,
                clip_cache=clip_cache,
            ),
            uses_gpu=True,
            specialist_label="Ollama qwen2.5vl:7b",
        )
        visual_notes = s4.get("visual_notes") or {}

        # STAGE 5 (GPU Slot 3): Editorial Director Reasoning (Ollama qwen2.5:14b, keep_alive=0)
        s5 = sched.run_stage(
            "s5_director",
            lambda: run_director_reasoning_stage(
                clips=clips,
                transcripts=transcripts,
                visual_notes=visual_notes,
                audio_analysis=audio_analysis,
                target_duration_sec=target_sec,
                creative_mode=creative_mode,
                story_prompt=story_prompt,
                ollama_base_url=ollama_base_url,
                vault_principles=vault_hits,
            ),
            uses_gpu=True,
            specialist_label="Ollama qwen2.5:14b",
        )
        llm_decision = s5.get("decision")

        # STAGE 6 (CPU): Visible Choreography + Resolve 21.1 Interchange Preparation
        def _run_stage6() -> Dict[str, Any]:
            raw_total = round(sum(float(c.get("duration_sec", 3.0)) for c in clips), 2)
            if raw_total < target_sec:
                warnings.append(
                    f"Available source footage totals {raw_total:.1f}s vs requested {target_sec}s target. "
                    "Karya never silently loops clips; building the strongest non-repeating cut within real handles."
                )

            selected: List[Dict[str, Any]] = []
            budget_used = 0.0
            for c in clips:
                dur = float(c.get("duration_sec", 3.0))
                if len(selected) >= 3 and budget_used + min(dur, preset["target_shot_sec"]) > target_sec:
                    break
                selected.append(c)
                budget_used += dur

            if llm_decision is not None:
                eff_mode = llm_decision["recommended_mode"]
                rationale = llm_decision["rationale"]
                actions = _build_actions_from_validated_llm_decision(
                    selected_clips=selected,
                    decision=llm_decision,
                    support=support,
                    target_sec=target_sec,
                    target_shot_sec=float(preset["target_shot_sec"]),
                )
            else:
                eff_mode, rationale, actions = _build_deterministic_actions(
                    selected_clips=selected,
                    preset=preset,
                    creative_mode=creative_mode,
                    support=support,
                    audio_analysis=audio_analysis,
                )

            plan_obj = {
                "ok": True,
                "mode": eff_mode,
                "requested_mode": creative_mode,
                "mode_label": f"Specialized Pipeline — {preset['label']}",
                "story_prompt": story_prompt,
                "target_duration_sec": target_sec,
                "action_count": len(actions),
                "actions": actions,
            }
            tl = apply_choreography_plan_headless(plan_obj, clips=selected)
            achieved_sec = round(sum(float(c["duration_sec"]) for c in tl["v1"]), 2)
            tl["name"] = f"Karya_Pipeline_{target_sec}s_{eff_mode}"

            return {
                "stage_status": "completed",
                "engine_used": "karya_choreography + gate1_resolve_interchange",
                "summary": f"Assembled {len(actions)} visible edit actions ({achieved_sec}s cut) ready for Ghost Cursor & Resolve 21.1.",
                "raw_total_sec": raw_total,
                "achieved_sec": achieved_sec,
                "effective_mode": eff_mode,
                "rationale": rationale,
                "selected_clips": selected,
                "plan": plan_obj,
                "timeline_preview": tl,
            }

        s6 = sched.run_stage(
            "s6_assembly",
            _run_stage6,
            uses_gpu=False,
            specialist_label="Karya Choreography + Gate 1 XML/OTIO",
        )
        pipeline_report = sched.finish_job(state="completed")

    except PipelineCancelledError as exc:
        pipeline_report = sched.finish_job(state="cancelled", error=str(exc))
        return {
            "ok": False,
            "cancelled": True,
            "job_id": job_id,
            "error": str(exc),
            "pipeline_run": pipeline_report,
        }
    except Exception as exc:
        pipeline_report = sched.finish_job(state="error", error=str(exc))
        return {
            "ok": False,
            "job_id": job_id,
            "error": str(exc),
            "pipeline_run": pipeline_report,
        }

    return {
        "ok": True,
        "job_id": job_id,
        "pipeline_run": pipeline_report,
        "autonomous_blueprint": {
            "architecture": "6-Stage Specialized Offline Pipeline (12 GB VRAM Serialized)",
            "target_duration_sec": target_sec,
            "preset_label": preset["label"],
            "raw_source_total_sec": s6["raw_total_sec"],
            "achieved_timeline_sec": s6["achieved_sec"],
            "effective_mode": s6["effective_mode"],
            "rationale": s6["rationale"],
            "using_demo_footage": using_demo_footage,
            "probe_mode": s1["engine_used"],
            "reasoning_engine": s5["engine_used"],
            "audio_rhythm": audio_analysis,
            "linked_assets_used": support,
            "indexed_clip_count": len(clips),
            "selected_clip_count": len(s6["selected_clips"]),
            "influenced_by_vault_entries": [
                {
                    "id": v["id"],
                    "bucket": v["bucket"],
                    "title": v["title"],
                    "citation": f"{v['source_label']}" + (f" ({v['source_locator']})" if v["source_locator"] else ""),
                }
                for v in vault_hits
            ],
            "cache_stats": clip_cache.stats() if clip_cache is not None else None,
            "warnings": warnings,
        },
        "clips": s6["selected_clips"],
        "plan": s6["plan"],
        "timeline_preview": s6["timeline_preview"],
    }
