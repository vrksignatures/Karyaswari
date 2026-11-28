"""
Karya's Studio — Native Resolve-Bound Always-on-Top Desktop Floating Widget (Tkinter, Zero External Deps).

Strict Resolve-Bound Visibility Lifecycle (User Requirement):
  1. Appears ONLY when DaVinci Resolve Studio 21.1 is open/running (`Resolve.exe` process active).
     It does NOT sit over the desktop when you are not using DaVinci Resolve.
  2. Minimizing DaVinci Resolve NEVER minimizes or hides this widget: it is an independent
     top-level window (`-topmost True`, not owned by Resolve) driven by Resolve's PROCESS state,
     not Resolve's window focus/minimize state — so when you minimize Resolve to check Windows
     File Explorer / raw footage folders, the Floating Widget stays pinned right on your desktop.
  3. When DaVinci Resolve is completely closed/exited (`Resolve.exe` ends), the Floating Widget
     automatically hides (or exits if `--exit-on-resolve-close` is passed).

Run on Windows 11 (Resolve-Bound default):
  python -m karya_studio.floating_dock
Run standalone for UI preview without Resolve open:
  python -m karya_studio.floating_dock --standalone
"""
from __future__ import annotations

import argparse
import platform
import subprocess
import threading
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from gate1_resolve_proof.resolve_bridge import launch_resolve_and_import
from karya_studio.autonomous_director import export_autonomous_edit_for_resolve
from karya_studio.link_manager import LinkManager

EXPORTS_DIR = Path(__file__).resolve().parent.parent / "workspace_data" / "resolve_exports"


