"""DaVinci Resolve Studio 21.1 Scripting API discovery, handshake probe, and Gate 1 round-trip verifier."""
from __future__ import annotations

import importlib
import os
import platform
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


def _candidate_resolve_paths() -> Dict[str, List[Path]]:
    system = platform.system().lower()
    if system == "windows":
        program_data = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
        program_files = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        script_api = [
            Path(os.environ["RESOLVE_SCRIPT_API"]) if os.environ.get("RESOLVE_SCRIPT_API") else None,
            program_data / "Blackmagic Design" / "DaVinci Resolve" / "Support" / "Developer" / "Scripting",
        ]
        script_lib = [
            Path(os.environ["RESOLVE_SCRIPT_LIB"]) if os.environ.get("RESOLVE_SCRIPT_LIB") else None,
            program_files / "Blackmagic Design" / "DaVinci Resolve" / "fusionscript.dll",
        ]
        executables = [
            program_files / "Blackmagic Design" / "DaVinci Resolve" / "Resolve.exe",
        ]
        workflow_plugins = [
            program_data / "Blackmagic Design" / "DaVinci Resolve" / "Support" / "Workflow Integration Plugins",
        ]
    elif system == "darwin":
        script_api = [
            Path(os.environ["RESOLVE_SCRIPT_API"]) if os.environ.get("RESOLVE_SCRIPT_API") else None,
            Path("/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting"),
        ]
        script_lib = [
            Path(os.environ["RESOLVE_SCRIPT_LIB"]) if os.environ.get("RESOLVE_SCRIPT_LIB") else None,
            Path("/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"),
        ]
        executables = [
            Path("/Applications/DaVinci Resolve/DaVinci Resolve.app"),
        ]
        workflow_plugins = [
            Path("/Library/Application Support/Blackmagic Design/DaVinci Resolve/Workflow Integration Plugins"),
        ]
    else:
        script_api = [
            Path(os.environ["RESOLVE_SCRIPT_API"]) if os.environ.get("RESOLVE_SCRIPT_API") else None,
            Path("/opt/resolve/Developer/Scripting"),
        ]
        script_lib = [
            Path(os.environ["RESOLVE_SCRIPT_LIB"]) if os.environ.get("RESOLVE_SCRIPT_LIB") else None,
            Path("/opt/resolve/libs/Fusion/fusionscript.so"),
        ]
        executables = [
            Path("/opt/resolve/bin/resolve"),
        ]
        workflow_plugins = [
            Path("/opt/resolve/Workflow Integration Plugins"),
        ]

    return {
        "script_api": [p for p in script_api if p is not None],
        "script_lib": [p for p in script_lib if p is not None],
        "executables": executables,
        "workflow_plugins": workflow_plugins,
    }


def discover_resolve_installation() -> Dict[str, Any]:
    """Read-only inspection of DaVinci Resolve Studio files, scripting SDK, and Workflow Integration folder."""
    cands = _candidate_resolve_paths()
    exe_found = next((str(p) for p in cands["executables"] if p.exists()), None)
    api_found = next((str(p) for p in cands["script_api"] if p.exists()), None)
    lib_found = next((str(p) for p in cands["script_lib"] if p.exists()), None)
    modules_dir = None
    dvr_module_py = None
    if api_found:
        mdir = Path(api_found) / "Modules"
        if mdir.exists():
            modules_dir = str(mdir)
            py_f = mdir / "DaVinciResolveScript.py"
            if py_f.exists():
                dvr_module_py = str(py_f)

    wf_dir = next((p for p in cands["workflow_plugins"] if p.exists()), None)
    wf_entries = sorted(p.name for p in wf_dir.iterdir()) if wf_dir else []

    return {
        "platform": platform.system(),
        "python_version": platform.python_version(),
        "python_arch": platform.architecture()[0],
        "resolve_executable": exe_found,
        "installed_detected": bool(exe_found or lib_found),
        "script_api_dir": api_found,
        "script_modules_dir": modules_dir,
        "dvr_script_module_py": dvr_module_py,
        "script_lib_path": lib_found,
        "workflow_integration_dir": str(wf_dir) if wf_dir else None,
        "workflow_integration_plugins": wf_entries,
        "env_vars": {
            "RESOLVE_SCRIPT_API": os.environ.get("RESOLVE_SCRIPT_API"),
            "RESOLVE_SCRIPT_LIB": os.environ.get("RESOLVE_SCRIPT_LIB"),
        },
    }


