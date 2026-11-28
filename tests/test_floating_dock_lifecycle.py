"""Automated tests for Karya's Resolve-Bound Always-on-Top Floating Desktop Widget lifecycle."""
from __future__ import annotations

from karya_studio.floating_dock import ResolveBoundDockController


def test_resolve_bound_dock_shows_only_with_resolve_and_stays_visible_when_minimized():
    state = {"resolve_process_alive": False}
    ctrl = ResolveBoundDockController(
        is_resolve_running_fn=lambda: state["resolve_process_alive"],
        bind_to_resolve=True,
        exit_on_resolve_close=False,
    )

    # 1. Before DaVinci Resolve is opened -> stays hidden (does not sit on desktop 24/7)
    t1 = ctrl.poll()
    assert t1.resolve_running is False
    assert t1.dock_visible is False
    assert t1.action == "stay_hidden"

    # 2. User opens DaVinci Resolve -> Floating Dock automatically appears on top
    state["resolve_process_alive"] = True
    t2 = ctrl.poll()
    assert t2.resolve_running is True
    assert t2.dock_visible is True
    assert t2.action == "show"

    # 3. User MINIMIZES DaVinci Resolve to browse File Explorer (process is still alive!)
    #    -> Floating Dock MUST stay visible on desktop and never minimize with Resolve!
    t3 = ctrl.poll()
    assert t3.resolve_running is True
    assert t3.dock_visible is True
    assert t3.action == "stay_visible"

    # 4. User fully closes DaVinci Resolve -> Floating Dock automatically hides
    state["resolve_process_alive"] = False
    t4 = ctrl.poll()
    assert t4.resolve_running is False
    assert t4.dock_visible is False
    assert t4.action == "hide"

    # 5. User re-opens DaVinci Resolve later -> Floating Dock cleanly shows again
    state["resolve_process_alive"] = True
    t5 = ctrl.poll()
    assert t5.dock_visible is True
    assert t5.action == "show"


def test_resolve_bound_dock_exit_on_resolve_close_and_standalone_mode():
    state = {"alive": True}
    ctrl_exit = ResolveBoundDockController(
        is_resolve_running_fn=lambda: state["alive"],
        bind_to_resolve=True,
        exit_on_resolve_close=True,
    )
    assert ctrl_exit.poll().action == "show"
    state["alive"] = False
    assert ctrl_exit.poll().action == "exit"

    # Standalone override stays visible even when Resolve is not running
    ctrl_standalone = ResolveBoundDockController(
        is_resolve_running_fn=lambda: False,
        bind_to_resolve=False,
    )
    tick = ctrl_standalone.poll()
    assert tick.dock_visible is True
    assert tick.action == "stay_visible"
