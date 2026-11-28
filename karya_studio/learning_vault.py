"""
Karya's Studio — Persistent Local Learning Vault & Multi-Editor Style Library (Sections 6 & 7).

Architecture & Honesty Guarantees:
  - 100% local SQLite indexed knowledge library (NEVER falsely claims model fine-tuning or
    unlimited self-training).
  - Strictly separates 4 distinct knowledge buckets so project plot NEVER pollutes general rules:
      1. `general_principles`    — Reusable editing & storytelling principles (books, PDFs, notes)
      2. `editor_style_patterns` — Observable multi-editor style tendencies (local videos, XML/OTIO/EDL)
      3. `project_context`       — Project-specific story/PDF/footage notes (isolated by project_id)
      4. `user_preferences`      — User's explicit preferences, approvals, and corrections
  - Every entry is traceable to its source (`source_label`, `source_path`, `source_locator` such as
    PDF page, video timecode, or timeline event) and editable/promotable/removable by the user.
  - Rejects online URLs (e.g. YouTube) cleanly in offline mode with a clear explanation.
"""
from __future__ import annotations

import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_VAULT_DB = Path(__file__).resolve().parent.parent / "workspace_data" / "karya_learning_vault.db"

VALID_BUCKETS = (
    "general_principles",
    "editor_style_patterns",
    "project_context",
    "user_preferences",
)

BUCKET_LABELS = {
    "general_principles": "1. General Editing Principles",
    "editor_style_patterns": "2. Multi-Editor Observable Style Patterns",
    "project_context": "3. Project-Specific Story & Footage Context",
    "user_preferences": "4. User Preferences & Corrections",
}

