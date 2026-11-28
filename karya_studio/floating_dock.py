"""
Karya's Studio — Native Always-on-Top Desktop Floating Widget (Tkinter, Zero External Deps).

Designed to sit pinned on top of Windows File Explorer / File Manager so the user never has
to manually import files one by one:
  - Link PERMANENT primary vault folders (LUTs, Transitions, SFX, Primary Music Vault).
  - Link TEMPORARY project folders / audio files (Raw Footage, Film Dump, Session Audio).
  - One-click Safe Reset clears ONLY Temporary links (never deletes user files on disk).
  - Pick Target Duration (30s / 1m / 2m) and trigger Autonomous AI Discovery +
    DaVinci Resolve Studio 21.1 auto-launch & timeline handoff.

Run on Windows 11:
  python -m karya_studio.floating_dock
"""
from __future__ import annotations

import argparse
import threading
import webbrowser
from pathlib import Path
from typing import Optional

from gate1_resolve_proof.resolve_bridge import launch_resolve_and_import
from karya_studio.autonomous_director import export_autonomous_edit_for_resolve
from karya_studio.link_manager import LinkManager

EXPORTS_DIR = Path(__file__).resolve().parent.parent / "workspace_data" / "resolve_exports"


def run_floating_dock(server_url: str = "http://127.0.0.1:8765", db_path: Optional[Path] = None) -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox
    except Exception as exc:
        print(f"Tkinter desktop GUI is not available in this environment: {exc}")
        return 1

    lm = LinkManager(db_path=db_path)

    root = tk.Tk()
    root.title("Karya Floating Dock")
    root.geometry("390x640+36+64")
    root.configure(bg="#111419")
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
    status_var = tk.StringVar(value="Pinned above File Explorer • Zero-copy link ready")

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
            root.geometry("390x640")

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
    auto_box = tk.LabelFrame(body, text=" 🤖 AUTONOMOUS DIRECTOR (Decide & Build For Me) ", bg=PANEL, fg=ACCENT, font=("Segoe UI", 8, "bold"), padx=8, pady=8)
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
        status_var.set("Scanning linked folders & planning offline cut...")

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
    tk.Label(body, textvariable=status_var, bg="#0c0f13", fg=MUTED, anchor="w", padx=8, pady=6, wraplength=355, justify="left", font=("Segoe UI", 8)).pack(fill="x", side="bottom")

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

    refresh_lists()
    root.mainloop()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Karya Always-on-Top Desktop Floating Widget")
    parser.add_argument("--server-url", default="http://127.0.0.1:8765", help="Companion Studio UI URL")
    parser.add_argument("--check", action="store_true", help="Headless self-check without launching desktop window")
    args = parser.parse_args()

    if args.check:
        lm = LinkManager()
        summary = lm.list_links()
        print(f"Karya Floating Dock self-check OK (permanent={summary['permanent_count']}, temporary={summary['temporary_count']})")
        return 0

    return run_floating_dock(server_url=args.server_url)


if __name__ == "__main__":
    raise SystemExit(main())
