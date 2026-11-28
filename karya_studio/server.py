"""
Karya's Studio Companion UI Server.

Security-by-default (Section 5.7):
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
from urllib.parse import urlparse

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
    ) -> None:
        self.link_manager = link_manager or LinkManager()
        self.exports_dir = exports_dir or EXPORTS_DIR
        super().__init__(server_address, handler_cls)


class KaryaRequestHandler(BaseHTTPRequestHandler):
    server_version = "KaryaStudio/0.2"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    @property
    def _lm(self) -> LinkManager:
        return getattr(self.server, "link_manager")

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
            self._send_json({
                "ok": True,
                "app": "Karya's Studio Companion UI",
                "version": "0.2.0",
                "visible_choreography": "active",
                "floating_link_dock": "active",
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
            status = HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_REQUEST
            self._send_json(res, status=status)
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
) -> KaryaStudioServer:
    return KaryaStudioServer((host, port), KaryaRequestHandler, link_manager=link_manager, exports_dir=exports_dir)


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