def is_davinci_resolve_running() -> bool:
    """
    Detect whether DaVinci Resolve's process is currently alive (regardless of whether
    its window is focused, behind File Explorer, or minimized).
    Zero extra packages required (uses built-in Windows `tasklist` / POSIX `pgrep`).
    """
    system = platform.system().lower()
    try:
        if system == "windows":
            # CREATE_NO_WINDOW prevents flashing console windows during background polling
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq Resolve.exe", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=creationflags,
            )
            return "resolve.exe" in (proc.stdout or "").lower()
        if system == "darwin":
            proc = subprocess.run(
                ["pgrep", "-f", "-i", "DaVinci Resolve.app/Contents/MacOS/Resolve"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            return proc.returncode == 0
        # Linux
        proc = subprocess.run(
            ["pgrep", "-f", "/opt/resolve/bin/resolve"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        return proc.returncode == 0
    except Exception:
        return False


@dataclass
class LifecycleTickResult:
    resolve_running: bool
    dock_visible: bool
    action: str  # "show" | "hide" | "stay_visible" | "stay_hidden" | "exit"
    status_text: str


class ResolveBoundDockController:
    """
    Deterministic window visibility state machine enforcing:
      - Show ONLY when DaVinci Resolve is open/running (`bind_to_resolve=True`).
      - Never minimize or hide when Resolve is minimized (process is still alive!).
      - Automatically hide (or exit if `exit_on_resolve_close=True`) when Resolve closes.
    """

    def __init__(
        self,
        is_resolve_running_fn: Callable[[], bool] = is_davinci_resolve_running,
        bind_to_resolve: bool = True,
        exit_on_resolve_close: bool = False,
    ) -> None:
        self._check_running = is_resolve_running_fn
        self.bind_to_resolve = bind_to_resolve
        self.exit_on_resolve_close = exit_on_resolve_close
        self.dock_visible: bool = not bind_to_resolve
        self.seen_resolve_open: bool = False

    def poll(self) -> LifecycleTickResult:
        if not self.bind_to_resolve:
            action = "stay_visible" if self.dock_visible else "show"
            self.dock_visible = True
            return LifecycleTickResult(
                resolve_running=bool(self._check_running()),
                dock_visible=True,
                action=action,
                status_text="Standalone Preview Mode • Pinned above desktop",
            )

        running = bool(self._check_running())
        if running:
            self.seen_resolve_open = True
            if not self.dock_visible:
                self.dock_visible = True
                return LifecycleTickResult(
                    resolve_running=True,
                    dock_visible=True,
                    action="show",
                    status_text="DaVinci Resolve active • Floating Dock stays on desktop even if Resolve is minimized",
                )
            return LifecycleTickResult(
                resolve_running=True,
                dock_visible=True,
                action="stay_visible",
                status_text="DaVinci Resolve active • Floating Dock stays on desktop even if Resolve is minimized",
            )

        # Resolve is NOT running
        if self.dock_visible:
            self.dock_visible = False
            if self.exit_on_resolve_close and self.seen_resolve_open:
                return LifecycleTickResult(
                    resolve_running=False,
                    dock_visible=False,
                    action="exit",
                    status_text="DaVinci Resolve closed • Exiting Floating Dock",
                )
            return LifecycleTickResult(
                resolve_running=False,
                dock_visible=False,
                action="hide",
                status_text="DaVinci Resolve closed • Floating Dock hidden until Resolve opens again",
            )

        return LifecycleTickResult(
            resolve_running=False,
            dock_visible=False,
            action="stay_hidden",
            status_text="Waiting for DaVinci Resolve Studio 21.1 to open...",
        )


def run_floating_dock(
    server_url: str = "http://127.0.0.1:8765",
    db_path: Optional[Path] = None,
    bind_to_resolve: bool = True,
    exit_on_resolve_close: bool = False,
    poll_interval_ms: int = 2000,
) -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox
    except Exception as exc:
        print(f"Tkinter desktop GUI is not available in this environment: {exc}")
        return 1

    lm = LinkManager(db_path=db_path)
    controller = ResolveBoundDockController(
        is_resolve_running_fn=is_davinci_resolve_running,
        bind_to_resolve=bind_to_resolve,
        exit_on_resolve_close=exit_on_resolve_close,
    )

    root = tk.Tk()
    root.title("Karya Floating Dock (Resolve-Bound)")
    root.geometry("395x655+36+64")
    root.configure(bg="#111419")
    # Independent top-level always-on-top window (NOT transient/child of Resolve)
    # so minimizing DaVinci Resolve NEVER minimizes or hides this widget!
    root.wm_attributes("-topmost", True)
    root.resizable(True, True)

    BG = "#111419"
    PANEL = "#181d25"
    CARD = "#202733"
    TEXT = "#edf1f7"
    MUTED = "#8d99ad"
    ACCENT = "#4da3ff"
    GOLD = "#f5a623"
    GREEN = "#38d39f"
    RED = "#ff5c72"

    topmost_var = tk.BooleanVar(value=True)
    compact_var = tk.BooleanVar(value=False)
    duration_var = tk.IntVar(value=60)
    mode_var = tk.StringVar(value="auto_discover")
    auto_launch_var = tk.BooleanVar(value=True)
    status_var = tk.StringVar(
        value="Resolve-Bound: Shows only when Resolve is open • Stays visible even when Resolve is minimized"
        if bind_to_resolve
        else "Standalone Mode • Pinned above File Explorer"
    )

    # Header bar
    hdr = tk.Frame(root, bg="#0c0f13", pady=8, padx=10)
    hdr.pack(fill="x")
    tk.Label(hdr, text="◆ KARYA FLOATING DOCK", bg="#0c0f13", fg=TEXT, font=("Segoe UI", 10, "bold")).pack(side="left")

    def toggle_topmost() -> None:
        root.wm_attributes("-topmost", bool(topmost_var.get()))

    tk.Checkbutton(
        hdr,
        text="Pin Top",
        variable=topmost_var,
        command=toggle_topmost,
        bg="#0c0f13",
        fg=GREEN,
        selectcolor="#1b222c",
        activebackground="#0c0f13",
        activeforeground=GREEN,
        font=("Segoe UI", 8, "bold"),
    ).pack(side="right")

    body = tk.Frame(root, bg=BG, padx=10, pady=8)
    body.pack(fill="both", expand=True)

    def toggle_compact() -> None:
        if compact_var.get():
            body.pack_forget()
            root.geometry("340x48")
        else:
            body.pack(fill="both", expand=True)
            root.geometry("395x655")

    tk.Checkbutton(
        hdr,
        text="Mini",
        variable=compact_var,
        command=toggle_compact,
        bg="#0c0f13",
        fg=MUTED,
        selectcolor="#1b222c",
        activebackground="#0c0f13",
        font=("Segoe UI", 8),
    ).pack(side="right", padx=6)

    # Resolve-Bound Behavior Banner
    tk.Label(
        body,
        text="Resolve-Bound Window: Opens only with DaVinci Resolve • Stays on desktop even if Resolve is minimized",
        bg="#142230",
        fg="#8ad0ff",
        padx=7,
        pady=4,
        wraplength=360,
        justify="left",
        font=("Segoe UI", 8),
    ).pack(fill="x", pady=(0, 8))

    # --- SECTION 1: TEMPORARY LINKS (Session) ---
    temp_box = tk.LabelFrame(body, text=" ⏱ TEMPORARY LINKS (Current Session — Cleared on Reset) ", bg=PANEL, fg=GOLD, font=("Segoe UI", 8, "bold"), padx=8, pady=6)
    temp_box.pack(fill="x", pady=(0, 8))

    temp_list = tk.Listbox(temp_box, height=4, bg=CARD, fg=TEXT, selectbackground="#2c4360", relief="flat", font=("Consolas", 8))
    temp_list.pack(fill="x", pady=(2, 6))

    temp_btns = tk.Frame(temp_box, bg=PANEL)
    temp_btns.pack(fill="x")

    def add_folder(tier: str, category: str, title: str) -> None:
        chosen = filedialog.askdirectory(title=title)
        if chosen:
            lm.add_link(tier=tier, category=category, path=chosen)
            refresh_lists()
            status_var.set(f"Linked ({tier}): {Path(chosen).name}")

    def add_audio_file(tier: str, category: str, title: str) -> None:
        chosen = filedialog.askopenfilename(
            title=title,
            filetypes=[("Audio Files", "*.wav *.mp3 *.flac *.m4a *.aac *.ogg"), ("All Files", "*.*")],
        )
        if chosen:
            lm.add_link(tier=tier, category=category, path=chosen)
            refresh_lists()
            status_var.set(f"Linked audio ({tier}): {Path(chosen).name}")

    tk.Button(temp_btns, text="+ Raw Folder", bg=CARD, fg=TEXT, relief="flat", padx=6, pady=3, font=("Segoe UI", 8), command=lambda: add_folder("temporary", "raw_footage", "Select Raw Footage Folder")).pack(side="left", padx=(0, 4))
    tk.Button(temp_btns, text="+ Film Folder", bg=CARD, fg=TEXT, relief="flat", padx=6, pady=3, font=("Segoe UI", 8), command=lambda: add_folder("temporary", "film_pool", "Select Film / Long-Clip Folder")).pack(side="left", padx=(0, 4))
    tk.Button(temp_btns, text="+ Audio File", bg=CARD, fg=TEXT, relief="flat", padx=6, pady=3, font=("Segoe UI", 8), command=lambda: add_audio_file("temporary", "session_audio", "Select Session Audio / Music")).pack(side="left")

    def do_safe_reset() -> None:
        res = lm.reset_temporary_links()
        refresh_lists()
        status_var.set(res["message"])

    tk.Button(temp_box, text="↺ Safe Reset Temp Links (Keeps Permanent Vault & Disk Files)", bg="#2e1820", fg=RED, relief="flat", pady=4, font=("Segoe UI", 8, "bold"), command=do_safe_reset).pack(fill="x", pady=(6, 0))

    # --- SECTION 2: PERMANENT LINKS (Primary Asset Vault) ---
    perm_box = tk.LabelFrame(body, text=" 🔒 PERMANENT LINKS (Primary Vault — Always Saved) ", bg=PANEL, fg=GREEN, font=("Segoe UI", 8, "bold"), padx=8, pady=6)
    perm_box.pack(fill="x", pady=(0, 8))

    perm_list = tk.Listbox(perm_box, height=4, bg=CARD, fg=TEXT, selectbackground="#224438", relief="flat", font=("Consolas", 8))
    perm_list.pack(fill="x", pady=(2, 6))

    perm_btns = tk.Frame(perm_box, bg=PANEL)
    perm_btns.pack(fill="x")
    tk.Button(perm_btns, text="+ LUTs", bg=CARD, fg=TEXT, relief="flat", padx=6, pady=3, font=("Segoe UI", 8), command=lambda: add_folder("permanent", "luts", "Select Permanent LUTs Folder")).pack(side="left", padx=(0, 4))
    tk.Button(perm_btns, text="+ Transitions", bg=CARD, fg=TEXT, relief="flat", padx=6, pady=3, font=("Segoe UI", 8), command=lambda: add_folder("permanent", "transitions", "Select Permanent Transitions Folder")).pack(side="left", padx=(0, 4))
    tk.Button(perm_btns, text="+ SFX", bg=CARD, fg=TEXT, relief="flat", padx=6, pady=3, font=("Segoe UI", 8), command=lambda: add_folder("permanent", "sfx", "Select Permanent SFX Vault")).pack(side="left", padx=(0, 4))
    tk.Button(perm_btns, text="+ Music Vault", bg=CARD, fg=TEXT, relief="flat", padx=6, pady=3, font=("Segoe UI", 8), command=lambda: add_folder("permanent", "music_vault", "Select Primary Music Vault")).pack(side="left")

    # --- SECTION 3: AUTONOMOUS DIRECTOR & RESOLVE 21.1 HANDOFF ---
    auto_box = tk.LabelFrame(body, text=" 🤖 AUTONOMOUS DIRECTOR (6-Stage Offline Pipeline) ", bg=PANEL, fg=ACCENT, font=("Segoe UI", 8, "bold"), padx=8, pady=8)
    auto_box.pack(fill="x", pady=(0, 8))

    dur_row = tk.Frame(auto_box, bg=PANEL)
    dur_row.pack(fill="x", pady=(0, 6))
    tk.Label(dur_row, text="Target Time:", bg=PANEL, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
    for secs, lbl in ((30, "30 sec"), (60, "1 min"), (120, "2 min")):
        tk.Radiobutton(
            dur_row,
            text=lbl,
            variable=duration_var,
            value=secs,
            bg=PANEL,
            fg=TEXT,
            selectcolor=CARD,
            activebackground=PANEL,
            font=("Segoe UI", 8, "bold"),
        ).pack(side="left", padx=4)

    mode_row = tk.Frame(auto_box, bg=PANEL)
    mode_row.pack(fill="x", pady=(0, 6))
    tk.Label(mode_row, text="Style:", bg=PANEL, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=(0, 6))
    tk.OptionMenu(mode_row, mode_var, "auto_discover", "suspense_twist", "glorification_aura", "exact_obey").pack(side="left", fill="x", expand=True)

    tk.Checkbutton(
        auto_box,
        text="Auto-launch / Connect DaVinci Resolve Studio 21.1",
        variable=auto_launch_var,
        bg=PANEL,
        fg=TEXT,
        selectcolor=CARD,
        activebackground=PANEL,
        font=("Segoe UI", 8),
    ).pack(anchor="w", pady=(0, 6))

    def run_autonomous_handoff() -> None:
        status_var.set("Running 6-Stage Specialized Offline Pipeline (12 GB VRAM Serialized)...")

        def _worker() -> None:
            res = export_autonomous_edit_for_resolve(
                link_manager=lm,
                out_dir=EXPORTS_DIR,
                target_duration_sec=int(duration_var.get()),
                creative_mode=str(mode_var.get()),
            )
            if not res.get("ok"):
                root.after(0, lambda: status_var.set("Export failed — check linked footage."))
                return

            xml_p = Path(res["export"]["xml_path"])
            otio_info = res["export"].get("otio") or {}
            otio_p = Path(otio_info["path"]) if otio_info.get("ok") and otio_info.get("path") else None

            handoff = launch_resolve_and_import(
                xml_path=xml_p,
                otio_path=otio_p,
                media_paths=res["media_paths"],
                auto_launch=bool(auto_launch_var.get()),
                lut_hint_path=res.get("lut_hint_path"),
            )

            def _done() -> None:
                st = handoff.get("status", "done")
                if handoff.get("ok"):
                    status_var.set(f"Assembled in Resolve Studio 21.1: {xml_p.name}")
                else:
                    status_var.set(f"Timeline exported ({st}): {xml_p.name}")
                    messagebox.showinfo(
                        "Karya Autonomous Export Ready",
                        f"Status: {st}\n\nXML: {xml_p}\nOTIO: {otio_p or 'N/A'}\n\n"
                        + "\n".join(handoff.get("manual_instructions") or []),
                    )

            root.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    tk.Button(
        auto_box,
        text="▶ Auto-Decide, Export & Open Resolve 21.1",
        bg=ACCENT,
        fg="#08131f",
        relief="flat",
        pady=7,
        font=("Segoe UI", 9, "bold"),
        command=run_autonomous_handoff,
    ).pack(fill="x", pady=(0, 5))

    tk.Button(
        auto_box,
        text="👁 Open Live Visual Choreography Studio (Ghost Cursor)",
        bg=CARD,
        fg=TEXT,
        relief="flat",
        pady=5,
        font=("Segoe UI", 8),
        command=lambda: webbrowser.open(server_url),
    ).pack(fill="x")

    # Footer status strip
    tk.Label(body, textvariable=status_var, bg="#0c0f13", fg=MUTED, anchor="w", padx=8, pady=6, wraplength=360, justify="left", font=("Segoe UI", 8)).pack(fill="x", side="bottom")

    def refresh_lists() -> None:
        listing = lm.list_links()
        temp_list.delete(0, "end")
        for lk in listing["temporary"]:
            tag = "OK" if lk["exists_on_disk"] else "DEMO/MISSING"
            temp_list.insert("end", f"[{lk['category']}] {lk['label']} ({lk['total_assets']} files • {tag})")
        perm_list.delete(0, "end")
        for lk in listing["permanent"]:
            tag = "OK" if lk["exists_on_disk"] else "DEMO/MISSING"
            perm_list.insert("end", f"[{lk['category']}] {lk['label']} ({lk['total_assets']} files • {tag})")

    def sync_resolve_lifecycle() -> None:
        tick = controller.poll()
        if tick.action == "show":
            root.deiconify()
            root.wm_attributes("-topmost", bool(topmost_var.get()))
            root.lift()
            status_var.set(tick.status_text)
        elif tick.action == "hide":
            root.withdraw()
        elif tick.action == "exit":
            root.destroy()
            return
        root.after(max(500, poll_interval_ms), sync_resolve_lifecycle)

    refresh_lists()
    if bind_to_resolve and not is_davinci_resolve_running():
        # Stay silently hidden until DaVinci Resolve Studio 21.1 is actually opened!
        root.withdraw()
    root.after(300, sync_resolve_lifecycle)
    root.mainloop()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Karya Resolve-Bound Always-on-Top Desktop Floating Widget")
    parser.add_argument("--server-url", default="http://127.0.0.1:8765", help="Companion Studio UI URL")
    parser.add_argument(
        "--standalone",
        action="store_true",
        help="Show immediately without waiting for DaVinci Resolve to open (useful for UI testing).",
    )
    parser.add_argument(
        "--exit-on-resolve-close",
        action="store_true",
        help="Exit the dock process completely once DaVinci Resolve closes (default: hide until Resolve opens again).",
    )
    parser.add_argument("--poll-ms", type=int, default=2000, help="Resolve process poll interval in milliseconds.")
    parser.add_argument("--check", action="store_true", help="Headless self-check without launching desktop window.")
    args = parser.parse_args()

    if args.check:
        lm = LinkManager()
        summary = lm.list_links()
        ctrl = ResolveBoundDockController(bind_to_resolve=not args.standalone)
        tick = ctrl.poll()
        print(
            f"Karya Floating Dock self-check OK (permanent={summary['permanent_count']}, "
            f"temporary={summary['temporary_count']}, resolve_running={tick.resolve_running}, "
            f"dock_visible={tick.dock_visible})"
        )
        return 0

    return run_floating_dock(
        server_url=args.server_url,
        bind_to_resolve=not args.standalone,
        exit_on_resolve_close=args.exit_on_resolve_close,
        poll_interval_ms=args.poll_ms,
    )


if __name__ == "__main__":
    raise SystemExit(main())
