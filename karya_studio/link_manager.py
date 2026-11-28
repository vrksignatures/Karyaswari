"""
Karya's Studio — Two-Tier Zero-Copy Link Manager (SQLite).

Manages:
  - Tier 1: PERMANENT LINKS (Primary Asset Vault: LUTs, Transitions, SFX, Primary Music Vault, Titles/Fonts)
            Saved permanently across sessions and NEVER cleared by session reset.
  - Tier 2: TEMPORARY LINKS (Project / Session-Specific: Raw Footage folders, Film dumps, Session Audio/Music)
            Cleared cleanly on one-click Safe Reset.

Zero-Copy & Non-Destructive Invariant:
  - Original user files and folders are NEVER copied, moved, renamed, or deleted.
  - Resetting temporary links deletes ONLY SQLite link pointers (`tier = 'temporary'`).
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "workspace_data" / "karya_links.db"

VALID_TIERS = ("permanent", "temporary")

PERMANENT_CATEGORIES = {
    "luts": "LUTs & Color Looks",
    "transitions": "Transitions & Fusion Macros",
    "sfx": "Sound Effects & Foley Vault",
    "music_vault": "Primary Music Vault",
    "titles_fonts": "Titles, Overlays & Fonts",
}

TEMPORARY_CATEGORIES = {
    "raw_footage": "Raw Footage Folder",
    "film_pool": "Film / Long-Clip Folder",
    "session_audio": "Session Audio / Music Track",
    "reference_media": "Reference / Extra Resources",
}

ALL_CATEGORIES: Dict[str, str] = {**PERMANENT_CATEGORIES, **TEMPORARY_CATEGORIES}

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".mxf", ".avi", ".webm", ".mts", ".m2ts", ".m4v"}
AUDIO_EXTS = {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".aiff", ".aif"}
LUT_EXTS = {".cube", ".3dl", ".look", ".mga"}
TRANSITION_EXTS = {".drfx", ".setting", ".comp", ".fuse"}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def classify_asset_extension(ext: str) -> Optional[str]:
    ext_l = ext.lower()
    if ext_l in VIDEO_EXTS:
        return "video"
    if ext_l in AUDIO_EXTS:
        return "audio"
    if ext_l in LUT_EXTS:
        return "lut"
    if ext_l in TRANSITION_EXTS:
        return "transition"
    return None


def _normalize_path_str(raw_path: str) -> str:
    cleaned = raw_path.strip().strip('"').strip("'")
    if not cleaned:
        return ""
    # Preserve Windows drive/UNC syntax on Linux sandboxes instead of mangling it with Path.resolve()
    if len(cleaned) >= 2 and cleaned[1] == ":" and cleaned[0].isalpha():
        return cleaned
    if cleaned.startswith("\\\\"):
        return cleaned
    try:
        return str(Path(cleaned).expanduser())
    except Exception:
        return cleaned


def scan_path_readonly(
    raw_path: str,
    max_depth: int = 4,
    max_files: int = 400,
) -> Dict[str, Any]:
    """
    Bounded read-only scan of a linked folder or single file.
    Never modifies any file; never hangs on deep drive roots.
    """
    p = Path(raw_path)
    exists = False
    is_file = False
    try:
        exists = p.exists()
        is_file = p.is_file() if exists else False
    except OSError:
        exists = False

    inventory: Dict[str, List[Dict[str, Any]]] = {
        "video": [],
        "audio": [],
        "lut": [],
        "transition": [],
    }
    truncated = False

    if not exists:
        return {
            "exists_on_disk": False,
            "is_file": False,
            "counts": {k: 0 for k in inventory},
            "total_assets": 0,
            "assets": inventory,
            "truncated": False,
        }

    def _record_file(fp: Path) -> None:
        kind = classify_asset_extension(fp.suffix)
        if not kind:
            return
        try:
            size_bytes = fp.stat().st_size
        except OSError:
            size_bytes = 0
        inventory[kind].append({
            "name": fp.name,
            "path": str(fp.resolve()),
            "ext": fp.suffix.lower(),
            "size_bytes": size_bytes,
            "kind": kind,
        })

    if is_file:
        _record_file(p)
    else:
        seen = 0
        base_parts = len(p.resolve().parts)
        for root, dirs, files in os.walk(p):
            root_path = Path(root)
            depth = len(root_path.resolve().parts) - base_parts
            if depth >= max_depth:
                dirs[:] = []
            # Skip hidden/system caches safely
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("$RECYCLE.BIN", "System Volume Information", "__pycache__", "node_modules"))
            for fname in sorted(files):
                if seen >= max_files:
                    truncated = True
                    break
                fp = root_path / fname
                if classify_asset_extension(fp.suffix):
                    _record_file(fp)
                    seen += 1
            if truncated:
                break

    counts = {k: len(v) for k, v in inventory.items()}
    return {
        "exists_on_disk": True,
        "is_file": is_file,
        "counts": counts,
        "total_assets": sum(counts.values()),
        "assets": inventory,
        "truncated": truncated,
    }


class LinkManager:
    """SQLite-backed Two-Tier Zero-Copy Link Manager."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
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
                CREATE TABLE IF NOT EXISTS resource_links (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tier TEXT NOT NULL CHECK(tier IN ('permanent', 'temporary')),
                    category TEXT NOT NULL,
                    label TEXT NOT NULL,
                    path TEXT NOT NULL,
                    is_demo_virtual INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    UNIQUE(tier, category, path)
                )
                """
            )
            conn.commit()

    def add_link(
        self,
        tier: str,
        category: str,
        path: str,
        label: Optional[str] = None,
        is_demo_virtual: bool = False,
    ) -> Dict[str, Any]:
        tier_l = tier.strip().lower()
        if tier_l not in VALID_TIERS:
            return {"ok": False, "error": f"Invalid tier '{tier}'. Expected 'permanent' or 'temporary'."}

        cat_l = category.strip().lower()
        if cat_l not in ALL_CATEGORIES:
            return {"ok": False, "error": f"Unknown category '{category}'. Valid: {', '.join(sorted(ALL_CATEGORIES))}."}

        norm_path = _normalize_path_str(path)
        if not norm_path:
            return {"ok": False, "error": "Folder or file path cannot be empty."}

        clean_label = (label or "").strip() or Path(norm_path.replace("\\", "/")).name or norm_path
        now = _utc_now()

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO resource_links (tier, category, label, path, is_demo_virtual, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(tier, category, path) DO UPDATE SET
                    label = excluded.label,
                    is_demo_virtual = excluded.is_demo_virtual
                """,
                (tier_l, cat_l, clean_label, norm_path, 1 if is_demo_virtual else 0, now),
            )
            row = conn.execute(
                "SELECT * FROM resource_links WHERE tier = ? AND category = ? AND path = ?",
                (tier_l, cat_l, norm_path),
            ).fetchone()
            conn.commit()

        enriched = self._enrich_row(dict(row))
        return {"ok": True, "link": enriched}

    def remove_link(self, link_id: int) -> Dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM resource_links WHERE id = ?", (link_id,)).fetchone()
            if not row:
                return {"ok": False, "error": f"Link id {link_id} not found."}
            conn.execute("DELETE FROM resource_links WHERE id = ?", (link_id,))
            conn.commit()
        return {
            "ok": True,
            "removed_id": link_id,
            "tier": row["tier"],
            "path": row["path"],
            "disk_files_deleted": 0,
        }

    def reset_temporary_links(self) -> Dict[str, Any]:
        """
        Safe Session Reset:
        Deletes ONLY 'temporary' session links from SQLite.
        Preserves 100% of 'permanent' links and NEVER touches user files on disk.
        """
        with self._connect() as conn:
            temp_cnt = conn.execute("SELECT COUNT(*) FROM resource_links WHERE tier = 'temporary'").fetchone()[0]
            perm_cnt = conn.execute("SELECT COUNT(*) FROM resource_links WHERE tier = 'permanent'").fetchone()[0]
            conn.execute("DELETE FROM resource_links WHERE tier = 'temporary'")
            conn.commit()
        return {
            "ok": True,
            "removed_temporary_links": int(temp_cnt),
            "permanent_links_preserved": int(perm_cnt),
            "disk_files_deleted": 0,
            "message": f"Safely cleared {temp_cnt} temporary session link(s). All {perm_cnt} permanent vault link(s) preserved. Zero files modified on disk.",
        }

    def _enrich_row(self, row: Dict[str, Any]) -> Dict[str, Any]:
        scan = scan_path_readonly(row["path"])
        return {
            "id": int(row["id"]),
            "tier": row["tier"],
            "category": row["category"],
            "category_label": ALL_CATEGORIES.get(row["category"], row["category"]),
            "label": row["label"],
            "path": row["path"],
            "is_demo_virtual": bool(row["is_demo_virtual"]),
            "created_at": row["created_at"],
            "exists_on_disk": scan["exists_on_disk"],
            "is_file": scan["is_file"],
            "counts": scan["counts"],
            "total_assets": scan["total_assets"],
            "truncated": scan["truncated"],
        }

    def list_links(self, tier: Optional[str] = None) -> Dict[str, Any]:
        with self._connect() as conn:
            if tier in VALID_TIERS:
                rows = conn.execute(
                    "SELECT * FROM resource_links WHERE tier = ? ORDER BY id ASC",
                    (tier,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM resource_links ORDER BY tier ASC, id ASC").fetchall()

        enriched = [self._enrich_row(dict(r)) for r in rows]
        permanent = [r for r in enriched if r["tier"] == "permanent"]
        temporary = [r for r in enriched if r["tier"] == "temporary"]
        return {
            "ok": True,
            "db_path": str(self.db_path),
            "permanent": permanent,
            "temporary": temporary,
            "permanent_count": len(permanent),
            "temporary_count": len(temporary),
            "categories": {
                "permanent": PERMANENT_CATEGORIES,
                "temporary": TEMPORARY_CATEGORIES,
            },
        }

    def scan_all_linked_resources(self) -> Dict[str, Any]:
        """
        Aggregate read-only inventory across Temporary (session) and Permanent (vault) links.
        Returns real on-disk assets where paths exist plus explicit virtual-demo flags when running preview demos.
        """
        listing = self.list_links()
        buckets: Dict[str, List[Dict[str, Any]]] = {
            "temp_videos": [],
            "temp_audios": [],
            "perm_luts": [],
            "perm_transitions": [],
            "perm_sfx": [],
            "perm_music_vault": [],
        }
        has_virtual_demo = False

        for link in listing["temporary"]:
            if link["is_demo_virtual"]:
                has_virtual_demo = True
            scan = scan_path_readonly(link["path"])
            for v in scan["assets"]["video"]:
                buckets["temp_videos"].append({**v, "link_id": link["id"], "link_label": link["label"], "tier": "temporary", "category": link["category"]})
            for a in scan["assets"]["audio"]:
                buckets["temp_audios"].append({**a, "link_id": link["id"], "link_label": link["label"], "tier": "temporary", "category": link["category"]})

        for link in listing["permanent"]:
            if link["is_demo_virtual"]:
                has_virtual_demo = True
            scan = scan_path_readonly(link["path"])
            for lut in scan["assets"]["lut"]:
                buckets["perm_luts"].append({**lut, "link_id": link["id"], "link_label": link["label"], "tier": "permanent"})
            for tr in scan["assets"]["transition"]:
                buckets["perm_transitions"].append({**tr, "link_id": link["id"], "link_label": link["label"], "tier": "permanent"})
            for a in scan["assets"]["audio"]:
                if link["category"] == "sfx":
                    buckets["perm_sfx"].append({**a, "link_id": link["id"], "link_label": link["label"], "tier": "permanent"})
                else:
                    buckets["perm_music_vault"].append({**a, "link_id": link["id"], "link_label": link["label"], "tier": "permanent"})

        return {
            "ok": True,
            "links": listing,
            "has_virtual_demo_links": has_virtual_demo,
            "inventory": buckets,
            "summary": {k: len(v) for k, v in buckets.items()},
        }

    def seed_demo_links(self) -> Dict[str, Any]:
        """
        Populate clearly-marked virtual demo links so users can test Permanent Vault +
        Temporary Session Linking + Safe Reset immediately in the Live Preview even without
        Windows drives mounted.
        """
        demos: List[Tuple[str, str, str, str]] = [
            ("permanent", "luts", r"D:\Karya_Vault\LUTs\Cinema_India_Pack", "Cinema India LUTs"),
            ("permanent", "transitions", r"D:\Karya_Vault\Transitions\Resolve_Macros", "Resolve DRFX Transitions"),
            ("permanent", "sfx", r"D:\Karya_Vault\Sound_Vault\SFX_Risers_Foley", "SFX Risers & Impacts"),
            ("permanent", "music_vault", r"D:\Karya_Vault\Sound_Vault\Primary_BGM_Bank", "Primary BGM Vault"),
            ("temporary", "raw_footage", r"G:\Shoot_Raw_Dump\Monsoon_Episode_01", "Raw Footage — Monsoon Ep01"),
            ("temporary", "session_audio", r"G:\Shoot_Raw_Dump\Audio\Tension_Cello_92BPM.wav", "Session Track — Tension Cello 92BPM"),
        ]
        for tier, cat, path, label in demos:
            self.add_link(tier=tier, category=cat, path=path, label=label, is_demo_virtual=True)
        return self.list_links()