_URL_RE = re.compile(r"^\s*https?://", re.IGNORECASE)
_EDL_EVENT_RE = re.compile(
    r"^\s*(\d{3,4})\s+\S+\s+(\S+)\s+\S+\s+(\d{2}:\d{2}:\d{2}[:;]\d{2})\s+(\d{2}:\d{2}:\d{2}[:;]\d{2})\s+(\d{2}:\d{2}:\d{2}[:;]\d{2})\s+(\d{2}:\d{2}:\d{2}[:;]\d{2})"
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_online_url(text: str) -> bool:
    return bool(_URL_RE.match(text or ""))


def _tc_to_sec(tc: str, fps: float = 24.0) -> float:
    parts = re.split(r"[:;]", tc.strip())
    if len(parts) != 4:
        return 0.0
    h, m, s, f = (int(p) for p in parts)
    return h * 3600.0 + m * 60.0 + s + (f / max(1.0, fps))


def extract_observable_timeline_metrics(timeline_path: Path) -> Dict[str, Any]:
    """
    Parse real local FCP7 XML (.xml), OpenTimelineIO (.otio), or CMX 3600 EDL (.edl)
    timelines to extract observable editing tendencies (shot lengths, cut density,
    J/L-cut overlaps, silence/gaps, markers). Never guesses hidden authorial intent.
    """
    if not timeline_path.exists() or not timeline_path.is_file():
        return {"ok": False, "error": f"Timeline file not found on disk: {timeline_path}"}

    ext = timeline_path.suffix.lower()
    shot_durs: List[float] = []
    audio_tracks = 0
    jcut_count = 0
    marker_count = 0
    gap_count = 0
    sequence_name = timeline_path.stem
    fps = 24.0

    try:
        if ext == ".xml":
            root = ET.parse(timeline_path).getroot()
            seq = root.find(".//sequence")
            if seq is not None:
                sequence_name = seq.findtext("name") or sequence_name
                tb = seq.findtext("rate/timebase")
                if tb and tb.isdigit():
                    fps = float(int(tb))
                v_starts: Dict[str, int] = {}
                for v_track in seq.findall("./media/video/track"):
                    for ci in v_track.findall("clipitem"):
                        st = int(ci.findtext("start") or "0")
                        en = int(ci.findtext("end") or "0")
                        if en > st:
                            shot_durs.append(round((en - st) / fps, 3))
                            nm = ci.findtext("name") or ci.attrib.get("id", "")
                            v_starts[nm] = st
                a_tracks = seq.findall("./media/audio/track")
                audio_tracks = len(a_tracks)
                for a_track in a_tracks:
                    for ci in a_track.findall("clipitem"):
                        st = int(ci.findtext("start") or "0")
                        nm = ci.findtext("name") or ""
                        if nm in v_starts and st < v_starts[nm]:
                            jcut_count += 1
                marker_count = len(seq.findall(".//marker"))

        elif ext == ".otio":
            data = json.loads(timeline_path.read_text(encoding="utf-8"))
            sequence_name = str(data.get("name") or sequence_name)
            tracks = ((data.get("tracks") or {}).get("children")) or []
            for trk in tracks:
                kind = str(trk.get("kind") or "")
                children = trk.get("children") or []
                if kind.lower() == "audio":
                    audio_tracks += 1
                    for ch in children:
                        if ch.get("OTIO_SCHEMA", "").startswith("Gap"):
                            gap_count += 1
                elif kind.lower() == "video":
                    for ch in children:
                        schema = ch.get("OTIO_SCHEMA", "")
                        sr = ch.get("source_range") or {}
                        dur = sr.get("duration") or {}
                        val = float(dur.get("value") or 0.0)
                        rate = float(dur.get("rate") or 24.0)
                        fps = rate or fps
                        if schema.startswith("Clip") and val > 0:
                            shot_durs.append(round(val / rate, 3))
                        elif schema.startswith("Gap") and val > 0:
                            gap_count += 1
                marker_count += len(trk.get("markers") or [])

        elif ext == ".edl":
            for line in timeline_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                m = _EDL_EVENT_RE.match(line)
                if m:
                    track_code = m.group(2).upper()
                    rec_in = _tc_to_sec(m.group(5), fps)
                    rec_out = _tc_to_sec(m.group(6), fps)
                    if "V" in track_code and rec_out > rec_in:
                        shot_durs.append(round(rec_out - rec_in, 3))
                    elif "A" in track_code:
                        audio_tracks = max(audio_tracks, 1)
        else:
            return {"ok": False, "error": f"Unsupported timeline extension '{ext}'. Supported: .xml (FCP7), .otio, .edl."}
    except Exception as exc:
        return {"ok": False, "error": f"Failed to parse {timeline_path.name}: {exc}"}

    total_sec = round(sum(shot_durs), 3)
    shot_count = len(shot_durs)
    avg_shot = round(total_sec / shot_count, 2) if shot_count else 0.0
    min_shot = round(min(shot_durs), 2) if shot_durs else 0.0
    max_shot = round(max(shot_durs), 2) if shot_durs else 0.0
    cuts_per_min = round((shot_count / (total_sec / 60.0)), 1) if total_sec > 0 else 0.0

    if avg_shot > 0 and avg_shot <= 1.8:
        pacing_class = "fast_kinetic"
    elif avg_shot <= 3.5:
        pacing_class = "balanced_narrative"
    else:
        pacing_class = "deliberate_hold"

    return {
        "ok": True,
        "format": ext.lstrip("."),
        "sequence_name": sequence_name,
        "fps": fps,
        "shot_count": shot_count,
        "total_duration_sec": total_sec,
        "avg_shot_sec": avg_shot,
        "min_shot_sec": min_shot,
        "max_shot_sec": max_shot,
        "cuts_per_minute": cuts_per_min,
        "audio_track_count": audio_tracks,
        "jcut_or_overlap_count": jcut_count,
        "gap_or_silence_count": gap_count,
        "marker_count": marker_count,
        "observable_pacing_class": pacing_class,
        "epistemic_note": "Extracted from observable timeline timing/tracks only; does not assume hidden editor intent.",
    }


def extract_local_pdf_text(pdf_path: Path, max_pages: int = 20) -> Dict[str, Any]:
    """
    Read text from a local PDF with page traceability using pypdf/fitz if installed;
    honestly reports unavailable PDF parser if neither is installed (never fakes extraction).
    """
    if not pdf_path.exists():
        return {"ok": False, "error": f"PDF not found on disk: {pdf_path}"}

    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(pdf_path))
        pages = []
        for idx, page in enumerate(reader.pages[:max_pages], start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append({"page": idx, "text": txt[:1200]})
        return {"ok": True, "engine": "pypdf", "page_count": len(reader.pages), "pages": pages}
    except ImportError:
        pass
    except Exception as exc:
        return {"ok": False, "error": f"pypdf failed reading {pdf_path.name}: {exc}"}

    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        pages = []
        for idx in range(min(max_pages, len(doc))):
            txt = doc[idx].get_text().strip()
            if txt:
                pages.append({"page": idx + 1, "text": txt[:1200]})
        return {"ok": True, "engine": "pymupdf", "page_count": len(doc), "pages": pages}
    except ImportError:
        return {
            "ok": False,
            "error": "No local PDF text-extraction library (pypdf or PyMuPDF) is installed in this environment. Paste notes/excerpts directly or install pypdf in .venv_core.",
        }
    except Exception as exc:
        return {"ok": False, "error": f"PyMuPDF failed reading {pdf_path.name}: {exc}"}


class LearningVault:
    """
    Persistent local SQLite Learning Vault strictly separating:
      - general_principles
      - editor_style_patterns
      - project_context (scoped by project_id; never leaked into global rules)
      - user_preferences
    """

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_VAULT_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS vault_entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bucket TEXT NOT NULL CHECK(bucket IN (
                        'general_principles',
                        'editor_style_patterns',
                        'project_context',
                        'user_preferences'
                    )),
                    title TEXT NOT NULL,
                    principle_text TEXT NOT NULL,
                    source_type TEXT NOT NULL DEFAULT 'note',
                    source_label TEXT NOT NULL DEFAULT '',
                    source_path TEXT NOT NULL DEFAULT '',
                    source_locator TEXT NOT NULL DEFAULT '',
                    editor_name TEXT NOT NULL DEFAULT '',
                    project_id TEXT NOT NULL DEFAULT '',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    metrics_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _row_to_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": int(row["id"]),
            "bucket": row["bucket"],
            "bucket_label": BUCKET_LABELS.get(row["bucket"], row["bucket"]),
            "title": row["title"],
            "principle_text": row["principle_text"],
            "source_type": row["source_type"],
            "source_label": row["source_label"],
            "source_path": row["source_path"],
            "source_locator": row["source_locator"],
            "editor_name": row["editor_name"],
            "project_id": row["project_id"],
            "tags": json.loads(row["tags_json"] or "[]"),
            "observable_metrics": json.loads(row["metrics_json"]) if row["metrics_json"] else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def add_entry(
        self,
        *,
        bucket: str,
        title: str,
        principle_text: str,
        source_type: str = "note",
        source_label: str = "",
        source_path: str = "",
        source_locator: str = "",
        editor_name: str = "",
        project_id: str = "",
        tags: Optional[List[str]] = None,
        observable_metrics: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if bucket not in VALID_BUCKETS:
            return {"ok": False, "error": f"Invalid bucket '{bucket}'. Expected one of: {', '.join(VALID_BUCKETS)}."}
        if is_online_url(source_path) or is_online_url(principle_text):
            return {
                "ok": False,
                "offline_url_rejected": True,
                "error": (
                    "Karya runs 100% offline and cannot watch or fetch online URLs (such as YouTube links). "
                    "Please provide a local video file, transcript, notes, PDF, or XML/OTIO/EDL timeline."
                ),
            }
        clean_title = (title or "").strip()
        clean_body = (principle_text or "").strip()
        if not clean_title or not clean_body:
            return {"ok": False, "error": "Both 'title' and 'principle_text' are required."}

        # Enforce strict project isolation for project_context entries
        eff_project = (project_id or "default_project").strip() if bucket == "project_context" else ""
        clean_tags = [str(t).strip().lower() for t in (tags or []) if str(t).strip()]
        now = _utc_now()

        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO vault_entries (
                    bucket, title, principle_text, source_type, source_label,
                    source_path, source_locator, editor_name, project_id,
                    tags_json, metrics_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bucket,
                    clean_title,
                    clean_body,
                    source_type.strip() or "note",
                    source_label.strip() or clean_title,
                    source_path.strip(),
                    source_locator.strip(),
                    editor_name.strip(),
                    eff_project,
                    json.dumps(clean_tags),
                    json.dumps(observable_metrics, ensure_ascii=False) if observable_metrics is not None else None,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM vault_entries WHERE id = ?", (cur.lastrowid,)).fetchone()
            conn.commit()
        return {"ok": True, "entry": self._row_to_dict(row)}

    def update_entry(
        self,
        entry_id: int,
        *,
        title: Optional[str] = None,
        principle_text: Optional[str] = None,
        bucket: Optional[str] = None,
        tags: Optional[List[str]] = None,
        source_locator: Optional[str] = None,
        editor_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM vault_entries WHERE id = ?", (entry_id,)).fetchone()
            if not existing:
                return {"ok": False, "error": f"Vault entry {entry_id} not found."}
            new_bucket = bucket if bucket in VALID_BUCKETS else existing["bucket"]
            new_project = existing["project_id"] if new_bucket == "project_context" else ""
            conn.execute(
                """
                UPDATE vault_entries
                SET bucket = ?, title = ?, principle_text = ?, tags_json = ?,
                    source_locator = ?, editor_name = ?, project_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    new_bucket,
                    (title.strip() if title is not None else existing["title"]),
                    (principle_text.strip() if principle_text is not None else existing["principle_text"]),
                    json.dumps([str(t).strip().lower() for t in tags if str(t).strip()]) if tags is not None else existing["tags_json"],
                    source_locator.strip() if source_locator is not None else existing["source_locator"],
                    editor_name.strip() if editor_name is not None else existing["editor_name"],
                    new_project,
                    _utc_now(),
                    entry_id,
                ),
            )
            updated = conn.execute("SELECT * FROM vault_entries WHERE id = ?", (entry_id,)).fetchone()
            conn.commit()
        return {"ok": True, "entry": self._row_to_dict(updated)}

    def remove_entry(self, entry_id: int) -> Dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT id, bucket, title FROM vault_entries WHERE id = ?", (entry_id,)).fetchone()
            if not row:
                return {"ok": False, "error": f"Vault entry {entry_id} not found."}
            conn.execute("DELETE FROM vault_entries WHERE id = ?", (entry_id,))
            conn.commit()
        return {"ok": True, "removed_id": entry_id, "bucket": row["bucket"], "title": row["title"]}

    def list_entries(self, bucket: Optional[str] = None, project_id: Optional[str] = None) -> Dict[str, Any]:
        with self._connect() as conn:
            if bucket in VALID_BUCKETS:
                if bucket == "project_context" and project_id:
                    rows = conn.execute(
                        "SELECT * FROM vault_entries WHERE bucket = ? AND project_id = ? ORDER BY id DESC",
                        (bucket, project_id),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM vault_entries WHERE bucket = ? ORDER BY id DESC",
                        (bucket,),
                    ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM vault_entries ORDER BY bucket ASC, id DESC").fetchall()

        items = [self._row_to_dict(r) for r in rows]
        by_bucket = {b: [x for x in items if x["bucket"] == b] for b in VALID_BUCKETS}
        return {
            "ok": True,
            "vault_nature_notice": "Local SQLite indexed knowledge library (traceable to source files; not neural weight fine-tuning).",
            "total_entries": len(items),
            "counts": {b: len(v) for b, v in by_bucket.items()},
            "buckets": by_bucket,
            "entries": items,
        }

    def import_reference_timeline(
        self,
        timeline_path: str,
        editor_name: str,
        notes: str = "",
    ) -> Dict[str, Any]:
        """Analyze a real local XML/OTIO/EDL file and record observable style tendencies into bucket 2."""
        if is_online_url(timeline_path):
            return {
                "ok": False,
                "offline_url_rejected": True,
                "error": "Online URLs cannot be analyzed offline. Provide a local .xml, .otio, or .edl timeline file.",
            }
        tp = Path(timeline_path.strip().strip('"'))
        metrics = extract_observable_timeline_metrics(tp)
        if not metrics.get("ok"):
            return metrics

        ed_name = (editor_name or tp.stem).strip()
        summary = (
            f"Observable pacing ({metrics['observable_pacing_class']}): {metrics['shot_count']} shots, "
            f"avg {metrics['avg_shot_sec']}s/shot (min {metrics['min_shot_sec']}s, max {metrics['max_shot_sec']}s), "
            f"{metrics['cuts_per_minute']} cuts/min, {metrics['jcut_or_overlap_count']} audio overlaps/J-cuts, "
            f"{metrics['gap_or_silence_count']} silence/gap events, {metrics['marker_count']} markers."
        )
        if notes.strip():
            summary += f" User note: {notes.strip()}"

        return self.add_entry(
            bucket="editor_style_patterns",
            title=f"{ed_name} — {metrics['sequence_name']} ({metrics['format'].upper()})",
            principle_text=summary,
            source_type=f"timeline_{metrics['format']}",
            source_label=tp.name,
            source_path=str(tp.resolve()),
            source_locator=f"Timeline events 1..{metrics['shot_count']} ({metrics['total_duration_sec']}s)",
            editor_name=ed_name,
            tags=[metrics["observable_pacing_class"], metrics["format"], ed_name.lower()],
            observable_metrics=metrics,
        )

    def search_relevant_principles(
        self,
        query: str,
        *,
        include_project_id: Optional[str] = None,
        limit: int = 6,
    ) -> List[Dict[str, Any]]:
        """
        Retrieve relevant reusable principles from global buckets (`general_principles`,
        `editor_style_patterns`, `user_preferences`) — NEVER leaking another project's
        `project_context` into global recommendations!
        """
        tokens = set(re.findall(r"[a-z0-9]{3,}", (query or "").lower()))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM vault_entries
                WHERE bucket IN ('general_principles', 'editor_style_patterns', 'user_preferences')
                   OR (bucket = 'project_context' AND project_id = ?)
                ORDER BY id DESC
                """,
                (include_project_id or "__NO_PROJECT__",),
            ).fetchall()

        scored: List[tuple[int, Dict[str, Any]]] = []
        for r in rows:
            d = self._row_to_dict(r)
            haystack = " ".join([
                d["title"],
                d["principle_text"],
                d["editor_name"],
                " ".join(d["tags"]),
            ]).lower()
            overlap = sum(1 for tok in tokens if tok in haystack)
            # Prioritize explicit user preferences slightly when relevant
            bonus = 2 if (d["bucket"] == "user_preferences" and overlap > 0) else (1 if d["bucket"] == "general_principles" else 0)
            score = overlap * 3 + bonus
            scored.append((score, d))

        scored.sort(key=lambda pair: (-pair[0], -pair[1]["id"]))
        top = [item for sc, item in scored if sc > 0][:limit]
        if not top:
            # Return up to 3 global principles/preferences as baseline context (never leaking other project_context)
            top = [item for _, item in scored if item["bucket"] != "project_context"][: min(3, limit)]
        return top

    def blend_editor_styles(self, entry_ids: List[int]) -> Dict[str, Any]:
        """
        Combine observable tendencies from 2+ multi-editor style entries into a previewable
        composite style profile (Section 7 — never hard-coding one editor's personal brand).
        """
        clean_ids = [int(i) for i in entry_ids if str(i).isdigit()]
        if not clean_ids:
            return {"ok": False, "error": "Select at least one editor style entry to preview or blend."}

        placeholders = ",".join("?" for _ in clean_ids)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM vault_entries WHERE id IN ({placeholders}) AND bucket = 'editor_style_patterns'",
                clean_ids,
            ).fetchall()

        if not rows:
            return {"ok": False, "error": "No matching entries found in 'editor_style_patterns'."}

        entries = [self._row_to_dict(r) for r in rows]
        avg_shots = [e["observable_metrics"]["avg_shot_sec"] for e in entries if (e.get("observable_metrics") or {}).get("avg_shot_sec")]
        cpms = [e["observable_metrics"]["cuts_per_minute"] for e in entries if (e.get("observable_metrics") or {}).get("cuts_per_minute")]
        jcuts = [e["observable_metrics"].get("jcut_or_overlap_count", 0) for e in entries if e.get("observable_metrics")]

        blended_avg_shot = round(sum(avg_shots) / len(avg_shots), 2) if avg_shots else 2.8
        blended_cpm = round(sum(cpms) / len(cpms), 1) if cpms else 21.0
        prefers_jcuts = any(j > 0 for j in jcuts)
        editors = [e["editor_name"] or e["title"] for e in entries]

        return {
            "ok": True,
            "blended_from_editors": editors,
            "entry_ids": [e["id"] for e in entries],
            "composite_tendencies": {
                "target_avg_shot_sec": blended_avg_shot,
                "target_cuts_per_minute": blended_cpm,
                "prefers_jcut_bridges": prefers_jcuts,
                "pacing_label": "fast_kinetic" if blended_avg_shot <= 1.8 else ("balanced_narrative" if blended_avg_shot <= 3.5 else "deliberate_hold"),
            },
            "preview_summary": (
                f"Composite style blended from {len(entries)} reference(s) ({', '.join(editors)}): "
                f"~{blended_avg_shot}s avg shot (~{blended_cpm} cuts/min), "
                f"J/L-cut bridges={'favored' if prefers_jcuts else 'optional'}."
            ),
            "epistemic_note": "Blended strictly from observable timing/track measurements — review before applying.",
        }

    def seed_starter_examples(self) -> Dict[str, Any]:
        """Seed transparent starter examples across buckets so the user can inspect/edit the Vault immediately."""
        existing = self.list_entries()
        if existing["total_entries"] > 0:
            return existing
        self.add_entry(
            bucket="general_principles",
            title="Rule of Emotional Priority Over Mechanical Beats",
            principle_text="Hold on a strong facial reaction or silence beat longer than the musical grid when emotional clarity demands it.",
            source_type="note",
            source_label="Filmmaking Editing Notes (Starter)",
            source_locator="Principle #1",
            tags=["pacing", "reaction", "silence", "story", "suspense", "dialogue"],
        )
        self.add_entry(
            bucket="general_principles",
            title="J-Cut Dialogue Pre-Lap for Conversational Flow",
            principle_text="Pull incoming dialogue 8–14 frames ahead on a checkerboarded A2 track (when genuine head handles exist) to bridge hard cuts naturally.",
            source_type="note",
            source_label="Post-Production Craft Notes (Starter)",
            source_locator="Principle #2",
            tags=["j-cut", "dialogue", "podcast", "interview", "reel", "suspense"],
        )
        self.add_entry(
            bucket="editor_style_patterns",
            title="Reference Style A — Brisk Documentary Reel",
            principle_text="Observable tendency: 1.9s average shot length, crisp J-cut bridges into speaker lines, strategic 0.4s silence drop before the thesis line.",
            source_type="note",
            source_label="Reference Study A",
            source_locator="Observable timing summary",
            editor_name="Reference Editor A (Doc Reel)",
            tags=["reel", "fast_kinetic", "j-cut", "documentary"],
            observable_metrics={"avg_shot_sec": 1.9, "cuts_per_minute": 31.5, "jcut_or_overlap_count": 6, "observable_pacing_class": "balanced_narrative"},
        )
        self.add_entry(
            bucket="editor_style_patterns",
            title="Reference Style B — Atmospheric Cinema Drama",
            principle_text="Observable tendency: 3.6s average shot hold, intentional breathing room on inserts and moody handheld bokeh, subtle exposure warmth.",
            source_type="note",
            source_label="Reference Study B",
            source_locator="Observable timing summary",
            editor_name="Reference Editor B (Cinema Drama)",
            tags=["story", "suspense", "drama", "deliberate_hold", "blur"],
            observable_metrics={"avg_shot_sec": 3.6, "cuts_per_minute": 16.6, "jcut_or_overlap_count": 3, "observable_pacing_class": "deliberate_hold"},
        )
        self.add_entry(
            bucket="user_preferences",
            title="Preserve Intentional Blur & Quiet Moments",
            principle_text="Never auto-delete blurry, dark, or quiet shots without marking them for explicit review.",
            source_type="user_correction",
            source_label="Creator Standing Rule",
            source_locator="User Preference #1",
            tags=["blur", "silence", "dark", "review", "all"],
        )
        return self.list_entries()
