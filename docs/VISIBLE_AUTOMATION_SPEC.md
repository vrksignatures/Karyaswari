# Karya's Studio — Visible On-Screen Auto-Editor Choreography Spec

**Purpose:** When Karya performs AI-assisted editing, the user must **never** be left staring at a black-box spinner while edits happen invisibly in the background. Every clip import, story-driven reorder (e.g., moving the last clip to the opening hook and shifting the first clip to the finale), trim, zoom punch-in, speed ramp, color adjustment, J-cut audio lead, title card, and rationale marker must be **visibly animated step by step on screen**—as if a master human editor is sitting at the console in front of the filmmaker.

---

## 1. Core Visual Feedback Pillars

1. **Ghost Cursor / Auto-Pointer (`#ghost-cursor`)**
   - Virtual cinema pointer glides smoothly from Media Pool → Timeline → Inspector sliders using real DOM target coordinates (`getBoundingClientRect()`).
   - Displays a dragged clip thumbnail ghost when moving or dropping clips onto `V1`, subtle click ripples, and visibly slides actual `<input type="range">` thumbs when applying zoom, speed, exposure, contrast, warmth, or J-cut lead.
   - Strictly bound to real atomic `EditAction` steps—never decorative or fake motion.
2. **Smooth FLIP Animated Timeline Clips**
   - Reordering clips uses the **FLIP (First-Last-Invert-Play)** animation technique so clips never blink out and reappear instantaneously.
   - Moving clips lift slightly with an amber highlight halo and directional swap badge (e.g., `#5 → #1`, `#1 → #5`) while gliding smoothly into their new timeline slots.
3. **Live Playhead & Program Monitor Sync**
   - Before every trim, zoom, color adjustment, J-cut, or title overlay, the vertical timeline playhead smoothly scrubs to that exact frame/timecode.
   - The Program Monitor updates immediately in real time so the user sees the zoom punch-in, color shift, film halation/glow, speed badge, or title card take effect on the frame as the Ghost Cursor moves the slider.
4. **Floating Status Micro-Labels**
   - Crisp floating editorial badges appear directly above the active timeline region and near the Ghost Cursor (e.g., *"Importing Shot 03 to V1..."*, *"Moving Shot 5 → Opening Hook for suspense..."*, *"Sliding Shot 1 → Finale callback..."*, *"Adding 1.22× zoom punch-in..."*, *"Checkerboarding 0.5s J-cut audio lead on A2..."*, *"Checking exposure (+0.12 EV)..."*).
   - Every micro-label corresponds to a real logged decision stored in the timeline's rationale markers and undo history.

---

## 2. Human-in-the-Loop Controls (Non-Black-Box Guarantee)

- **Watch Live / Pause / Resume / Step (1 Action)** — pause mid-automation at any instant to inspect or override.
- **Choreography Speed:** `0.6× Study` | `1× Real-Time` | `2× Fast` | `Instant` (apply all actions immediately without animation when in a hurry).
- **Mode Fidelity:**
  - *Suspense / Twist Mode:* Visibly imports footage, then glides the twist/climax shot to the opening hook and moves the opening shot to the finale callback.
  - *Character Glorification / Aura Mode:* Visibly tightens beat cuts, slides Zoom sliders for punch-ins, sets slow-mo impact speed, and checkerboards J-cut audio leads on `A2`.
  - *Exact Instruction Mode:* Imports clips in strict user order (`1 → 2 → 3 → ...`) with **zero** unauthorized reordering or creative overrides.
- **Full Manual Takeover & Undo/Redo:** Click any timeline clip to trim/zoom/grade/reorder manually at any time; `Ctrl+Z` reverts step by step; **Export to Resolve 21.1** emits real FCP7 XML + OTIO reflecting the exact visible timeline state.

---

## 3. Honest DaVinci Resolve Studio 21.1 Architectural Boundary

- **Where the Ghost Cursor & FLIP animations run:** Inside **Karya's Studio Companion UI** (dedicated local desktop/web workspace), where Karya owns full frame-accurate rendering and animation control.
- **What DaVinci Resolve Studio 21.1 does:** Resolve remains the authoritative NLE host for playback, final color grading, Fairlight mixing, and finishing.
- **Why we do NOT inject a fake cursor inside Resolve's native window:** DaVinci Resolve's official Python Scripting API (`DaVinciResolveScript`) does not expose UI overlay drawing or animated clip-drag hooks, and per Master Build Prompt Section 5.7, Karya will **never** use fragile OS mouse/keyboard hijacking macros to click around inside Resolve. Instead, Karya visibly performs and lets you review/modify the edit live in Karya's Companion UI, then hands off the verified frame-accurate timeline (FCP7 XML / OTIO / Resolve API `ImportTimelineFromFile`) directly to Resolve 21.1.
