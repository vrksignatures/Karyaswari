"""
Karya's Studio Companion UI Server.

Security-by-default (Section 13):
  - Binds to 127.0.0.1 by default on local workstations so LAN devices cannot access it without opt-in.
  - Accepts --host 0.0.0.0 explicitly when launched in a proxied preview environment or opt-in LAN session.
  - Zero external runtime dependencies required to boot (uses stdlib ThreadingHTTPServer + sqlite3).
"""
from __future__ import annotations

import argparse
import json
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from gate1_resolve_proof.resolve_bridge import (
    discover_resolve_installation,
    launch_resolve_and_import,
)
from karya_studio.autonomous_director import plan_autonomous_edit
from karya_studio.choreography import (
    export_timeline_for_resolve,
    generate_choreography_plan,
    get_sample_clips,
)
from karya_studio.clip_cache import ClipAnalysisCache
from karya_studio.creative_brief import generate_creative_brief
from karya_studio.learning_vault import LearningVault
from karya_studio.link_manager import LinkManager
from karya_studio.pipeline.gpu_scheduler import get_global_gpu_scheduler

UI_DIR = Path(__file__).resolve().parent / "ui"
EXPORTS_DIR = Path(__file__).resolve().parent.parent / "workspace_data" / "resolve_exports"


class KaryaStudioServer(ThreadingHTTPServer):
    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        link_manager: Optional[LinkManager] = None,
        exports_dir: Optional[Path] = None,
        learning_vault: Optional[LearningVault] = None,
        clip_cache: Optional[ClipAnalysisCache] = None,
    ) -> None:
        self.link_manager = link_manager or LinkManager()
        self.exports_dir = exports_dir or EXPORTS_DIR
        self.learning_vault = learning_vault or LearningVault()
        self.clip_cache = clip_cache or ClipAnalysisCache()
        super().__init__(server_address, handler_cls)