def connect_resolve(discovery: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Attempt a read-only connection to a running DaVinci Resolve Studio instance via DaVinciResolveScript.
    Never claims connection success unless scriptapp('Resolve') returns a live object.
    """
    disc = discovery or discover_resolve_installation()
    result: Dict[str, Any] = {
        "connected": False,
        "discovery": disc,
        "product_name": None,
        "version_string": None,
        "current_page": None,
        "scripting_surface": {},
        "error": None,
        "guidance": [],
        "_resolve_obj": None,
    }

    if not disc["installed_detected"]:
        result["error"] = "DaVinci Resolve installation not detected on this machine."
        result["guidance"].append("Finish installing DaVinci Resolve Studio 21.1 and launch it at least once.")
        return result

    if not disc["script_modules_dir"] or not disc["script_lib_path"]:
        result["error"] = "DaVinci Resolve scripting files (Modules/DaVinciResolveScript.py or fusionscript.dll) not found."
        result["guidance"].append("Verify Resolve Studio Developer Scripting files under %PROGRAMDATA%\\Blackmagic Design\\DaVinci Resolve\\Support\\Developer\\Scripting.")
        return result

    if disc["script_modules_dir"] not in sys.path:
        sys.path.insert(0, disc["script_modules_dir"])
    os.environ.setdefault("RESOLVE_SCRIPT_API", disc["script_api_dir"] or "")
    os.environ.setdefault("RESOLVE_SCRIPT_LIB", disc["script_lib_path"] or "")

    try:
        dvr = importlib.import_module("DaVinciResolveScript")
    except Exception as exc:
        result["error"] = f"Failed to import DaVinciResolveScript: {exc}"
        result["guidance"].append("Ensure 64-bit Python 3.11 is used (matching DaVinci Resolve Studio's fusionscript.dll ABI).")
        return result

    try:
        resolve = dvr.scriptapp("Resolve")
    except Exception as exc:
        result["error"] = f"DaVinciResolveScript.scriptapp('Resolve') raised: {exc}"
        return result

    if resolve is None:
        result["error"] = "Resolve scripting module loaded, but scriptapp('Resolve') returned None."
        result["guidance"].extend([
            "Launch DaVinci Resolve Studio 21.1 before running this check.",
            "In Resolve Preferences -> System -> General, set 'External scripting using' to 'Local', save, and restart Resolve.",
        ])
        return result

    result["connected"] = True
    result["_resolve_obj"] = resolve
    for attr, key in (
        ("GetProductName", "product_name"),
        ("GetVersionString", "version_string"),
        ("GetCurrentPage", "current_page"),
    ):
        try:
            fn = getattr(resolve, attr, None)
            if callable(fn):
                result[key] = fn()
        except Exception:
            pass

    # Probe documented top-level API methods without mutating user projects
    surface: Dict[str, bool] = {}
    for name in ("GetProjectManager", "GetMediaStorage", "OpenPage", "Fusion", "GetVersionString"):
        surface[name] = callable(getattr(resolve, name, None))

    try:
        pm = resolve.GetProjectManager()
        proj = pm.GetCurrentProject() if pm else None
        mp = proj.GetMediaPool() if proj else None
        surface["ProjectManager.GetCurrentProject"] = proj is not None
        surface["MediaPool.ImportMedia"] = bool(mp and callable(getattr(mp, "ImportMedia", None)))
        surface["MediaPool.ImportTimelineFromFile"] = bool(mp and callable(getattr(mp, "ImportTimelineFromFile", None)))
        surface["MediaPool.CreateTimelineFromClips"] = bool(mp and callable(getattr(mp, "CreateTimelineFromClips", None)))
    except Exception:
        pass

    result["scripting_surface"] = surface
    return result


def _inspect_resolve_timeline(tl: Any) -> Dict[str, Any]:
    """Read back actual frame rate, start TC, track counts, clips, and MediaPool relink status from Resolve."""
    info: Dict[str, Any] = {
        "name": tl.GetName(),
        "timeline_frame_rate": None,
        "start_timecode": None,
        "start_frame": None,
        "end_frame": None,
        "video_track_count": 0,
        "audio_track_count": 0,
        "video_items": [],
        "audio_tracks": {},
        "markers": {},
    }
    try:
        info["timeline_frame_rate"] = tl.GetSetting("timelineFrameRate")
    except Exception:
        pass
    for attr, key in (("GetStartTimecode", "start_timecode"), ("GetStartFrame", "start_frame"), ("GetEndFrame", "end_frame")):
        try:
            fn = getattr(tl, attr, None)
            if callable(fn):
                info[key] = fn()
        except Exception:
            pass

    try:
        v_cnt = int(tl.GetTrackCount("video") or 0)
        a_cnt = int(tl.GetTrackCount("audio") or 0)
        info["video_track_count"] = v_cnt
        info["audio_track_count"] = a_cnt

        for item in tl.GetItemListInTrack("video", 1) or []:
            mpi = item.GetMediaPoolItem()
            props = mpi.GetClipProperty() if mpi else {}
            info["video_items"].append({
                "name": item.GetName(),
                "start": item.GetStart(),
                "end": item.GetEnd(),
                "duration": item.GetDuration(),
                "left_offset": item.GetLeftOffset(),
                "linked_media_path": props.get("File Path", ""),
                "clip_fps": props.get("FPS", ""),
                "clip_resolution": props.get("Resolution", ""),
                "audio_ch": props.get("Audio Ch", ""),
                "audio_sample_rate": props.get("Audio Sample Rate", ""),
                "start_tc": props.get("Start TC", ""),
            })

        for t_idx in range(1, a_cnt + 1):
            items = tl.GetItemListInTrack("audio", t_idx) or []
            info["audio_tracks"][f"A{t_idx}"] = [
                {
                    "name": it.GetName(),
                    "start": it.GetStart(),
                    "end": it.GetEnd(),
                    "duration": it.GetDuration(),
                }
                for it in items
            ]

        if callable(getattr(tl, "GetMarkers", None)):
            info["markers"] = tl.GetMarkers() or {}
    except Exception as exc:
        info["inspection_error"] = str(exc)

    return info


def verify_timeline_import_in_resolve(
    sample_media_path: str,
    xml_path: Path,
    otio_path: Optional[Path] = None,
    create_project: bool = False,
    project_name: str = "Karya_Gate1_Proof",
) -> Dict[str, Any]:
    """
    Execute live Gate 1 verification against DaVinci Resolve Studio 21.1 if running.
    Never modifies or deletes user media; opens/imports only inside the target Resolve project.
    """
    conn = connect_resolve()
    resolve = conn.pop("_resolve_obj", None)

    report: Dict[str, Any] = {
        "resolve_connection": conn,
        "verified_in_resolve": False,
        "project_used": None,
        "media_import": None,
        "xml_import": None,
        "otio_import": None,
        "manual_steps_required": False,
        "manual_instructions": [],
    }

    if not conn["connected"] or resolve is None:
        report["manual_steps_required"] = True
        report["manual_instructions"] = [
            "1. Launch DaVinci Resolve Studio 21.1 and open a test project (e.g., Karya_Gate1_Proof).",
            f"2. File -> Import -> Timeline... and select: {xml_path}",
            "3. Confirm 'Automatically import source clips into media pool' is enabled and check frame rate.",
            "4. Verify 4 video cuts on V1, checkerboarded J-cut audio on A1/A2, online media, markers, and Clip Attributes -> Audio channel count.",
            f"5. Repeat with OTIO file (if generated): {otio_path}" if otio_path else "5. Install opentimelineio in .venv_core to also test .otio import.",
        ]
        return report

    try:
        pm = resolve.GetProjectManager()
        proj = None
        if create_project:
            proj = pm.LoadProject(project_name) or pm.CreateProject(project_name)
        if proj is None:
            proj = pm.GetCurrentProject()
        if proj is None:
            report["manual_steps_required"] = True
            report["resolve_connection"]["error"] = "Connected to Resolve, but no active project is open (pass --create-project or open a project)."
            return report

        report["project_used"] = proj.GetName()
        mp = proj.GetMediaPool()

        # 1. Import source media into Media Pool to test explicit relinking & channel inspection
        imported_items = mp.ImportMedia([str(Path(sample_media_path).resolve())]) or []
        report["media_import"] = {
            "ok": len(imported_items) > 0,
            "imported_count": len(imported_items),
            "clip_properties": imported_items[0].GetClipProperty() if imported_items else None,
        }

        # 2. Import FCP7 XML timeline
        xml_tl = mp.ImportTimelineFromFile(
            str(xml_path.resolve()),
            {
                "timelineName": f"Gate1_XML_{xml_path.stem}",
                "importSourceClips": True,
            },
        )
        if xml_tl:
            proj.SetCurrentTimeline(xml_tl)
            try:
                resolve.OpenPage("edit")
            except Exception:
                pass
            report["xml_import"] = {
                "ok": True,
                "timeline": _inspect_resolve_timeline(xml_tl),
            }
        else:
            report["xml_import"] = {
                "ok": False,
                "error": "MediaPool.ImportTimelineFromFile returned None for FCP7 XML. Check Resolve console/logs and test manual File -> Import -> Timeline.",
            }

        # 3. Import OTIO timeline if available
        if otio_path and otio_path.exists():
            otio_tl = mp.ImportTimelineFromFile(
                str(otio_path.resolve()),
                {
                    "timelineName": f"Gate1_OTIO_{otio_path.stem}",
                    "importSourceClips": True,
                },
            )
            if otio_tl:
                report["otio_import"] = {
                    "ok": True,
                    "timeline": _inspect_resolve_timeline(otio_tl),
                }
            else:
                report["otio_import"] = {
                    "ok": False,
                    "error": "MediaPool.ImportTimelineFromFile returned None for .otio. Verify whether this Resolve build imports .otio via UI.",
                }

        report["verified_in_resolve"] = bool(report["xml_import"] and report["xml_import"].get("ok"))
    except Exception as exc:
        report["manual_steps_required"] = True
        report["resolve_connection"]["error"] = f"Resolve verification raised exception: {exc}"

    return report


def launch_resolve_and_import(
    xml_path: Path,
    otio_path: Optional[Path] = None,
    media_paths: Optional[List[str]] = None,
    auto_launch: bool = True,
    wait_timeout_sec: float = 20.0,
    project_name: str = "Karya_AutoEdit_Session",
    lut_hint_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Connect to DaVinci Resolve Studio 21.1 (optionally auto-launching Resolve.exe if installed
    but not yet running), import linked source clips, and assemble the generated timeline via
    MediaPool.ImportTimelineFromFile.

    Honesty guarantee: never fakes a Resolve connection when Resolve is absent.
    """
    disc = discover_resolve_installation()
    conn = connect_resolve(disc)
    resolve = conn.pop("_resolve_obj", None)
    launched_process = False
    launch_error: Optional[str] = None

    if not conn["connected"] and auto_launch and disc.get("resolve_executable"):
        exe = disc["resolve_executable"]
        try:
            subprocess.Popen(
                [exe],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            launched_process = True
        except Exception as exc:
            launch_error = f"Failed to launch DaVinci Resolve executable ({exe}): {exc}"

        if launched_process and wait_timeout_sec > 0:
            deadline = time.monotonic() + wait_timeout_sec
            while time.monotonic() < deadline:
                time.sleep(1.5)
                conn = connect_resolve(disc)
                resolve = conn.pop("_resolve_obj", None)
                if conn["connected"] and resolve is not None:
                    break

    report: Dict[str, Any] = {
        "ok": False,
        "status": "export_ready_awaiting_resolve_21_1",
        "resolve_installed": bool(disc.get("installed_detected")),
        "resolve_executable": disc.get("resolve_executable"),
        "resolve_launched": launched_process,
        "launch_error": launch_error,
        "resolve_connection": conn,
        "project_used": None,
        "media_imported_count": 0,
        "timeline_imported": False,
        "timeline_info": None,
        "lut_hint_path": lut_hint_path,
        "xml_path": str(xml_path),
        "otio_path": str(otio_path) if otio_path else None,
        "manual_instructions": [],
    }

    if not conn["connected"] or resolve is None:
        report["manual_instructions"] = [
            "DaVinci Resolve Studio 21.1 is not currently connected via Scripting API on this machine.",
            f"1. Open DaVinci Resolve Studio 21.1 (Preferences -> System -> General -> External scripting using = Local).",
            f"2. Import the generated verified timeline: File -> Import -> Timeline... -> {xml_path}",
            f"3. Optional OTIO interchange file: {otio_path}" if otio_path else "3. Install opentimelineio in .venv_core for .otio handoff.",
        ]
        if lut_hint_path:
            report["manual_instructions"].append(
                f"4. Suggested Permanent Vault LUT (apply/verify in Resolve Color page): {lut_hint_path}"
            )
        return report

    try:
        pm = resolve.GetProjectManager()
        proj = pm.GetCurrentProject() if pm else None
        if proj is None and pm is not None:
            proj = pm.LoadProject(project_name) or pm.CreateProject(project_name)
        if proj is None:
            report["status"] = "connected_no_open_project"
            report["resolve_connection"]["error"] = "Connected to Resolve, but no active project could be opened."
            return report

        report["project_used"] = proj.GetName()
        mp = proj.GetMediaPool()

        existing_media = [str(Path(p).resolve()) for p in (media_paths or []) if Path(p).exists()]
        if existing_media:
            imported = mp.ImportMedia(existing_media) or []
            report["media_imported_count"] = len(imported)

        tl = mp.ImportTimelineFromFile(
            str(xml_path.resolve()),
            {
                "timelineName": xml_path.stem,
                "importSourceClips": True,
            },
        )
        if tl is not None:
            proj.SetCurrentTimeline(tl)
            try:
                resolve.OpenPage("edit")
            except Exception:
                pass
            report["ok"] = True
            report["status"] = "assembled_in_resolve"
            report["timeline_imported"] = True
            report["timeline_info"] = _inspect_resolve_timeline(tl)
        else:
            report["status"] = "connected_import_returned_none"
            report["manual_instructions"] = [
                f"Resolve connected, but ImportTimelineFromFile returned None. Try manual File -> Import -> Timeline... -> {xml_path}"
            ]
    except Exception as exc:
        report["status"] = "resolve_handoff_exception"
        report["resolve_connection"]["error"] = str(exc)

    return report

