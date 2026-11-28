"""
Karya's Studio — Persistent SQLite Clip Analysis Cache (Section 3, 9 & 13).

Keyed strictly by `(source_path, file_size, mtime_ns)` so:
  - Unchanged clips in large shoot folders (50–300+ clips) reuse cached ffprobe,
    Whisper transcript, multi-frame Vision, and audio analysis immediately.
  - Replaced or modified clips automatically miss cache and re-index cleanly
    (never leaving stale analysis or stale previews behind).
  - Full project reset or per-clip invalidation clears only cache rows — NEVER
    touches original linked media on disk.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

DEFAULT_CACHE_DB = Path(__file__).resolve().parent.parent / "workspace_data" / "karya_clip_cache.db"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def file_fingerprint(source_path: str) -> Optional[Tuple[str, int, int]]:
    """Return `(resolved_path, size_bytes, mtime_ns)` if file exists on disk, else None."""
    p = Path(source_path)
    try:
        if not p.exists() or not p.is_file():
            return None
        st = p.stat()
        return str(p.resolve()), int(st.st_size), int(st.st_mtime_ns)
    except OSError:
        return None


class ClipAnalysisCache:
    """SQLite-backed content-fingerprint analysis cache for large footage folders."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_CACHE_DB
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._hits = 0
        self._misses = 0
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS clip_analysis_cache (
                    source_path TEXT PRIMARY KEY,
                    file_size INTEGER NOT NULL,
                    mtime_ns INTEGER NOT NULL,
                    probe_json TEXT,
                    transcript_json TEXT,
                    vision_json TEXT,
                    audio_json TEXT,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def get(self, source_path: str) -> Optional[Dict[str, Any]]:
        """Return cached analysis ONLY if file exists and `(file_size, mtime_ns)` still match."""
        fp = file_fingerprint(source_path)
        if fp is None:
            self._misses += 1
            return None
        resolved, size_b, mtime_ns = fp
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM clip_analysis_cache WHERE source_path = ?",
                (resolved,),
            ).fetchone()
        if not row or int(row["file_size"]) != size_b or int(row["mtime_ns"]) != mtime_ns:
            self._misses += 1
            return None
        self._hits += 1
        return {
            "source_path": resolved,
            "file_size": size_b,
            "mtime_ns": mtime_ns,
            "probe": json.loads(row["probe_json"]) if row["probe_json"] else None,
            "transcript": json.loads(row["transcript_json"]) if row["transcript_json"] else None,
            "vision": json.loads(row["vision_json"]) if row["vision_json"] else None,
            "audio": json.loads(row["audio_json"]) if row["audio_json"] else None,
            "updated_at": row["updated_at"],
        }

    def put(
        self,
        source_path: str,
        *,
        probe: Optional[Dict[str, Any]] = None,
        transcript: Optional[Dict[str, Any]] = None,
        vision: Optional[Dict[str, Any]] = None,
        audio: Optional[Dict[str, Any]] = None,
    ) -> bool:
        fp = file_fingerprint(source_path)
        if fp is None:
            return False
        resolved, size_b, mtime_ns = fp
        existing = self.get(resolved) or {}

        merged_probe = probe if probe is not None else existing.get("probe")
        merged_tx = transcript if transcript is not None else existing.get("transcript")
        merged_vis = vision if vision is not None else existing.get("vision")
        merged_aud = audio if audio is not None else existing.get("audio")

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO clip_analysis_cache
                    (source_path, file_size, mtime_ns, probe_json, transcript_json, vision_json, audio_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_path) DO UPDATE SET
                    file_size = excluded.file_size,
                    mtime_ns = excluded.mtime_ns,
                    probe_json = excluded.probe_json,
                    transcript_json = excluded.transcript_json,
                    vision_json = excluded.vision_json,
                    audio_json = excluded.audio_json,
                    updated_at = excluded.updated_at
                """,
                (
                    resolved,
                    size_b,
                    mtime_ns,
                    json.dumps(merged_probe, ensure_ascii=False) if merged_probe is not None else None,
                    json.dumps(merged_tx, ensure_ascii=False) if merged_tx is not None else None,
                    json.dumps(merged_vis, ensure_ascii=False) if merged_vis is not None else None,
                    json.dumps(merged_aud, ensure_ascii=False) if merged_aud is not None else None,
                    _utc_now(),
                ),
            )
            conn.commit()
        return True

    def invalidate_path(self, source_path: str) -> int:
        resolved = str(Path(source_path).resolve()) if Path(source_path).exists() else source_path
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM clip_analysis_cache WHERE source_path = ? OR source_path = ?",
                (source_path, resolved),
            )
            conn.commit()
            return int(cur.rowcount or 0)

    def clear_all(self) -> Dict[str, Any]:
        """Clear all cached analysis rows (zero user media files touched on disk)."""
        with self._connect() as conn:
            cnt = int(conn.execute("SELECT COUNT(*) FROM clip_analysis_cache").fetchone()[0])
            conn.execute("DELETE FROM clip_analysis_cache")
            conn.commit()
        self._hits = 0
        self._misses = 0
        return {
            "ok": True,
            "cleared_entries": cnt,
            "disk_files_deleted": 0,
            "message": f"Cleared {cnt} cached clip analysis record(s). Original media files untouched.",
        }

    def stats(self) -> Dict[str, Any]:
        with self._connect() as conn:
            cnt = int(conn.execute("SELECT COUNT(*) FROM clip_analysis_cache").fetchone()[0])
        return {
            "ok": True,
            "db_path": str(self.db_path),
            "cached_clips": cnt,
            "session_hits": self._hits,
            "session_misses": self._misses,
        }