class KaryaRequestHandler(BaseHTTPRequestHandler):
    server_version = "KaryaStudio/0.3"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    @property
    def _lm(self) -> LinkManager:
        return getattr(self.server, "link_manager")

    @property
    def _vault(self) -> LearningVault:
        return getattr(self.server, "learning_vault")

    @property
    def _cache(self) -> ClipAnalysisCache:
        return getattr(self.server, "clip_cache")

    @property
    def _exports_dir(self) -> Path:
        return getattr(self.server, "exports_dir")

    def _send_json(self, payload: Dict[str, Any], status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return
        mime, _ = mimetypes.guess_type(str(path))
        raw = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        is_text = (mime or "").startswith("text/") or path.suffix in (".js", ".css", ".html", ".json")
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8" if is_text else (mime or "application/octet-stream"))
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 2_000_000))
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path
        qs = parse_qs(parsed.query)

        if route in ("/", "/index.html"):
            self._send_file(UI_DIR / "index.html")
            return
        if route.startswith("/static/"):
            rel = route.removeprefix("/static/").lstrip("/")
            candidate = (UI_DIR / rel).resolve()
            if UI_DIR.resolve() in candidate.parents:
                self._send_file(candidate)
                return
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if route == "/api/health":
            disc = discover_resolve_installation()
            links_info = self._lm.list_links()
            vault_info = self._vault.list_entries()
            self._send_json({
                "ok": True,
                "app": "Karya's Studio Companion UI",
                "version": "0.3.0",
                "visible_choreography": "active",
                "floating_link_dock": "active",
                "learning_vault": {
                    "total_entries": vault_info["total_entries"],
                    "counts": vault_info["counts"],
                },
                "clip_cache": self._cache.stats(),
                "links_summary": {
                    "permanent_count": links_info["permanent_count"],
                    "temporary_count": links_info["temporary_count"],
                },
                "resolve_host": {
                    "installed_detected": disc["installed_detected"],
                    "platform": disc["platform"],
                    "status": "awaiting_windows_resolve_21_1" if not disc["installed_detected"] else "detected_ready_for_gate1",
                },
            })
            return
        if route == "/api/demo-clips":
            self._send_json({
                "ok": True,
                "notice": "Interactive sample story clips for Visible Auto-Editor Choreography preview (zero external media modified).",
                "clips": get_sample_clips(),
            })
            return
        if route == "/api/links":
            self._send_json(self._lm.list_links())
            return
        if route == "/api/pipeline/status":
            self._send_json({"ok": True, "pipeline": get_global_gpu_scheduler().get_status()})
            return
        if route == "/api/vault":
            bucket = (qs.get("bucket") or [None])[0]
            project_id = (qs.get("project_id") or [None])[0]
            self._send_json(self._vault.list_entries(bucket=bucket, project_id=project_id))
            return
        if route == "/api/cache/stats":
            self._send_json(self._cache.stats())
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path
        body = self._read_json_body()

        if route == "/api/links":
            res = self._lm.add_link(
                tier=str(body.get("tier") or ""),
                category=str(body.get("category") or ""),
                path=str(body.get("path") or ""),
                label=body.get("label"),
                is_demo_virtual=bool(body.get("is_demo_virtual", False)),
            )
            self._send_json(res, status=HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)
            return

        if route == "/api/links/remove":
            try:
                link_id = int(body.get("id"))
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "Missing numeric link 'id'."}, status=HTTPStatus.BAD_REQUEST)
                return
            res = self._lm.remove_link(link_id)
            self._send_json(res, status=HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND)
            return

        if route == "/api/links/reset-temp":
            self._send_json(self._lm.reset_temporary_links())
            return

        if route == "/api/links/seed-demo":
            self._send_json(self._lm.seed_demo_links())
            return

        # --- LEARNING VAULT & MULTI-EDITOR STYLE LIBRARY (Sections 6 & 7) ---
        if route == "/api/vault/entry":
            res = self._vault.add_entry(
                bucket=str(body.get("bucket") or ""),
                title=str(body.get("title") or ""),
                principle_text=str(body.get("principle_text") or ""),
                source_type=str(body.get("source_type") or "note"),
                source_label=str(body.get("source_label") or ""),
                source_path=str(body.get("source_path") or ""),
                source_locator=str(body.get("source_locator") or ""),
                editor_name=str(body.get("editor_name") or ""),
                project_id=str(body.get("project_id") or ""),
                tags=body.get("tags") if isinstance(body.get("tags"), list) else [],
            )
            self._send_json(res, status=HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)
            return

        if route == "/api/vault/update":
            try:
                eid = int(body.get("id"))
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "Missing numeric entry 'id'."}, status=HTTPStatus.BAD_REQUEST)
                return
            res = self._vault.update_entry(
                eid,
                title=body.get("title"),
                principle_text=body.get("principle_text"),
                bucket=body.get("bucket"),
                tags=body.get("tags") if isinstance(body.get("tags"), list) else None,
                source_locator=body.get("source_locator"),
                editor_name=body.get("editor_name"),
            )
            self._send_json(res, status=HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND)
            return

        if route == "/api/vault/remove":
            try:
                eid = int(body.get("id"))
            except (TypeError, ValueError):
                self._send_json({"ok": False, "error": "Missing numeric entry 'id'."}, status=HTTPStatus.BAD_REQUEST)
                return
            res = self._vault.remove_entry(eid)
            self._send_json(res, status=HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND)
            return

        if route == "/api/vault/import-timeline":
            res = self._vault.import_reference_timeline(
                timeline_path=str(body.get("timeline_path") or ""),
                editor_name=str(body.get("editor_name") or ""),
                notes=str(body.get("notes") or ""),
            )
            self._send_json(res, status=HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)
            return

        if route == "/api/vault/blend-styles":
            ids = body.get("entry_ids") if isinstance(body.get("entry_ids"), list) else []
            res = self._vault.blend_editor_styles(ids)
            self._send_json(res, status=HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST)
            return

        if route == "/api/vault/seed-examples":
            self._send_json(self._vault.seed_starter_examples())
            return

        # --- NATURAL-LANGUAGE INTENT & EDITABLE CREATIVE BRIEF (Sections 4 & 5) ---
        if route == "/api/brief/generate":
            clips = body.get("clips") if isinstance(body.get("clips"), list) else get_sample_clips()
            dur_raw = body.get("target_duration_sec")
            dur_val = int(dur_raw) if dur_raw not in (None, "") else None
            res = generate_creative_brief(
                mode=str(body.get("mode") or "discover_raw"),
                behavior=str(body.get("behavior") or "suggest_improvements"),
                prompt=str(body.get("prompt") or ""),
                story_notes=str(body.get("story_notes") or ""),
                target_duration_sec=dur_val,
                clips=clips,
                learning_vault=self._vault,
                project_id=str(body.get("project_id") or "default_project"),
            )
            self._send_json(res)
            return

        if route == "/api/cache/invalidate":
            path = body.get("source_path")
            if path:
                removed = self._cache.invalidate_path(str(path))
                self._send_json({"ok": True, "removed": removed, "disk_files_deleted": 0})
            else:
                self._send_json(self._cache.clear_all())
            return

        if route == "/api/autonomous/plan":
            try:
                dur = int(body.get("target_duration_sec") or 60)
            except (TypeError, ValueError):
                dur = 60
            mode = str(body.get("creative_mode") or "auto_discover")
            prompt = str(body.get("story_prompt") or "")
            res = plan_autonomous_edit(
                link_manager=self._lm,
                target_duration_sec=dur,
                creative_mode=mode,
                story_prompt=prompt,
                scheduler=get_global_gpu_scheduler(),
                clip_cache=self._cache,
                learning_vault=self._vault,
                project_id=str(body.get("project_id") or "default_project"),
            )
            self._send_json(res)
            return

        if route == "/api/pipeline/cancel":
            self._send_json({"ok": True, "pipeline": get_global_gpu_scheduler().cancel_current()})
            return

        if route == "/api/choreography/plan":
            mode = str(body.get("mode") or "suspense_twist")
            prompt = str(body.get("story_prompt") or "")
            clips = body.get("clips") if isinstance(body.get("clips"), list) else None
            plan = generate_choreography_plan(mode=mode, story_prompt=prompt, clips=clips)
            self._send_json(plan)
            return

        if route == "/api/export/resolve":
            tl = body.get("timeline")
            if not isinstance(tl, dict):
                self._send_json({"ok": False, "error": "Missing 'timeline' payload."}, status=HTTPStatus.BAD_REQUEST)
                return
            res = export_timeline_for_resolve(tl, self._exports_dir)
            self._send_json(res)
            return

        if route == "/api/resolve/handoff":
            tl = body.get("timeline")
            if not isinstance(tl, dict):
                self._send_json({"ok": False, "error": "Missing 'timeline' payload."}, status=HTTPStatus.BAD_REQUEST)
                return
            exp = export_timeline_for_resolve(tl, self._exports_dir)
            if not exp.get("ok"):
                self._send_json(exp, status=HTTPStatus.BAD_REQUEST)
                return
            xml_p = Path(exp["xml_path"])
            otio_info = exp.get("otio") or {}
            otio_p = Path(otio_info["path"]) if otio_info.get("ok") and otio_info.get("path") else None
            media_paths = [c.get("source_path", "") for c in (tl.get("v1") or []) if c.get("source_path")]
            handoff = launch_resolve_and_import(
                xml_path=xml_p,
                otio_path=otio_p,
                media_paths=media_paths,
                auto_launch=bool(body.get("auto_launch", True)),
                wait_timeout_sec=float(body.get("wait_timeout_sec", 0.0)),
                lut_hint_path=body.get("lut_hint_path"),
            )
            self._send_json({"ok": True, "export": exp, "resolve_handoff": handoff})
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    link_manager: Optional[LinkManager] = None,
    exports_dir: Optional[Path] = None,
    learning_vault: Optional[LearningVault] = None,
    clip_cache: Optional[ClipAnalysisCache] = None,
) -> KaryaStudioServer:
    return KaryaStudioServer(
        (host, port),
        KaryaRequestHandler,
        link_manager=link_manager,
        exports_dir=exports_dir,
        learning_vault=learning_vault,
        clip_cache=clip_cache,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Karya's Studio Companion UI Server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (defaults to 127.0.0.1 for local security; use 0.0.0.0 only for opt-in preview).")
    parser.add_argument("--port", type=int, default=8765, help="Port to listen on.")
    args = parser.parse_args()

    srv = create_server(host=args.host, port=args.port)
    print(f"Karya's Studio Companion UI listening on http://{args.host}:{args.port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
