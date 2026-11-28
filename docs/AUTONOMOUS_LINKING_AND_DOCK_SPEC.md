# Karya's Studio — Always-on-Top Floating Widget, Two-Tier Zero-Copy Link Manager & Autonomous Discovery Spec

**Status:** Core SQLite Link Manager, Autonomous Duration-Budgeted Planner, Native Windows Always-on-Top Tkinter Floating Dock, Browser Companion Quick-Link Dock, and Resolve Studio 21.1 Auto-Launch/Handoff Bridge **Implemented & Unit-Tested**; live Windows 11 + DaVinci Resolve Studio 21.1 + real disk footage + local Ollama/Whisper runtime verification **Pending Gate 1 / Gate 2 on User's Windows Machine**.

---

## 1. Three Flexible Media Intake Workflows

Karya never forces an editor into a single rigid import ritual. A user can start an edit in **any** of three ways:

1. **Media Pool Import:** Import/link clips into Karya's Media Pool first, then manually or automatically assemble onto the timeline.
2. **Direct-to-Timeline Drop:** Drop clips straight onto timeline track `V1` without manually staging them in the Media Pool first.
3. **Always-on-Top Desktop Floating Widget (Zero-Copy Folder Linking beside Windows File Explorer):**
   - **Resolve-Bound Visibility Lifecycle (Strict User Rule):**
     - The desktop Floating Widget is **NOT** permanently sitting over your desktop 24/7 when you aren't editing.
     - It **appears ONLY when DaVinci Resolve Studio 21.1 is open/running** (`Resolve.exe` process active).
     - **Minimizing DaVinci Resolve NEVER minimizes or hides the Floating Widget:** because it is an independent top-level always-on-top window (`-topmost True`, not a child/transient window of Resolve) driven strictly by Resolve's *process state* (not window focus/minimize state), when you minimize Resolve to browse Windows File Explorer / raw footage folders, the Floating Widget **stays pinned right on your desktop** so you can link folders effortlessly.
     - When you **close/quit DaVinci Resolve completely** (`Resolve.exe` exits), the Floating Widget **automatically hides** (or closes cleanly) until the next time Resolve is opened.
   - Instead of importing files one by one, the user links entire folders (raw footage, messy disk dump, film folder, audio/music files) into the widget in one click.

---

## 2. Two-Tier Zero-Copy Linking Architecture (`karya_studio/link_manager.py`)

Stored locally in SQLite (`workspace_data/karya_links.db`) — **zero files are ever copied, moved, renamed, or deleted** on the user's drives.

| Tier | Purpose | Supported Categories | Behavior on **Safe Session Reset** |
| --- | --- | --- | --- |
| **Tier 1: Permanent Links** (`permanent`) | Primary creative asset vault reused across all future projects | `luts` (`.cube`, `.3dl`), `transitions` (`.drfx`, `.setting`), `sfx` (sound effects / foley / risers), `music_vault` (primary music bank), `titles_fonts` | **100% Preserved.** Never removed by Reset. |
| **Tier 2: Temporary Links** (`temporary`) | Project/session-specific raw material for today's edit | `raw_footage` (camera/raw dump folder), `film_pool` (existing films/long clips), `session_audio` (specific song/VO/dialogue file or folder), `reference_media` | **Safely Cleared from SQLite.** Zero files touched on disk. |

During autonomous editing, Karya combines **both tiers**:
- Video & session dialogue/music are sourced primarily from **Temporary Links**.
- Color LUTs, transitions, SFX risers/impacts, and fallback/supporting BGM beds are pulled automatically from **Permanent Links** whenever the session needs them.

---

## 3. Autonomous Discovery ("Decide For Me") Workflow (`karya_studio/autonomous_director.py`)

Designed for the exact real-world moment where the user has a disk full of raw footage or films and says: *"I don't know what story is here — scan everything, pick what's meaningful, fit it to **30 seconds / 1 minute / 2 minutes**, use my linked audio + permanent LUTs/transitions/SFX, show me the edit happening visibly, and open DaVinci Resolve Studio 21.1 to assemble it."*

1. **Read-Only Folder Scan:** Recursively inventories linked folders (bounded file depth/count so linking a large drive never hangs) without modifying originals.
2. **Real Media Probing (when `ffprobe` is installed):** Uses `gate1_resolve_proof.media_probe.probe_media_file` to read true rational FPS, duration, resolution, timecode, rotation, and audio channel layout. When `ffprobe` is unavailable (e.g., sandbox), reports `probe_mode: "file_inventory_only"` honestly rather than fabricating technical metadata.
3. **100% Offline AI Policy (Correction to Cloud Proposals):**
   - Per Master Build Prompt Sections 1–2, **cloud APIs (including Gemini Multimodal API) are NOT used.**
   - Local offline understanding uses the user's already-installed **Ollama (`qwen2.5vl:7b` for visual keyframes, `qwen2.5:14b` for story/cut reasoning) + `faster-whisper` (speech/dialogue) + FFmpeg/OpenCV** — strictly serialized for the RTX 3060 12 GB VRAM budget.
   - When Ollama is not running locally, the planner falls back transparently to a deterministic duration-budgeted editorial planner (`reasoning_engine: "deterministic_offline_fallback"`) and clearly labels that fact.
4. **Duration-Budgeted Assembly (`30s` / `60s` / `120s` / Custom):**
   - Computes target beat count, opening hook window, rising-action shot lengths, climax zoom/slow-mo placement, checkerboarded `A2` J-cut audio leads (only where genuine head handles exist), linked audio bed (preferring Temporary Session Audio, falling back to Permanent Primary Music Vault), and Permanent LUT + Transition + SFX picks.
5. **Visible On-Screen Auto-Editor Choreography:**
   - Emits standard atomic `EditAction` steps so the user watches the Ghost Cursor, FLIP smooth clip swaps, live Playhead/Preview sync, and status micro-labels animate the autonomous cut on screen — never hidden silently in the background.
6. **DaVinci Resolve Studio 21.1 Auto-Launch & Handoff (`gate1_resolve_proof/resolve_bridge.py`):**
   - Detects whether **DaVinci Resolve Studio 21.1** (`Resolve.exe` + `DaVinciResolveScript`) is installed and running.
   - If installed and `auto_launch=True`, starts `Resolve.exe` cleanly, waits for the scripting API handshake, imports linked source clips into Media Pool, and runs `ImportTimelineFromFile` on the generated verified FCP7 XML + OTIO bundle.
   - If Resolve is not yet installed/running on the current machine, honestly reports `status: "export_ready_awaiting_resolve_21_1"` with the exact generated XML + OTIO paths and manual import instructions.
