"""
Karya's Studio — Four Creative Modes, 3-Level Behavior Control & Editable Creative Brief (Sections 4 & 5).

Converts natural-language prompts (English / Hinglish / Hindi), linked footage context,
and traceable Learning Vault principles into a concise, human-editable Creative Brief
BEFORE running the heavy pipeline.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from karya_studio.learning_vault import LearningVault, is_online_url

CREATIVE_MODES: Dict[str, Dict[str, str]] = {
    "discover_raw": {
        "label": "Mode 1 — Discover from Raw Footage",
        "short": "Discover Raw",
        "description": "No prompt needed: analyze footage, infer plausible edit formats/themes, and select only what serves the cut.",
    },
    "intent_glorification": {
        "label": "Mode 2 — Intent, Character, or Content Glorification",
        "short": "Glorification / Intent",
        "description": "Elevate a character/person, product, idea, or content piece while preserving the distinction between them.",
    },
    "story_suspense": {
        "label": "Mode 3 — Story, Suspense, and Narrative Edit",
        "short": "Story & Suspense",
        "description": "Shape footage around a story/outline/narration with reveals, pacing, and honest missing-coverage notes.",
    },
    "prompt_reference": {
        "label": "Mode 4 — Prompt-Led Creation & Reference Direction",
        "short": "Prompt & Reference",
        "description": "Extract purpose, audience, duration, platform, constraints, and observable style from local references.",
    },
}

BEHAVIOR_CONTROLS: Dict[str, Dict[str, str]] = {
    "follow_instructions": {
        "label": "Follow my instructions",
        "description": "Honor your stated order, duration, style, and constraints without silent creative overrides.",
    },
    "suggest_improvements": {
        "label": "Suggest improvements",
        "description": "Highlight where pacing/structure changes may help and let you accept or decline before applying.",
    },
    "improvise_creatively": {
        "label": "Improvise creatively",
        "description": "Build a stronger creative cut when the prompt is incomplete while listing key assumptions clearly.",
    },
}

_DURATION_SEC_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-|\s)?(?:seconds?|secs?|sec|s\b)", re.IGNORECASE)
_DURATION_MIN_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-|\s)?(?:minutes?|mins?|min)\b", re.IGNORECASE)
_ANY_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)


def _extract_duration_sec(prompt: str, fallback: Optional[int] = None) -> tuple[int, bool]:
    m_min = _DURATION_MIN_RE.search(prompt or "")
    if m_min:
        return max(10, min(600, int(round(float(m_min.group(1)) * 60)))), True
    m_sec = _DURATION_SEC_RE.search(prompt or "")
    if m_sec:
        return max(10, min(600, int(round(float(m_sec.group(1)))))), True
    return int(fallback or 60), False


def _infer_format_and_platform(prompt: str, mode: str) -> Dict[str, Any]:
    p = (prompt or "").lower()

    if any(k in p for k in ("podcast", "interview", "speaking to camera", "talking head", "monologue")):
        if any(k in p for k in ("reel", "short", "shorts", "vertical", "9:16")):
            return {
                "format": "Creator Talking-Head / Podcast Reel",
                "platform": "YouTube Shorts / Instagram Reels (9:16)",
                "aspect": "9:16",
                "emotion": "Authoritative, punchy, high-retention clarity",
                "pacing": "Brisk hook + dialogue-led J-cut rhythm",
                "options": [
                    "Punchy authority reel (strong opening thesis + subtle punch-ins + clean dialogue ducking)",
                    "Thoughtful cinematic monologue (longer holds + subtle underscore + minimal cuts)",
                    "Dynamic chapter reel (text callouts + rhythmic B-roll/inserts over speech)",
                ],
            }
        return {
            "format": "Podcast / Interview Dialogue Cut",
            "platform": "YouTube / Long-Form (16:9)",
            "aspect": "16:9",
            "emotion": "Clear, authentic conversational weight",
            "pacing": "Dialogue-priority pacing with natural breath pauses",
            "options": [
                "Clean dialogue-first edit (preserve natural pauses & facial emphasis)",
                "Highlight reel excerpt (tighten filler, hook with strongest insight)",
            ],
        }

    if any(k in p for k in ("product", "launch", "brand", "ad ", "commercial", "bottle", "watch", "phone")):
        return {
            "format": "Product Glorification / Showcase Edit",
            "platform": "Social Reel / Commercial Spot",
            "aspect": "9:16 or 16:9",
            "emotion": "Desirable, crisp, elevated craftsmanship",
            "pacing": "Detail-reveal build -> hero macro drop -> clean finish",
            "glorification_target": "product",
            "options": [
                "Luxury slow-build product showcase (macro details + clean risers)",
                "Fast kinetic launch reel (beat-aligned cuts + bold title callouts)",
            ],
        }

    if any(k in p for k in ("idea", "concept", "inspiring", "message", "philosophy", "motivation")):
        return {
            "format": "Idea / Concept Glorification Essay",
            "platform": "YouTube / Channel Reel",
            "aspect": "16:9 or 9:16",
            "emotion": "Inspiring, resonant, reflective momentum",
            "pacing": "Thoughtful build -> emotional peak -> resonant landing",
            "glorification_target": "idea",
            "options": [
                "Inspiring visual essay (narration-led + atmospheric BGM swell)",
                "Punchy shareable quote reel (sharp opening hook + subtle captions)",
            ],
        }

    if any(k in p for k in ("game", "gaming", "reaction", "stream", "facecam", "gameplay")):
        return {
            "format": "Gaming / Reaction Highlight Edit",
            "platform": "YouTube / Shorts",
            "aspect": "16:9",
            "emotion": "Energetic, expressive, comedic/high-stakes",
            "pacing": "Context setup -> reaction peak punch-in -> payoff (never stripping needed setup)",
            "options": [
                "Story-preserving reaction cut (keeps build-up before big reaction)",
                "Fast highlight reel (peaks + captions + subtle SFX cues)",
            ],
        }

    if any(k in p for k in ("twist", "suspense", "story", "thriller", "flashback", "drama", "kahani", "raat", "film")) or mode == "story_suspense":
        return {
            "format": "Narrative / Suspense Short Edit",
            "platform": "Cinema / YouTube (16:9)",
            "aspect": "16:9",
            "emotion": "Suspenseful, atmospheric, emotionally layered",
            "pacing": "Cold-open hook -> rising tension -> confrontation peak -> circular callback",
            "options": [
                "Cold-open twist structure (reveal hook first -> flashback -> full payoff)",
                "Chronological suspense build (preserve exact story timeline -> slow-burn climax)",
            ],
        }

    if any(k in p for k in ("powerful", "hero", "aura", "glorify", "mass", "entry", "epic")) or mode == "intent_glorification":
        return {
            "format": "Character / Person Glorification Edit",
            "platform": "Instagram Reels / YouTube Shorts (9:16) or 16:9",
            "aspect": "9:16 or 16:9",
            "emotion": "Commanding, iconic, high-impact presence",
            "pacing": "Atmospheric anticipation -> dramatic hero drop -> lingering impact",
            "glorification_target": "character/person",
            "options": [
                "Commanding aura edit (mood build + slow-mo impact + tight punch-in)",
                "Grounded charismatic portrait (subtle contrast + natural dialogue weight)",
            ],
        }

    if any(k in p for k in ("reel", "short", "shorts", "vertical")):
        return {
            "format": "Creator Short / Channel Reel",
            "platform": "YouTube Shorts / Instagram Reels (9:16)",
            "aspect": "9:16",
            "emotion": "Engaging, clear, creator-authentic",
            "pacing": "Strong 3s hook -> crisp rhythmic progression -> memorable close",
            "options": [
                "Hook-led creator reel (strongest moment first)",
                "Montage / visual mood reel (music-led pacing)",
            ],
        }

    return {
        "format": "Documentary / Narrative Montage Draft (Inferred from Footage)",
        "platform": "YouTube / Cinema (16:9)",
        "aspect": "16:9",
        "emotion": "Balanced narrative warmth & curiosity",
        "pacing": "Hook -> rising visual & dialogue development -> grounded landing",
        "options": [
            "Narrative story cut (cold-open hook + dialogue J-cuts)",
            "Visual mood montage (music-led energy arc)",
            "Strict chronological assembly (zero reordering)",
        ],
    }


def _detect_missing_coverage(story_text: str, clips: List[Dict[str, Any]]) -> List[str]:
    """Identify narrative beats mentioned in a story/outline that appear missing from available clips."""
    if not (story_text or "").strip() or not clips:
        return []
    clip_corpus = " ".join(
        f"{c.get('name', '')} {c.get('story_role', '')} {c.get('prop_label', '')} {c.get('mood', '')}"
        for c in clips
    ).lower()

    coverage_probes = [
        ("crowd / public street reaction", ("crowd", "market", "bazaar", "audience", "stadium")),
        ("night exterior / driving transition", ("car", "highway", "driving", "train", "station")),
        ("product close-up / hero macro shot", ("unboxing", "macro", "logo", "packaging")),
        ("interviewer / reaction cutaway", ("interviewer", "reaction shot", "cutaway", "b-roll")),
    ]
    missing: List[str] = []
    st_low = story_text.lower()
    for label, keywords in coverage_probes:
        if any(k in st_low for k in keywords) and not any(k in clip_corpus for k in keywords):
            missing.append(
                f"Story mentions '{label}', which was not found in current linked clip metadata. "
                "Recommendation: capture a 3–5s insert/cutaway, or use an honest fallback hold/J-cut over existing shots."
            )
    return missing


def generate_creative_brief(
    *,
    mode: str = "discover_raw",
    behavior: str = "suggest_improvements",
    prompt: str = "",
    story_notes: str = "",
    target_duration_sec: Optional[int] = None,
    clips: Optional[List[Dict[str, Any]]] = None,
    learning_vault: Optional[LearningVault] = None,
    project_id: str = "default_project",
) -> Dict[str, Any]:
    """
    Build a concise, editable Creative Brief from natural language, footage metadata,
    and traceable Learning Vault principles (Sections 4, 5 & 6).
    """
    eff_mode = mode if mode in CREATIVE_MODES else "discover_raw"
    eff_behavior = behavior if behavior in BEHAVIOR_CONTROLS else "suggest_improvements"
    combined_text = f"{prompt or ''}\n{story_notes or ''}".strip()

    urls_found = _ANY_URL_RE.findall(combined_text)
    inferred = _infer_format_and_platform(combined_text, eff_mode)
    duration_sec, duration_explicit = _extract_duration_sec(combined_text, fallback=target_duration_sec or 60)

    clip_list = clips or []
    raw_total = round(sum(float(c.get("duration_sec", 3.0)) for c in clip_list), 2)

    # Detect uncertainty in user prompt (e.g. "I don't know what kind of edit suits it")
    p_low = combined_text.lower()
    user_uncertain = any(
        phrase in p_low
        for phrase in (
            "don't know",
            "dont know",
            "do not know",
            "not sure",
            "pata nahi",
            "no idea",
            "unsure",
            "what kind of edit",
            "what edit suits",
            "help me choose",
            "suggest",
            "decide",
        )
    ) or (eff_mode == "discover_raw" and not combined_text)

    # Query traceable Learning Vault principles (never leaking other projects' plot!)
    vault_hits: List[Dict[str, Any]] = []
    if learning_vault is not None:
        query_str = f"{eff_mode} {inferred['format']} {combined_text}"
        raw_hits = learning_vault.search_relevant_principles(
            query_str,
            include_project_id=project_id,
            limit=5,
        )
        vault_hits = [
            {
                "id": h["id"],
                "bucket": h["bucket"],
                "bucket_label": h["bucket_label"],
                "title": h["title"],
                "principle_text": h["principle_text"],
                "citation": f"{h['source_label']}" + (f" ({h['source_locator']})" if h["source_locator"] else ""),
                "editor_name": h["editor_name"],
            }
            for h in raw_hits
        ]

    # Map cleanly to our Specialized Pipeline execution mode while honoring Behavior Control
    if eff_behavior == "follow_instructions" and any(k in p_low for k in ("exact", "strict", "same order", "don't reorder", "chronological")):
        mapped_pipeline_mode = "exact_obey"
    elif eff_mode == "intent_glorification" or inferred.get("glorification_target") in ("character/person", "product"):
        mapped_pipeline_mode = "glorification_aura"
    elif eff_mode == "story_suspense" or "suspense" in inferred["format"].lower() or "twist" in p_low:
        mapped_pipeline_mode = "suspense_twist"
    else:
        mapped_pipeline_mode = "auto_discover"

    uncertainties: List[str] = []
    if urls_found:
        uncertainties.append(
            f"Offline URL limit: detected online link ({urls_found[0]}). Karya works 100% offline and cannot watch online URLs — "
            "link a local video, transcript, or XML/OTIO/EDL timeline instead."
        )
    if user_uncertain:
        uncertainties.append("Preferred editorial treatment is open — choose one of the suggested directions below or edit this brief.")
    if not duration_explicit:
        uncertainties.append(f"No explicit duration stated; proposing {duration_sec}s (editable before rendering).")
    if clip_list and raw_total < duration_sec:
        uncertainties.append(
            f"Linked clips currently total {raw_total:.1f}s vs target {duration_sec}s; Karya will not silently loop footage."
        )

    missing_coverage = _detect_missing_coverage(combined_text, clip_list)
    if missing_coverage:
        uncertainties.extend(missing_coverage)

    # Focused clarifying question ONLY when confidence is low / user asked for direction
    clarifying_question = None
    if user_uncertain:
        clarifying_question = {
            "question": f"Which editorial feel fits your {inferred['format']} best?",
            "choices": inferred.get("options") or [
                "Punchy hook-first cut",
                "Balanced narrative pacing",
                "Strict chronological assembly",
            ],
        }

    # Summarize key visual/dialogue moments from available clips
    key_moments = [
        f"{c.get('name', 'Clip')} ({c.get('duration_sec', '?')}s): {c.get('story_role') or c.get('shot_type') or 'Linked footage'}"
        for c in clip_list[:5]
    ]

    constraints: List[str] = [
        f"Behavior control: {BEHAVIOR_CONTROLS[eff_behavior]['label']}",
        "Never auto-delete intentional blur, dark frames, or quiet pauses without review.",
        "Original linked files remain zero-copy and untouched on disk.",
    ]
    if eff_behavior == "follow_instructions":
        constraints.insert(0, "Honor explicit user instructions, duration, and ordering without unsolicited overrides.")

    return {
        "ok": True,
        "editable_brief": {
            "mode": eff_mode,
            "mode_label": CREATIVE_MODES[eff_mode]["label"],
            "behavior": eff_behavior,
            "behavior_label": BEHAVIOR_CONTROLS[eff_behavior]["label"],
            "mapped_pipeline_mode": mapped_pipeline_mode,
            "inferred_format": inferred["format"],
            "intended_platform": inferred["platform"],
            "aspect_hint": inferred["aspect"],
            "main_subject": inferred.get("glorification_target") or ("Spoken creator / narrative subject" if clip_list else "Linked footage subject"),
            "glorification_target_type": inferred.get("glorification_target"),
            "emotional_direction": inferred["emotion"],
            "pacing": inferred["pacing"],
            "proposed_duration_sec": duration_sec,
            "duration_was_explicit": duration_explicit,
            "key_moments": key_moments,
            "audio_direction": (
                "Dialogue-priority mix with dynamic music ducking, handle-safe A2 J-cuts, and measured mastering loudness."
                if "talking" in inferred["format"].lower() or "podcast" in inferred["format"].lower() or "narrative" in inferred["format"].lower()
                else "Rhythm-aware music bed (Temporary Audio or Permanent Music Vault) + subtle SFX transitions."
            ),
            "user_constraints": constraints,
            "uncertainties": uncertainties,
            "missing_coverage_notes": missing_coverage,
            "clarifying_question": clarifying_question,
            "offline_url_warning": bool(urls_found),
            "influenced_by_vault_entries": vault_hits,
        },
        "modes": CREATIVE_MODES,
        "behaviors": BEHAVIOR_CONTROLS,
    }
