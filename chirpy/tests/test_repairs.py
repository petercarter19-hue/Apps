"""Isolated regression tests for Chirpy 1.1.0 repairs (findings 2/C1, 3/C2, 9/C3, and C4 / B1-B5).

Uses fake device/OS backends only: no real sounddevice, onnx_asr, pynput, winsound,
clipboard, UIA, window handles, SendInput, or installer/script runs on the host.
"""
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import types
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

TESTS_DIR = Path(__file__).resolve().parent
BASE_DIR = TESTS_DIR if (TESTS_DIR / "app").is_dir() else TESTS_DIR.parent
APP_DIR = BASE_DIR / "app"
INSTALLER_DIR = BASE_DIR / "installer"
ISS_PATH = INSTALLER_DIR / "chirpy.iss"
UNINSTALL_PS1_PATH = INSTALLER_DIR / "uninstall.ps1"
REQS_PATH = INSTALLER_DIR / "requirements-friend.txt"

if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


def _install_fake_backends():
    """Install lightweight fake modules for hardware/device/OS backends before importing app modules."""
    if "sounddevice" not in sys.modules:
        sd = types.ModuleType("sounddevice")
        sd.query_devices = lambda: []
        sd.InputStream = lambda *a, **k: SimpleNamespace(start=lambda: None, stop=lambda: None, close=lambda: None)
        sd._terminate = lambda: None
        sd._initialize = lambda: None
        sys.modules["sounddevice"] = sd

    if "onnx_asr" not in sys.modules:
        oa = types.ModuleType("onnx_asr")
        oa.load_model = lambda *a, **k: SimpleNamespace(recognize=lambda *a, **k: "")
        sys.modules["onnx_asr"] = oa

    if "winsound" not in sys.modules:
        ws = types.ModuleType("winsound")
        ws.SND_FILENAME = 0x20000
        ws.SND_ASYNC = 0x1
        ws.SND_NODEFAULT = 0x2
        ws.PlaySound = lambda *a, **k: None
        sys.modules["winsound"] = ws

    if "pynput" not in sys.modules:
        pynput = types.ModuleType("pynput")
        kb = types.ModuleType("pynput.keyboard")

        class _FakeKeyVal:
            def __init__(self, vk):
                self.value = SimpleNamespace(vk=vk)

        class _FakeKey:
            alt_l = _FakeKeyVal(0xA4)
            alt_r = _FakeKeyVal(0xA5)
            ctrl_r = _FakeKeyVal(0xA3)
            caps_lock = _FakeKeyVal(0x14)
            ctrl = _FakeKeyVal(0x11)
            shift = _FakeKeyVal(0x10)
            for _i in range(13, 25):
                locals()[f"f{_i}"] = _FakeKeyVal(0x70 + _i - 1)

        class _FakeController:
            def pressed(self, key):
                class _Ctx:
                    def __enter__(self_ctx):
                        return self_ctx

                    def __exit__(self_ctx, *exc):
                        return False

                return _Ctx()

            def tap(self, key):
                pass

        kb.Key = _FakeKey
        kb.Controller = _FakeController
        pynput.keyboard = kb
        sys.modules["pynput"] = pynput
        sys.modules["pynput.keyboard"] = kb

    if "win32con" not in sys.modules:
        wcon = types.ModuleType("win32con")
        wcon.CF_UNICODETEXT = 13
        wcon.WM_KEYDOWN = 0x0100
        wcon.WM_SYSKEYDOWN = 0x0104
        wcon.VK_SHIFT = 0x10
        wcon.VK_CONTROL = 0x11
        wcon.VK_MENU = 0x12
        wcon.VK_LWIN = 0x5B
        wcon.VK_RWIN = 0x5C
        wcon.VK_ESCAPE = 0x1B
        wcon.VK_RMENU = 0xA5
        wcon.KEYEVENTF_KEYUP = 0x0002
        wcon.GWL_EXSTYLE = -20
        wcon.WS_EX_NOACTIVATE = 0x08000000
        wcon.WS_EX_TOOLWINDOW = 0x00000080
        wcon.WS_EX_TRANSPARENT = 0x00000020
        wcon.WS_EX_LAYERED = 0x00080000
        wcon.PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        sys.modules["win32con"] = wcon

    if "win32api" not in sys.modules:
        wapi = types.ModuleType("win32api")
        wapi.GetAsyncKeyState = lambda vk: 0
        wapi.keybd_event = lambda *a, **k: None
        wapi.GetLastError = lambda: 0
        wapi.GetCurrentProcess = lambda: 0
        wapi.CloseHandle = lambda h: None
        wapi.OpenProcess = lambda *a: 0
        sys.modules["win32api"] = wapi

    if "win32clipboard" not in sys.modules:
        wcb = types.ModuleType("win32clipboard")
        _formats = {}
        wcb.RegisterClipboardFormat = lambda name: _formats.setdefault(name, 0xC000 + len(_formats))
        wcb.OpenClipboard = lambda *a: None
        wcb.CloseClipboard = lambda: None
        wcb.EmptyClipboard = lambda: None
        wcb.EnumClipboardFormats = lambda fmt: 0
        wcb.GetClipboardData = lambda fmt: ""
        wcb.SetClipboardData = lambda fmt, data: None
        wcb.SetClipboardText = lambda text, fmt=13: None
        wcb.IsClipboardFormatAvailable = lambda fmt: False
        wcb.GetClipboardSequenceNumber = lambda: 1
        wcb.GetClipboardOwner = lambda: 0
        sys.modules["win32clipboard"] = wcb

    if "win32gui" not in sys.modules:
        wgui = types.ModuleType("win32gui")
        wgui.GetForegroundWindow = lambda: 0
        wgui.GetWindowText = lambda h: ""
        wgui.SetForegroundWindow = lambda h: None
        wgui.GetParent = lambda h: 0
        wgui.GetWindowLong = lambda h, i: 0
        wgui.SetWindowLong = lambda h, i, v: 0
        sys.modules["win32gui"] = wgui

    if "win32process" not in sys.modules:
        wproc = types.ModuleType("win32process")
        wproc.GetWindowThreadProcessId = lambda h: (0, 0)
        wproc.GetModuleFileNameEx = lambda h, m: ""
        wproc.SetPriorityClass = lambda *a: None
        wproc.ABOVE_NORMAL_PRIORITY_CLASS = 0x8000
        sys.modules["win32process"] = wproc

    if "win32event" not in sys.modules:
        wevt = types.ModuleType("win32event")
        wevt.OpenMutex = lambda *a: (_ for _ in ()).throw(OSError("not found"))
        wevt.CreateMutex = lambda *a: 1
        wevt.CreateEvent = lambda *a: 1
        wevt.SetEvent = lambda *a: None
        wevt.OpenEvent = lambda *a: 1
        wevt.WaitForSingleObject = lambda *a: 0
        wevt.EVENT_MODIFY_STATE = 0x0002
        wevt.INFINITE = -1
        sys.modules["win32event"] = wevt

    if "winerror" not in sys.modules:
        werr = types.ModuleType("winerror")
        werr.ERROR_ALREADY_EXISTS = 183
        sys.modules["winerror"] = werr


_install_fake_backends()

os.environ["VOICETOOL_TEST"] = "1"

import commands  # noqa: E402
import corrections  # noqa: E402
import light_files  # noqa: E402
import light_keys  # noqa: E402
import settings_window  # noqa: E402
import ui_api  # noqa: E402
import voicetool as vt  # noqa: E402


ALT = 0xA4


def verified_win(hwnd=10, focus=101, field_id=(1, 101), title="Draft", app="notepad.exe",
                 selection_state=("none", "caret:0:0:init:init"), pid=100):
    return {
        "app": app,
        "title": title,
        "hwnd": hwnd,
        "focus": focus,
        "pid": pid,
        "field_id": field_id,
        "selection_state": selection_state,
    }


class FakeRecorder:
    device, level = None, 0.0

    def __init__(self):
        self.running = False

    def start(self):
        self.running = True

    def stop(self):
        was, self.running = self.running, False
        return np.full(int(vt.RATE * 2), 0.3, np.float32) if was else np.zeros(0, np.float32)


class FakeLight:
    def __init__(self):
        self.state, self.level, self.root = None, 0.0, None
        self.window = SimpleNamespace(destroy=lambda: None)

    def set(self, state):
        self.state = state

    def draw(self):
        pass


class FakeClipboard:
    """In-memory fake Windows clipboard tracking sequence number, owner PID, open lock, and formats."""

    def __init__(self, initial=None, owner_pid=100, bump_on_close=False):
        self.data = dict(initial or {})
        self.seq = 1
        self.owner_pid = owner_pid
        self.bump_on_close = bump_on_close
        self._dirty = False
        self.is_open = False
        self.empty_calls = 0
        self.open_errors = []
        self.fail_formats_on_get = set()
        self.fail_formats_on_set = set()
        self.on_close = None

    def open(self):
        if self.open_errors:
            err = self.open_errors.pop(0)
            if err is not None:
                raise err
        if self.is_open:
            raise OSError("clipboard already open")
        self.is_open = True

    def close(self):
        self.is_open = False
        if self.bump_on_close and self._dirty:
            self.seq += 1
        self._dirty = False
        if self.on_close is not None:
            cb = self.on_close
            self.on_close = None
            cb()

    def empty(self):
        assert self.is_open, "EmptyClipboard called while clipboard not open"
        self.empty_calls += 1
        self.data.clear()
        self._dirty = True
        self.seq += 1

    def enum(self, fmt):
        assert self.is_open, "EnumClipboardFormats called while clipboard not open"
        keys = list(self.data.keys())
        if fmt == 0:
            return keys[0] if keys else 0
        try:
            idx = keys.index(fmt)
            return keys[idx + 1] if idx + 1 < len(keys) else 0
        except ValueError:
            return 0

    def get_data(self, fmt):
        assert self.is_open, "GetClipboardData called while clipboard not open"
        if fmt in self.fail_formats_on_get:
            raise OSError(f"delayed render failed for {fmt}")
        return self.data[fmt]

    def set_data(self, fmt, val):
        assert self.is_open, "SetClipboardData called while clipboard not open"
        if fmt in self.fail_formats_on_set:
            raise OSError(f"set failed for {fmt}")
        self.data[fmt] = val
        self._dirty = True
        self.seq += 1

    def set_text(self, text, fmt=13):
        self.set_data(fmt, text)

    def is_available(self, fmt):
        return fmt in self.data

    def seq_num(self):
        return self.seq

    def external_copy(self, text, pid=999):
        self.data = {13: text}
        self.owner_pid = pid
        self.seq += 1


def wire_fake_clipboard(monkeypatch, cb):
    for mod in (vt.win32clipboard, commands.win32clipboard):
        monkeypatch.setattr(mod, "OpenClipboard", cb.open)
        monkeypatch.setattr(mod, "CloseClipboard", cb.close)
        monkeypatch.setattr(mod, "EmptyClipboard", cb.empty)
        monkeypatch.setattr(mod, "EnumClipboardFormats", cb.enum)
        monkeypatch.setattr(mod, "GetClipboardData", cb.get_data)
        monkeypatch.setattr(mod, "SetClipboardData", cb.set_data)
        monkeypatch.setattr(mod, "SetClipboardText", cb.set_text)
        monkeypatch.setattr(mod, "IsClipboardFormatAvailable", cb.is_available)
        monkeypatch.setattr(mod, "GetClipboardSequenceNumber", cb.seq_num)
    monkeypatch.setattr(commands, "_clipboard_owner_pid", lambda: cb.owner_pid)


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    for mod in (vt, ui_api, settings_window, corrections):
        monkeypatch.setattr(mod, "HERE", tmp_path)
    monkeypatch.setattr(ui_api, "HISTORY", tmp_path / "history.jsonl")
    monkeypatch.setattr(ui_api, "WORDS", tmp_path / "words.txt")
    monkeypatch.setattr(corrections, "FILE", tmp_path / "corrections.json")
    monkeypatch.setattr(corrections, "PENDING", tmp_path / "corrections_pending.json")
    monkeypatch.setattr(corrections, "USUAL", tmp_path / "usual_words.json")
    monkeypatch.setattr(corrections, "_cache", {"mtime": None, "pairs": [], "rules": []})
    monkeypatch.setattr(vt, "beep", lambda *a: None)
    monkeypatch.setattr(vt.win32api, "keybd_event", lambda *a: None)
    monkeypatch.setattr(vt.win32api, "GetAsyncKeyState", lambda vk: 0)
    monkeypatch.setattr(vt.log, "disabled", True)
    monkeypatch.setattr(light_keys, "READ_WAIT_SECONDS", 0)
    monkeypatch.setattr(light_keys, "on_problem", None)
    monkeypatch.setattr(light_keys, "_STATE", {"settings": None, "no_save": False})
    monkeypatch.setattr(light_keys, "_RUN_ONLY", {})
    monkeypatch.setattr(light_keys, "FORCED", {})
    vt.clear_pending_restore_state()
    config = dict(vt.CONFIG)
    yield tmp_path
    vt.clear_pending_restore_state()
    vt.CONFIG.clear()
    vt.CONFIG.update(config)


def make_tool(monkeypatch, pasted_list=None):
    t = vt.VoiceTool(recorder=FakeRecorder(), transcriber=lambda audio: "Fictional dictation.", with_ui=False)
    t.light = FakeLight()
    t.light.root = SimpleNamespace(destroy=lambda: None)
    t.cards = []
    t.card_seconds = []
    if pasted_list is not None:
        monkeypatch.setattr(vt, "paste", lambda text: pasted_list.append(text))
    monkeypatch.setattr(
        t,
        "_card",
        lambda title, body, seconds=60, speak=False, buttons=None: (
            t.cards.append((title, body, buttons or [])),
            t.card_seconds.append(seconds),
        ),
    )
    return t


def run_jobs(tool):
    while not tool.jobs.empty():
        job, audio = tool.jobs.get()
        tool._dictate(job, audio)


def button_map(card):
    return {label: fn for label, fn in card[2]}


# ==============================================================================
# Finding 2 / C1 & B2: Same-window field/selection protection & fail-closed probes
# ==============================================================================

def test_c1_dictation_refuses_when_focus_control_changes_in_same_window(monkeypatch):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    state = {"win": verified_win(focus=101, field_id=(1, 101))}
    monkeypatch.setattr(tool, "_front_window", lambda: dict(state["win"]))

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    state["win"] = verified_win(focus=202, field_id=(1, 202))
    run_jobs(tool)

    assert pasted == []
    assert tool.cards and "Copy" in button_map(tool.cards[-1])


def test_c1_dictation_refuses_when_uia_field_id_changes_in_same_window(monkeypatch):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    state = {"win": verified_win(app="chrome.exe", title="Compose - Browser", focus=50, field_id=(1, 100))}
    monkeypatch.setattr(tool, "_front_window", lambda: dict(state["win"]))

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    state["win"] = verified_win(app="chrome.exe", title="Compose - Browser", focus=50, field_id=(1, 200))
    run_jobs(tool)

    assert pasted == []
    assert tool.cards and "Copy" in button_map(tool.cards[-1])


def test_c1_dictation_refuses_when_selection_appears_or_changes_in_same_field(monkeypatch):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    state = {"win": verified_win(selection_state=("none", None))}
    monkeypatch.setattr(tool, "_front_window", lambda: dict(state["win"]))

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    state["win"] = verified_win(selection_state=("selected", "0:3:5:abc"))
    run_jobs(tool)

    assert pasted == []
    assert tool.cards and "Copy" in button_map(tool.cards[-1])


def test_c1_dictation_refuses_when_selection_changes_from_one_text_to_another(monkeypatch):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    state = {"win": verified_win(selection_state=("selected", "0:3:3:aaa"))}
    monkeypatch.setattr(tool, "_front_window", lambda: dict(state["win"]))

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    state["win"] = verified_win(selection_state=("selected", "10:13:3:aaa"))
    run_jobs(tool)

    assert pasted == []
    assert tool.cards and "Copy" in button_map(tool.cards[-1])


def test_c1_dictation_refuses_when_selection_becomes_unreadable(monkeypatch):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    state = {"win": verified_win()}
    monkeypatch.setattr(tool, "_front_window", lambda: dict(state["win"]))

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    state["win"] = verified_win(selection_state=("unreadable", None))
    run_jobs(tool)

    assert pasted == []
    assert tool.cards and "Copy" in button_map(tool.cards[-1])


@pytest.mark.parametrize(
    "probe_pair",
    [
        ({"app": "notepad.exe", "title": "Draft", "hwnd": 10, "focus": 101},
         {"app": "notepad.exe", "title": "Draft", "hwnd": 10, "focus": 101}),
        ({"app": "chrome.exe", "title": "Tab", "hwnd": 10, "focus": 50, "field_id": (1, 100)},
         {"app": "chrome.exe", "title": "Tab", "hwnd": 10, "focus": 50, "field_id": (1, 100)}),
        ({"app": "chrome.exe", "title": "Tab", "hwnd": 10, "focus": 50, "selection_state": ("none", None)},
         {"app": "chrome.exe", "title": "Tab", "hwnd": 10, "focus": 50, "selection_state": ("none", None)}),
    ],
)
def test_b2_dictation_fails_closed_when_field_or_selection_probe_is_missing(monkeypatch, probe_pair):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    before, after = probe_pair
    calls = {"n": 0}

    def front():
        calls["n"] += 1
        return dict(before if calls["n"] <= 2 else after)

    monkeypatch.setattr(tool, "_front_window", front)
    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    run_jobs(tool)

    assert pasted == [], "Must fail closed and offer Copy when field_id or selection_state cannot be verified"
    assert tool.cards and "Copy" in button_map(tool.cards[-1])


def test_c1_dictation_refuses_on_focus_change_during_clipboard_prep(monkeypatch):
    cb = FakeClipboard({13: "Original clipboard"})
    wire_fake_clipboard(monkeypatch, cb)

    tapped = []

    class FakeKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            tapped.append(k)

    monkeypatch.setattr(vt.keyboard, "Controller", FakeKb)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)

    tool = make_tool(monkeypatch)
    calls = {"n": 0}

    def front():
        calls["n"] += 1
        focus = 101 if calls["n"] <= 3 else 202
        return verified_win(focus=focus, field_id=(1, focus))

    monkeypatch.setattr(tool, "_front_window", front)
    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    run_jobs(tool)

    assert tapped == []
    assert cb.data.get(13) == "Original clipboard"
    assert tool.cards and "Copy" in button_map(tool.cards[-1])


def test_c1_normal_dictation_same_field_and_cursor_succeeds(monkeypatch):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win())

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    run_jobs(tool)

    assert pasted == ["Fictional dictation."]


def test_b2_native_edit_probe_distinguishes_same_word_at_different_offsets(monkeypatch):
    class FakeUser32:
        def GetClassNameW(self, hwnd, buf, n):
            buf.value = "Edit"
            return 4

        def SendMessageTimeoutW(self, hwnd, msg, wp, lp, flags, timeout, res):
            if msg == commands._EM_GETSEL:
                ctypes.cast(wp, ctypes.POINTER(ctypes.c_ulong))[0] = state["start"]
                ctypes.cast(lp, ctypes.POINTER(ctypes.c_ulong))[0] = state["end"]
                return 1
            if msg == commands._EM_GETPASSWORDCHAR:
                return 1
            if msg == commands._WM_GETTEXTLENGTH:
                ctypes.cast(res, ctypes.POINTER(ctypes.c_size_t))[0] = len(state["text"])
                return 1
            if msg == commands._WM_GETTEXT:
                addr = lp.value if hasattr(lp, "value") else lp
                buf_arr = (ctypes.c_wchar * (len(state["text"]) + 1)).from_address(addr)
                for i, ch in enumerate(state["text"] + "\x00"):
                    buf_arr[i] = ch
                return 1
            return 0

    state = {"start": 4, "end": 4, "text": "the cat saw the dog"}
    monkeypatch.setattr(ctypes.windll, "user32", FakeUser32())
    snap_none = commands._native_edit_snapshot(123)
    assert snap_none["field_id"] == ("win32_edit", 123)
    assert snap_none["selection_state"][0] == "none" and snap_none["selection_state"][1] is not None
    state["start"] = state["end"] = 10
    snap_none_moved = commands._native_edit_snapshot(123)
    assert snap_none["selection_state"] != snap_none_moved["selection_state"]

    state["start"], state["end"] = 0, 3
    snap_first = commands._native_edit_snapshot(123)
    state["start"], state["end"] = 12, 15
    snap_second = commands._native_edit_snapshot(123)
    assert snap_first["selection_state"] != snap_second["selection_state"]


def test_b2_uia_multi_range_and_password_selection_protection(monkeypatch):
    pasted = []
    tool = make_tool(monkeypatch, pasted)

    # Collapsed caret in a password field with verified field_id still works for ordinary dictation.
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win(selection_state=("none", None)) | {"is_password": True})
    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    run_jobs(tool)
    assert pasted == ["Fictional dictation."]

    # Non-empty password selection (unverified content -> ("selected", None)) must fail closed!
    pasted.clear()
    tool.cards.clear()
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win(selection_state=("selected", None)) | {"is_password": True})
    tool._handle("trigger", tool.triggers[ALT], True, 3.0)
    tool._handle("trigger", tool.triggers[ALT], False, 4.0)
    run_jobs(tool)
    assert pasted == []
    assert tool.cards and "Copy" in button_map(tool.cards[-1])

    # Multi-range selection change ("2:..." -> "2:...") must fail!
    tool.cards.clear()
    state = {"sel": ("selected", "2:3:aaa|3:bbb")}
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win(selection_state=state["sel"]))
    tool._handle("trigger", tool.triggers[ALT], True, 5.0)
    tool._handle("trigger", tool.triggers[ALT], False, 6.0)
    state["sel"] = ("selected", "2:3:aaa|3:ccc")
    run_jobs(tool)
    assert pasted == []
    assert tool.cards and "Copy" in button_map(tool.cards[-1])


# ==============================================================================
# Finding 2 / B3: Teach capture, held Shift, target drift, & recovery Copy card
# ==============================================================================

def test_c1_teach_after_failed_selection_capture_saves_without_replacing(monkeypatch, isolated_env):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    monkeypatch.setattr(vt, "bring_to_front", lambda hwnd, tries=10: True)
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win())

    copied = []
    monkeypatch.setattr(vt, "set_clipboard_text", lambda txt: copied.append(txt))

    failed_ctx = {"app": "notepad.exe", "title": "Draft", "hwnd": 10, "focus": 101, "selection": ""}
    tool._learn_typed("cube ernest", "Kubernetes", 10, "cube ernest", context=failed_ctx)

    assert pasted == []
    assert corrections.load() == [("cube ernest", "Kubernetes")]
    assert "Kubernetes" in (isolated_env / "words.txt").read_text(encoding="utf-8")
    assert tool.cards and "Copy" in button_map(tool.cards[-1])
    button_map(tool.cards[-1])["Copy"]()
    assert copied == ["Kubernetes"]


def test_b3_teach_held_shift_past_timeout_skips_capture_and_opens_empty(monkeypatch):
    captured = []
    opened = []
    tool = make_tool(monkeypatch)
    monkeypatch.setattr(tool, "_capture", lambda trig: captured.append(1))
    monkeypatch.setattr(vt, "TeachWindow", lambda root, sel, target, cb: opened.append((sel, target)))
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win())
    monkeypatch.setattr(vt.win32api, "GetAsyncKeyState", lambda vk: 0x8000 if vk == 0x10 else 0)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)

    tool._teach(tool.triggers[ALT])
    tool.ui.get_nowait()()
    assert captured == [], "Must never send Ctrl+Shift+C when Shift stays held past timeout"
    assert opened == [("", 10)]


def test_b3_teach_target_drift_during_capture_discards_context(monkeypatch):
    opened = []
    tool = make_tool(monkeypatch)
    monkeypatch.setattr(vt, "TeachWindow", lambda root, sel, target, cb: opened.append((sel, target)))

    state = {"win": verified_win(focus=101, field_id=(1, 101))}
    monkeypatch.setattr(tool, "_front_window", lambda: dict(state["win"]))

    def drifting_capture(trig):
        # During _capture's 50ms sleep, focus drifts to another control!
        state["win"] = verified_win(focus=202, field_id=(1, 202))
        trig.context = dict(state["win"], selection="drifted word", selection_id="12:xyz")

    monkeypatch.setattr(tool, "_capture", drifting_capture)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)

    tool._teach(tool.triggers[ALT])
    tool.ui.get_nowait()()
    assert opened == [("", 10)], "Drifted capture must be discarded so wrong field is never replaced"


def test_b3_learn_typed_blocked_replacement_keeps_copy_card_alongside_saved_fix(monkeypatch, isolated_env):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    monkeypatch.setattr(vt, "bring_to_front", lambda hwnd, tries=10: True)
    # Selection changed in target window before replacement -> _deliver_now_result blocks it.
    monkeypatch.setattr(
        tool,
        "_front_window",
        lambda: verified_win(selection_state=("selected", "99:105:different")),
    )
    copied = []
    monkeypatch.setattr(vt, "set_clipboard_text", lambda txt: copied.append(txt))

    ctx = dict(
        verified_win(selection_state=("selected", "0:11:11:orig")),
        selection="cube ernest",
        selection_id=commands.selection_identity("cube ernest"),
    )
    tool._learn_typed("cube ernest", "Kubernetes", 10, "cube ernest", context=ctx)

    assert pasted == []
    assert corrections.load() == [("cube ernest", "Kubernetes")]
    # Final visible card must retain the Copy button (not destroyed by a second Learned card).
    assert len(tool.cards) == 1
    assert "Copy" in button_map(tool.cards[-1])
    button_map(tool.cards[-1])["Copy"]()
    assert copied == ["Kubernetes"]


def test_b3_learn_typed_refuses_when_selection_changes_during_clipboard_prep(monkeypatch):
    cb = FakeClipboard({13: "Original"})
    wire_fake_clipboard(monkeypatch, cb)
    tapped = []

    class FakeKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            tapped.append(k)

    monkeypatch.setattr(vt.keyboard, "Controller", FakeKb)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)
    monkeypatch.setattr(vt, "bring_to_front", lambda hwnd, tries=10: True)

    tool = make_tool(monkeypatch)
    monkeypatch.setattr(tool, "_recopy_selection", lambda target_pid=0: "cube ernest")
    calls = {"n": 0}

    def front():
        calls["n"] += 1
        # Initial checks see original selection; inside _can_paste (call 3) selection changed!
        sel = ("selected", "0:11:orig") if calls["n"] <= 2 else ("selected", "50:55:other")
        return verified_win(selection_state=sel)

    monkeypatch.setattr(tool, "_front_window", front)
    ctx = dict(
        verified_win(selection_state=("selected", "0:11:orig")),
        selection="cube ernest",
        selection_id=commands.selection_identity("cube ernest"),
    )
    tool._learn_typed("cube ernest", "Kubernetes", 10, "cube ernest", context=ctx)

    assert tapped == []
    assert cb.data.get(13) == "Original"
    assert len(tool.cards) == 1 and "Copy" in button_map(tool.cards[-1])


# ==============================================================================
# Finding 3 / C2: History errors & disabled History honesty
# ==============================================================================

def test_c2_history_write_failure_delivers_and_offers_transient_copy(monkeypatch):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win())
    monkeypatch.setattr(light_files, "append_history", lambda *a, **k: (_ for _ in ()).throw(OSError("ENOSPC: disk full")))

    copied = []
    monkeypatch.setattr(vt, "set_clipboard_text", lambda txt: copied.append(txt))

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    run_jobs(tool)

    assert pasted == ["Fictional dictation."]
    assert tool.cards
    btns = button_map(tool.cards[-1])
    assert "Copy" in btns
    btns["Copy"]()
    assert copied == ["Fictional dictation."]


def test_c2_history_write_failure_with_blocked_delivery_never_claims_saved(monkeypatch):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    state = {"hwnd": 10}
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win(hwnd=state["hwnd"]))
    monkeypatch.setattr(light_files, "append_history", lambda *a, **k: (_ for _ in ()).throw(PermissionError("locked")))

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    state["hwnd"] = 20
    run_jobs(tool)

    assert pasted == []
    assert tool.cards
    _, body, _ = tool.cards[-1]
    assert "saved in History" not in body
    assert "Copy" in button_map(tool.cards[-1])


def test_c2_history_disabled_blocked_delivery_never_claims_saved_and_writes_nothing(monkeypatch, isolated_env):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    vt.CONFIG["keep_history"] = False
    state = {"hwnd": 10}
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win(hwnd=state["hwnd"]))

    copied = []
    monkeypatch.setattr(vt, "set_clipboard_text", lambda txt: copied.append(txt))

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    state["hwnd"] = 20
    run_jobs(tool)

    assert pasted == []
    assert not (isolated_env / "history.jsonl").exists()
    assert not (isolated_env / "usual_words.json").exists()
    assert tool.cards
    _, body, _ = tool.cards[-1]
    assert "saved in History" not in body
    btns = button_map(tool.cards[-1])
    assert "Copy" in btns
    btns["Copy"]()
    assert copied == ["Fictional dictation."]


# ==============================================================================
# Finding 9 / C3 & B1 & B4: Held keys, non-text clipboards, races, & shutdown
# ==============================================================================

def test_c3_held_key_past_timeout_aborts_delivery_and_offers_copy(monkeypatch):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win())
    monkeypatch.setattr(vt, "RELEASE_WAIT_SECONDS", 0.02)
    monkeypatch.setattr(vt, "RELEASE_POLL_SECONDS", 0.005)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    monkeypatch.setattr(vt.win32api, "GetAsyncKeyState", lambda vk: 0x8000 if vk in (0x12, ALT) else 0)
    run_jobs(tool)

    assert pasted == []
    assert tool.cards and "Copy" in button_map(tool.cards[-1])


def wire_fake_send_input(monkeypatch, on_batch=None):
    """Stub user32.SendInput only, decoding real _send_unicode_text KEYBDINPUT events."""
    captured_chars = []
    calls = []

    def fake_send_input(count, arr, size):
        calls.append(int(count))
        batch_units = []
        batch_chars = []
        i = 0
        while i < int(count):
            inp = arr[i]
            ki = inp.u.ki
            if ki.dwFlags == 0 and ki.wVk == 0x0D:
                batch_chars.append("\n")
                i += 1
            elif ki.dwFlags == 0x0002 and ki.wVk == 0x0D:
                i += 1
            elif ki.dwFlags == 0x0004:
                batch_units.append(int(ki.wScan))
                i += 1
            elif ki.dwFlags == 0x0006:
                i += 1
            else:
                i += 1
            if len(batch_units) == 2 and 0xD800 <= batch_units[0] <= 0xDBFF and 0xDC00 <= batch_units[1] <= 0xDFFF:
                raw = batch_units[0].to_bytes(2, "little") + batch_units[1].to_bytes(2, "little")
                batch_chars.append(raw.decode("utf-16-le"))
                batch_units.clear()
            elif len(batch_units) == 1 and not (0xD800 <= batch_units[0] <= 0xDBFF):
                batch_chars.append(chr(batch_units.pop()))
        if batch_chars:
            text_chunk = "".join(batch_chars)
            captured_chars.append(text_chunk)
            if on_batch is not None:
                on_batch(text_chunk, "".join(captured_chars))
        return int(count)

    fake_user32 = SimpleNamespace(SendInput=fake_send_input)
    fake_windll = SimpleNamespace(user32=fake_user32)
    monkeypatch.setattr(vt.ctypes, "windll", fake_windll, raising=False)
    return SimpleNamespace(chunks=captured_chars, calls=calls, text=lambda: "".join(captured_chars))


@pytest.mark.parametrize(
    "initial_clip,fail_get",
    [
        ({15: ("C:\\fake\\file.txt",)}, set()),
        ({13: "Text", 0xC100: b"delayed"}, {0xC100}),
    ],
)
def test_b1_paste_non_text_or_delayed_clipboard_types_via_unicode_without_dropping_clipboard(
    monkeypatch, initial_clip, fail_get
):
    cb = FakeClipboard(initial_clip)
    cb.fail_formats_on_get = set(fail_get)
    wire_fake_clipboard(monkeypatch, cb)
    si = wire_fake_send_input(monkeypatch)

    res = vt.paste("Fictional dictation.", should_continue=lambda: True)
    assert res is True
    assert si.text() == "Fictional dictation."
    assert cb.empty_calls == 0, "Clipboard must never be emptied when non-text/delayed formats are present"
    assert cb.data == initial_clip


def _wire_window_probe_env(monkeypatch, state_fn, probes_log):
    """Wire commands.win32* + commands.probe_field so VoiceTool._front_window() runs real window_info/probe_field."""
    monkeypatch.setattr(commands.win32gui, "GetForegroundWindow", lambda: state_fn()["hwnd"])
    monkeypatch.setattr(commands.win32gui, "GetWindowText", lambda hwnd: state_fn()["title"])
    monkeypatch.setattr(commands.win32process, "GetWindowThreadProcessId", lambda hwnd: (1, state_fn()["pid"]))
    monkeypatch.setattr(commands.win32api, "OpenProcess", lambda *a: 123)
    monkeypatch.setattr(commands.win32process, "GetModuleFileNameEx", lambda handle, mod: state_fn()["app_path"])
    monkeypatch.setattr(commands, "focus_control", lambda hwnd: state_fn()["focus"])

    def fake_probe_field(focus_hwnd=0):
        probes_log.append(focus_hwnd)
        return dict(state_fn()["probe"])

    monkeypatch.setattr(commands, "probe_field", fake_probe_field)


def test_r2_unicode_fallback_probes_field_per_chunk_allows_caret_and_types_full_text(monkeypatch):
    # Copied file (CF_HDROP) on clipboard -> routes through _send_unicode_text without touching clipboard!
    cb = FakeClipboard({15: ("C:\\fake\\file.txt",)})
    wire_fake_clipboard(monkeypatch, cb)
    tool = make_tool(monkeypatch)
    monkeypatch.setattr(vt, "_UNICODE_CHUNK_SIZE", 8)

    probes = []
    editor = {
        "hwnd": 10,
        "app_path": "C:\\Windows\\System32\\notepad.exe",
        "title": "Untitled - Notepad",
        "focus": 20,
        "pid": 100,
        "probe": {
            "field_id": ("win32_edit", 20),
            "selection_state": ("selected", "0:9:orig"),
            "is_password": False,
            "is_read_only": False,
        },
        "doc": "",
    }
    _wire_window_probe_env(monkeypatch, lambda: editor, probes)

    def on_batch(chunk, so_far):
        editor["doc"] += chunk
        editor["title"] = "*Untitled - Notepad"
        # First chunk clears selection; each subsequent chunk advances caret/digest inside SAME field!
        editor["probe"]["selection_state"] = (
            "none",
            f"{len(so_far)}:{hashlib.sha256(so_far.encode()).hexdigest()[:8]}",
        )

    si = wire_fake_send_input(monkeypatch, on_batch=on_batch)
    target_text = "Kubernetes 🚀\r\nNext line is full!"
    replacing = {
        "hwnd": 10,
        "app": "notepad.exe",
        "title": "Untitled - Notepad",
        "focus": 20,
        "pid": 100,
        "field_id": ("win32_edit", 20),
        "selection_state": ("selected", "0:9:orig"),
        "is_password": False,
        "is_read_only": False,
        "selection": "kubernets",
        "selection_id": commands.selection_identity("kubernets"),
    }
    monkeypatch.setattr(tool, "_recopy_selection", lambda target_pid=0: "kubernets")

    ok, card_info = tool._deliver_now_result(target_text, 10, "fix", replacing=replacing, dest=replacing)
    assert ok is True and card_info is None
    assert si.text() == "Kubernetes 🚀\nNext line is full!"
    assert editor["doc"] == "Kubernetes 🚀\nNext line is full!"
    assert len(probes) >= 4, "Must probe original field identity before each chunk"
    assert cb.empty_calls == 0


def test_r2_unicode_fallback_stops_on_changed_browser_field_sharing_same_hwnd_and_native_focus(monkeypatch):
    # Realistic Chrome window: same hwnd, same tab title, AND same Chrome_RenderWidgetHostHWND native focus!
    cb = FakeClipboard({15: ("C:\\fake\\file.txt",)})
    wire_fake_clipboard(monkeypatch, cb)
    tool = make_tool(monkeypatch)
    monkeypatch.setattr(vt, "_UNICODE_CHUNK_SIZE", 8)
    copied = []
    monkeypatch.setattr(vt, "set_clipboard_text", lambda txt: copied.append(txt))

    probes = []
    browser = {
        "hwnd": 500,
        "app_path": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
        "title": "Workspace - Google Chrome",
        "focus": 505,
        "pid": 300,
        "probe": {
            "field_id": ("uia", "search-box"),
            "selection_state": ("none", "0:0:init"),
            "is_password": False,
            "is_read_only": False,
        },
        "field_a_doc": "",
        "field_b_doc": "",
    }
    _wire_window_probe_env(monkeypatch, lambda: browser, probes)

    def on_batch(chunk, so_far):
        if browser["probe"]["field_id"] == ("uia", "search-box"):
            browser["field_a_doc"] += chunk
        else:
            browser["field_b_doc"] += chunk
        # After Chunk 1 lands in search-box, focus shifts inside the SAME Chrome page & native focus HWND:
        if len(so_far) >= 8:
            browser["probe"] = {
                "field_id": ("uia", "compose-box"),
                "selection_state": ("none", "0:0:other"),
                "is_password": False,
                "is_read_only": False,
            }
        else:
            browser["probe"]["selection_state"] = ("none", f"{len(so_far)}:after")

    si = wire_fake_send_input(monkeypatch, on_batch=on_batch)
    full_text = "FirstParSecondPartThirdPart"
    dest = tool._front_window()
    ok, card_info = tool._deliver_now_result(full_text, 500, "dictation", dest=dest)

    assert ok is False
    assert card_info is not None and card_info[0] == "Cleaned text ready"
    assert "partway" in card_info[1].lower()
    assert si.text() == "FirstPar", "Must stop before Chunk 2 and never duplicate the prefix"
    assert browser["field_a_doc"] == "FirstPar"
    assert browser["field_b_doc"] == "", "New browser field sharing native focus must receive ZERO characters"
    assert tool.cards and "Copy" in button_map(tool.cards[-1])
    button_map(tool.cards[-1])["Copy"]()
    assert copied == [full_text]
    assert cb.empty_calls == 0


@pytest.mark.parametrize(
    "uncertain_probe",
    [
        {"field_id": "__timeout__", "selection_state": ("none", "8:after1")},
        {"selection_state": ("none", "8:after1")},
        {"field_id": ("uia", "search-box"), "selection_state": ("unreadable", None)},
        {"field_id": ("uia", "search-box"), "selection_state": ("selected", None), "is_password": True},
        {"field_id": ("uia", "search-box"), "selection_state": ("none", "8:after1"), "is_read_only": True},
    ],
)
def test_r2_unicode_fallback_stops_truthfully_when_field_becomes_uncertain_midstream(monkeypatch, uncertain_probe):
    cb = FakeClipboard({15: ("C:\\fake\\file.txt",)})
    wire_fake_clipboard(monkeypatch, cb)
    tool = make_tool(monkeypatch)
    monkeypatch.setattr(vt, "_UNICODE_CHUNK_SIZE", 8)
    copied = []
    monkeypatch.setattr(vt, "set_clipboard_text", lambda txt: copied.append(txt))

    probes = []
    browser = {
        "hwnd": 500,
        "app_path": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
        "title": "Workspace - Google Chrome",
        "focus": 505,
        "pid": 300,
        "probe": {
            "field_id": ("uia", "search-box"),
            "selection_state": ("none", "0:0:init"),
            "is_password": False,
            "is_read_only": False,
        },
    }
    _wire_window_probe_env(monkeypatch, lambda: browser, probes)

    def become_uncertain_after_chunk1(chunk, so_far):
        if len(so_far) >= 8:
            browser["probe"] = dict(uncertain_probe)
        else:
            browser["probe"]["selection_state"] = ("none", f"{len(so_far)}:after")

    si = wire_fake_send_input(monkeypatch, on_batch=become_uncertain_after_chunk1)
    dest = tool._front_window()
    full_text = "FirstParSecondPartThirdPart"
    ok, card_info = tool._deliver_now_result(full_text, 500, "dictation", dest=dest)

    assert ok is False
    assert card_info is not None and card_info[0] == "Cleaned text ready"
    assert "partway" in card_info[1].lower()
    assert si.text() == "FirstPar", "Must abort before Chunk 2 and never duplicate the prefix"
    assert tool.cards and "Copy" in button_map(tool.cards[-1])
    button_map(tool.cards[-1])["Copy"]()
    assert copied == [full_text]
    assert cb.empty_calls == 0


def test_r2_unicode_fallback_refuses_untrusted_initial_target_and_stops_on_window_switch(monkeypatch):
    cb = FakeClipboard({15: ("C:\\fake\\file.txt",)})
    wire_fake_clipboard(monkeypatch, cb)
    tool = make_tool(monkeypatch)
    si = wire_fake_send_input(monkeypatch)

    # Case 1: Missing field_id before char 0 -> refuse completely, 0 SendInput calls!
    monkeypatch.setattr(tool, "_front_window", lambda: {"hwnd": 10, "app": "notepad.exe", "title": "Untitled", "focus": 20})
    dest_missing = {"hwnd": 10, "app": "notepad.exe", "title": "Untitled", "focus": 20}
    ok, _ = tool._deliver_now_result("Should never start", 10, "dictation", dest=dest_missing)
    assert ok is False
    assert si.calls == []
    assert tool.cards and tool.cards[-1][0] == "Not typed: the active box changed"

    # Case 2: Valid initial target switches to another window after first chunk -> stops mid-stream cleanly!
    monkeypatch.setattr(vt, "_UNICODE_CHUNK_SIZE", 8)
    state = {"hwnd": 10, "title": "Tab A - Chrome", "sel": ("none", "caret:0:0:init:init")}
    monkeypatch.setattr(
        tool,
        "_front_window",
        lambda: verified_win(hwnd=state["hwnd"], title=state["title"], selection_state=state["sel"]),
    )

    def switch_after_first_chunk(chunk, so_far):
        if len(so_far) >= 8:
            state["hwnd"] = 99
            state["title"] = "Bank - Chrome"
        else:
            state["sel"] = ("none", f"caret:{len(so_far)}:{len(so_far)}:p:d")

    si2 = wire_fake_send_input(monkeypatch, on_batch=switch_after_first_chunk)
    tool.cards.clear()
    ok2, info2 = tool._deliver_now_result(
        "FirstChunk SecondChunkThird",
        10,
        "dictation",
        dest=verified_win(hwnd=10, title="Tab A - Chrome"),
    )
    assert ok2 is False
    assert info2 is not None and info2[0] == "Cleaned text ready"
    assert si2.text() == "FirstChu"
    assert tool.cards and "Copy" in button_map(tool.cards[-1])


def test_b1_retry_restore_is_bounded_warns_truthfully_and_preserves_later_copies(monkeypatch):
    cb = FakeClipboard({13: "Original"})
    wire_fake_clipboard(monkeypatch, cb)
    take = {"n": 0}
    notices = []
    monkeypatch.setattr(vt, "notice", lambda msg: notices.append(msg))

    class FakeKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            take["n"] += 1
            if take["n"] == 1:
                # Make every restore OpenClipboard fail during retry window on take 1.
                cb.open_errors = [OSError("locked")] * 80

    real_sleep = time.sleep
    monkeypatch.setattr(vt.keyboard, "Controller", FakeKb)
    monkeypatch.setattr(vt, "RESTORE_RETRY_DELAYS", (0.005, 0.005))
    monkeypatch.setattr(vt.time, "sleep", lambda s: real_sleep(0.001) if s < 0.1 else None)

    tool = make_tool(monkeypatch)
    destroyed = []
    tool.light.window = SimpleNamespace(destroy=lambda: destroyed.append("window"))
    tool.light.root = SimpleNamespace(destroy=lambda: destroyed.append("root"))
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win())

    ok, _ = tool._deliver_now_result("Dictation 1", 10, "dictation", dest=verified_win())
    assert ok is True
    assert take["n"] == 1, "Must never repeat Ctrl+V when only clipboard restore is pending"
    assert vt.wait_pending_restores(timeout=1.0) is False, "Must report False when restore exhausted and failed"
    assert vt.paste.__dict__["_pending_restores"] == set()
    assert tool.cards and "Clipboard wasn't restored" in tool.cards[-1][0]

    # Quit after exhausted blocked restore MUST still warn the user truthfully!
    tool._quit()
    assert notices and "could not put your earlier clipboard back" in notices[-1]
    assert destroyed == ["window", "root"]

    # Future copy & paste must NOT be locked out and must preserve the fresh copy!
    cb.open_errors.clear()
    cb.data = {13: "Fresh copy"}
    cb.seq += 1
    assert vt.paste("Dictation 2") is True
    assert cb.data.get(13) == "Fresh copy"
    assert vt.wait_pending_restores(timeout=1.0) is True


def test_b1_restore_partial_format_error_reports_failure_warns_and_preserves_later_copy(monkeypatch):
    cb = FakeClipboard({13: "Original", 0xC099: b"aux"})
    wire_fake_clipboard(monkeypatch, cb)

    class FakeKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            cb.fail_formats_on_set = {0xC099}

    real_sleep = time.sleep
    monkeypatch.setattr(vt.keyboard, "Controller", FakeKb)
    monkeypatch.setattr(vt, "RESTORE_RETRY_DELAYS", (0.005, 0.005))
    monkeypatch.setattr(vt.time, "sleep", lambda s: real_sleep(0.001) if s < 0.1 else None)

    warnings = []
    res = vt.paste("Dictation 1", on_restore_failed=lambda reason: warnings.append(reason))
    assert res == "restore_pending"
    assert cb.data.get(13) == "Original"
    assert vt.wait_pending_restores(timeout=1.0) is False, "Per-format failure must not claim full restore success"
    assert warnings == ["format_error"]
    assert vt.paste.__dict__["_pending_restores"] == set()

    # Subsequent user copy is preserved and next paste succeeds cleanly:
    cb.fail_formats_on_set.clear()
    cb.external_copy("User copied afterwards", pid=200)
    assert vt.paste("Dictation 2") is True
    assert cb.data.get(13) == "User copied afterwards"


def test_b4_paste_aborts_before_ctrl_when_competing_copy_arrives_during_should_continue(monkeypatch):
    cb = FakeClipboard({13: "Original"})
    wire_fake_clipboard(monkeypatch, cb)

    ctrl_entered = []

    class FakeKb:
        def pressed(self, k):
            ctrl_entered.append(k)

            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            raise AssertionError("tap must not be called")

    monkeypatch.setattr(vt.keyboard, "Controller", FakeKb)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)

    def should_cont():
        cb.external_copy("User copied during UIA check")
        return True

    res = vt.paste("Fictional dictation.", should_continue=should_cont)
    assert ctrl_entered == [], "Must not press Ctrl when competing copy arrived during should_continue()"
    assert cb.data.get(13) == "User copied during UIA check"
    assert res == "clipboard_unchanged"


def test_c3_paste_input_error_restores_clipboard_without_repeating(monkeypatch):
    cb = FakeClipboard({13: "Original"})
    wire_fake_clipboard(monkeypatch, cb)

    attempts = []

    class FailingKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            attempts.append(k)
            raise RuntimeError("SendInput failed mid-paste")

    monkeypatch.setattr(vt.keyboard, "Controller", FailingKb)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)

    res = vt.paste("Fictional dictation.")
    assert attempts == ["v"]
    assert cb.data.get(13) == "Original"
    assert res != True  # noqa: E712


def test_c3_paste_competing_copy_before_restore_is_preserved(monkeypatch):
    cb = FakeClipboard({13: "Original"})
    wire_fake_clipboard(monkeypatch, cb)

    class FakeKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            pass

    monkeypatch.setattr(vt.keyboard, "Controller", FakeKb)
    monkeypatch.setattr(vt.time, "sleep", lambda s: cb.external_copy("New user copy"))

    vt.paste("Fictional dictation.")
    assert cb.data.get(13) == "New user copy"


def test_b4_selected_text_rejects_competing_pid_and_allows_same_pid_multiformat(monkeypatch):
    # Case 1: Unresponsive editor (pid=100) + competing app (pid=999) copies -> return "" and keep competing copy.
    cb = FakeClipboard({13: "Original"}, owner_pid=100)
    wire_fake_clipboard(monkeypatch, cb)

    class UnresponsiveKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            cb.external_copy("Unrelated background copy", pid=999)

    monkeypatch.setattr(commands.keyboard, "Controller", UnresponsiveKb)
    monkeypatch.setattr(commands.time, "sleep", lambda s: None)
    got = commands.selected_text(cb.open, vt.save_clipboard, vt.restore_clipboard, target_pid=100)
    assert got == ""
    assert cb.data.get(13) == "Unrelated background copy"

    # Case 2: Multi-format editor (same pid=100) writes second format during 0.03s settle -> accepted and restored.
    cb2 = FakeClipboard({13: "Original"}, owner_pid=100)
    wire_fake_clipboard(monkeypatch, cb2)

    class MultiFormatKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            cb2.external_copy("Selected word", pid=100)

    monkeypatch.setattr(commands.keyboard, "Controller", MultiFormatKb)
    sleeps = {"n": 0}

    def settle_sleep(s):
        sleeps["n"] += 1
        if sleeps["n"] == 2:
            # Same-PID secondary format added during 0.03s settle:
            cb2.open()
            cb2.set_data(0xC055, b"<html>Selected word</html>")
            cb2.close()

    monkeypatch.setattr(commands.time, "sleep", settle_sleep)
    got2 = commands.selected_text(cb2.open, vt.save_clipboard, vt.restore_clipboard, target_pid=100)
    assert got2 == "Selected word"
    assert cb2.data == {13: "Original"}

    # Case 3: open_clipboard fails after sequence bump -> copy_seq is None -> never overwrites clipboard!
    cb3 = FakeClipboard({13: "Original"}, owner_pid=100)
    wire_fake_clipboard(monkeypatch, cb3)

    class FailOpenKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            cb3.external_copy("Other copy", pid=999)
            cb3.open_errors = [OSError("clipboard busy")]

    monkeypatch.setattr(commands.keyboard, "Controller", FailOpenKb)
    with pytest.raises(OSError):
        commands.selected_text(cb3.open, vt.save_clipboard, vt.restore_clipboard, target_pid=100)
    assert cb3.data == {13: "Other copy"}

    # Case 4: Unresponsive editor (pid=100) + single ownerless copy (owner_pid=0, stable sequence) -> refuse & keep copy!
    cb4 = FakeClipboard({13: "Original"}, owner_pid=100)
    wire_fake_clipboard(monkeypatch, cb4)

    class OwnerlessCopyKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            cb4.external_copy("Ownerless copy", pid=0)

    monkeypatch.setattr(commands.keyboard, "Controller", OwnerlessCopyKb)
    monkeypatch.setattr(commands.time, "sleep", lambda s: None)
    got4 = commands.selected_text(cb4.open, vt.save_clipboard, vt.restore_clipboard, target_pid=100)
    assert got4 == ""
    assert cb4.data == {13: "Ownerless copy"}, "Must never overwrite an unverified ownerless copy"

    # Case 5: Unknown target_pid == 0 -> refuse immediately without sending Ctrl+C or modifying clipboard.
    cb5 = FakeClipboard({13: "Original"}, owner_pid=0)
    wire_fake_clipboard(monkeypatch, cb5)
    monkeypatch.setattr(commands.win32gui, "GetForegroundWindow", lambda: 0)
    assert commands.selected_text(cb5.open, vt.save_clipboard, vt.restore_clipboard, target_pid=0) == ""
    assert cb5.empty_calls == 0


def test_c3_step_aside_waits_for_pending_restore_and_warns_if_blocked(monkeypatch):
    tool = make_tool(monkeypatch)
    notices = []
    monkeypatch.setattr(vt, "notice", lambda text: notices.append(text))
    monkeypatch.setattr(tool, "_quit", lambda: None)

    ev = threading.Event()
    with vt.paste.__dict__.setdefault("_pending_lock", threading.Lock()):
        vt.paste.__dict__.setdefault("_pending_events", {})[b"tok"] = ev
    threading.Timer(0.05, lambda: (vt.paste.__dict__["_pending_events"].pop(b"tok", None), ev.set())).start()

    tool._step_aside()
    assert notices == [vt.DAILY_STARTED_TEXT]

    # Now simulate a restore that remains blocked past timeout:
    notices.clear()
    blocked_ev = threading.Event()
    with vt.paste.__dict__["_pending_lock"]:
        vt.paste.__dict__["_pending_events"][b"stuck"] = blocked_ev
    monkeypatch.setattr(vt, "wait_pending_restores", lambda timeout=2.5, consume_failures=False: False)
    tool._step_aside()
    assert notices and "could not put your earlier clipboard back" in notices[0]


def test_c3_quit_waits_for_pending_restore_and_warns_when_unrestored(monkeypatch):
    tool = make_tool(monkeypatch)
    destroyed = []
    notices = []
    monkeypatch.setattr(vt, "notice", lambda text: notices.append(text))
    tool.light.window = SimpleNamespace(destroy=lambda: destroyed.append("window"))
    tool.light.root = SimpleNamespace(destroy=lambda: destroyed.append("root"))

    ev = threading.Event()
    finished = []
    with vt.paste.__dict__.setdefault("_pending_lock", threading.Lock()):
        vt.paste.__dict__.setdefault("_pending_events", {})[b"quit-tok"] = ev

    def finish_restore():
        finished.append("restored")
        with vt.paste.__dict__["_pending_lock"]:
            vt.paste.__dict__["_pending_events"].pop(b"quit-tok", None)
        ev.set()

    threading.Timer(0.05, finish_restore).start()
    tool._quit()
    assert finished == ["restored"]
    assert destroyed == ["window", "root"]
    assert notices == []

    # When restoration had already failed before quit -> quit must warn truthfully:
    tool2 = make_tool(monkeypatch)
    tool2.light.window = SimpleNamespace(destroy=lambda: None)
    tool2.light.root = SimpleNamespace(destroy=lambda: None)
    with vt.paste.__dict__["_pending_lock"]:
        vt.paste.__dict__.setdefault("_failed_restores", {})[b"failed-tok"] = "locked"
    tool2._quit()
    assert notices and "could not put your earlier clipboard back" in notices[0]
    assert vt.paste.__dict__["_failed_restores"] == {}


# ==============================================================================
# Finding C4 & B5: Actual chirpy.iss checks & REAL uninstall.ps1 subprocess tests
# ==============================================================================

def _parse_ps_string_array(text: str, var_name: str):
    m = re.search(rf"\${re.escape(var_name)}\s*=\s*@\((.*?)\)", text, re.S)
    assert m, f"${var_name} not found in uninstall.ps1"
    return re.findall(r"'([^']+)'", m.group(1))


def _run_real_uninstall_ps1(
    tmp_path: Path,
    app_dir: Path,
    temp_dir: Path,
    appdata_dir: Path,
    *,
    locked_rel_paths=(),
    shortcut_target: str = "",
    run_entry: str = "",
):
    """Execute the ACTUAL shipping chirpy/installer/uninstall.ps1 in an isolated PowerShell subprocess.

    Host cmdlets touching processes, Start Menu COM, and HKCU Run registry are shadowed by
    session-local mock functions inside the child PowerShell harness, and $env:TEMP/$env:APPDATA
    are confined to tmp_path.
    """
    appdata_dir.mkdir(parents=True, exist_ok=True)
    if shortcut_target:
        sc_path = appdata_dir / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Chirpy.lnk"
        sc_path.parent.mkdir(parents=True, exist_ok=True)
        sc_path.write_text("fake-lnk", encoding="utf-8")

    state_file = tmp_path / "ps_mock_state.json"
    driver = tmp_path / "run_uninstall_isolated.ps1"
    ps_script = app_dir / "uninstall.ps1"
    locked_ps = ", ".join("'" + str(app_dir / p).replace("'", "''") + "'" for p in locked_rel_paths)

    driver.write_text(
        f"""
$ErrorActionPreference = 'Stop'
$env:TEMP = '{str(temp_dir).replace("'", "''")}'
$env:TMP = '{str(temp_dir).replace("'", "''")}'
$env:APPDATA = '{str(appdata_dir).replace("'", "''")}'

$global:MockState = [ordered]@{{
    stopped_pids = @()
    removed_run = $false
}}

function Get-CimInstance {{
    param($ClassName)
    $all = @([PSCustomObject]@{{
        Name = 'pythonw.exe'
        ProcessId = 999999
        ExecutablePath = '{str(app_dir / "python" / "pythonw.exe").replace("'", "''")}'
        CommandLine = '"{str(app_dir / "python" / "pythonw.exe").replace("'", "''")}" -s -E "{str(app_dir / "voicetool.py").replace("'", "''")}"'
        CreationDate = '20261214100000'
    }})
    return @($all | Where-Object {{ $_.ProcessId -notin $global:MockState.stopped_pids }})
}}
function Stop-Process {{
    param($Id, [switch]$Force, $ErrorAction)
    $global:MockState.stopped_pids += $Id
}}
function Start-Sleep {{
    param([int]$Seconds = 0, [int]$Milliseconds = 0)
}}
function Get-ItemProperty {{
    param($Path, $Name, $ErrorAction)
    if ('{run_entry.replace("'", "''")}') {{
        return [PSCustomObject]@{{ Chirpy = '{run_entry.replace("'", "''")}' }}
    }}
    return $null
}}
function Remove-ItemProperty {{
    param($Path, $Name)
    $global:MockState.removed_run = $true
}}
function New-Object {{
    [CmdletBinding(DefaultParameterSetName='Net')]
    param(
        [Parameter(ParameterSetName='Net', Position=0, Mandatory=$true)][string]$TypeName,
        [Parameter(ParameterSetName='Net', Position=1)][Object[]]$ArgumentList,
        [Parameter(ParameterSetName='Com', Mandatory=$true)][string]$ComObject
    )
    if ($PSCmdlet.ParameterSetName -eq 'Com') {{
        if ($ComObject -eq 'WScript.Shell') {{
            return [PSCustomObject]@{{}} | Add-Member -MemberType ScriptMethod -Name CreateShortcut -PassThru -Value {{
                param($p)
                return [PSCustomObject]@{{
                    WorkingDirectory = ''
                    TargetPath = '{shortcut_target.replace("'", "''")}'
                }}
            }}
        }}
        return Microsoft.PowerShell.Utility\\New-Object -ComObject $ComObject
    }}
    if ($PSBoundParameters.ContainsKey('ArgumentList')) {{
        return Microsoft.PowerShell.Utility\\New-Object -TypeName $TypeName -ArgumentList $ArgumentList
    }}
    return Microsoft.PowerShell.Utility\\New-Object -TypeName $TypeName
}}

$lockedHandles = @()
foreach ($lp in @({locked_ps})) {{
    if (Test-Path -LiteralPath $lp) {{
        if ([IO.Path]::GetFileName($lp) -ieq 'uninstall.ps1') {{
            $lockedHandles += [IO.File]::Open($lp, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
        }} else {{
            $lockedHandles += [IO.File]::Open($lp, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
        }}
    }}
}}

$exitCode = 0
try {{
    & '{str(ps_script).replace("'", "''")}' -Yes
    $exitCode = $LASTEXITCODE
}} finally {{
    foreach ($h in $lockedHandles) {{ $h.Dispose() }}
    $global:MockState | ConvertTo-Json | Set-Content -LiteralPath '{str(state_file).replace("'", "''")}' -Encoding UTF8
}}
exit $exitCode
""",
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(driver)],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
    )
    mock_state = json.loads(state_file.read_text(encoding="utf-8-sig")) if state_file.is_file() else {}
    return proc.returncode, proc.stdout + "\n" + proc.stderr, mock_state


def test_c4_iss_and_uninstall_ps1_meet_strict_inventory_and_redirect_rules():
    iss_text = ISS_PATH.read_text(encoding="utf-8")
    ps_text = UNINSTALL_PS1_PATH.read_text(encoding="utf-8")

    # chirpy.iss checks:
    assert "UninstallLogMode=overwrite" in iss_text.split("[Files]")[0], (
        "Upgrading 1.1.0 -> 1.1.1 must overwrite old unins000.dat rather than inheriting old [UninstallDelete] rules"
    )
    assert "[UninstallDelete]" not in iss_text, "Broad [UninstallDelete] folders/wildcards must be removed"
    readme_path = BASE_DIR / "README.md"
    if readme_path.is_file():
        assert "before copying the rest" not in readme_path.read_text(encoding="utf-8")
    assert "filesandordirs" not in iss_text
    assert "DelTree(" not in iss_text
    assert "DeleteMatching(" not in iss_text
    assert "config.backup*" not in iss_text
    assert "voicetool.log*" not in iss_text
    assert "IsNotReparsePoint(Dir)" in iss_text
    assert "IsNotReparsePoint(FullPath)" in iss_text
    assert "CleanOwnedSounds" in iss_text and "IsOwnedSoundFile" in iss_text
    assert "CleanOwnedPycache" in iss_text and "IsOwnedPycacheFile" in iss_text
    assert "if not RegDeleteValue(HKCU, RunKey, 'Chirpy')" in iss_text
    assert 'Type: files; Name: "{app}\\.chirpy-owned.tsv"' in iss_text
    assert "chirpy-owned.tsv" not in iss_text.split("[InstallDelete]")[0]

    # uninstall.ps1 checks:
    assert "-Recurse" not in ps_text
    assert "config.backup" not in ps_text
    assert "recordings" not in ps_text
    assert "$name.Length -lt ($prefix.Length + 14)" in ps_text, "Must guard short .tmp filenames like words.txt.tmp"
    assert "$name.Length -lt ($prefix.Length + $ext.Length + 15)" in ps_text
    assert "Test-NotReparsePoint $modelsInfo" in ps_text, "Must check models dir before descending"
    assert "Get-ChildItem" in ps_text
    assert "$ownedPycKeys.Contains($prefix)" in ps_text, "Must not strip __pycache__ from pyc key lookup"
    assert "-like \"*$dir\\*\"" not in ps_text and "-like '*$dir\\*'" not in ps_text

    # Every pinned package in requirements-friend.txt must be represented in uninstall.ps1's dist-info prefixes:
    reqs = [line.split("==")[0].strip().lower() for line in REQS_PATH.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")]
    dist_prefixes = {p.rstrip("-").lower() for p in _parse_ps_string_array(ps_text, "ownedSitePackageDistPrefixes")}
    for pkg in reqs:
        assert pkg.replace("-", "_") in dist_prefixes or pkg in dist_prefixes, pkg


def test_c4_real_uninstall_ps1_with_manifest_pyc_junction_lock_edits_and_retry(tmp_path):
    app_dir = tmp_path / "Chirpy"
    temp_dir = tmp_path / "Temp"
    appdata_dir = tmp_path / "AppData"
    junction_target = tmp_path / "ExternalModelsTarget"
    app_dir.mkdir()
    temp_dir.mkdir()
    junction_target.mkdir()
    (junction_target / "personal-model.onnx").write_text("keep target model", encoding="utf-8")

    # Install the REAL shipping uninstall.ps1 into the isolated Chirpy fixture:
    shutil.copy2(UNINSTALL_PS1_PATH, app_dir / "uninstall.ps1")

    owned_shipped = {
        "voicetool.py": b"orig voicetool",
        "ui\\index.html": b"<html>orig</html>",
        "ui\\pc_overrides.js": b"// edited by user",  # differs from manifest hash -> must survive!
        "python\\pythonw.exe": b"exe",
        "python\\Lib\\site-packages\\sounddevice.py": b"sd",
        "python\\Lib\\site-packages\\pkg\\mod.py": b"mod",
    }
    manifest_lines = []
    for rel, content in owned_shipped.items():
        p = app_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
        expected = b"// original" if rel == "ui\\pc_overrides.js" else content
        manifest_lines.append(f"{rel.replace(chr(92), '/')}\t{hashlib.sha256(expected).hexdigest()}\n")
    manifest_lines.append(
        f"models/parakeet-tdt-0.6b-v2/config.json\t{hashlib.sha256(b'{}').hexdigest()}\n"
    )
    (app_dir / ".chirpy-owned.tsv").write_text("".join(manifest_lines), encoding="utf-8")

    # Owned .pyc files (both top-level site-packages and nested pkg, plus root app __pycache__) + runtime data:
    for rel in (
        "history.jsonl", "config.json", "words.txt", "voicetool.log",
        "config.damaged-20261214-091500.json", "words.txt.1234-abcdef01.tmp",
        "__pycache__\\voicetool.cpython-313.pyc",
        "python\\Lib\\site-packages\\__pycache__\\sounddevice.cpython-313.pyc",
        "python\\Lib\\site-packages\\pkg\\__pycache__\\mod.cpython-313.pyc",
        "Uninstall Chirpy.cmd", ".voicetool-light-from-daily",
    ):
        p = app_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("data", encoding="utf-8")

    # Real NTFS junction on models pointing outside Chirpy -> must NOT traverse or delete target!
    mk = subprocess.run(["cmd", "/c", "mklink", "/J", str(app_dir / "models"), str(junction_target)], capture_output=True, text=True)
    assert mk.returncode == 0, mk.stdout + mk.stderr

    # Unrelated / user-added / invalid-temp / unowned .pyc files that MUST survive:
    unrelated = [
        "words.txt.tmp",
        "config.backup-notes.txt",
        "recordings\\personal.wav",
        "ui\\custom-theme.css",
        "__pycache__\\custom_script.cpython-313.pyc",
        "python\\runtime-note.txt",
        "python\\Lib\\notes.txt",
        "python\\Lib\\__pycache__\\custom.cpython-313.pyc",
        "python\\Lib\\site-packages\\custom_note.txt",
        "my-personal-notes.txt",
    ]
    for rel in unrelated:
        p = app_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("keep", encoding="utf-8")

    sounds = temp_dir / "voicetool-light-sounds"
    sounds.mkdir()
    (sounds / "880-60_1320-60_v12.wav").write_text("wav", encoding="utf-8")
    (sounds / "personal-sound.wav").write_text("keep", encoding="utf-8")

    # Pass 1: real OS file lock on history.jsonl + real junction on models -> exits 1, preserves recovery!
    rc, out, mock_state = _run_real_uninstall_ps1(
        tmp_path,
        app_dir,
        temp_dir,
        appdata_dir,
        locked_rel_paths=("history.jsonl",),
        shortcut_target=str(app_dir / "python" / "pythonw.exe"),
        run_entry=f'"{app_dir / "python" / "pythonw.exe"}" "{app_dir / "voicetool.py"}"',
    )
    assert rc == 1, out
    assert "history.jsonl" in out and "models" in out
    assert 999999 in mock_state.get("stopped_pids", [])
    assert mock_state.get("removed_run") is True
    assert not (appdata_dir / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Chirpy.lnk").exists()
    assert (app_dir / "history.jsonl").exists()
    assert (app_dir / ".voicetool-light-from-daily").exists()
    assert (app_dir / "uninstall.ps1").exists()
    assert (app_dir / ".chirpy-owned.tsv").exists()
    # Owned .pyc files inside python/ AND root must already be removed on Pass 1!
    assert not (app_dir / "python\\Lib\\site-packages\\__pycache__\\sounddevice.cpython-313.pyc").exists()
    assert not (app_dir / "python\\Lib\\site-packages\\pkg\\__pycache__\\mod.cpython-313.pyc").exists()
    assert not (app_dir / "__pycache__\\voicetool.cpython-313.pyc").exists()
    # Junction target & edited/unrelated/temp-personal files preserved!
    assert (junction_target / "personal-model.onnx").exists()
    assert (app_dir / "ui\\pc_overrides.js").exists()
    assert not (sounds / "880-60_1320-60_v12.wav").exists()
    assert (sounds / "personal-sound.wav").exists()
    for rel in unrelated:
        assert (app_dir / rel).exists(), f"{rel} must survive"

    # Replace junction with a normal empty/model dir for Pass 2 retry recovery test:
    subprocess.run(["cmd", "/c", "rmdir", str(app_dir / "models")], check=True)
    (app_dir / "models\\parakeet-tdt-0.6b-v2").mkdir(parents=True)
    (app_dir / "models\\parakeet-tdt-0.6b-v2\\config.json").write_text("{}", encoding="utf-8")

    # Pass 2: unlocked retry finishes cleanup and removes self-files while keeping edited & unrelated files!
    rc2, out2, _ = _run_real_uninstall_ps1(tmp_path, app_dir, temp_dir, appdata_dir)
    assert rc2 == 0, out2
    assert not (app_dir / "history.jsonl").exists()
    assert not (app_dir / "python\\pythonw.exe").exists()
    assert not (app_dir / "models\\parakeet-tdt-0.6b-v2\\config.json").exists()
    assert not (app_dir / ".voicetool-light-from-daily").exists()
    assert not (app_dir / "uninstall.ps1").exists()
    assert (app_dir / "ui\\pc_overrides.js").exists()
    for rel in unrelated:
        assert (app_dir / rel).exists(), f"{rel} must survive recovery"


@pytest.mark.parametrize("manifest_mode", ["missing", "damaged", "partial"])
def test_c4_real_uninstall_ps1_preserves_unverified_runtime_subfolders_on_missing_damaged_or_partial_manifest(
    tmp_path, manifest_mode
):
    app_dir = tmp_path / f"Chirpy_{manifest_mode}"
    temp_dir = tmp_path / "Temp"
    appdata_dir = tmp_path / "AppData"
    app_dir.mkdir()
    temp_dir.mkdir()
    shutil.copy2(UNINSTALL_PS1_PATH, app_dir / "uninstall.ps1")
    (app_dir / ".voicetool-light-from-daily").write_text("1.1.0", encoding="utf-8")

    owned_files = {
        "python\\pythonw.exe": b"exe",
        "python\\Lib\\site-packages\\sounddevice.py": b"sd",
    }
    for rel, content in owned_files.items():
        p = app_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
    owned_pyc = app_dir / "python\\Lib\\site-packages\\__pycache__\\sounddevice.cpython-313.pyc"
    owned_pyc.parent.mkdir(parents=True, exist_ok=True)
    owned_pyc.write_bytes(b"pyc")

    if manifest_mode == "damaged":
        (app_dir / ".chirpy-owned.tsv").write_text("CORRUPT LINE WITHOUT HASH\n", encoding="utf-8")
    elif manifest_mode == "partial":
        # Lists ONLY pythonw.exe (not sounddevice.py or anything else!)
        sha = hashlib.sha256(b"exe").hexdigest()
        (app_dir / ".chirpy-owned.tsv").write_text(f"python/pythonw.exe\t{sha}\n", encoding="utf-8")

    must_survive = [
        "python\\runtime-note.txt",
        "python\\Lib\\notes.txt",
        "python\\Lib\\personal_pkg\\secret.txt",
        "python\\Lib\\custom_mod\\__pycache__\\personal.cpython-313.pyc",
        "python\\tcl\\notes.txt",
        "python\\tcl\\tcl8.6\\init.tcl",
        "python\\DLLs\\custom.dll",
        "python\\Lib\\site-packages\\custom_note.txt",
        "python\\Lib\\site-packages\\numpy\\notes.txt",
    ]
    for rel in must_survive:
        p = app_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("personal keep", encoding="utf-8")

    rc, out, _ = _run_real_uninstall_ps1(tmp_path, app_dir, temp_dir, appdata_dir)
    assert rc == 0, out
    assert not (app_dir / "python\\pythonw.exe").exists()
    if manifest_mode in ("missing", "damaged"):
        # Fallback removes exact named top-level single-file runtime modules + matching pyc only:
        assert not (app_dir / "python\\Lib\\site-packages\\sounddevice.py").exists()
        assert not owned_pyc.exists()
    else:
        # Partial manifest must NOT delete unverified sounddevice.py omitted from inventory:
        assert (app_dir / "python\\Lib\\site-packages\\sounddevice.py").exists()
        assert owned_pyc.exists()
    for rel in must_survive:
        assert (app_dir / rel).exists(), f"{rel} MUST survive in {manifest_mode} manifest mode"


@pytest.mark.parametrize(
    "locked_final_file",
    [
        ".chirpy-owned.tsv",
        "Uninstall Chirpy.cmd",
        "uninstall.ps1",
        ".voicetool-light-from-daily",
    ],
)
def test_c4_real_uninstall_ps1_keeps_retry_usable_when_final_file_is_locked(tmp_path, locked_final_file):
    app_dir = tmp_path / "ChirpyFinalLock"
    temp_dir = tmp_path / "Temp"
    appdata_dir = tmp_path / "AppData"
    app_dir.mkdir()
    temp_dir.mkdir()
    shutil.copy2(UNINSTALL_PS1_PATH, app_dir / "uninstall.ps1")
    (app_dir / ".voicetool-light-from-daily").write_text("1.1.0", encoding="utf-8")
    (app_dir / "Uninstall Chirpy.cmd").write_text("@echo off\r\n", encoding="utf-8")
    exe_sha = hashlib.sha256(b"exe").hexdigest()
    (app_dir / ".chirpy-owned.tsv").write_text(f"python/pythonw.exe\t{exe_sha}\n", encoding="utf-8")
    (app_dir / "python").mkdir()
    (app_dir / "python\\pythonw.exe").write_bytes(b"exe")
    (app_dir / "my-personal-notes.txt").write_text("keep", encoding="utf-8")

    # Pass 1: lock one of the final files -> exits 1, MUST keep uninstall.ps1 + marker intact for retry!
    rc1, out1, _ = _run_real_uninstall_ps1(
        tmp_path, app_dir, temp_dir, appdata_dir, locked_rel_paths=(locked_final_file,)
    )
    assert rc1 == 1, out1
    assert locked_final_file in out1
    assert "run uninstall.ps1 again" in out1
    assert (app_dir / locked_final_file).exists()
    assert (app_dir / "uninstall.ps1").exists(), "Retry script must stay available on final cleanup failure"
    assert (app_dir / ".voicetool-light-from-daily").exists(), "Positive marker must stay available for retry"
    assert (app_dir / "my-personal-notes.txt").exists()

    # Pass 2: retry after unlocking succeeds and cleans up final Chirpy files while preserving unrelated file!
    rc2, out2, _ = _run_real_uninstall_ps1(tmp_path, app_dir, temp_dir, appdata_dir)
    assert rc2 == 0, out2
    for self_file in (".chirpy-owned.tsv", "Uninstall Chirpy.cmd", "uninstall.ps1", ".voicetool-light-from-daily"):
        assert not (app_dir / self_file).exists(), f"{self_file} should be cleaned on retry"
    assert (app_dir / "my-personal-notes.txt").exists()


def test_win11_close_clipboard_seq_bump_pastes_restores_and_aborts_on_compete(monkeypatch, caplog):
    # Case 1: Windows 11 CloseClipboard() commits formats and bumps GetClipboardSequenceNumber().
    # Ordinary paste must still send Ctrl+V, restore the user's prior clipboard, and leave no temporary text behind.
    cb = FakeClipboard({13: "User prior clip"}, bump_on_close=True)
    wire_fake_clipboard(monkeypatch, cb)
    tapped = []

    class FakeKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            tapped.append(k)

    real_sleep = time.sleep
    monkeypatch.setattr(vt.keyboard, "Controller", FakeKb)
    monkeypatch.setattr(vt, "RESTORE_RETRY_DELAYS", (0.005, 0.005))
    monkeypatch.setattr(vt.time, "sleep", lambda s: real_sleep(0.001) if s < 0.1 else None)

    res = vt.paste("Ordinary dictation.")
    assert res is True
    assert tapped == ["v"]
    assert cb.data == {13: "User prior clip"}

    # Case 2: Under bump_on_close=True, partial restore retry must still recognize our partial_ours after CloseClipboard().
    cb_retry = FakeClipboard({13: "Orig", 0xC099: b"aux"}, bump_on_close=True)
    wire_fake_clipboard(monkeypatch, cb_retry)
    tapped_retry = []

    class RetryKb(FakeKb):
        def tap(self, k):
            tapped_retry.append(k)
            cb_retry.fail_formats_on_set = {0xC099}

    monkeypatch.setattr(vt.keyboard, "Controller", RetryKb)
    warnings = []
    res_retry = vt.paste("Retry dictation.", on_restore_failed=lambda r: warnings.append(r))
    # Even if fail_formats_on_set clears before the 2nd retry delay, retry must succeed when partial_ours matched post-close seq!
    cb_retry.fail_formats_on_set.clear()
    assert res_retry == "restore_pending"
    assert tapped_retry == ["v"]
    assert vt.wait_pending_restores(timeout=1.0) is True
    assert warnings == []
    assert cb_retry.data == {13: "Orig", 0xC099: b"aux"}

    # Case 3: A competing external copy landing INSIDE CloseClipboard() MUST still abort Ctrl+V, log a warning,
    # preserve the competing copy, and never overwrite it.
    cb_compete = FakeClipboard({13: "User prior clip"}, bump_on_close=True)
    wire_fake_clipboard(monkeypatch, cb_compete)
    tapped_compete = []

    class CompeteKb(FakeKb):
        def tap(self, k):
            tapped_compete.append(k)

    monkeypatch.setattr(vt.keyboard, "Controller", CompeteKb)
    cb_compete.on_close = lambda: cb_compete.external_copy("Competed during CloseClipboard", pid=999)
    monkeypatch.setattr(vt.log, "disabled", False)
    with caplog.at_level("WARNING", logger=vt.log.name):
        res_compete = vt.paste("Should abort cleanly.")
    assert res_compete == "clipboard_unchanged"
    assert tapped_compete == []
    assert cb_compete.data == {13: "Competed during CloseClipboard"}
    assert any("paste aborted" in rec.getMessage().lower() for rec in caplog.records)


def test_unicode_fallback_sends_single_char_per_sendinput_with_interkey_delay(monkeypatch):
    # CF_HDROP triggers Unicode fallback typing without touching the clipboard.
    cb = FakeClipboard({15: ("C:\\fake\\file.txt",)})
    wire_fake_clipboard(monkeypatch, cb)
    tool = make_tool(monkeypatch)
    probes = []
    editor = {
        "hwnd": 10,
        "app_path": "C:\\Program Files\\WindowsApps\\Microsoft.WindowsNotepad\\Notepad.exe",
        "title": "Untitled - Notepad",
        "focus": 20,
        "pid": 100,
        "probe": {
            "field_id": ("uia", "TextBox"),
            "selection_state": ("none", "0:0:start"),
            "is_password": False,
            "is_read_only": False,
        },
    }
    _wire_window_probe_env(monkeypatch, lambda: editor, probes)
    # Case 2: Updating probe simulates real cursor advancing as each character lands.
    def advance_caret(chunk, so_far):
        editor["probe"]["selection_state"] = ("none", f"{len(so_far)}:{hashlib.sha256(so_far.encode()).hexdigest()[:8]}")

    si = wire_fake_send_input(monkeypatch, on_batch=advance_caret)
    sleeps = []
    monkeypatch.setattr(vt.time, "sleep", lambda s: sleeps.append(s))

    sample = "Today, hello world!\nEmoji 🚀 end"
    dest = tool._front_window()
    ok, card_info = tool._deliver_now_result(sample, 10, "dictation", dest=dest)
    assert ok is True and card_info is None
    assert si.text() == sample
    assert len(si.calls) == len(sample), "Must emit one character per SendInput call instead of 32-event chunk dumps"
    assert max(si.calls) <= 4
    # First 6 BMP characters ("Today,") must use 2 events (down + up) per SendInput call:
    assert si.calls[:6] == [2, 2, 2, 2, 2, 2]
    assert len(sleeps) >= len(sample) - 1
    assert all(s > 0 for s in sleeps)
    assert cb.empty_calls == 0


# ==============================================================================
# Final Review Fixes (Findings 1-7 on 66c1115d)
# ==============================================================================

def test_final_1_partial_restore_and_rollback_preserve_racing_copy(monkeypatch):
    class FakeKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(self_ctx):
                    return self_ctx

                def __exit__(self_ctx, *exc):
                    return False

            return _Ctx()

        def tap(self, k):
            pass

    real_sleep = time.sleep
    monkeypatch.setattr(vt, "RESTORE_RETRY_DELAYS", (0.005, 0.005))
    monkeypatch.setattr(vt.time, "sleep", lambda s: real_sleep(0.001) if s < 0.1 else None)

    # Case A: Partial format failure -> on_close races a new multi-format user copy BEFORE seq is sampled!
    cb = FakeClipboard({13: "Original", 0xC099: b"aux"}, bump_on_close=True)
    wire_fake_clipboard(monkeypatch, cb)
    tapped = []

    class PartialRaceKb(FakeKb):
        def tap(self, k):
            tapped.append(k)
            cb.fail_formats_on_set = {0xC099}
            cb.on_close = lambda: cb.external_copy("Raced after partial close", pid=999)

    monkeypatch.setattr(vt.keyboard, "Controller", PartialRaceKb)
    warnings = []
    res = vt.paste("Dictation", on_restore_failed=lambda r: warnings.append(r))
    # Clear fail_formats_on_set: if retry blindly trusted sequence number alone it would wipe "Raced after partial close"!
    cb.fail_formats_on_set.clear()
    cb.data[0xC088] = b"keep-extra"
    assert vt.wait_pending_restores(timeout=1.0) is True
    assert tapped == ["v"]
    assert warnings == []
    assert cb.data.get(13) == "Raced after partial close"
    assert cb.data.get(0xC088) == b"keep-extra"

    # Case B: Initial clipboard setup fails partway + on_close races competing copy during rollback!
    cb_roll = FakeClipboard({13: "Orig", 0xC099: b"aux"}, bump_on_close=True)
    wire_fake_clipboard(monkeypatch, cb_roll)
    tapped_roll = []

    class RollKb(FakeKb):
        def tap(self, k):
            tapped_roll.append(k)

    monkeypatch.setattr(vt.keyboard, "Controller", RollKb)
    cb_roll.fail_formats_on_set = {13}  # First attempt (setup SetClipboardText OR rollback) fails on 13; restore writes 0xC099? Fail both!
    orig_set = cb_roll.set_data

    def fail_setup_then_partial_rollback(fmt, val):
        if fmt == 13 and val == "Dictation":
            cb_roll.fail_formats_on_set = {0xC099}
            cb_roll.on_close = lambda: cb_roll.external_copy("Racing during rollback close", pid=999)
            raise OSError("setup write failed")
        return orig_set(fmt, val)

    monkeypatch.setattr(cb_roll, "set_data", fail_setup_then_partial_rollback)
    res_roll = vt.paste("Dictation")
    cb_roll.fail_formats_on_set.clear()
    assert res_roll != True  # noqa: E712
    assert tapped_roll == []
    assert vt.wait_pending_restores(timeout=1.0) is True
    assert cb_roll.data.get(13) == "Racing during rollback close"

    # Case C: Setup rollback raises inside restore_open() leaving unprovable ownership -> never reports restored!
    vt.clear_pending_restore_state()
    cb_err = FakeClipboard({13: "Unknown", 0xC099: b"aux"})
    wire_fake_clipboard(monkeypatch, cb_err)
    orig_set2 = cb_err.set_data

    def fail_setup_and_owner_mark(fmt, val):
        if fmt == 13 and val == "Dictation":
            raise OSError("setup fail")
        if fmt == vt._cf_paste_owner and cb_err.empty_calls >= 2:
            raise OSError("cannot mark owner")
        return orig_set2(fmt, val)

    monkeypatch.setattr(cb_err, "set_data", fail_setup_and_owner_mark)
    cb_err.fail_formats_on_set = {0xC099}
    warnings_err = []
    res_err = vt.paste("Dictation", on_restore_failed=lambda r: warnings_err.append(r))
    assert res_err != True  # noqa: E712
    assert vt.wait_pending_restores(timeout=1.0) is False
    assert warnings_err, "Unprovable rollback ownership must warn rather than claim success"


def test_final_2_exact_selection_caret_utf16_and_readonly_teach(monkeypatch):
    # Case A: Native Win32 Edit UTF-16 emoji offset, collapsed caret motion, WM_GETTEXT failure -> unreadable, ES_READONLY
    # "Hi " (3) + "🚀" (2 UTF-16 units) + " " (1) = offset 6..9 -> "cat"
    state = {"start": 6, "end": 9, "text": "Hi 🚀 cat dog", "fail_text": False, "style": 0}

    class FakeUser32:
        def GetClassNameW(self, hwnd, buf, n):
            buf.value = "Edit"
            return 4

        def GetWindowLongW(self, hwnd, idx):
            return state["style"]

        def SendMessageTimeoutW(self, hwnd, msg, wp, lp, flags, timeout, res):
            raw_u16 = state["text"].encode("utf-16-le")
            u16_len = len(raw_u16) // 2
            if msg == commands._EM_GETSEL:
                ctypes.cast(wp, ctypes.POINTER(ctypes.c_ulong))[0] = state["start"]
                ctypes.cast(lp, ctypes.POINTER(ctypes.c_ulong))[0] = state["end"]
                return 1
            if msg == commands._EM_GETPASSWORDCHAR:
                return 1
            if msg == commands._WM_GETTEXTLENGTH:
                ctypes.cast(res, ctypes.POINTER(ctypes.c_size_t))[0] = u16_len
                return 0 if state["fail_text"] else 1
            if msg == commands._WM_GETTEXT:
                if state["fail_text"]:
                    return 0
                addr = lp.value if hasattr(lp, "value") else lp
                units = [int.from_bytes(raw_u16[i:i + 2], "little") for i in range(0, len(raw_u16), 2)] + [0]
                buf_arr = (ctypes.c_uint16 * len(units)).from_address(addr)
                for i, u in enumerate(units):
                    buf_arr[i] = u
                return 1
            return 0

    monkeypatch.setattr(ctypes.windll, "user32", FakeUser32())
    snap_cat = commands._native_edit_snapshot(123)
    # "Hi " (3) + "🚀" (2 UTF-16 units) = offset 5..8 -> exact "cat"!
    assert snap_cat["selection_probe_id"] == commands.selection_identity("cat")

    # Collapsed caret movement must change selection_state!
    state["start"] = state["end"] = 5
    snap_caret1 = commands._native_edit_snapshot(123)
    state["start"] = state["end"] = 9
    snap_caret2 = commands._native_edit_snapshot(123)
    assert snap_caret1["selection_state"][0] == "none"
    assert snap_caret1["selection_state"] != snap_caret2["selection_state"]

    # Read failure must return ("unreadable", None), never "span:lo:hi"!
    state["start"], state["end"] = 6, 9
    state["fail_text"] = True
    snap_fail = commands._native_edit_snapshot(123)
    assert snap_fail["selection_state"] == ("unreadable", None)

    # Read-only field must fail editable target check!
    state["fail_text"] = False
    state["style"] = 0x0800  # ES_READONLY
    snap_ro = commands._native_edit_snapshot(123)
    assert snap_ro["is_read_only"] is True
    tool = make_tool(monkeypatch)
    assert tool._field_problem(snap_ro, snap_ro) is not None

    # Case B: Chrome/UIA _query_uia_focus_direct distinguishes equal words at different positions,
    # detects suffix changes >12k chars, and preserves collapsed caret position!
    long_prefix = "a" * 12005
    doc_state = {"text": "hello middle hello", "sel_start": 0, "sel_end": 5, "read_only": False}

    class FakeTextRange:
        def __init__(self, s, e):
            self.s, self.e = s, e

        def clone(self):
            return FakeTextRange(self.s, self.e)

        def compare_endpoints(self, src_end, target, target_end):
            a = self.s if src_end == 0 else self.e
            b = target.s if target_end == 0 else target.e
            return -1 if a < b else (1 if a > b else 0)

        def move_endpoint_by_range(self, end_id, target, target_end):
            val = target.s if target_end == 0 else target.e
            if end_id == 0:
                self.s = val
            else:
                self.e = val

        def get_text(self, max_len):
            txt = doc_state["text"][self.s:self.e]
            return txt if max_len < 0 else txt[:max_len]

    snap_uia_1 = commands._query_uia_focus_from_objs(
        runtime_id=(1, 2, 3),
        is_password=False,
        is_read_only=lambda: doc_state["read_only"],
        get_doc_range=lambda: FakeTextRange(0, len(doc_state["text"])),
        get_sel_ranges=lambda: [FakeTextRange(doc_state["sel_start"], doc_state["sel_end"])],
    )
    doc_state["sel_start"], doc_state["sel_end"] = 13, 18  # Second "hello"!
    snap_uia_2 = commands._query_uia_focus_from_objs(
        runtime_id=(1, 2, 3),
        is_password=False,
        is_read_only=lambda: doc_state["read_only"],
        get_doc_range=lambda: FakeTextRange(0, len(doc_state["text"])),
        get_sel_ranges=lambda: [FakeTextRange(doc_state["sel_start"], doc_state["sel_end"])],
    )
    assert snap_uia_1["selection_state"] != snap_uia_2["selection_state"]

    # Changed suffix past 12,000 chars:
    doc_state["text"] = long_prefix + "1"
    doc_state["sel_start"], doc_state["sel_end"] = 0, len(doc_state["text"])
    snap_long1 = commands._query_uia_focus_from_objs(
        runtime_id=(1, 2, 3), is_password=False, is_read_only=lambda: False,
        get_doc_range=lambda: FakeTextRange(0, len(doc_state["text"])),
        get_sel_ranges=lambda: [FakeTextRange(doc_state["sel_start"], doc_state["sel_end"])],
    )
    doc_state["text"] = long_prefix + "2"
    doc_state["sel_end"] = len(doc_state["text"])
    snap_long2 = commands._query_uia_focus_from_objs(
        runtime_id=(1, 2, 3), is_password=False, is_read_only=lambda: False,
        get_doc_range=lambda: FakeTextRange(0, len(doc_state["text"])),
        get_sel_ranges=lambda: [FakeTextRange(doc_state["sel_start"], doc_state["sel_end"])],
    )
    assert snap_long1["selection_state"] != snap_long2["selection_state"]

    # Collapsed caret position in UIA:
    doc_state["text"] = "hello middle hello"
    snap_c1 = commands._query_uia_focus_from_objs(
        runtime_id=(1, 2, 3), is_password=False, is_read_only=lambda: False,
        get_doc_range=lambda: FakeTextRange(0, len(doc_state["text"])),
        get_sel_ranges=lambda: [FakeTextRange(2, 2)],
    )
    snap_c2 = commands._query_uia_focus_from_objs(
        runtime_id=(1, 2, 3), is_password=False, is_read_only=lambda: False,
        get_doc_range=lambda: FakeTextRange(0, len(doc_state["text"])),
        get_sel_ranges=lambda: [FakeTextRange(10, 10)],
    )
    assert snap_c1["selection_state"][0] == "none"
    assert snap_c1["selection_state"] != snap_c2["selection_state"]

    # Case C: Same-field selection drift DURING Teach capture -> must clear context and refuse replace!
    pasted = []
    tool2 = make_tool(monkeypatch, pasted)
    teach_state = {"step": 0}
    monkeypatch.setattr(tool2, "ui", SimpleNamespace(put=lambda fn: setattr(tool2, "_ui_cb", fn)))
    monkeypatch.setattr(vt, "bring_to_front", lambda hwnd, tries=10: True)

    def teach_front():
        teach_state["step"] += 1
        sel = ("selected", "0:4:orig") if teach_state["step"] <= 2 else ("selected", "10:14:drifted")
        return verified_win(selection_state=sel)

    monkeypatch.setattr(tool2, "_front_window", teach_front)

    def fake_capture(t):
        t.capture.context = dict(verified_win(selection_state=("selected", "10:14:drifted")), selection="word", selection_id=commands.selection_identity("word"))

    monkeypatch.setattr(tool2, "_capture", fake_capture)
    seen_teach = []
    monkeypatch.setattr(vt, "TeachWindow", lambda root, sel, tgt, cb: seen_teach.append((sel, tgt, cb)))
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)
    monkeypatch.setattr(vt.win32api, "GetAsyncKeyState", lambda vk: 0)
    t_job = vt.Trigger("teach", "alt_l", True)
    t_job.target = 10
    t_job.app = verified_win(selection_state=("selected", "0:4:orig"))
    tool2._teach(t_job)
    tool2._ui_cb()
    assert seen_teach and seen_teach[0][0] == "", "Teach must clear captured selection when selection changed across capture"


def test_final_3_reopen_revalidation_and_single_char_fallback(monkeypatch):
    # Case A: Focus changes while paste() waits on clipboard reopen -> aborts BEFORE pressing Ctrl and restores clipboard!
    cb = FakeClipboard({13: "Original"})
    wire_fake_clipboard(monkeypatch, cb)
    orig_open = cb.open
    probe_state = {"focused_a": True}
    open_calls = {"n": 0}

    def slow_open_then_drift():
        open_calls["n"] += 1
        if open_calls["n"] == 2:
            probe_state["focused_a"] = False  # Focus switched while reopening clipboard before Ctrl+V!
        return orig_open()

    monkeypatch.setattr(cb, "open", slow_open_then_drift)
    for mod in (vt.win32clipboard, commands.win32clipboard):
        monkeypatch.setattr(mod, "OpenClipboard", slow_open_then_drift)

    ctrl_entered = []

    class FakeKb:
        def pressed(self, k):
            ctrl_entered.append(k)
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()
        def tap(self, k):
            raise AssertionError("tap must not be called")

    monkeypatch.setattr(vt.keyboard, "Controller", FakeKb)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)
    res = vt.paste("Dictation", should_continue=lambda: probe_state["focused_a"])
    assert res is False
    assert ctrl_entered == [], "Must revalidate should_continue() AFTER _open_clipboard wait before Ctrl press"
    assert cb.data == {13: "Original"}

    # Case B: _send_unicode_text checks focus BEFORE EVERY CHARACTER -> switch after char 1 of "Hello" sends 0 suffix!
    cb_bmp = FakeClipboard({15: ("C:\\fake\\file.txt",)})
    wire_fake_clipboard(monkeypatch, cb_bmp)
    tool = make_tool(monkeypatch)
    browser = {
        "hwnd": 500, "app_path": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
        "title": "Workspace - Google Chrome", "focus": 505, "pid": 300,
        "probe": {"field_id": ("uia", "a"), "selection_state": ("none", "0:0:init"), "is_password": False, "is_read_only": False},
        "a": "", "b": "",
    }
    _wire_window_probe_env(monkeypatch, lambda: browser, [])

    def on_char_switch(ch, so_far):
        if browser["probe"]["field_id"] == ("uia", "a"):
            browser["a"] += ch
        else:
            browser["b"] += ch
        browser["probe"] = {"field_id": ("uia", "b"), "selection_state": ("none", "0:0:other"), "is_password": False, "is_read_only": False}

    si = wire_fake_send_input(monkeypatch, on_batch=on_char_switch)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)
    ok, _ = tool._deliver_now_result("Hello", 500, "dictation", dest=tool._front_window())
    assert ok is False
    assert si.text() == "H", "Must check focus before char 2, never waiting for chunk 16"
    assert browser["a"] == "H" and browser["b"] == ""

    # Case C: Midstream selection appearing inside same field stops immediately!
    browser2 = {
        "hwnd": 500, "app_path": "C:\\Windows\\System32\\notepad.exe",
        "title": "Untitled - Notepad", "focus": 20, "pid": 100,
        "probe": {"field_id": ("win32_edit", 20), "selection_state": ("none", "0:0:init"), "is_password": False, "is_read_only": False},
    }
    _wire_window_probe_env(monkeypatch, lambda: browser2, [])

    def on_char_select(ch, so_far):
        browser2["probe"]["selection_state"] = ("selected", "0:1:accidental")

    si2 = wire_fake_send_input(monkeypatch, on_batch=on_char_select)
    ok2, info2 = tool._deliver_now_result("Hello", 500, "dictation", dest=tool._front_window())
    assert ok2 is False and info2 is not None
    assert si2.text() == "H"


def test_final_4_save_clipboard_delayed_format_and_same_pid_compete(monkeypatch):
    # Case A: Clipboard with CF_UNICODETEXT + unreadable delayed format must return None (never discard delayed format)!
    cb = FakeClipboard({13: "Original", 0xC100: b"delayed"}, owner_pid=100)
    cb.fail_formats_on_get = {0xC100}
    wire_fake_clipboard(monkeypatch, cb)
    assert vt.save_clipboard() is None
    got = commands.selected_text(cb.open, vt.save_clipboard, vt.restore_clipboard, target_pid=100)
    assert got == "" and cb.data == {13: "Original", 0xC100: b"delayed"}

    # Case B: Two copies from SAME pid=100 during settle delay -> reject & preserve newer copy!
    cb2 = FakeClipboard({13: "Original"}, owner_pid=100)
    wire_fake_clipboard(monkeypatch, cb2)

    class TwoCopyKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()
        def tap(self, k):
            cb2.external_copy("First copy", pid=100)

    monkeypatch.setattr(commands.keyboard, "Controller", TwoCopyKb)
    sleeps = {"n": 0}
    def second_copy_sleep(s):
        sleeps["n"] += 1
        if sleeps["n"] == 2:
            cb2.external_copy("Second newer copy", pid=100)
    monkeypatch.setattr(commands.time, "sleep", second_copy_sleep)
    got2 = commands.selected_text(cb2.open, vt.save_clipboard, vt.restore_clipboard, target_pid=100)
    assert got2 == "", "Two distinct same-PID copies must abort without consuming or overwriting newer copy"
    assert cb2.data == {13: "Second newer copy"}

    # Case C: Same-PID copied text mismatches independently probed selection -> reject & preserve copy!
    cb3 = FakeClipboard({13: "Original"}, owner_pid=100)
    wire_fake_clipboard(monkeypatch, cb3)

    class WrongSamePidKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()
        def tap(self, k):
            cb3.external_copy("Auto-copied unrelated text", pid=100)

    monkeypatch.setattr(commands.keyboard, "Controller", WrongSamePidKb)
    monkeypatch.setattr(commands.time, "sleep", lambda s: None)
    monkeypatch.setattr(commands, "window_info", lambda include_field=True: {
        "app": "notepad.exe", "title": "Draft", "pid": 100, "hwnd": 10, "focus": 20,
        "field_id": ("win32_edit", 20),
        "selection_state": ("selected", "0:5:probe"),
        "selection_probe_id": commands.selection_identity("alpha"),
    })
    ctx3 = commands.capture_context(cb3.open, vt.save_clipboard, vt.restore_clipboard)
    assert ctx3["selection"] == ""
    assert cb3.data == {13: "Auto-copied unrelated text"}

    # Case D: Restore failure after valid capture propagates truthfully instead of ignored!
    cb4 = FakeClipboard({13: "Original", 0xC055: b"aux"}, owner_pid=100)
    wire_fake_clipboard(monkeypatch, cb4)
    class GoodCopyKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()
        def tap(self, k):
            cb4.external_copy("alpha", pid=100)
            cb4.fail_formats_on_set = {0xC055}
    monkeypatch.setattr(commands.keyboard, "Controller", GoodCopyKb)
    status = {}
    got4 = commands.selected_text(cb4.open, vt.save_clipboard, vt.restore_clipboard, target_pid=100, status=status)
    assert got4 == "alpha"
    assert status.get("restored") is False


def test_final_5_recovery_card_copy_failure_and_warning_preservation(monkeypatch):
    # Case A: set_clipboard_text preserves prior clipboard on SetClipboardText failure and returns False!
    cb = FakeClipboard({13: "Prior clip"})
    wire_fake_clipboard(monkeypatch, cb)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)
    monkeypatch.setattr(vt.win32clipboard, "SetClipboardText", lambda *a: (_ for _ in ()).throw(OSError("text write failed")))
    assert vt.set_clipboard_text("Replacement text") is False
    assert cb.data.get(13) == "Prior clip"

    # Case B: Aborted paste + History off + _on_restore_failed must keep Copy button & recovery text intact!
    tool = make_tool(monkeypatch)
    vt.CONFIG["keep_history"] = False
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win())
    cb2 = FakeClipboard({13: "Earlier clip"})
    wire_fake_clipboard(monkeypatch, cb2)

    class FailPasteKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()
        def tap(self, k):
            cb2.open_errors = [OSError("busy"), OSError("busy"), OSError("busy")]
            raise RuntimeError("SendInput failed")

    real_sleep = time.sleep
    monkeypatch.setattr(vt.keyboard, "Controller", FailPasteKb)
    monkeypatch.setattr(vt, "RESTORE_RETRY_DELAYS", (0.005,))
    monkeypatch.setattr(vt.time, "sleep", lambda s: real_sleep(0.001) if s < 0.1 else None)

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    run_jobs(tool)
    vt.wait_pending_restores(timeout=1.0)

    assert tool.cards
    title, body, _ = tool.cards[-1]
    assert "typed your words" not in body.lower(), "Must NEVER claim typed when paste aborted"
    btns = button_map(tool.cards[-1])
    assert "Copy" in btns
    btns["Copy"]()
    assert cb2.data.get(13) == "Fictional dictation."

    # Case C: ResultCard action button must NOT close card when Copy returns False!
    assert vt._card_button_action_keeps_open_on_false() is True


def test_final_6_shutdown_during_delayed_paste_and_process_ownership(tmp_path, monkeypatch):
    # Case A: Shutdown waits for in-flight paste registered BEFORE clipboard modification!
    cb = FakeClipboard({13: "Original"})
    wire_fake_clipboard(monkeypatch, cb)
    in_paste = threading.Event()
    release_paste = threading.Event()
    notices = []
    monkeypatch.setattr(vt, "notice", lambda txt: notices.append(txt))

    class SlowKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()
        def tap(self, k):
            in_paste.set()
            release_paste.wait(timeout=2.0)

    real_sleep = time.sleep
    monkeypatch.setattr(vt.keyboard, "Controller", SlowKb)
    monkeypatch.setattr(vt.time, "sleep", lambda s: real_sleep(0.01) if s > 0.5 else None)

    tool = make_tool(monkeypatch)
    destroyed = []
    tool.light.window = SimpleNamespace(destroy=lambda: destroyed.append("window"))
    tool.light.root = SimpleNamespace(destroy=lambda: destroyed.append("root"))

    worker_res = []
    th = threading.Thread(target=lambda: worker_res.append(vt.paste("Temp dictation")), daemon=True)
    th.start()
    assert in_paste.wait(timeout=1.0)
    threading.Timer(0.15, release_paste.set).start()
    tool._quit()
    th.join(timeout=2.0)
    assert worker_res == [True]
    assert cb.data == {13: "Original"}, "Quit must wait for in-flight paste to restore original clipboard"
    assert notices == []

    # Case B: Process-stop ownership in uninstall.ps1 ignores unrelated python processes & waits orderly first!
    app_dir = tmp_path / "ChirpyProc"
    temp_dir = tmp_path / "Temp"
    appdata_dir = tmp_path / "AppData"
    app_dir.mkdir()
    temp_dir.mkdir()
    shutil.copy2(UNINSTALL_PS1_PATH, app_dir / "uninstall.ps1")
    (app_dir / ".voicetool-light-from-daily").write_text("1.1.1", encoding="utf-8")
    (app_dir / "my-other.py").write_text("print('keep running')", encoding="utf-8")
    state_file = tmp_path / "proc_state.json"
    driver = tmp_path / "proc_driver.ps1"
    driver.write_text(
        f"""
$ErrorActionPreference = 'Stop'
$env:TEMP = '{str(temp_dir).replace("'", "''")}'
$env:TMP = '{str(temp_dir).replace("'", "''")}'
$env:APPDATA = '{str(appdata_dir).replace("'", "''")}'
$global:MockState = [ordered]@{{ stopped_pids = @() }}
$pyExe = '{str(app_dir / "python" / "pythonw.exe").replace("'", "''")}'
$chirpyCmd = ('"' + $pyExe + '" -s -E "' + '{str(app_dir / "voicetool.py").replace("'", "''")}' + '"')
$otherCmd = ('"' + '{str(app_dir / "python" / "python.exe").replace("'", "''")}' + '" "' + '{str(app_dir / "my-other.py").replace("'", "''")}' + '"')
function Get-CimInstance {{
    param($ClassName)
    $all = @(
        [PSCustomObject]@{{ Name = 'pythonw.exe'; ProcessId = 777001; ExecutablePath = $pyExe; CommandLine = $chirpyCmd; CreationDate = '20261214100000' }},
        [PSCustomObject]@{{ Name = 'python.exe'; ProcessId = 888002; ExecutablePath = '{str(app_dir / "python" / "python.exe").replace("'", "''")}'; CommandLine = $otherCmd; CreationDate = '20261214100001' }}
    )
    return @($all | Where-Object {{ $_.ProcessId -notin $global:MockState.stopped_pids }})
}}
function Stop-Process {{
    param($Id, [switch]$Force, $ErrorAction)
    $global:MockState.stopped_pids += $Id
}}
function Start-Sleep {{ param([int]$Seconds = 0, [int]$Milliseconds = 0) }}
function Get-ItemProperty {{ return $null }}
function Remove-ItemProperty {{ }}
try {{ & '{str(app_dir / "uninstall.ps1").replace("'", "''")}' -Yes }} finally {{
    $global:MockState | ConvertTo-Json | Set-Content -LiteralPath '{str(state_file).replace("'", "''")}' -Encoding UTF8
}}
""",
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(driver)],
        cwd=str(tmp_path), capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    pstate = json.loads(state_file.read_text(encoding="utf-8-sig"))
    assert 777001 in pstate.get("stopped_pids", [])
    assert 888002 not in pstate.get("stopped_pids", []), "Unrelated script sharing python runtime must NEVER be killed!"
    assert "Test-IsChirpyCmd" in (BASE_DIR / "app" / "Stop Chirpy.cmd").read_text(encoding="utf-8")
    assert "Test-IsChirpyCmd" in (INSTALLER_DIR / "chirpy.iss").read_text(encoding="utf-8")


def test_final_7_zip_setup_no_purge_and_uninstall_retry_preserves_edited(tmp_path):
    setup_ps1 = (INSTALLER_DIR / "setup.ps1").read_text(encoding="utf-8")
    assert "/MIR" not in setup_ps1, "setup.ps1 must never purge added files in python/models via robocopy /MIR"
    assert "/E " in setup_ps1

    # Simulated ZIP uninstall with edited ui/pc_overrides.js + locked Uninstall Chirpy.cmd on Pass 1 -> Pass 2 retry!
    app_dir = tmp_path / "ChirpyEditedRetry"
    temp_dir = tmp_path / "Temp"
    appdata_dir = tmp_path / "AppData"
    app_dir.mkdir()
    temp_dir.mkdir()
    shutil.copy2(UNINSTALL_PS1_PATH, app_dir / "uninstall.ps1")
    (app_dir / ".voicetool-light-from-daily").write_text("1.1.1", encoding="utf-8")
    (app_dir / "Uninstall Chirpy.cmd").write_text("@echo off\r\n", encoding="utf-8")
    (app_dir / "ui").mkdir()
    edited_js = app_dir / "ui" / "pc_overrides.js"
    edited_js.write_text("/* user custom */", encoding="utf-8")
    orig_js_sha = hashlib.sha256(b"/* shipped */").hexdigest()
    exe_sha = hashlib.sha256(b"exe").hexdigest()
    (app_dir / "python").mkdir()
    (app_dir / "python" / "pythonw.exe").write_bytes(b"exe")
    (app_dir / ".chirpy-owned.tsv").write_text(
        f"ui/pc_overrides.js\t{orig_js_sha}\npython/pythonw.exe\t{exe_sha}\n",
        encoding="utf-8",
    )

    rc1, out1, _ = _run_real_uninstall_ps1(
        tmp_path, app_dir, temp_dir, appdata_dir, locked_rel_paths=("Uninstall Chirpy.cmd",)
    )
    assert rc1 == 1, out1
    assert (app_dir / ".chirpy-owned.tsv").exists(), "Manifest MUST remain across retry so edited files stay protected"
    assert edited_js.read_text(encoding="utf-8") == "/* user custom */"

    rc2, out2, _ = _run_real_uninstall_ps1(tmp_path, app_dir, temp_dir, appdata_dir)
    assert rc2 == 0, out2
    assert edited_js.read_text(encoding="utf-8") == "/* user custom */", (
        "Retry Pass 2 MUST preserve user-edited ui/pc_overrides.js!"
    )


def test_neon_b1_iss_and_sitecustomize_prevent_and_clean_runtime_pycache():
    iss_text = ISS_PATH.read_text(encoding="utf-8")
    assert "CleanOwnedRuntimePycache" in iss_text, (
        "Inno uninstaller must clean runtime python\\...\\__pycache__ before deleting Marker"
    )
    sc_text = (INSTALLER_DIR / "sitecustomize.py").read_text(encoding="utf-8")
    assert "dont_write_bytecode = True" in sc_text


def test_neon_b2_unicode_fallback_completes_when_notepad_untitled_tab_renames(monkeypatch):
    cb = FakeClipboard({15: ("C:\\fake\\file.txt",)})
    wire_fake_clipboard(monkeypatch, cb)
    tool = make_tool(monkeypatch)
    editor = {
        "hwnd": 10,
        "app_path": "C:\\Program Files\\WindowsApps\\Microsoft.WindowsNotepad\\Notepad.exe",
        "title": "Untitled - Notepad",
        "focus": 20,
        "pid": 100,
        "probe": {
            "field_id": ("uia", "TextBox"),
            "selection_state": ("none", "caret:0:0:e3b0c44298fc:e3b0c44298fc"),
            "is_password": False,
            "is_read_only": False,
        },
    }
    _wire_window_probe_env(monkeypatch, lambda: editor, [])

    def rename_tab_and_advance(chunk, so_far):
        # Windows 11 Store Notepad dynamically renames an untitled tab to the first words as typed!
        editor["title"] = f"{so_far[:16]} - Notepad"
        u16 = len(so_far.encode("utf-16-le")) // 2
        editor["probe"]["selection_state"] = ("none", f"caret:{u16}:{u16}:p:d")

    si = wire_fake_send_input(monkeypatch, on_batch=rename_tab_and_advance)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)
    sample = "Today, hello world inside untitled Notepad tab"
    ok, card_info = tool._deliver_now_result(sample, 10, "dictation", dest=tool._front_window())
    assert ok is True and card_info is None
    assert si.text() == sample


def test_neon_b3_teach_unverified_and_save_fail_never_claims_saved(monkeypatch, isolated_env):
    pasted = []
    tool = make_tool(monkeypatch, pasted)
    monkeypatch.setattr(vt, "bring_to_front", lambda hwnd, tries=10: True)
    monkeypatch.setattr(corrections, "add_saved", lambda *a, **k: {"saved": False, "failed": True, "error": "disk full", "kept": None})
    copied = []
    monkeypatch.setattr(vt, "set_clipboard_text", lambda txt: copied.append(txt))

    unverified_ctx = {"app": "notepad.exe", "title": "Draft", "hwnd": 10, "focus": 101, "selection": ""}
    tool._learn_typed("cube ernest", "Kubernetes", 10, "cube ernest", context=unverified_ctx)
    assert pasted == []
    assert tool.cards
    title, body, _ = tool.cards[-1]
    assert title == "Couldn't save"
    assert "saved your fix" not in body.lower(), f"Contradictory saved claim in failure card: {body!r}"
    assert "Copy" in button_map(tool.cards[-1])
    button_map(tool.cards[-1])["Copy"]()
    assert copied == ["Kubernetes"]


# ==============================================================================
# Focused recheck repairs (items 1-6)
# ==============================================================================

def test_recheck_1_paste_handles_synthetic_ctrl_and_rechecks_sequence_after_last_probe(monkeypatch):
    # Case A: Windows reports synthetic Key.ctrl pressed via GetAsyncKeyState(VK_CONTROL) during kb.pressed(ctrl).
    # Normal dictation in Notepad and Chrome must STILL type once, while physical held Ctrl before paste must block!
    for app_name, hwnd, field_id in (
        ("notepad.exe", 10, ("win32_edit", 20)),
        ("chrome.exe", 500, ("uia", "compose-box")),
    ):
        cb = FakeClipboard({13: "Earlier clip"})
        wire_fake_clipboard(monkeypatch, cb)
        tool = make_tool(monkeypatch)
        win = {
            "app": app_name,
            "title": "Draft",
            "hwnd": hwnd,
            "focus": 20,
            "pid": 100,
            "field_id": field_id,
            "selection_state": ("none", "caret:0:0:init:init"),
        }
        monkeypatch.setattr(tool, "_front_window", lambda w=win: dict(w))
        key_state = {"syn_ctrl": False, "phys_ctrl": False}
        monkeypatch.setattr(
            vt.win32api,
            "GetAsyncKeyState",
            lambda vk, ks=key_state: 0x8000 if (vk == 0x11 and (ks["syn_ctrl"] or ks["phys_ctrl"])) else 0,
        )
        tapped = []

        class SyntheticCtrlKb:
            def pressed(self, k):
                class _Ctx:
                    def __enter__(s):
                        key_state["syn_ctrl"] = True
                        return s

                    def __exit__(s, *e):
                        key_state["syn_ctrl"] = False
                        return False

                return _Ctx()

            def tap(self, k):
                tapped.append((k, key_state["syn_ctrl"]))

        monkeypatch.setattr(vt.keyboard, "Controller", SyntheticCtrlKb)
        monkeypatch.setattr(vt.time, "sleep", lambda s: None)

        ok, card_info = tool._deliver_now_result("Normal dictated text.", hwnd, "dictation", dest=win)
        assert ok is True and card_info is None, f"{app_name} paste was falsely blocked by own synthetic Ctrl"
        assert tapped == [("v", True)], f"{app_name} must tap 'v' exactly once while synthetic Ctrl is down"
        assert cb.data == {13: "Earlier clip"}

        # Physical Ctrl held BEFORE paste starts MUST still block!
        tapped.clear()
        key_state["phys_ctrl"] = True
        ok_phys, _ = tool._deliver_now_result("Blocked text.", hwnd, "dictation", dest=win)
        assert ok_phys is False
        assert tapped == []
        assert cb.data == {13: "Earlier clip"}

    # Case B: Non-injected physical Ctrl keydown reported via _filter during synthetic Ctrl MUST also block!
    cb_phys = FakeClipboard({13: "Saved clip"})
    wire_fake_clipboard(monkeypatch, cb_phys)
    tool_p = make_tool(monkeypatch)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)
    win_p = verified_win(selection_state=("none", "caret:0:0:init:init"))
    monkeypatch.setattr(tool_p, "_front_window", lambda: dict(win_p))
    tapped_p = []

    class HookPhysKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s):
                    # Deliver a non-injected physical LCONTROL keydown right after Ctrl press:
                    tool_p._filter(vt.win32con.WM_KEYDOWN, vt._KBDLLHOOKSTRUCT(0xA2, 0x1D, 0, 0, 0))
                    return s

                def __exit__(s, *e):
                    tool_p._filter(vt.win32con.WM_KEYUP, vt._KBDLLHOOKSTRUCT(0xA2, 0x1D, 0, 0, 0))
                    return False

            return _Ctx()

        def tap(self, k):
            tapped_p.append(k)

    monkeypatch.setattr(vt.keyboard, "Controller", HookPhysKb)
    ok_hook, _ = tool_p._deliver_now_result("Should block", 10, "dictation", dest=win_p)
    assert ok_hook is False
    assert tapped_p == []
    assert cb_phys.data == {13: "Saved clip"}

    # Case C: Competing copy happens DURING the final blocking should_continue() probe (call 4 inside ctrl) -> Ctrl+V MUST abort!
    cb2 = FakeClipboard({13: "Initial clip"})
    wire_fake_clipboard(monkeypatch, cb2)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)
    tapped2 = []

    class ProbeRaceKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s):
                    return s

                def __exit__(s, *e):
                    return False

            return _Ctx()

        def tap(self, k):
            tapped2.append(k)

    monkeypatch.setattr(vt.keyboard, "Controller", ProbeRaceKb)
    probes = {"n": 0}

    def competing_on_last_probe():
        probes["n"] += 1
        # Call 4 is the final blocking probe inside `with kb.pressed(Key.ctrl):` right before Ctrl+V dispatch!
        if probes["n"] >= 4:
            cb2.data = {13: "User fresh external copy"}
            cb2.seq += 1
            cb2.owner_pid = 999
        return True

    res = vt.paste("Dictation words", should_continue=competing_on_last_probe)
    assert res == "clipboard_unchanged"
    assert probes["n"] >= 4
    assert tapped2 == [], "Must recheck clipboard sequence AFTER last blocking probe before Ctrl+V dispatch"
    assert cb2.data == {13: "User fresh external copy"}


def test_recheck_2_missing_caret_proof_fails_closed(monkeypatch):
    # Case A: UIA empty selection range list (even with readable DocumentRange) MUST fail closed (not doc:0:...)!
    class FakeDoc:
        def get_text(self, limit):
            return "Existing document text"

        def release(self):
            pass

    snap_empty = commands._query_uia_focus_from_objs(
        ("uia", "box"), get_sel_ranges=lambda: [], get_doc_range=lambda: FakeDoc(), is_password=False
    )
    assert snap_empty["selection_state"] == ("unreadable", None)

    # Case B: UIA collapsed range with missing DocumentRange on non-password field MUST fail closed!
    class CollapsedRng:
        def compare_endpoints(self, *a):
            return 0

    snap_nodoc = commands._query_uia_focus_from_objs(
        ("uia", "box"), get_sel_ranges=lambda: [CollapsedRng()], get_doc_range=lambda: None, is_password=False
    )
    assert snap_nodoc["selection_state"] == ("unreadable", None)

    # Existing password handling remains intact:
    snap_pw = commands._query_uia_focus_from_objs(
        ("uia", "pw"), get_sel_ranges=lambda: [CollapsedRng()], get_doc_range=lambda: None, is_password=True
    )
    assert snap_pw["selection_state"] == ("none", None)

    # Case C: Repeated equal unknown/doc-only selection_state on ordinary non-password field refuses delivery!
    for bad_state in (("none", None), ("none", "doc:0:5:empty:deadbeef")):
        with monkeypatch.context() as mp:
            pasted = []
            tool = make_tool(mp, pasted)
            win = verified_win(selection_state=bad_state)
            mp.setattr(tool, "_front_window", lambda w=win: dict(w))
            tool._handle("trigger", tool.triggers[ALT], True, 1.0)
            tool._handle("trigger", tool.triggers[ALT], False, 2.0)
            run_jobs(tool)
            assert pasted == [], f"Must refuse ordinary delivery without caret proof: {bad_state!r}"
            assert tool.cards and "Copy" in button_map(tool.cards[-1])

    # Case D: Lost caret, backward jump, and stagnant caret past lag bound fail closed during _send_unicode_text!
    for mid_state, text_to_type, max_len in (
        (("none", None), "Hello world", 1),
        (("none", "0:0:init"), "ABCDEFGHIJKLMNOPQRSTUVWX", 17),
    ):
        cb = FakeClipboard({15: ("C:\\fake\\file.txt",)})
        wire_fake_clipboard(monkeypatch, cb)
        tool = make_tool(monkeypatch)
        copied = []
        monkeypatch.setattr(vt, "set_clipboard_text", lambda txt: copied.append(txt))
        browser = {
            "hwnd": 500,
            "app_path": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
            "title": "Compose - Chrome",
            "focus": 505,
            "pid": 300,
            "probe": {
                "field_id": ("uia", "box"),
                "selection_state": ("none", "0:0:init"),
                "is_password": False,
                "is_read_only": False,
            },
        }
        _wire_window_probe_env(monkeypatch, lambda: browser, [])

        def mutate_after_char1(ch, so_far, ms=mid_state):
            if len(so_far) >= 1:
                browser["probe"]["selection_state"] = ms

        si = wire_fake_send_input(monkeypatch, on_batch=mutate_after_char1)
        ok, card_info = tool._deliver_now_result(text_to_type, 500, "dictation", dest=tool._front_window())
        assert ok is False
        assert 1 <= len(si.text()) <= max_len, f"Expected early stop for {mid_state!r}, got {len(si.text())}"
        assert card_info and card_info[0] == "Cleaned text ready"

    # Case E: Asynchronous UIA caret lagging 1-2 chars behind SendInput catches up monotonically and completes!
    cb_lag = FakeClipboard({15: ("C:\\fake\\file.txt",)})
    wire_fake_clipboard(monkeypatch, cb_lag)
    tool_lag = make_tool(monkeypatch)
    browser_lag = {
        "hwnd": 500,
        "app_path": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
        "title": "Compose - Chrome",
        "focus": 505,
        "pid": 300,
        "probe": {
            "field_id": ("uia", "box"),
            "selection_state": ("none", "caret:0:0:p:d"),
            "is_password": False,
            "is_read_only": False,
        },
    }
    _wire_window_probe_env(monkeypatch, lambda: browser_lag, [])

    def lagging_caret(ch, so_far):
        seen = max(0, len(so_far) - 2)
        browser_lag["probe"]["selection_state"] = ("none", f"caret:{seen}:{seen}:p:d")

    si_lag = wire_fake_send_input(monkeypatch, on_batch=lagging_caret)
    ok_lag, info_lag = tool_lag._deliver_now_result("Hello async world!", 500, "dictation", dest=tool_lag._front_window())
    assert ok_lag is True and info_lag is None
    assert si_lag.text() == "Hello async world!"


def test_recheck_3_teach_recopy_checks_probe_preserves_nontext_and_warns_on_restore_failure(monkeypatch, isolated_env):
    # Case A: Same-PID single unrelated copy BEFORE first sample must NOT be overwritten by restore,
    # both via commands.selected_text(expected_probe=...) AND via tool._selection_problem(...)!
    cb = FakeClipboard({13: "Existing clipboard"}, owner_pid=100)
    wire_fake_clipboard(monkeypatch, cb)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)
    monkeypatch.setattr(commands.time, "sleep", lambda s: None)

    class SingleWrongCopyKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()

        def tap(self, k):
            cb.data = {13: "Unrelated copy from same PID"}
            cb.seq += 1

    monkeypatch.setattr(commands.keyboard, "Controller", SingleWrongCopyKb)
    expected_id = commands.selection_identity("kubernets")
    st = {}
    got = commands.selected_text(cb.open, vt.save_clipboard, vt.restore_clipboard, target_pid=100, expected_probe=expected_id, status=st)
    assert got == ""
    assert st.get("competing") is True
    assert cb.data == {13: "Unrelated copy from same PID"}, "Must never overwrite single same-PID unrelated copy"

    # Full _selection_problem path (without mocking _recopy_selection!) must forward expected_probe:
    tool = make_tool(monkeypatch)
    ctx = verified_win(selection_state=("selected", "0:9:kubernets")) | {
        "selection": "kubernets",
        "selection_id": expected_id,
        "selection_probe_id": expected_id,
    }
    now = verified_win(selection_state=("selected", "0:9:kubernets"))
    prob = tool._selection_problem(ctx, now, recopy=True)
    assert prob in ("changed", "unchecked")
    assert cb.data == {13: "Unrelated copy from same PID"}

    # Case B: Same-PID non-text copy even when expected_probe is None (e.g. initial capture) must stay untouched!
    cb_bmp = FakeClipboard({13: "Existing"}, owner_pid=100)
    wire_fake_clipboard(monkeypatch, cb_bmp)

    class NonTextSamePidKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()

        def tap(self, k):
            cb_bmp.data = {2: 777111}
            cb_bmp.seq += 1

    monkeypatch.setattr(commands.keyboard, "Controller", NonTextSamePidKb)
    st_bmp = {}
    got_bmp = commands.selected_text(cb_bmp.open, vt.save_clipboard, vt.restore_clipboard, target_pid=100, expected_probe=None, status=st_bmp)
    assert got_bmp == ""
    assert st_bmp.get("competing") is True
    assert cb_bmp.data == {2: 777111}, "Must NEVER restore old text over same-PID non-text copy!"

    # Case C: Failed final recopy restore aborts replacement and warns with Copy!
    cb_lock = FakeClipboard({13: "Earlier clip"}, owner_pid=100)
    wire_fake_clipboard(monkeypatch, cb_lock)

    class RightCopyFailRestoreKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()

        def tap(self, k):
            cb_lock.data = {13: "kubernets"}
            cb_lock.seq += 1
            # Fail the final restore OpenClipboard (beyond _open_clipboard's 21 retries) inside selected_text!
            cb_lock.open_errors = [None, None] + [OSError("restore locked")] * 30

    monkeypatch.setattr(commands.keyboard, "Controller", RightCopyFailRestoreKb)
    monkeypatch.setattr(vt, "bring_to_front", lambda hwnd, tries=10: True)
    tool2 = make_tool(monkeypatch)
    ctx_ok = verified_win(selection_state=("selected", "0:9:kubernets")) | {
        "selection": "kubernets",
        "selection_id": expected_id,
        "selection_probe_id": expected_id,
    }
    monkeypatch.setattr(tool2, "_front_window", lambda: verified_win(selection_state=("selected", "0:9:kubernets")))
    tool2._learn_typed("kubernets", "Kubernetes", 10, "kubernets", context=ctx_ok)
    assert tool2._last_restore_failed is not None
    assert tool2.cards
    title, body, _ = tool2.cards[-1]
    assert "restore" in title.lower() or "clipboard wasn't restored" in body.lower() or "put your earlier clipboard back" in body.lower()
    assert "Copy" in button_map(tool2.cards[-1])


def test_recheck_4_atomic_copy_and_isolated_history_recovery_cards(monkeypatch):
    # Case A: set_clipboard_text uses ONE open lock; never empties bitmap or delayed clipboard!
    for uncopyable_cb in (
        FakeClipboard({2: 444555}),
        FakeClipboard({0xC100: b"delayed"}),
    ):
        if 0xC100 in uncopyable_cb.data:
            uncopyable_cb.fail_formats_on_get = {0xC100}
        wire_fake_clipboard(monkeypatch, uncopyable_cb)
        before_data = dict(uncopyable_cb.data)
        assert vt.set_clipboard_text("Unsaved recovery words") is False
        assert uncopyable_cb.empty_calls == 0
        assert uncopyable_cb.data == before_data

    # Also verify single open lock (no competing copy window between snapshot and replace):
    cb_single = FakeClipboard({13: "Prior text"})
    wire_fake_clipboard(monkeypatch, cb_single)
    orig_open = cb_single.open
    open_count = {"n": 0}

    def count_open():
        open_count["n"] += 1
        return orig_open()

    monkeypatch.setattr(cb_single, "open", count_open)
    monkeypatch.setattr(vt.win32clipboard, "OpenClipboard", count_open)
    monkeypatch.setattr(vt.win32clipboard, "SetClipboardText", lambda *a: (_ for _ in ()).throw(OSError("write failed")))
    assert vt.set_clipboard_text("Should rollback") is False
    assert open_count["n"] == 1, "Snapshot + replace + rollback MUST happen under a single clipboard lock"
    assert cb_single.data == {13: "Prior text"}

    # Case B: Successful paste + failed History + DELAYED async restore failure retains Copy + History notice!
    cb_async = FakeClipboard({13: "Original async"})
    wire_fake_clipboard(monkeypatch, cb_async)
    monkeypatch.setattr(light_files, "append_history", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    monkeypatch.setattr(vt, "RESTORE_RETRY_DELAYS", (0.01,))
    real_sleep = time.sleep
    monkeypatch.setattr(vt.time, "sleep", lambda s: real_sleep(0.002) if s < 0.1 else None)

    class LockRestoreKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()

        def tap(self, k):
            cb_async.open_errors = [OSError("locked")] * 80

    monkeypatch.setattr(vt.keyboard, "Controller", LockRestoreKb)
    tool = make_tool(monkeypatch)
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win(selection_state=("none", "caret:0:0:init:init")))
    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    run_jobs(tool)
    assert vt.wait_pending_restores(timeout=1.0) is False
    assert tool.cards
    last_title, last_body, _ = tool.cards[-1]
    assert "clipboard wasn't restored" in last_title.lower()
    assert "history" in last_body.lower(), f"Lost History failure info after _dictate cleanup: {last_body!r}"
    assert "Copy" in button_map(tool.cards[-1]), "Must KEEP Copy button on async restore failure when History failed!"

    # Case C: Successful paste + failed History + IMMEDIATE sync restore failure retains Copy + History notice!
    cb_sync = FakeClipboard({13: "Original sync"})
    wire_fake_clipboard(monkeypatch, cb_sync)
    monkeypatch.setattr(vt, "RESTORE_RETRY_DELAYS", ())

    class SyncLockRestoreKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()

        def tap(self, k):
            cb_sync.open_errors = [OSError("locked")] * 80

    monkeypatch.setattr(vt.keyboard, "Controller", SyncLockRestoreKb)
    tool_sync = make_tool(monkeypatch)
    monkeypatch.setattr(tool_sync, "_front_window", lambda: verified_win(selection_state=("none", "caret:0:0:init:init")))
    tool_sync._handle("trigger", tool_sync.triggers[ALT], True, 1.0)
    tool_sync._handle("trigger", tool_sync.triggers[ALT], False, 2.0)
    run_jobs(tool_sync)
    assert tool_sync.cards
    sync_title, sync_body, _ = tool_sync.cards[-1]
    assert "Copy" in button_map(tool_sync.cards[-1]), f"Must retain Copy on immediate restore failure: {sync_title} / {sync_body}"
    assert "history" in sync_body.lower()

    # Case D: Late _on_restore_failed from Dictation 1 MUST NOT overwrite Dictation 2's active Copy card!
    tool_iso = make_tool(monkeypatch)
    cb_iso = FakeClipboard({13: "Orig"})
    wire_fake_clipboard(monkeypatch, cb_iso)
    monkeypatch.setattr(vt, "RESTORE_RETRY_DELAYS", (0.04,))
    monkeypatch.setattr(light_files, "append_history", lambda *a, **k: None)

    class FailFirstRestoreKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()

        def tap(self, k):
            cb_iso.open_errors = [OSError("locked")] * 80

    monkeypatch.setattr(vt.keyboard, "Controller", FailFirstRestoreKb)
    monkeypatch.setattr(tool_iso, "_front_window", lambda: verified_win(hwnd=10, selection_state=("none", "caret:0:0:init:init")))
    ok1, _ = tool_iso._deliver_now_result("First dictated words", 10, "dictation", dest=verified_win(hwnd=10, selection_state=("none", "caret:0:0:init:init")))
    assert ok1 is True
    # Job 2 gets blocked by window switch and puts up its Recovery Copy card:
    monkeypatch.setattr(tool_iso, "_front_window", lambda: verified_win(hwnd=99, selection_state=("none", "caret:0:0:init:init")))
    ok2, _ = tool_iso._deliver_now_result("Second unsaved words", 10, "dictation", dest=verified_win(hwnd=10, selection_state=("none", "caret:0:0:init:init")))
    assert ok2 is False
    cards_before_late_fail = len(tool_iso.cards)
    assert "Copy" in button_map(tool_iso.cards[-1])
    assert vt.wait_pending_restores(timeout=1.0) is False
    assert len(tool_iso.cards) == cards_before_late_fail, "Late restore fail from Job 1 must NEVER replace Job 2's active Copy card!"


def _extract_stop_matcher_ps(file_name):
    """Extract the exact PowerShell process-matching code from Stop Chirpy.cmd, setup.ps1, chirpy.iss, or uninstall.ps1."""
    if file_name == "uninstall.ps1":
        text = UNINSTALL_PS1_PATH.read_text(encoding="utf-8")
        m = re.search(r"(function Get-OwnedChirpyProcesses.*?\n\})\r?\n", text, re.DOTALL)
        assert m, "Get-OwnedChirpyProcesses missing in uninstall.ps1"
        return m.group(1) + "\nfunction Invoke-Check($d) { return @(Get-OwnedChirpyProcesses $d) }\n"
    if file_name == "setup.ps1":
        text = (INSTALLER_DIR / "setup.ps1").read_text(encoding="utf-8")
        m = re.search(r"(function Get-OwnedChirpy\(.*?\n\})\r?\n", text, re.DOTALL)
        assert m, "Get-OwnedChirpy missing in setup.ps1"
        return m.group(1) + "\nfunction Invoke-Check($d) { return @(Get-OwnedChirpy @($d)) }\n"
    if file_name == "Stop Chirpy.cmd":
        text = (APP_DIR / "Stop Chirpy.cmd").read_text(encoding="utf-8")
        m = re.search(r'-Command\s+"(.+?)"\s*\r?\nif errorlevel', text, re.DOTALL)
        assert m, "PowerShell command missing in Stop Chirpy.cmd"
        ps = m.group(1).replace('""', '"')
        ps = ps.split("; $matched = @(Get-Chirpy)")[0]
        return ps + "\nfunction Invoke-Check($d) { $script:here = [IO.Path]::GetFullPath($d.TrimEnd('\\')); return @(Get-Chirpy) }\n"
    if file_name == "chirpy.iss":
        text = ISS_PATH.read_text(encoding="utf-8")
        m = re.search(r"'-NoProfile -Command \"(.+?)\"'\s*,", text, re.DOTALL)
        assert m, "PowerShell command missing in chirpy.iss"
        ps = m.group(1).replace("''", "'").replace('""', '"')
        ps = ps.split("; $matched = @(Get-Chirpy)")[0]
        return ps + "\nfunction Invoke-Check($d) { $script:here = [IO.Path]::GetFullPath($d.TrimEnd('\\')); return @(Get-Chirpy) }\n"
    raise ValueError(file_name)


def test_recheck_5_process_ownership_parses_canonical_script_argument(tmp_path):
    install_dir = tmp_path / "Chirpy"
    other_dir = tmp_path / "Other"
    py_dir = install_dir / "python"
    py_dir.mkdir(parents=True)
    other_dir.mkdir(parents=True)
    pyw = str(py_dir / "pythonw.exe")
    py = str(py_dir / "python.exe")

    cases = [
        # Real installed launchers (absolute paths only):
        (101, "pythonw.exe", pyw, f'"{pyw}" -s -E "{install_dir / "voicetool.py"}" --settings', True),
        (102, "python.exe", py, f'"{py}" -u "{install_dir / "light_start.py"}"', True),
        # Counterexample 0: unresolved relative/drive-relative names cannot prove working directory!
        (103, "pythonw.exe", pyw, f'"{pyw}" -s -E "voicetool.py"', False),
        (104, "pythonw.exe", pyw, f'"{pyw}" -s -E ".\\voicetool.py"', False),
        (105, "pythonw.exe", pyw, f'"{pyw}" "\\voicetool.py"', False),
        (106, "pythonw.exe", pyw, f'"{pyw}" "C:voicetool.py"', False),
        # Counterexample 1: different script in same runtime passing voicetool.py as a file argument!
        (201, "python.exe", py, f'"{py}" -s "{install_dir / "tools" / "inspect.py"}" "{install_dir / "voicetool.py"}"', False),
        (202, "python.exe", py, f'"{py}" "D:\\scripts\\backup.py" voicetool.py', False),
        # Counterexample 2: voicetool.py in another directory using this runtime!
        (203, "python.exe", py, f'"{py}" -s "{other_dir / "voicetool.py"}"', False),
        # Counterexample 3: inline -c code referencing voicetool.py!
        (204, "python.exe", py, f'"{py}" -c "print(\'voicetool.py\')"', False),
    ]
    cim_rows = ",\n        ".join(
        "[PSCustomObject]@{{ Name = '{n}'; ProcessId = {pid}; ExecutablePath = '{e}'; CommandLine = '{c}' }}".format(
            n=n, pid=pid, e=exe.replace("'", "''"), c=cmd.replace("'", "''")
        )
        for pid, n, exe, cmd, _ in cases
    )
    expected_pids = [pid for pid, _, _, _, want in cases if want]

    for fname in ("Stop Chirpy.cmd", "setup.ps1", "chirpy.iss", "uninstall.ps1"):
        fn_block = _extract_stop_matcher_ps(fname)
        probe = tmp_path / f"check_{fname.replace(' ', '_').replace('.', '_')}.ps1"
        probe.write_text(
            f"""
$ErrorActionPreference = 'Stop'
$env:CHIRPY_FOLDER = '{str(install_dir).replace("'", "''")}'
function Get-CimInstance {{
    param($ClassName)
    return @(
        {cim_rows}
    )
}}
{fn_block}
$got = @(Invoke-Check '{str(install_dir).replace("'", "''")}' | ForEach-Object {{ $_.ProcessId }})
ConvertTo-Json -InputObject $got -Compress
""",
            encoding="utf-8",
        )
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(probe)],
            capture_output=True, text=True,
        )
        assert res.returncode == 0, f"{fname}: {res.stdout}\n{res.stderr}"
        got_pids = json.loads(res.stdout.strip())
        assert got_pids == expected_pids, f"{fname} returned {got_pids!r}, expected {expected_pids!r}"


def test_recheck_6_build_derived_pyc_and_zip_root_docs_and_manifest_retention(tmp_path):
    sys.path.insert(0, str(BASE_DIR / "tools"))
    try:
        import build_package
    finally:
        sys.path.pop(0)

    # Synthetic mini Python 3.13 runtime + model (only Lib/site-packages layout tested locally):
    fake_rt = tmp_path / "rt"
    fake_model = tmp_path / "model"
    out_dir = tmp_path / "pkg_out"
    (fake_rt / "Lib" / "site-packages" / "webview" / "sub").mkdir(parents=True)
    (fake_rt / "Lib" / "json").mkdir(parents=True)
    for name in ("python.exe", "pythonw.exe", *build_package.VC_DLLS):
        (fake_rt / name).write_bytes(b"bin")
    (fake_rt / "Lib" / "site-packages" / "sitecustomize.py").write_text("# sc\n", encoding="utf-8")
    (fake_rt / "Lib" / "site-packages" / "webview" / "__init__.py").write_text("# wv\n", encoding="utf-8")
    (fake_rt / "Lib" / "site-packages" / "webview" / "sub" / "helper.py").write_text("# h\n", encoding="utf-8")
    (fake_rt / "Lib" / "json" / "__init__.py").write_text("# json\n", encoding="utf-8")
    (fake_rt / "tcl").mkdir()
    (fake_rt / "tcl" / "init.tcl").write_text("# tcl\n", encoding="utf-8")
    fake_model.mkdir()
    for mf in build_package.MODEL_FILES:
        (fake_model / mf).write_text("m", encoding="utf-8")

    # Monkeypatch check_runtime so synthetic runtime doesn't execute python.exe:
    orig_check = build_package.check_runtime
    build_package.check_runtime = lambda rt: None
    try:
        pkg = build_package.build(fake_rt, fake_model, out_dir, "deadbeef", "1.1.1")
    finally:
        build_package.check_runtime = orig_check

    # Case A: build_package emits exact build-derived .pyc inventory (chirpy-owned-pyc.iss) used by chirpy.iss!
    iss_pyc = out_dir / "chirpy-owned-pyc.iss"
    assert iss_pyc.is_file(), "build_package.py must generate build-derived chirpy-owned-pyc.iss"
    pyc_code = iss_pyc.read_text(encoding="utf-8")
    assert "python\\lib\\site-packages\\webview\\sub\\__pycache__" in pyc_code.lower()
    assert "|python\\tcl|" in pyc_code.lower()
    assert "helper" in pyc_code.lower()
    assert "voicetool" in pyc_code.lower()
    assert "|personal|" not in pyc_code.lower() and "|custom|" not in pyc_code.lower()
    iss_text = ISS_PATH.read_text(encoding="utf-8")
    assert "chirpy-owned-pyc.iss" in iss_text
    assert "IsBuildOwnedPycFile(" in iss_text
    assert "parakeet-tdt-0.6b-v2" in iss_text
    assert ".cpython-313." in iss_text

    # Case B: ZIP manifest includes all three root doc files and uninstall.ps1 removes them cleanly on Delete!
    manifest_text = (pkg / "chirpy-owned.tsv").read_text(encoding="utf-8")
    manifest_entries = {line.split("\t")[0] for line in manifest_text.splitlines() if "\t" in line}
    for root_doc in ("LICENSE.txt", "THIRD-PARTY-NOTICES.md", "README.txt"):
        assert root_doc in manifest_entries, f"Missing {root_doc} in build_package.py manifest!"

    app_dir = tmp_path / "ChirpyZipClean"
    temp_dir = tmp_path / "Temp"
    appdata_dir = tmp_path / "AppData"
    temp_dir.mkdir()
    shutil.copytree(pkg / "app", app_dir, ignore=shutil.ignore_patterns("FILES.sha256"))
    shutil.copytree(pkg / "python", app_dir / "python")
    shutil.copytree(pkg / "models", app_dir / "models")
    shutil.copy2(pkg / "uninstall.ps1", app_dir / "uninstall.ps1")
    shutil.copy2(pkg / "chirpy-owned.tsv", app_dir / ".chirpy-owned.tsv")
    for root_doc in ("LICENSE.txt", "THIRD-PARTY-NOTICES.md", "README.txt"):
        shutil.copy2(pkg / root_doc, app_dir / root_doc)
    (app_dir / "Uninstall Chirpy.cmd").write_text("@echo off\n", encoding="utf-8")
    (app_dir / ".voicetool-light-from-daily").write_text((pkg / "VERSION.txt").read_text(encoding="utf-8"), encoding="utf-8")
    # Unrelated orphan .pyc files in Lib and nested site-packages MUST survive!
    lib_orphan = app_dir / "python" / "Lib" / "__pycache__" / "personal.cpython-313.pyc"
    lib_orphan.parent.mkdir(parents=True, exist_ok=True)
    lib_orphan.write_bytes(b"keep-lib-orphan")
    nested_orphan = app_dir / "python" / "Lib" / "site-packages" / "webview" / "sub" / "__pycache__" / "custom.cpython-313.pyc"
    nested_orphan.parent.mkdir(parents=True, exist_ok=True)
    nested_orphan.write_bytes(b"keep-nested-orphan")

    # Separate fully clean package dir without user orphans -> must remove completely!
    clean_app_dir = tmp_path / "ChirpyZipOnlyOwned"
    shutil.copytree(app_dir, clean_app_dir)
    shutil.rmtree(clean_app_dir / "python" / "Lib" / "__pycache__")
    shutil.rmtree(clean_app_dir / "python" / "Lib" / "site-packages" / "webview" / "sub" / "__pycache__")

    rc_clean, out_clean, _ = _run_real_uninstall_ps1(tmp_path, clean_app_dir, temp_dir, appdata_dir)
    assert rc_clean == 0, out_clean
    assert not clean_app_dir.exists(), "Clean ZIP install must be completely removed including shipped root docs"

    # Package with orphan .pyc -> orphan .pyc files survive while owned files/docs/marker are removed cleanly!
    rc_orphan, out_orphan, _ = _run_real_uninstall_ps1(tmp_path, app_dir, temp_dir, appdata_dir)
    assert rc_orphan == 0, out_orphan
    assert lib_orphan.read_bytes() == b"keep-lib-orphan"
    assert nested_orphan.read_bytes() == b"keep-nested-orphan"
    for doc in ("LICENSE.txt", "THIRD-PARTY-NOTICES.md", "README.txt", ".voicetool-light-from-daily"):
        assert not (app_dir / doc).exists()

    # Case C: uninstall.ps1 deletes .chirpy-owned.tsv strictly AFTER cmd/script/marker so failure keeps manifest!
    un_text = UNINSTALL_PS1_PATH.read_text(encoding="utf-8")
    idx_cmd = un_text.index("Remove-OwnedFile $dir $cmdPath")
    idx_script = un_text.index("Remove-OwnedFile $dir $scriptPath")
    idx_marker = un_text.index("Remove-OwnedFile $dir $markerPath")
    idx_manifest = un_text.index("Remove-OwnedFile $dir $manifestPath")
    assert max(idx_cmd, idx_script, idx_marker) < idx_manifest, (
        "Must delete .chirpy-owned.tsv AFTER retry script and marker so actual cleanup failure preserves inventory!"
    )


def test_rc4b_r2_inno_uninstall_lifecycle_handles_consent_locks_marker_and_logging():
    iss = ISS_PATH.read_text(encoding="utf-8")
    # 1. Documented InitializeUninstall must pre-check silently requested /DELETEDATA locks BEFORE unins000.dat is wiped,
    # without deleting any file prior to consent!
    assert "function InitializeUninstall" in iss
    init_block = iss.split("function InitializeUninstall")[1].split("procedure CurUninstallStepChanged")[0]
    assert "CreateFileW" in iss
    assert "HasSwitch('/DELETEDATA')" in init_block and "UninstallSilent" in init_block
    assert "DeleteFile(" not in init_block and "TryDeleteOwnedFile(" not in init_block, (
        "Must NEVER perform destructive deletes inside InitializeUninstall before consent!"
    )

    # 2. Consented user-data removal must execute inside usUninstall (AFTER AskDeleteData consent,
    # BEFORE Inno removes unins000.dat and signals Phase 1 done) and log nonsecret outcomes!
    us_uninst = iss.split("if CurUninstallStep = usUninstall then")[1].split("if CurUninstallStep = usPostUninstall then")[0]
    us_post = iss.split("if CurUninstallStep = usPostUninstall then")[1]
    assert "AskDeleteData" in us_uninst
    assert "DeleteOwnedDataAndGenerated" in us_uninst
    assert "Log(" in us_uninst
    assert "DeleteOwnedDataAndGenerated" not in us_post, "Must NOT defer consented data deletion to usPostUninstall"

    # 3. Preserve Marker on Keep OR if leftovers/unknown caches remain in Dir so reinstall FolderIsFine passes!
    assert "OnlyMarkerOrEmpty(" in iss
    assert "OnlyMarkerOrEmpty(Dir, Marker)" in us_post
    assert "FolderIsFine" in iss


def test_rc4b_r3_bounded_uia_window_probe_handles_long_doc_and_aborts_on_lost_caret(monkeypatch):
    # Case A: 100,000-char long document using move_endpoint_by_unit must NEVER call unbounded get_text(-1)
    # and must complete asynchronous UIA Unicode typing cleanly while aborting immediately on external drift!
    left_part = "X" * 50000
    right_part = "Y" * 50000
    doc_state = {"text": left_part + right_part, "caret": 50000, "get_calls": []}

    class FakeBoundedUiaRange:
        def __init__(self, s, e):
            self.s, self.e = s, e

        def clone(self):
            return FakeBoundedUiaRange(self.s, self.e)

        def compare_endpoints(self, src_end, target, target_end):
            a = self.s if src_end == 0 else self.e
            b = target.s if target_end == 0 else target.e
            return -1 if a < b else (1 if a > b else 0)

        def move_endpoint_by_range(self, end_id, target, target_end):
            val = target.s if target_end == 0 else target.e
            if end_id == 0:
                self.s = val
            else:
                self.e = val

        def move_endpoint_by_unit(self, end_id, unit, count):
            if end_id == 0:
                new_pos = max(0, min(len(doc_state["text"]), self.s + int(count)))
                delta = new_pos - self.s
                self.s = new_pos
                return delta
            new_pos = max(0, min(len(doc_state["text"]), self.e + int(count)))
            delta = new_pos - self.e
            self.e = new_pos
            return delta

        def get_text(self, max_len):
            doc_state["get_calls"].append(int(max_len))
            assert max_len > 0 and max_len <= 4096, f"Unbounded UIA get_text call: {max_len}"
            seg = doc_state["text"][self.s:self.e]
            return seg[:max_len]

        def release(self):
            pass

    snap = commands._query_uia_focus_from_objs(
        runtime_id=("uia", "long-doc"),
        is_password=False,
        is_read_only=False,
        get_doc_range=lambda: FakeBoundedUiaRange(0, len(doc_state["text"])),
        get_sel_ranges=lambda: [FakeBoundedUiaRange(doc_state["caret"], doc_state["caret"])],
    )
    assert snap["selection_state"][0] == "none" and snap["selection_state"][1].startswith("caret:50000:100000:")
    assert snap.get("caret_window") == (doc_state["text"][50000 - 512:50000], doc_state["text"][50000:50256])
    assert doc_state["get_calls"] and max(doc_state["get_calls"]) <= commands._UIA_CARET_LEFT * 4 + 16

    # Also verify non-unit FakeTextRange exceeding _UIA_MAX_RAW_CHARS fails closed rather than unbounded get_text(-1):
    class RawOverCapRange:
        def __init__(self, s, e):
            self.s, self.e = s, e
        def clone(self):
            return RawOverCapRange(self.s, self.e)
        def compare_endpoints(self, src_end, target, target_end):
            a = self.s if src_end == 0 else self.e
            b = target.s if target_end == 0 else target.e
            return -1 if a < b else (1 if a > b else 0)
        def move_endpoint_by_range(self, end_id, target, target_end):
            val = target.s if target_end == 0 else target.e
            if end_id == 0:
                self.s = val
            else:
                self.e = val
        def get_text(self, max_len):
            assert max_len > 0, "Must never call get_text(-1) unboundedly"
            return "Z" * (max_len + 1) if max_len > 0 else "Z"

    over_cap = commands._query_uia_focus_from_objs(
        runtime_id=("uia", "raw"),
        is_password=False,
        is_read_only=False,
        get_doc_range=lambda: RawOverCapRange(0, 50000),
        get_sel_ranges=lambda: [RawOverCapRange(25000, 25000)],
    )
    assert over_cap["selection_state"] == ("unreadable", None)

    # Wire live VoiceTool Unicode fallback typing into the 100k-char document with 2-char UIA async lag!
    cb = FakeClipboard({15: ("C:\\fake\\file.txt",)})
    wire_fake_clipboard(monkeypatch, cb)
    tool = make_tool(monkeypatch)
    browser = {
        "hwnd": 500,
        "app_path": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
        "title": "Long Doc - Chrome",
        "focus": 505,
        "pid": 300,
    }
    monkeypatch.setattr(commands.win32gui, "GetForegroundWindow", lambda: browser["hwnd"])
    monkeypatch.setattr(commands.win32gui, "GetWindowText", lambda h: browser["title"])
    monkeypatch.setattr(commands.win32process, "GetWindowThreadProcessId", lambda h: (1, browser["pid"]))
    monkeypatch.setattr(commands.win32api, "OpenProcess", lambda *a: 123)
    monkeypatch.setattr(commands.win32process, "GetModuleFileNameEx", lambda *a: browser["app_path"])
    monkeypatch.setattr(commands, "focus_control", lambda h: browser["focus"])
    monkeypatch.setattr(
        commands,
        "probe_field",
        lambda focus_hwnd=0: commands._query_uia_focus_from_objs(
            runtime_id=("uia", "long-doc"),
            is_password=False,
            is_read_only=False,
            get_doc_range=lambda: FakeBoundedUiaRange(0, len(doc_state["text"])),
            get_sel_ranges=lambda: [FakeBoundedUiaRange(doc_state["caret"], doc_state["caret"])],
        ),
    )

    def apply_lagged(ch, so_far):
        # Model real Windows SendInput / AXTree IPC lag: typed chars take ~2 batches to commit into UIA.
        if len(so_far) > 2:
            commit_ch = so_far[-3]
            pos = doc_state["caret"]
            doc_state["text"] = doc_state["text"][:pos] + commit_ch + doc_state["text"][pos:]
            doc_state["caret"] = pos + 1

    si = wire_fake_send_input(monkeypatch, on_batch=apply_lagged)
    dest = tool._front_window()
    ok, card_info = tool._deliver_now_result("Hello huge doc!", 500, "dictation", dest=dest)
    assert ok is True and card_info is None
    assert si.text() == "Hello huge doc!"

    # Case B: External jump/lost position mid-typing inside the 100k doc aborts cleanly with Copy!
    doc_state["text"] = left_part + right_part
    doc_state["caret"] = 50000
    dest2 = tool._front_window()
    copied = []
    monkeypatch.setattr(vt, "set_clipboard_text", lambda txt: copied.append(txt))

    def jump_after_first(ch, so_far):
        if len(so_far) == 1:
            doc_state["text"] = doc_state["text"][:50000] + ch + doc_state["text"][50000:]
            doc_state["caret"] = 50001
        else:
            doc_state["caret"] = 100  # User clicked elsewhere in the huge doc!

    si2 = wire_fake_send_input(monkeypatch, on_batch=jump_after_first)
    ok2, info2 = tool._deliver_now_result("Aborted dictation", 500, "dictation", dest=dest2)
    assert ok2 is False and info2 and info2[0] == "Cleaned text ready"
    assert len(si2.text()) <= 2
    assert tool.cards and "Copy" in button_map(tool.cards[-1])


def test_rc4b_stop_latch_quits_when_signaled_during_startup(monkeypatch):
    import queue

    class FakeEvent:
        def __init__(self, initial=False):
            self.set_flag = threading.Event()
            if initial:
                self.set_flag.set()

    events = []
    stop_ev_ref = []
    quit_calls = []

    monkeypatch.setattr(vt, "hide_console_windows", lambda: None)
    monkeypatch.setattr(vt.screen_layout, "make_dpi_aware", lambda: None)
    monkeypatch.setattr(vt, "daily_running", lambda: False)
    monkeypatch.setattr(vt, "_open_log", lambda: None)
    monkeypatch.setattr(vt, "_start_settings", lambda: None)
    monkeypatch.setattr(vt.win32event, "CreateMutex", lambda *a: 1)
    monkeypatch.setattr(vt.win32api, "GetLastError", lambda: 0)

    def fake_create_event(sa, manual, init, name):
        ev = FakeEvent(init)
        events.append((name, ev))
        if "Chirpy-Stop-" in name:
            stop_ev_ref.append(ev)
        return ev

    def fake_wait(ev, ms):
        if isinstance(ev, FakeEvent):
            ev.set_flag.wait()
        else:
            threading.Event().wait(5.0)
        return 0

    monkeypatch.setattr(vt.win32event, "CreateEvent", fake_create_event)
    monkeypatch.setattr(vt.win32event, "WaitForSingleObject", fake_wait)

    class DelayedVoiceTool:
        def __init__(self, *a, **k):
            # Signal Local\Chirpy-Stop-* BEFORE VoiceTool finishes constructing (tool is still None in main)!
            stop_ev_ref[0].set_flag.set()
            time.sleep(0.05)
            self.ui = queue.Queue()
            self.test_mode = False

        def _quit(self):
            quit_calls.append("quit")

        def _open_app(self):
            quit_calls.append("open")

        def run(self, hardware=True):
            # Drain ui queue once as mainloop would:
            deadline = time.monotonic() + 0.5
            while time.monotonic() < deadline and not quit_calls:
                try:
                    self.ui.get(timeout=0.05)()
                except queue.Empty:
                    pass

    monkeypatch.setattr(vt, "VoiceTool", DelayedVoiceTool)
    vt.main()
    assert "quit" in quit_calls, "Stop signal during VoiceTool initialization must latch and invoke tool._quit!"


# ==============================================================================
# Focused 8d8722c4 recheck repairs (findings 1-3)
# ==============================================================================

def test_rc5_1_destination_identity_repeated_text_long_selection_512_crossing_and_password(monkeypatch):
    doc_state = {"text": "A" * 2000, "caret": 600, "sel_start": 600, "sel_end": 600, "get_calls": []}

    class FakeUnitRange:
        def __init__(self, s, e):
            self.s, self.e = s, e

        def clone(self):
            return FakeUnitRange(self.s, self.e)

        def compare_endpoints(self, src_end, target, target_end):
            a = self.s if src_end == 0 else self.e
            b = target.s if target_end == 0 else target.e
            return -1 if a < b else (1 if a > b else 0)

        def move_endpoint_by_range(self, end_id, target, target_end):
            val = target.s if target_end == 0 else target.e
            if end_id == 0:
                self.s = val
            else:
                self.e = val

        def move_endpoint_by_unit(self, end_id, unit, count):
            if end_id == 0:
                new_pos = max(0, min(len(doc_state["text"]), self.s + int(count)))
                delta = new_pos - self.s
                self.s = new_pos
                return delta
            new_pos = max(0, min(len(doc_state["text"]), self.e + int(count)))
            delta = new_pos - self.e
            self.e = new_pos
            return delta

        def get_text(self, max_len):
            doc_state["get_calls"].append(int(max_len))
            assert 0 < max_len <= 16386, f"Unbounded get_text: {max_len}"
            return doc_state["text"][self.s:self.e][:max_len]

        def release(self):
            pass

    def probe_doc(pw=False):
        return commands._query_uia_focus_from_objs(
            runtime_id=("uia", "editor"),
            is_password=pw,
            is_read_only=False,
            get_doc_range=lambda: FakeUnitRange(0, len(doc_state["text"])),
            get_sel_ranges=lambda: [FakeUnitRange(doc_state["sel_start"], doc_state["sel_end"])],
        )

    # 1a: 2,000 identical 'A's -> offset 600 vs 900 MUST differ and refuse ordinary paste!
    snap_600 = probe_doc()
    doc_state["sel_start"] = doc_state["sel_end"] = doc_state["caret"] = 900
    snap_900 = probe_doc()
    assert snap_600["selection_state"][0] == "none"
    assert snap_600["selection_state"] != snap_900["selection_state"], (
        "Caret move inside 2,000 identical characters must change selection_state!"
    )
    tool = make_tool(monkeypatch)
    win_600 = verified_win(selection_state=snap_600["selection_state"]) | {"caret_window": snap_600.get("caret_window")}
    win_900 = verified_win(selection_state=snap_900["selection_state"]) | {"caret_window": snap_900.get("caret_window")}
    assert tool._destination_problem(win_600, win_900) == "changed"

    # Saturation (> _UIA_OFFSET_CAP) where start cannot be verified against doc_rng must fail closed:
    huge = "B" * (commands._UIA_OFFSET_CAP + 500)
    doc_state["text"] = huge
    doc_state["sel_start"] = doc_state["sel_end"] = commands._UIA_OFFSET_CAP + 200
    snap_sat = probe_doc()
    assert snap_sat["selection_state"] == ("unreadable", None)

    # 1b: Nonempty selection past 512 and at 50,000 chars MUST NOT raise TypeError or mark unreadable!
    for off in (700, 50000):
        doc_state["text"] = ("a" * off) + "selected" + ("z" * 100)
        doc_state["sel_start"], doc_state["sel_end"] = off, off + 8
        snap_sel = probe_doc()
        assert snap_sel["selection_state"][0] == "selected" and snap_sel["selection_state"][1] is not None
        assert snap_sel["selection_state"][1].startswith(f"{off}:{off + 8}:")
        assert snap_sel.get("selection_probe_id") == commands.selection_identity("selected")
        doc_state["sel_start"] = off + 1
        snap_moved = probe_doc()
        w_sel = verified_win(selection_state=snap_sel["selection_state"]) | {"selection_probe_id": snap_sel.get("selection_probe_id")}
        w_moved = verified_win(selection_state=snap_moved["selection_state"]) | {"selection_probe_id": snap_moved.get("selection_probe_id")}
        assert tool._destination_problem(w_sel, w_moved) == "changed"

    # 1c: Transition at exact 512 chars AND Unicode replacement of selection at 50,000 both succeed!
    doc_state["text"] = "a" * 512
    doc_state["sel_start"] = doc_state["sel_end"] = doc_state["caret"] = 512
    cb = FakeClipboard({15: ("C:\\fake\\file.txt",)})
    wire_fake_clipboard(monkeypatch, cb)
    tool_512 = make_tool(monkeypatch)
    browser = {
        "hwnd": 500,
        "app_path": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
        "title": "Editor - Chrome",
        "focus": 505,
        "pid": 300,
    }
    monkeypatch.setattr(commands.win32gui, "GetForegroundWindow", lambda: browser["hwnd"])
    monkeypatch.setattr(commands.win32gui, "GetWindowText", lambda h: browser["title"])
    monkeypatch.setattr(commands.win32process, "GetWindowThreadProcessId", lambda h: (1, browser["pid"]))
    monkeypatch.setattr(commands.win32api, "OpenProcess", lambda *a: 123)
    monkeypatch.setattr(commands.win32process, "GetModuleFileNameEx", lambda *a: browser["app_path"])
    monkeypatch.setattr(commands, "focus_control", lambda h: browser["focus"])
    monkeypatch.setattr(commands, "probe_field", lambda focus_hwnd=0: probe_doc())

    def insert_char_512(ch, so_far):
        s, e = doc_state["sel_start"], doc_state["sel_end"]
        pos = s if s != e else doc_state["caret"]
        end = e if s != e else doc_state["caret"]
        doc_state["text"] = doc_state["text"][:pos] + ch + doc_state["text"][end:]
        doc_state["caret"] = doc_state["sel_start"] = doc_state["sel_end"] = pos + 1

    si_512 = wire_fake_send_input(monkeypatch, on_batch=insert_char_512)
    dest_512 = tool_512._front_window()
    ok_512, info_512 = tool_512._deliver_now_result("word", 500, "dictation", dest=dest_512)
    assert ok_512 is True and info_512 is None, f"Failed crossing 512 chars: {info_512}"
    assert si_512.text() == "word"
    assert doc_state["text"] == ("a" * 512) + "word"

    doc_state["text"] = ("a" * 50000) + "selected" + ("z" * 20)
    doc_state["sel_start"], doc_state["sel_end"], doc_state["caret"] = 50000, 50008, 50000
    dest_50k = tool_512._front_window()
    sel_ctx_50k = dict(dest_50k) | {"selection_id": dest_50k["selection_probe_id"]}
    assert tool_512._selection_problem(sel_ctx_50k, dest_50k, recopy=False) is None
    ok_50k, info_50k = tool_512._deliver_now_result("fixed", 500, "dictation", dest=dest_50k)
    assert ok_50k is True and info_50k is None, f"Failed Unicode replacement at 50000: {info_50k}"
    assert doc_state["text"] == ("a" * 50000) + "fixed" + ("z" * 20)

    # 1d: Native Edit & UIA collapsed password fields are consistent ("none", None), succeed for ordinary
    # dictation, and still block nonempty password selections without reading password text!
    pw_state = {"sel": (3, 3), "text_queried": False}

    class FakePwUser32:
        def GetClassNameW(self, hwnd, buf, n):
            buf.value = "Edit"
            return 4

        def GetWindowLongW(self, hwnd, idx):
            return 0

        def SendMessageTimeoutW(self, hwnd, msg, wp, lp, flags, timeout, res):
            if msg == commands._EM_GETSEL:
                ctypes.cast(wp, ctypes.POINTER(ctypes.c_ulong))[0] = pw_state["sel"][0]
                ctypes.cast(lp, ctypes.POINTER(ctypes.c_ulong))[0] = pw_state["sel"][1]
                return 1
            if msg == commands._EM_GETPASSWORDCHAR:
                ctypes.cast(res, ctypes.POINTER(ctypes.c_size_t))[0] = 1
                return 1
            if msg in (commands._WM_GETTEXTLENGTH, commands._WM_GETTEXT):
                pw_state["text_queried"] = True
                return 0
            return 0

    monkeypatch.setattr(commands.ctypes.windll, "user32", FakePwUser32())
    native_pw = commands._native_edit_snapshot(20)
    uia_pw = probe_doc(pw=True)
    assert native_pw["selection_state"] == ("none", None)
    assert uia_pw["selection_state"] == ("none", None)
    assert pw_state["text_queried"] is False, "Must NEVER query password field text"

    wire_fake_clipboard(monkeypatch, FakeClipboard({13: "prev"}))
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win(focus=20, field_id=native_pw["field_id"], selection_state=native_pw["selection_state"]) | {"is_password": True})
    assert tool._destination_problem(tool._front_window(), tool._front_window()) is None
    ok_pw, _ = tool._deliver_now_result("pass", 10, "dictation", dest=tool._front_window())
    assert ok_pw is True

    # Nonempty selection in native password field still blocks cleanly:
    pw_state["sel"] = (1, 5)
    native_pw_sel = commands._native_edit_snapshot(20)
    assert native_pw_sel["selection_state"] == ("selected", None)
    bad_pw_win = verified_win(focus=20, field_id=native_pw_sel["field_id"], selection_state=native_pw_sel["selection_state"]) | {"is_password": True}
    assert tool._destination_problem(bad_pw_win, bad_pw_win) == "unchecked"


def test_rc5_2_failed_copy_reports_false_through_winhost_ui_api_and_html(monkeypatch):
    cb = FakeClipboard({2: 888999})
    wire_fake_clipboard(monkeypatch, cb)
    tool = make_tool(monkeypatch)
    host = vt.WinHost(tool)
    api = ui_api.API(host, vt.CONFIG, lambda cfg, ch: {"saved": True, "toast": "Saved"})

    # 1. Refusing Copy over existing bitmap returns False at every layer and preserves the bitmap!
    assert host.copy_text("Unsaved history item") is False
    res = api.call("copy", {"text": "Unsaved history item"})
    assert res == {"copied": False}, f"api_copy must propagate False rather than reporting copied=True: {res!r}"
    assert cb.data == {2: 888999}
    assert cb.empty_calls == 0

    # 2. Succeeding Copy over plain text reports True cleanly:
    cb_txt = FakeClipboard({13: "Prior plain text"})
    wire_fake_clipboard(monkeypatch, cb_txt)
    assert api.call("copy", {"text": "History entry"}) == {"copied": True}
    assert cb_txt.data.get(13) == "History entry"

    # 3. History UI HTML only displays "Copied" when r && r.copied is truthy:
    html_text = (APP_DIR / "ui" / "index.html").read_text(encoding="utf-8")
    m = re.search(r'if \(c\) \{[^\n]*\}', html_text)
    assert m, "Copy click handler missing in ui/index.html"
    handler = m.group(0)
    assert "r && r.copied" in handler or "r?.copied" in handler, (
        f"ui/index.html must check copied result before showing Copied toast: {handler!r}"
    )
    assert '"Copied"' in handler and "Couldn't copy" in handler

    # 4. Blocked dictation with History off preserves existing screenshot when Copy fails and keeps Recovery card open!
    wire_fake_clipboard(monkeypatch, cb)
    vt.CONFIG["keep_history"] = False
    state = {"hwnd": 10}
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win(hwnd=state["hwnd"]))
    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    state["hwnd"] = 20
    run_jobs(tool)
    assert tool.cards
    btns = button_map(tool.cards[-1])
    assert "Copy" in btns
    closed = []
    assert vt._run_card_action(lambda: closed.append(1), btns["Copy"]) is False
    assert closed == [], "Failed Copy action must keep Recovery card open cleanly"
    assert cb.data == {2: 888999}


def test_rc5_3_stop_ownership_rejects_relative_paths_across_all_four_entry_points(tmp_path):
    install_dir = tmp_path / "ChirpyRel"
    py_dir = install_dir / "python"
    py_dir.mkdir(parents=True)
    pyw = str(py_dir / "pythonw.exe")
    py = str(py_dir / "python.exe")

    cases = [
        (101, "pythonw.exe", pyw, f'"{pyw}" -s -E "{install_dir / "voicetool.py"}" --settings', True),
        (102, "python.exe", py, f'"{py}" "{install_dir / "light_start.py"}"', True),
        (301, "pythonw.exe", pyw, f'"{pyw}" -s -E "voicetool.py"', False),
        (302, "pythonw.exe", pyw, f'"{pyw}" ".\\voicetool.py"', False),
        (303, "pythonw.exe", pyw, f'"{pyw}" "\\voicetool.py"', False),
        (304, "pythonw.exe", pyw, f'"{pyw}" "C:voicetool.py"', False),
    ]
    cim_rows = ",\n        ".join(
        "[PSCustomObject]@{{ Name = '{n}'; ProcessId = {pid}; ExecutablePath = '{e}'; CommandLine = '{c}' }}".format(
            n=n, pid=pid, e=exe.replace("'", "''"), c=cmd.replace("'", "''")
        )
        for pid, n, exe, cmd, _ in cases
    )
    for fname in ("Stop Chirpy.cmd", "setup.ps1", "chirpy.iss", "uninstall.ps1"):
        fn_block = _extract_stop_matcher_ps(fname)
        probe = tmp_path / f"relcheck_{fname.replace(' ', '_').replace('.', '_')}.ps1"
        probe.write_text(
            f"""
$ErrorActionPreference = 'Stop'
$env:CHIRPY_FOLDER = '{str(install_dir).replace("'", "''")}'
function Get-CimInstance {{ param($ClassName); return @( {cim_rows} ) }}
{fn_block}
$got = @(Invoke-Check '{str(install_dir).replace("'", "''")}' | ForEach-Object {{ $_.ProcessId }})
ConvertTo-Json -InputObject $got -Compress
""",
            encoding="utf-8",
        )
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(probe)],
            capture_output=True, text=True,
        )
        assert res.returncode == 0, res.stdout + res.stderr
        assert json.loads(res.stdout.strip()) == [101, 102], f"{fname} accepted unresolved relative script path!"


def _uia_units(text):
    """Split text into UIA TextUnit_Character tokens where CRLF is 1 UIA unit returning 2 Python chars."""
    units = []
    i = 0
    while i < len(text):
        if text[i:i + 2] == "\r\n":
            units.append("\r\n")
            i += 2
        else:
            units.append(text[i])
            i += 1
    return units


def test_rc5_4_r3b_crlf_multiline_uia_and_long_selection(monkeypatch):
    # Realistic Windows 11 Notepad RichEditD2DPT / Chromium multiline CRLF document (>10 lines, >1000 chars)
    line = "Line item with multiple words and details here.\r\n"
    crlf_doc = line * 25  # 25 * 50 = 1250 Python chars, 1225 UIA character units
    doc_state = {"text": crlf_doc, "sel_start": 0, "sel_end": 0, "caret": 0}

    class FakeCrlfUiaRange:
        def __init__(self, s_unit, e_unit):
            self.s, self.e = s_unit, e_unit

        def _total(self):
            return len(_uia_units(doc_state["text"]))

        def clone(self):
            return FakeCrlfUiaRange(self.s, self.e)

        def compare_endpoints(self, src_end, target, target_end):
            a = self.s if src_end == 0 else self.e
            b = target.s if target_end == 0 else target.e
            return -1 if a < b else (1 if a > b else 0)

        def move_endpoint_by_range(self, end_id, target, target_end):
            val = target.s if target_end == 0 else target.e
            if end_id == 0:
                self.s = val
            else:
                self.e = val

        def move_endpoint_by_unit(self, end_id, unit, count):
            total = self._total()
            if end_id == 0:
                nxt = max(0, min(total, self.s + int(count)))
                delta = nxt - self.s
                self.s = nxt
                return delta
            nxt = max(0, min(total, self.e + int(count)))
            delta = nxt - self.e
            self.e = nxt
            return delta

        def get_text(self, max_len):
            assert 0 < max_len <= 16386, f"Unbounded get_text: {max_len}"
            return "".join(_uia_units(doc_state["text"])[self.s:self.e])[:max_len]

        def release(self):
            pass

    def probe_crlf():
        return commands._query_uia_focus_from_objs(
            runtime_id=("uia", "notepad"),
            is_password=False,
            is_read_only=False,
            get_doc_range=lambda: FakeCrlfUiaRange(0, len(_uia_units(doc_state["text"]))),
            get_sel_ranges=lambda: [FakeCrlfUiaRange(doc_state["sel_start"], doc_state["sel_end"])],
        )

    # Top (pos=0, >256 chars after caret containing many \r\n), middle (>512 before & >256 after), and end:
    total_units = len(_uia_units(crlf_doc))
    for unit_pos in (0, total_units // 2, total_units):
        doc_state["caret"] = doc_state["sel_start"] = doc_state["sel_end"] = unit_pos
        snap = probe_crlf()
        assert snap["selection_state"][0] == "none" and snap["selection_state"][1] is not None, (
            f"CRLF UIA probe failed closed at unit_pos={unit_pos}: {snap!r}"
        )
        assert snap.get("caret_window") is not None

    # Selection past char 512 (offset ~600 UIA units with CRLF before it) works cleanly without TypeError:
    doc_state["sel_start"], doc_state["sel_end"] = 600, 610
    sel_snap = probe_crlf()
    assert sel_snap["selection_state"][0] == "selected" and sel_snap["selection_state"][1] is not None

    # Dictating 20 newlines + words in middle of CRLF doc via Unicode fallback (CF_HDROP on clipboard):
    doc_state["caret"] = doc_state["sel_start"] = doc_state["sel_end"] = total_units // 2
    cb = FakeClipboard({15: ("C:\\fake\\file.txt",)})
    wire_fake_clipboard(monkeypatch, cb)
    tool = make_tool(monkeypatch)
    notepad = {
        "hwnd": 600,
        "app_path": "C:\\Windows\\System32\\notepad.exe",
        "title": "Notes.txt - Notepad",
        "focus": 605,
        "pid": 400,
    }
    monkeypatch.setattr(commands.win32gui, "GetForegroundWindow", lambda: notepad["hwnd"])
    monkeypatch.setattr(commands.win32gui, "GetWindowText", lambda h: notepad["title"])
    monkeypatch.setattr(commands.win32process, "GetWindowThreadProcessId", lambda h: (1, notepad["pid"]))
    monkeypatch.setattr(commands.win32api, "OpenProcess", lambda *a: 123)
    monkeypatch.setattr(commands.win32process, "GetModuleFileNameEx", lambda *a: notepad["app_path"])
    monkeypatch.setattr(commands, "focus_control", lambda h: notepad["focus"])
    monkeypatch.setattr(commands, "probe_field", lambda focus_hwnd=0: probe_crlf())

    def insert_crlf_batch(chunk, so_far):
        units = _uia_units(doc_state["text"])
        pos = doc_state["caret"]
        # Real Windows Notepad converts Enter (\n) to \r\n (1 UIA unit)!
        inserted = ["\r\n" if ch == "\n" else ch for ch in chunk]
        doc_state["text"] = "".join(units[:pos] + inserted + units[pos:])
        doc_state["caret"] = doc_state["sel_start"] = doc_state["sel_end"] = pos + len(inserted)

    si = wire_fake_send_input(monkeypatch, on_batch=insert_crlf_batch)
    payload = ("Alpha line\n" * 18) + "Final line."
    dest = tool._front_window()
    ok, info = tool._deliver_now_result(payload, 600, "dictation", dest=dest)
    assert ok is True and info is None, f"CRLF multiline Unicode delivery failed: {info}"
    assert si.text() == payload


def test_rc6_1_stop_chirpy_cmd_survives_real_cmd_batch_parsing_and_ast(tmp_path):
    raw_bytes = (APP_DIR / "Stop Chirpy.cmd").read_bytes()
    assert b"\r\r\n" not in raw_bytes, "CRCRLF detected in Stop Chirpy.cmd"
    text = raw_bytes.decode("utf-8")
    assert len(text) < 6000, f"Stop Chirpy.cmd unexpectedly long: {len(text)}"
    m = re.search(r'-Command\s+"(.+?)"\s*\r?\nif errorlevel', text, re.DOTALL)
    assert m, "PowerShell -Command block missing in Stop Chirpy.cmd"
    cmd_body = m.group(1)
    assert "%" not in cmd_body, "PowerShell -Command inside .cmd must contain zero '%' (use -band 1, never %)"

    # Exercise real cmd.exe batch parsing by routing the executable token to Python (captures argv cleanly; never invokes Stop-Process/Cim).
    capture_py = tmp_path / "cap_args.py"
    captured_out = tmp_path / "captured.json"
    capture_py.write_text(
        f"import json, pathlib, sys; pathlib.Path(r'{captured_out}').write_text(json.dumps(sys.argv[1:]), encoding='utf-8')\n",
        encoding="utf-8",
    )
    probe_dir = tmp_path / "Dir & (Test) [1]"
    probe_dir.mkdir()
    probe_cmd = probe_dir / "Stop Chirpy.cmd"
    rewritten = re.sub(
        r'"%SystemRoot%\\System32\\WindowsPowerShell\\v1\.0\\powershell\.exe"',
        lambda _m: f'"{sys.executable}" "{capture_py}"',
        text,
        count=1,
    )
    assert rewritten != text
    probe_cmd.write_bytes(rewritten.encode("utf-8"))

    cmd_res = subprocess.run(["cmd.exe", "/d", "/c", "call", str(probe_cmd)], capture_output=True, text=True)
    assert cmd_res.returncode == 0, cmd_res.stdout + cmd_res.stderr
    argv = json.loads(captured_out.read_text(encoding="utf-8"))
    assert "-Command" in argv, argv
    ps_script = argv[argv.index("-Command") + 1]
    assert "-NonInteractive" in argv
    assert "($bs -band 1)" in ps_script and "[char]::IsWhiteSpace($c)" in ps_script

    ast_script = tmp_path / "parse_ast.ps1"
    payload_ps = tmp_path / "received.ps1"
    payload_ps.write_text(ps_script, encoding="utf-8")
    ast_script.write_text(
        f"""
$ErrorActionPreference = 'Stop'
$tokens = $null
$errs = $null
[void][System.Management.Automation.Language.Parser]::ParseFile('{str(payload_ps).replace("'", "''")}', [ref]$tokens, [ref]$errs)
if ($errs.Count -ne 0) {{
    $errs | ForEach-Object {{ Write-Error $_.ToString() }}
    exit 1
}}
Write-Output 'AST_OK'
""",
        encoding="utf-8",
    )
    ps_res = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(ast_script)],
        capture_output=True, text=True,
    )
    assert ps_res.returncode == 0 and "AST_OK" in ps_res.stdout, ps_res.stdout + ps_res.stderr


def test_rc6_2_usual_words_cache_reflects_updates_with_unchanged_mtime_and_size(tmp_path, monkeypatch):
    import usual_words

    usual_path = tmp_path / "usual_words.json"
    hist_path = tmp_path / "history.jsonl"
    monkeypatch.setattr(usual_words, "_cache", {})

    real_stat = os.stat
    fixed_ns = 1_700_000_000_000_000_000

    def coarse_stat(path, *a, **kw):
        st = real_stat(path, *a, **kw)
        if Path(path) == usual_path:
            # Simulate coarse NTFS tick (~15.6ms) and no inode change on fast sequential writes:
            return os.stat_result((st.st_mode, 0, st.st_dev, st.st_nlink, st.st_uid, st.st_gid, st.st_size, fixed_ns, fixed_ns, fixed_ns))
        return st

    monkeypatch.setattr(usual_words.os, "stat", coarse_stat)

    phrase = "Restart the kubernetes cluster."
    for _ in range(3):
        hist_path.open("a", encoding="utf-8").write(json.dumps({"text": phrase}) + "\n")
        # Trigger _load cache population before write (just like voicetool._dictate does via apply -> count_dictation!)
        usual_words.apply(usual_path, phrase, after=3, on=True)
        assert usual_words.count_dictation(usual_path, phrase, history=hist_path, on=True, changed=False) is True

    fixed, count = usual_words.apply(usual_path, "Restart the kubernetis cluster.", after=3, on=True)
    assert count == 1 and fixed == "Restart the kubernetes cluster.", (
        f"Stale usual_words cache missed same-mtime/same-size update: {fixed!r} (count={count})"
    )


def test_rc7_1_chrome_uia_overshoot_clamps_to_doc_and_blocks_wrong_field(monkeypatch):
    # Models real Chromium Blink UIA behavior from chrome-uia-diag.json:
    # DocumentRange stays scoped to the focused control, whereas MoveEndpointByUnit walks across
    # surrounding DOM text outside DocumentRange!
    page_prefix = "Chrome UIA Probe Fixture\nPrimary textarea\n"  # 42 chars
    page_suffix = "\n\nSingle-line input\n\ufffc\n\nOther textarea (wrong-field test)\nOther control baseline"  # 81 chars
    state = {
        "field": "Hello world",
        "sel_start": 11,
        "sel_end": 11,
        "suffix": page_suffix,
        "get_calls": [],
        "runtime_id": ("uia", "primary_ta"),
    }

    def full_page():
        return page_prefix + state["field"] + state["suffix"]

    class FakeChromeOvershootRange:
        def __init__(self, s, e):
            self.s, self.e = s, e

        def clone(self):
            return FakeChromeOvershootRange(self.s, self.e)

        def compare_endpoints(self, src_end, target, target_end):
            a = self.s if src_end == 0 else self.e
            b = target.s if target_end == 0 else target.e
            return -1 if a < b else (1 if a > b else 0)

        def move_endpoint_by_range(self, end_id, target, target_end):
            val = target.s if target_end == 0 else target.e
            if end_id == 0:
                self.s = val
            else:
                self.e = val

        def move_endpoint_by_unit(self, end_id, unit, count):
            total = len(full_page())
            if end_id == 0:
                nxt = max(0, min(total, self.s + int(count)))
                delta = nxt - self.s
                self.s = nxt
                return delta
            nxt = max(0, min(total, self.e + int(count)))
            delta = nxt - self.e
            self.e = nxt
            return delta

        def get_text(self, max_len):
            state["get_calls"].append((self.s, self.e, int(max_len)))
            assert 0 < max_len <= 16386, f"Unbounded UIA get_text: {max_len}"
            return full_page()[self.s:self.e][:max_len]

        def release(self):
            pass

    def probe_chrome(sel_override=None):
        off0 = len(page_prefix)
        doc_rng = FakeChromeOvershootRange(off0, off0 + len(state["field"]))
        if sel_override is None:
            sel_rng = FakeChromeOvershootRange(off0 + state["sel_start"], off0 + state["sel_end"])
        else:
            sel_rng = sel_override
        t0 = time.perf_counter()
        res = commands._query_uia_focus_from_objs(
            runtime_id=state["runtime_id"],
            is_password=False,
            is_read_only=False,
            get_doc_range=lambda: doc_rng,
            get_sel_ranges=lambda: [sel_rng],
        )
        assert (time.perf_counter() - t0) < 0.12
        return res

    tool = make_tool(monkeypatch)

    # 1. ta_short_end ("Hello world", caret 11): overshoot (-53, +81) must clamp strictly to doc_rng ("Hello world", "")
    snap_end = probe_chrome()
    assert snap_end["selection_state"][0] == "none"
    assert snap_end["selection_state"][1].startswith("caret:11:11:")
    assert snap_end["caret_window"] == ("Hello world", "")
    assert "Chrome UIA Probe" not in snap_end["caret_window"][0]
    assert "Other textarea" not in snap_end["caret_window"][1]

    # 2. ta_short_mid ("Hello world", caret 5)
    state["sel_start"] = state["sel_end"] = 5
    snap_mid = probe_chrome()
    assert snap_mid["selection_state"][1].startswith("caret:5:11:")
    assert snap_mid["caret_window"] == ("Hello", " world")
    w_end = verified_win(selection_state=snap_end["selection_state"]) | {"caret_window": snap_end["caret_window"]}
    w_mid = verified_win(selection_state=snap_mid["selection_state"]) | {"caret_window": snap_mid["caret_window"]}
    assert tool._destination_problem(w_end, w_mid) == "changed"

    # 3. Repeated 2,000 'A's with overshoot at 600 vs 900 must produce distinct in-field carets!
    state["field"] = "A" * 2000
    state["sel_start"] = state["sel_end"] = 600
    s600 = probe_chrome()
    state["sel_start"] = state["sel_end"] = 900
    s900 = probe_chrome()
    assert s600["selection_state"][1].startswith("caret:600:2000:")
    assert s900["selection_state"][1].startswith("caret:900:2000:")
    assert len(s600["caret_window"][0]) == 512 and set(s600["caret_window"][0]) == {"A"}
    assert "Chrome UIA Probe" not in s600["caret_window"][0]
    assert tool._destination_problem(
        verified_win(selection_state=s600["selection_state"]) | {"caret_window": s600["caret_window"]},
        verified_win(selection_state=s900["selection_state"]) | {"caret_window": s900["caret_window"]},
    ) == "changed"

    # 4. Selection 560..578 in 628-char field (with prefix overshoot -602): exact verified signature, zero prefix leakage!
    prefix_560 = ("midword " * 70)[:560]
    sel_tok = "SELECTED_SPAN_END "
    tail_50 = ("tail " * 10)[:50]
    state["field"] = prefix_560 + sel_tok + tail_50
    state["sel_start"], state["sel_end"] = 560, 578
    s_sel = probe_chrome()
    assert s_sel["selection_state"][0] == "selected" and s_sel["selection_state"][1] is not None
    expected_l_hash = hashlib.sha256(prefix_560[-512:].encode("utf-16-le")).hexdigest()[:12]
    assert s_sel["selection_state"][1] == f"560:578:{expected_l_hash}:{commands.selection_identity(sel_tok)}"
    assert s_sel.get("selection_probe_id") == commands.selection_identity(sel_tok)

    # 5. Giant surrounding web page (> _UIA_OFFSET_CAP) around short field still clamps cleanly to doc_rng:
    state["field"] = "Hello world"
    state["sel_start"] = state["sel_end"] = 11
    state["suffix"] = "Z" * 80000
    snap_huge_page = probe_chrome()
    assert snap_huge_page["selection_state"][1].startswith("caret:11:11:")
    assert snap_huge_page["caret_window"] == ("Hello world", "")
    state["suffix"] = page_suffix

    # 6. Oversized > _UIA_MAX_RAW_CHARS field with overshoot MUST fail closed without truncation:
    state["field"] = "B" * 30000
    state["sel_start"] = state["sel_end"] = 20000
    snap_over = probe_chrome()
    assert snap_over["selection_state"] == ("unreadable", None)

    # 7. Wrong-field isolation: range outside doc_rng fails closed without reading across fields, and switching control blocks!
    state["field"] = "Hello world"
    state["sel_start"] = state["sel_end"] = 11
    state["get_calls"].clear()
    wrong_range_after = FakeChromeOvershootRange(len(page_prefix) + len(state["field"]) + 10, len(page_prefix) + len(state["field"]) + 15)
    snap_outside = probe_chrome(sel_override=wrong_range_after)
    assert snap_outside["selection_state"] == ("unreadable", None)
    wrong_collapsed_before = FakeChromeOvershootRange(5, 5)
    snap_outside_left = probe_chrome(sel_override=wrong_collapsed_before)
    assert snap_outside_left["selection_state"] == ("unreadable", None)

    # Field switch inside same Chrome HWND:
    snap_a = probe_chrome()
    state["runtime_id"] = ("uia", "other_ta")
    state["field"] = "Other control baseline"
    state["sel_start"] = state["sel_end"] = 10
    snap_b = probe_chrome()
    assert tool._destination_problem(
        verified_win(field_id=snap_a["field_id"], selection_state=snap_a["selection_state"]),
        verified_win(field_id=snap_b["field_id"], selection_state=snap_b["selection_state"]),
    ) == "changed"

    # 8. Empty Chrome <input> ("\ufffc" placeholder) succeeds end-to-end via CF_HDROP Unicode fallback without aborting after 1st char!
    state["runtime_id"] = ("uia", "inp_empty")
    state["field"] = "\ufffc"
    state["sel_start"] = state["sel_end"] = 0
    cb = FakeClipboard({15: ("C:\\fake\\file.txt",)})
    wire_fake_clipboard(monkeypatch, cb)
    tool_inp = make_tool(monkeypatch)
    browser = {
        "hwnd": 700,
        "app_path": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
        "title": "Chrome UIA Probe - Google Chrome",
        "focus": 705,
        "pid": 500,
    }
    monkeypatch.setattr(commands.win32gui, "GetForegroundWindow", lambda: browser["hwnd"])
    monkeypatch.setattr(commands.win32gui, "GetWindowText", lambda h: browser["title"])
    monkeypatch.setattr(commands.win32process, "GetWindowThreadProcessId", lambda h: (1, browser["pid"]))
    monkeypatch.setattr(commands.win32api, "OpenProcess", lambda *a: 123)
    monkeypatch.setattr(commands.win32process, "GetModuleFileNameEx", lambda *a: browser["app_path"])
    monkeypatch.setattr(commands, "focus_control", lambda h: browser["focus"])
    monkeypatch.setattr(commands, "probe_field", lambda focus_hwnd=0: probe_chrome())

    def insert_into_inp(ch, so_far):
        if state["field"] == "\ufffc":
            state["field"] = ""
        pos = state["sel_start"]
        state["field"] = state["field"][:pos] + ch + state["field"][pos:]
        state["sel_start"] = state["sel_end"] = pos + 1

    si = wire_fake_send_input(monkeypatch, on_batch=insert_into_inp)
    dest_inp = tool_inp._front_window()
    assert dest_inp["caret_window"] == ("", "\ufffc")
    ok_inp, info_inp = tool_inp._deliver_now_result("Hello", 700, "dictation", dest=dest_inp)
    assert ok_inp is True and info_inp is None, f"Empty Chrome input Unicode delivery failed: {info_inp}"
    assert si.text() == "Hello" and state["field"] == "Hello"
    assert cb.data == {15: ("C:\\fake\\file.txt",)} and cb.empty_calls == 0


def test_rc8_1_utf16_bounded_reads_reject_truncated_emoji_prefixes_and_selections(monkeypatch):
    # Models Windows COM BSTR GetText(max_units) capping by UTF-16 code units, not Python codepoints,
    # alongside Chrome MoveEndpointByUnit DOM overshoot.
    page_prefix = "Page Header\n"
    page_suffix = "\nFooter"
    doc = {"field": "\U0001F680" + ("A" * 20000), "sel_start": 17000, "sel_end": 17001}

    def full_page():
        return page_prefix + doc["field"] + page_suffix

    class FakeUtf16OvershootRange:
        def __init__(self, s, e):
            self.s, self.e = s, e

        def clone(self):
            return FakeUtf16OvershootRange(self.s, self.e)

        def compare_endpoints(self, src_end, target, target_end):
            a = self.s if src_end == 0 else self.e
            b = target.s if target_end == 0 else target.e
            return -1 if a < b else (1 if a > b else 0)

        def move_endpoint_by_range(self, end_id, target, target_end):
            val = target.s if target_end == 0 else target.e
            if end_id == 0:
                self.s = val
            else:
                self.e = val

        def move_endpoint_by_unit(self, end_id, unit, count):
            total = len(full_page())
            if end_id == 0:
                nxt = max(0, min(total, self.s + int(count)))
                delta = nxt - self.s
                self.s = nxt
                return delta
            nxt = max(0, min(total, self.e + int(count)))
            delta = nxt - self.e
            self.e = nxt
            return delta

        def get_text(self, max_units):
            assert 0 < max_units <= 16386, f"Unbounded get_text({max_units})"
            seg = full_page()[self.s:self.e]
            raw = seg.encode("utf-16-le", "surrogatepass")
            return raw[: int(max_units) * 2].decode("utf-16-le", "surrogatepass")

        def release(self):
            pass

    def probe_utf16(use_unit=True):
        off0 = len(page_prefix)
        if not use_unit:
            class NonUnitRange:
                def __init__(self, s, e):
                    self._r = FakeUtf16OvershootRange(s, e)
                def clone(self):
                    c = self._r.clone()
                    return NonUnitRange(c.s, c.e)
                def compare_endpoints(self, se, t, te):
                    return self._r.compare_endpoints(se, t._r, te)
                def move_endpoint_by_range(self, eid, t, te):
                    return self._r.move_endpoint_by_range(eid, t._r, te)
                def get_text(self, mu):
                    return self._r.get_text(mu)
                def release(self):
                    pass

            doc_rng = NonUnitRange(off0, off0 + len(doc["field"]))
            sel_rng = NonUnitRange(off0 + doc["sel_start"], off0 + doc["sel_end"])
        else:
            doc_rng = FakeUtf16OvershootRange(off0, off0 + len(doc["field"]))
            sel_rng = FakeUtf16OvershootRange(off0 + doc["sel_start"], off0 + doc["sel_end"])
        return commands._query_uia_focus_from_objs(
            runtime_id=("uia", "utf16-editor"),
            is_password=False,
            is_read_only=False,
            get_doc_range=lambda: doc_rng,
            get_sel_ranges=lambda: [sel_rng],
        )

    tool = make_tool(monkeypatch)

    # 1. Counterexample from ef75bcac review:
    # Leading emoji (2 UTF-16 units) + 20,000 'A's; selecting 'A' at 17,000 vs 18,000 MUST NOT collide!
    doc["sel_start"], doc["sel_end"] = 17000, 17001
    s_17k = probe_utf16()
    doc["sel_start"], doc["sel_end"] = 18000, 18001
    s_18k = probe_utf16()
    assert s_17k["selection_state"] == ("selected", None)
    assert s_18k["selection_state"] == ("selected", None)
    assert tool._destination_problem(
        verified_win(selection_state=s_17k["selection_state"]),
        verified_win(selection_state=s_18k["selection_state"]),
    ) in ("changed", "unchecked")

    # Collapsed caret past UTF-16 cap in overshooting field also fails closed ("unreadable", None):
    doc["sel_start"] = doc["sel_end"] = 17000
    assert probe_utf16()["selection_state"] == ("unreadable", None)

    # Exact UTF-16 boundary: 1 emoji (2 u16) + 16,382 'A's = 16,384 u16 ACCEPTED; 16,383 'A's = 16,385 u16 REJECTED!
    doc["sel_start"], doc["sel_end"] = 16383, 16384  # prefix = 1 emoji + 16382 'A's = 16384 UTF-16 units
    s_edge_ok = probe_utf16()
    assert s_edge_ok["selection_state"][0] == "selected" and s_edge_ok["selection_state"][1] is not None
    assert s_edge_ok["selection_state"][1].startswith("16384:16385:")

    doc["sel_start"], doc["sel_end"] = 16384, 16385  # prefix = 1 emoji + 16383 'A's = 16385 UTF-16 units (> 16384)
    s_edge_bad = probe_utf16()
    assert s_edge_bad["selection_state"] == ("selected", None)

    # 2. Selection range itself exceeding 16,384 UTF-16 units (1 emoji + 16,383 'A's = 16,384 Python chars!) MUST reject:
    doc["sel_start"], doc["sel_end"] = 0, 16384
    assert probe_utf16()["selection_state"] == ("selected", None)

    # 3. Non-unit prefix fallback also checks UTF-16 code units:
    doc["sel_start"], doc["sel_end"] = 16384, 16385
    assert probe_utf16(use_unit=False)["selection_state"] == ("selected", None)
    doc["sel_start"] = doc["sel_end"] = 16384
    assert probe_utf16(use_unit=False)["selection_state"] == ("unreadable", None)

    # 4. Normal valid short/medium emoji cases work cleanly and distinguish movement:
    doc["field"] = "\U0001F680 Hello world \U0001F600"
    doc["sel_start"] = doc["sel_end"] = len(doc["field"])
    s_norm_end = probe_utf16()
    expected_u16 = len(doc["field"].encode("utf-16-le")) // 2
    assert s_norm_end["selection_state"][0] == "none"
    assert s_norm_end["selection_state"][1].startswith(f"caret:{expected_u16}:{expected_u16}:")
    assert s_norm_end["caret_window"] == (doc["field"], "")

    doc["sel_start"], doc["sel_end"] = 1, 7  # " Hello" right after leading emoji
    s_norm_sel = probe_utf16()
    assert s_norm_sel["selection_state"][0] == "selected"
    assert s_norm_sel["selection_state"][1].startswith("2:8:")
    assert s_norm_sel.get("selection_probe_id") == commands.selection_identity(" Hello")


# ==============================================================================
# Chirpy 1.1.1 Dec 14 repairs:
#   1. Approved screenshot/image-on-clipboard pause & recovery card policy
#   2. Exact 16,384 UTF-16 emoji Chrome UIA boundary without O(N) step walk
# ==============================================================================

IMAGE_CARD_MSG = "Your clipboard still has an image. You can try again or replace it with your words."


@pytest.mark.parametrize(
    "image_clip",
    [
        {2: 987654},          # CF_BITMAP
        {8: b"fake-dib"},     # CF_DIB
        {17: b"fake-dibv5"},  # CF_DIBV5
        {3: 111222},          # CF_METAFILEPICT
        {14: 333444},         # CF_ENHMETAFILE
    ],
)
def test_rc9_1_image_on_clipboard_pauses_typing_protects_image_and_offers_approved_controls(
    monkeypatch, isolated_env, image_clip
):
    cb = FakeClipboard(dict(image_clip))
    wire_fake_clipboard(monkeypatch, cb)
    si = wire_fake_send_input(monkeypatch)
    tapped = []

    class RecordingKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()

        def tap(self, k):
            tapped.append(k)

    monkeypatch.setattr(vt.keyboard, "Controller", RecordingKb)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)

    vt.CONFIG["keep_history"] = False
    tool = make_tool(monkeypatch)
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win())

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    run_jobs(tool)

    # Automatic typing MUST pause (0 SendInput, 0 Ctrl+V, 0 EmptyClipboard), image stays intact, zero disk writes!
    assert si.calls == []
    assert tapped == []
    assert cb.empty_calls == 0
    assert cb.data == image_clip
    assert not (isolated_env / "history.jsonl").exists()
    assert not (isolated_env / "usual_words.json").exists()

    # Exact approved message, 3 controls in exact order, and NO 60s auto-expiry!
    assert len(tool.cards) == 1
    title, body, buttons = tool.cards[-1]
    assert body == IMAGE_CARD_MSG
    assert [label for label, _ in buttons] == ["Retry", "Replace clipboard", "Close"]
    assert tool.card_seconds[-1] is None
    assert "Fictional dictation." in tool._pending_recovery.values()


def test_rc9_2_image_on_clipboard_retry_replace_close_and_failure_paths(monkeypatch, isolated_env):
    # 1. Retry while image is STILL on clipboard -> keeps image intact, types nothing, returns False (card stays open!)
    cb = FakeClipboard({2: 987654})
    wire_fake_clipboard(monkeypatch, cb)
    si = wire_fake_send_input(monkeypatch)
    tapped = []

    class RecordingKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()

        def tap(self, k):
            tapped.append(k)

    monkeypatch.setattr(vt.keyboard, "Controller", RecordingKb)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)

    vt.CONFIG["keep_history"] = False
    tool = make_tool(monkeypatch)
    state = {"win": verified_win()}
    monkeypatch.setattr(tool, "_front_window", lambda: dict(state["win"]))

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    run_jobs(tool)
    assert len(tool.cards) == 1
    btns = button_map(tool.cards[-1])

    closed = []
    assert vt._run_card_action(lambda: closed.append("closed"), btns["Retry"]) is False
    assert closed == []
    assert cb.data == {2: 987654}
    assert cb.empty_calls == 0
    assert tapped == [] and si.calls == []
    assert "Fictional dictation." in tool._pending_recovery.values()

    # 2. Clear the image (user pasted screenshot and copied plain text) -> Retry delivers cleanly & closes card!
    cb.data = {13: "Plain text after screenshot"}
    cb.seq += 1
    assert vt._run_card_action(lambda: closed.append("closed"), btns["Retry"]) is True
    assert closed == ["closed"]
    assert tapped == ["v"]
    assert cb.data == {13: "Plain text after screenshot"}
    assert tool._pending_recovery == {}
    assert not (isolated_env / "history.jsonl").exists()

    # 3. Retry after clearing image when target window switched -> NEVER types into wrong app, shows Copy card (no expiry)!
    tapped.clear()
    tool.cards.clear()
    tool.card_seconds.clear()
    cb.data = {2: 555666}
    cb.seq += 1
    tool._handle("trigger", tool.triggers[ALT], True, 3.0)
    tool._handle("trigger", tool.triggers[ALT], False, 4.0)
    run_jobs(tool)
    assert len(tool.cards) == 1
    btns_switch = button_map(tool.cards[-1])
    cb.data = {13: "Cleared image"}
    cb.seq += 1
    state["win"] = verified_win(hwnd=99, title="Other App")
    closed_sw = []
    assert vt._run_card_action(lambda: closed_sw.append("closed"), btns_switch["Retry"]) is False
    assert closed_sw == []
    assert tapped == []
    assert len(tool.cards) == 2
    assert tool.cards[-1][0] == "Not typed: you switched windows"
    assert tool.card_seconds[-1] is None
    assert "Copy" in button_map(tool.cards[-1])
    assert button_map(tool.cards[-1])["Copy"]() is True
    assert cb.data.get(13) == "Fictional dictation."
    assert tool._pending_recovery == {}

    # 4. Replace clipboard failure keeps words in memory and card OPEN; subsequent Replace clipboard succeeds & clears memory!
    state["win"] = verified_win(hwnd=10, title="Draft")
    tool.cards.clear()
    tool.card_seconds.clear()
    cb.data = {2: 777888}
    cb.seq += 1
    tool._handle("trigger", tool.triggers[ALT], True, 5.0)
    tool._handle("trigger", tool.triggers[ALT], False, 6.0)
    run_jobs(tool)
    btns_rep = button_map(tool.cards[-1])

    orig_set_text = cb.set_text
    monkeypatch.setattr(vt.win32clipboard, "SetClipboardText", lambda *a: (_ for _ in ()).throw(OSError("write failed")))
    closed_rep = []
    assert vt._run_card_action(lambda: closed_rep.append("closed"), btns_rep["Replace clipboard"]) is False
    assert closed_rep == []
    assert "Fictional dictation." in tool._pending_recovery.values()

    monkeypatch.setattr(vt.win32clipboard, "SetClipboardText", orig_set_text)
    assert vt._run_card_action(lambda: closed_rep.append("closed"), btns_rep["Replace clipboard"]) is True
    assert closed_rep == ["closed"]
    assert cb.data.get(13) == "Fictional dictation."
    assert 2 not in cb.data
    assert tool._pending_recovery == {}

    # 5. Close discards in-memory recovery text, leaves image untouched, writes nothing to disk!
    tool.cards.clear()
    cb.data = {2: 123987}
    cb.seq += 1
    cb.empty_calls = 0
    tool._handle("trigger", tool.triggers[ALT], True, 7.0)
    tool._handle("trigger", tool.triggers[ALT], False, 8.0)
    run_jobs(tool)
    assert "Fictional dictation." in tool._pending_recovery.values()
    button_map(tool.cards[-1])["Close"]()
    assert tool._pending_recovery == {}
    assert cb.data == {2: 123987}
    assert cb.empty_calls == 0
    assert not (isolated_env / "history.jsonl").exists()


def test_rc9_3_history_on_vs_off_unsaved_expiry_result_card_and_clean_quit(monkeypatch, isolated_env):
    # 1. History ON with image on clipboard: saves to History normally AND pauses typing with no-expiry card!
    cb = FakeClipboard({2: 444111})
    wire_fake_clipboard(monkeypatch, cb)
    vt.CONFIG["keep_history"] = True
    tool = make_tool(monkeypatch)
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win())

    tool._handle("trigger", tool.triggers[ALT], True, 1.0)
    tool._handle("trigger", tool.triggers[ALT], False, 2.0)
    run_jobs(tool)
    assert (isolated_env / "history.jsonl").is_file()
    assert "Fictional dictation." in (isolated_env / "history.jsonl").read_text(encoding="utf-8")
    assert tool.cards[-1][1] == IMAGE_CARD_MSG
    assert tool.card_seconds[-1] is None

    # 2. Other unsaved recovery cards when History is OFF (e.g. window switched) also do NOT auto-expire after 60s!
    vt.CONFIG["keep_history"] = False
    cb.data = {13: "Normal text"}
    cb.seq += 1
    tool.cards.clear()
    tool.card_seconds.clear()
    state = {"hwnd": 10}
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win(hwnd=state["hwnd"]))
    tool._handle("trigger", tool.triggers[ALT], True, 3.0)
    tool._handle("trigger", tool.triggers[ALT], False, 4.0)
    state["hwnd"] = 20
    run_jobs(tool)
    assert tool.cards and tool.cards[-1][0] == "Not typed: you switched windows"
    assert tool.card_seconds[-1] is None

    # 3. ResultCard.show(seconds=None) schedules ZERO after() timers; seconds=60 schedules 60000ms timer;
    #    and replacing a card inside an action does NOT close the newly shown replacement card!
    import win32gui

    after_calls = []
    destroyed = []

    class FakeCardWidget:
        def __init__(self, parent=None, **kw):
            self.parent, self.kw, self.children = parent, kw, []
            if parent is not None:
                parent.children.append(self)

        def pack(self, **kw): return self
        def configure(self, **kw): pass
        def overrideredirect(self, v): pass
        def attributes(self, *a): pass
        def update_idletasks(self): pass
        def update(self): pass
        def geometry(self, g): pass
        def winfo_reqwidth(self): return 320
        def winfo_reqheight(self): return 120
        def winfo_id(self): return 42
        def after(self, ms, fn): after_calls.append((ms, fn))
        def destroy(self): destroyed.append(self)

    fake_tk = SimpleNamespace(Toplevel=FakeCardWidget, Frame=FakeCardWidget, Label=FakeCardWidget, Button=FakeCardWidget)
    monkeypatch.setattr(vt, "tk", fake_tk)
    monkeypatch.setattr(vt.screen_layout, "work_area_and_dpi", lambda: ((0, 0, 1920, 1040), 96))
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 10)
    monkeypatch.setattr(win32gui, "GetParent", lambda h: 0)
    monkeypatch.setattr(win32gui, "GetWindowLong", lambda h, i: 0)
    monkeypatch.setattr(win32gui, "SetWindowLong", lambda h, i, v: 0)
    monkeypatch.setattr(win32gui, "SetForegroundWindow", lambda h: None)

    card = vt.ResultCard(FakeCardWidget())
    card.show("No expiry", IMAGE_CARD_MSG, buttons=[("Retry", lambda: False), ("Close", lambda: None)], seconds=None)
    assert after_calls == [], "seconds=None must NEVER schedule an auto-expiry timer"
    card.show("With expiry", "Body", buttons=[("Close", lambda: None)], seconds=60)
    assert len(after_calls) == 1 and after_calls[0][0] == 60000

    # Action that replaces the card and returns True must NOT destroy the new replacement card:
    def replace_card():
        card.show("Replacement", "Kept open", buttons=[("Close", lambda: None)], seconds=None)
        return True

    card.show("First", "Body", buttons=[("Retry", replace_card), ("Close", lambda: None)], seconds=None)
    first_win = card.win
    # Find the Retry button command:
    retry_btn = next(b for f in first_win.children for row in f.children for b in row.children if b.kw.get("text") == "Retry")
    retry_btn.kw["command"]()
    assert card.win is not None and card.win is not first_win
    assert card.win not in destroyed

    # 4. Shutdown (_quit) closes active card and clears in-memory recovery cleanly with zero hangs!
    tool.card = card
    tool._pending_recovery[99] = "Held in memory"
    tool._quit()
    assert tool._pending_recovery == {}
    assert tool._active_copy_token is None
    assert card.win is None


def test_rc9_4_chrome_utf16_exact_16384_boundary_skips_long_unit_walk_and_rejects_16385(monkeypatch):
    # Models real Chromium Blink UIA where DocumentRange is scoped to <textarea> and MoveEndpointByUnit
    # overshoots into surrounding DOM (and is slow/capped on 16,384 character steps!).
    page_prefix = "Chirpy synthetic editing fixture\nDictation draft\n"
    page_suffix = "\nIndependent draft\nKeep this line."
    state = {
        "field": "\U0001F680" + ("A" * 16382),  # 16,383 chars == 16,384 UTF-16 code units!
        "sel_start": 16383,
        "sel_end": 16383,
        "move_unit_steps": 0,
        "surrogate_safe_trunc": False,
        "trailing_layout_nl": False,
    }

    def full_page():
        tail = "\n" if state["trailing_layout_nl"] else ""
        return page_prefix + state["field"] + tail + page_suffix

    class FakeChromeBoundaryRange:
        def __init__(self, s, e):
            self.s, self.e = s, e

        def clone(self):
            return FakeChromeBoundaryRange(self.s, self.e)

        def compare_endpoints(self, src_end, target, target_end):
            a = self.s if src_end == 0 else self.e
            b = target.s if target_end == 0 else target.e
            return -1 if a < b else (1 if a > b else 0)

        def move_endpoint_by_range(self, end_id, target, target_end):
            val = target.s if target_end == 0 else target.e
            if end_id == 0:
                self.s = val
            else:
                self.e = val

        def move_endpoint_by_unit(self, end_id, unit, count):
            total = len(full_page())
            if end_id == 0:
                nxt = max(0, min(total, self.s + int(count)))
                delta = nxt - self.s
                self.s = nxt
            else:
                nxt = max(0, min(total, self.e + int(count)))
                delta = nxt - self.e
                self.e = nxt
            state["move_unit_steps"] += abs(delta)
            return delta

        def get_text(self, max_units):
            assert 0 < max_units <= 16386, f"Unbounded get_text({max_units})"
            seg = full_page()[self.s:self.e]
            raw = seg.encode("utf-16-le", "surrogatepass")
            cut = min(len(raw), int(max_units) * 2)
            if state["surrogate_safe_trunc"] and cut < len(raw) and cut >= 2:
                last_unit = int.from_bytes(raw[cut - 2:cut], "little")
                if 0xD800 <= last_unit <= 0xDBFF:
                    cut -= 2  # Never emit lone high surrogate at truncation boundary
            return raw[:cut].decode("utf-16-le", "surrogatepass")

        def release(self):
            pass

    def probe():
        state["move_unit_steps"] = 0
        off0 = len(page_prefix)
        doc_len = len(state["field"]) + (1 if state["trailing_layout_nl"] else 0)
        return commands._query_uia_focus_from_objs(
            runtime_id=("uia", "chrome-ta"),
            is_password=False,
            is_read_only=False,
            get_doc_range=lambda: FakeChromeBoundaryRange(off0, off0 + doc_len),
            get_sel_ranges=lambda: [FakeChromeBoundaryRange(off0 + state["sel_start"], off0 + state["sel_end"])],
        )

    # 1. Exact 16,384 UTF-16 code units ("\U0001F680" + "A" * 16382): ACCEPTED without walking 16k chars!
    snap_ok = probe()
    assert snap_ok["selection_state"][0] == "none"
    assert snap_ok["selection_state"][1].startswith("caret:16384:16384:")
    assert snap_ok["caret_window"] == ("A" * 512, "")
    assert state["move_unit_steps"] <= 4, f"Must not walk 16k chars with MoveEndpointByUnit, walked {state['move_unit_steps']}"

    # 2. Exact 16,384 UTF-16 prefix with Chrome trailing layout '\n' after caret -> ACCEPTED as caret:16384:16385!
    state["trailing_layout_nl"] = True
    snap_nl = probe()
    assert snap_nl["selection_state"][0] == "none"
    assert snap_nl["selection_state"][1].startswith("caret:16384:16385:")
    assert snap_nl["caret_window"] == ("A" * 512, "\n")
    state["trailing_layout_nl"] = False

    # 3. 16,385 UTF-16 code units ("\U0001F680" + "A" * 16383): REJECTED (fails closed)!
    state["field"] = "\U0001F680" + ("A" * 16383)
    state["sel_start"] = state["sel_end"] = len(state["field"])
    snap_over = probe()
    assert snap_over["selection_state"] == ("unreadable", None)
    assert state["move_unit_steps"] <= 4

    # 4. Surrogate-pair boundary defense: ("A" * 16384) + "\U0001F680" (16,386 UTF-16 units) MUST STILL fail closed
    #    even when provider avoids splitting the surrogate pair at odd cut lengths!
    state["surrogate_safe_trunc"] = True
    state["field"] = ("A" * 16384) + "\U0001F680"
    state["sel_start"] = state["sel_end"] = len(state["field"])
    snap_surr = probe()
    assert snap_surr["selection_state"] == ("unreadable", None)
    state["surrogate_safe_trunc"] = False

    # 5. Selection collision check past cap (17,000 vs 18,000): both return ("selected", None) with <= 4 unit steps!
    state["field"] = "\U0001F680" + ("A" * 20000)
    state["sel_start"], state["sel_end"] = 17000, 17004
    s17 = probe()
    assert s17["selection_state"] == ("selected", None) and state["move_unit_steps"] <= 4
    state["sel_start"], state["sel_end"] = 18000, 18004
    s18 = probe()
    assert s18["selection_state"] == ("selected", None) and state["move_unit_steps"] <= 4


def test_rc9_5_image_card_protected_from_late_restore_fail_png_format_and_teach(monkeypatch, isolated_env):
    # 1. Registered PNG format pauses automatic typing just like CF_BITMAP/CF_DIB/CF_DIBV5!
    cb_png = FakeClipboard({vt._cf_png: b"\x89PNG\r\n\x1a\nfake"})
    wire_fake_clipboard(monkeypatch, cb_png)
    si = wire_fake_send_input(monkeypatch)
    tool_png = make_tool(monkeypatch)
    monkeypatch.setattr(tool_png, "_front_window", lambda: verified_win())
    ok_png, _ = tool_png._deliver_now_result("PNG guarded words", 10, "dictation", dest=verified_win())
    assert ok_png is False
    assert si.calls == []
    assert cb_png.empty_calls == 0
    assert tool_png.cards[-1][1] == IMAGE_CARD_MSG
    assert [lbl for lbl, _ in tool_png.cards[-1][2]] == ["Retry", "Replace clipboard", "Close"]
    assert tool_png.card_seconds[-1] is None

    # 2. Late _on_restore_failed from Dictation 1 MUST NOT overwrite Dictation 2's active image-on-clipboard card!
    tool_iso = make_tool(monkeypatch)
    cb_iso = FakeClipboard({13: "Orig"})
    wire_fake_clipboard(monkeypatch, cb_iso)
    monkeypatch.setattr(vt, "RESTORE_RETRY_DELAYS", (0.04,))
    real_sleep = time.sleep
    monkeypatch.setattr(vt.time, "sleep", lambda s: real_sleep(0.002) if s < 0.1 else None)

    class FailFirstRestoreKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()

        def tap(self, k):
            cb_iso.open_errors = [OSError("locked")] * 80

    monkeypatch.setattr(vt.keyboard, "Controller", FailFirstRestoreKb)
    monkeypatch.setattr(tool_iso, "_front_window", lambda: verified_win(hwnd=10))
    ok1, _ = tool_iso._deliver_now_result("First dictated", 10, "dictation", dest=verified_win(hwnd=10))
    assert ok1 is True

    # Dictation 2 arrives with an image on the clipboard:
    cb_iso.open_errors.clear()
    cb_iso.data = {2: 999888}
    cb_iso.seq += 1
    ok2, _ = tool_iso._deliver_now_result("Protected words", 10, "dictation", dest=verified_win(hwnd=10))
    assert ok2 is False
    cards_before = len(tool_iso.cards)
    assert tool_iso.cards[-1][1] == IMAGE_CARD_MSG
    vt.wait_pending_restores(timeout=1.0)
    assert len(tool_iso.cards) == cards_before, "Late restore fail must NOT overwrite active image-on-clipboard card"

    # 3. Teach a word with an image on the clipboard: saves fix, keeps image intact, shows approved image card!
    tool_teach = make_tool(monkeypatch)
    cb_teach = FakeClipboard({2: 314159})
    wire_fake_clipboard(monkeypatch, cb_teach)
    monkeypatch.setattr(vt, "bring_to_front", lambda hwnd, tries=10: True)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)
    ctx_teach = dict(
        verified_win(selection_state=("selected", "0:9:orig")),
        selection="kubernets",
        selection_id=commands.selection_identity("kubernets"),
        selection_probe_id=commands.selection_identity("kubernets"),
    )
    monkeypatch.setattr(tool_teach, "_front_window", lambda: dict(ctx_teach))
    monkeypatch.setattr(tool_teach, "_recopy_selection", lambda target_pid=0, expected_probe=None, status=None: "kubernets")
    tool_teach._learn_typed("kubernets", "Kubernetes", 10, "kubernets", context=ctx_teach)

    assert corrections.load() == [("kubernets", "Kubernetes")]
    assert cb_teach.data == {2: 314159}
    assert cb_teach.empty_calls == 0
    assert tool_teach.cards[-1][1] == IMAGE_CARD_MSG
    assert [lbl for lbl, _ in tool_teach.cards[-1][2]] == ["Retry", "Replace clipboard", "Close"]
    assert tool_teach.card_seconds[-1] is None
    assert button_map(tool_teach.cards[-1])["Replace clipboard"]() is True
    assert cb_teach.data.get(13) == "Kubernetes"


# ==============================================================================
# Neon strong-review fix round (B1, B2, B3, N1, N2 on 0ccadc6a)
# ==============================================================================

@pytest.mark.parametrize(
    "locked_image_clip",
    [
        {2: 987654},          # CF_BITMAP
        {8: b"fake-dib"},     # CF_DIB
        {17: b"fake-dibv5"},  # CF_DIBV5
        {6: b"fake-tiff"},    # CF_TIFF
    ],
)
def test_rc10_b1_locked_clipboard_with_image_pauses_instead_of_unicode_fallback(monkeypatch, locked_image_clip):
    # Clipboard is momentarily held open by Snipping Tool / cbdhsvc -> OpenClipboard fails past retry window,
    # while lock-free IsClipboardFormatAvailable() still reports an image format!
    cb = FakeClipboard(dict(locked_image_clip))
    cb.open_errors = [OSError("clipboard locked")] * 60
    wire_fake_clipboard(monkeypatch, cb)
    si = wire_fake_send_input(monkeypatch)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)

    # 1. Lock-free clipboard_has_image() MUST return True when OpenClipboard fails on an image clipboard!
    assert vt.clipboard_has_image() is True

    # 2. paste() MUST return "clipboard_image" and emit ZERO SendInput calls!
    cb.open_errors = [OSError("clipboard locked")] * 60
    assert vt.paste("Locked screenshot words", should_continue=lambda: True) == "clipboard_image"
    assert si.calls == []
    assert cb.empty_calls == 0
    assert cb.data == locked_image_clip

    # 3. Full VoiceTool delivery pauses cleanly and shows the approved image card; Retry while still locked stays open!
    cb.open_errors = [OSError("clipboard locked")] * 60
    tool = make_tool(monkeypatch)
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win())
    ok, _ = tool._deliver_now_result("Locked screenshot words", 10, "dictation", dest=verified_win())
    assert ok is False
    assert si.calls == []
    assert tool.cards[-1][1] == IMAGE_CARD_MSG
    assert [lbl for lbl, _ in tool.cards[-1][2]] == ["Retry", "Replace clipboard", "Close"]

    cb.open_errors = [OSError("clipboard locked")] * 60
    assert button_map(tool.cards[-1])["Retry"]() is False
    assert si.calls == []


def test_rc10_b2_retry_with_unsaved_history_preserves_sync_and_async_restore_failure_cards(monkeypatch, isolated_env):
    # Case 1: Synchronous restore failure on Retry with history_unsaved=True MUST retain _pending_recovery & _active_copy_token!
    cb_sync = FakeClipboard({2: 999111})
    wire_fake_clipboard(monkeypatch, cb_sync)
    monkeypatch.setattr(light_files, "append_history", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    monkeypatch.setattr(vt, "RESTORE_RETRY_DELAYS", ())
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)

    class LockRestoreKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()

        def tap(self, k):
            cb_sync.open_errors = [OSError("locked")] * 80

    monkeypatch.setattr(vt.keyboard, "Controller", LockRestoreKb)
    tool_sync = make_tool(monkeypatch)
    monkeypatch.setattr(tool_sync, "_front_window", lambda: verified_win())

    tool_sync._handle("trigger", tool_sync.triggers[ALT], True, 1.0)
    tool_sync._handle("trigger", tool_sync.triggers[ALT], False, 2.0)
    run_jobs(tool_sync)
    assert tool_sync.cards[-1][1] == IMAGE_CARD_MSG
    btns_sync = button_map(tool_sync.cards[-1])

    # Clear screenshot -> Retry types words, sync restore fails immediately -> MUST keep Copy card tracked!
    cb_sync.data = {13: "Prior text"}
    cb_sync.seq += 1
    assert btns_sync["Retry"]() is True
    assert tool_sync.cards[-1][0] == "Clipboard wasn't restored"
    assert "history" in tool_sync.cards[-1][1].lower()
    assert "Copy" in button_map(tool_sync.cards[-1])
    assert tool_sync._active_copy_token is not None, "Sync restore failure Copy card lost _active_copy_token!"
    assert "Fictional dictation." in tool_sync._pending_recovery.values(), "Sync restore failure lost _pending_recovery!"

    # Case 2: Async restore failure on Retry with history_unsaved=True MUST upgrade 'Couldn't save to History' card!
    vt.clear_pending_restore_state()
    cb_async = FakeClipboard({2: 888222})
    wire_fake_clipboard(monkeypatch, cb_async)
    monkeypatch.setattr(vt, "RESTORE_RETRY_DELAYS", (0.01,))
    allow_async_retry = threading.Event()
    monkeypatch.setattr(
        vt.time,
        "sleep",
        lambda s: allow_async_retry.wait(timeout=2.0) if s == 0.01 else None,
    )

    class AsyncLockRestoreKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()

        def tap(self, k):
            cb_async.open_errors = [OSError("locked")] * 80

    monkeypatch.setattr(vt.keyboard, "Controller", AsyncLockRestoreKb)
    tool_async = make_tool(monkeypatch)
    monkeypatch.setattr(tool_async, "_front_window", lambda: verified_win())

    tool_async._handle("trigger", tool_async.triggers[ALT], True, 3.0)
    tool_async._handle("trigger", tool_async.triggers[ALT], False, 4.0)
    run_jobs(tool_async)
    assert tool_async.cards[-1][1] == IMAGE_CARD_MSG
    btns_async = button_map(tool_async.cards[-1])

    cb_async.data = {13: "Prior async text"}
    cb_async.seq += 1
    assert btns_async["Retry"]() is True
    assert tool_async.cards[-1][0] == "Couldn't save to History"
    allow_async_retry.set()
    assert vt.wait_pending_restores(timeout=1.0) is False
    assert tool_async.cards[-1][0] == "Clipboard wasn't restored", (
        f"Async restore failure on Retry was silently suppressed! Last card: {tool_async.cards[-1][0]!r}"
    )
    assert "history" in tool_async.cards[-1][1].lower()
    assert "Copy" in button_map(tool_async.cards[-1])
    assert tool_async._active_copy_token is not None
    assert "Fictional dictation." in tool_async._pending_recovery.values()


def test_rc10_b3_retry_runs_off_ui_thread_guards_reentrancy_and_serializes_pasting(monkeypatch):
    import win32gui

    # Wire fake Tk ResultCard so VoiceTool runs with_ui=True just like production!
    destroyed = []

    class FakeUiWidget:
        def __init__(self, parent=None, **kw):
            self.parent, self.kw, self.children = parent, kw, []
            if parent is not None:
                parent.children.append(self)

        def pack(self, **kw): return self
        def configure(self, **kw): pass
        def overrideredirect(self, v): pass
        def attributes(self, *a): pass
        def update_idletasks(self): pass
        def update(self): pass
        def geometry(self, g): pass
        def winfo_reqwidth(self): return 320
        def winfo_reqheight(self): return 120
        def winfo_id(self): return 42
        def after(self, ms, fn): pass
        def destroy(self): destroyed.append(self)

    monkeypatch.setattr(vt, "tk", SimpleNamespace(Toplevel=FakeUiWidget, Frame=FakeUiWidget, Label=FakeUiWidget, Button=FakeUiWidget))
    monkeypatch.setattr(vt.screen_layout, "work_area_and_dpi", lambda: ((0, 0, 1920, 1040), 96))
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 10)
    monkeypatch.setattr(win32gui, "GetParent", lambda h: 0)
    monkeypatch.setattr(win32gui, "GetWindowLong", lambda h, i: 0)
    monkeypatch.setattr(win32gui, "SetWindowLong", lambda h, i, v: 0)
    monkeypatch.setattr(win32gui, "SetForegroundWindow", lambda h: None)

    cb = FakeClipboard({2: 123456})
    wire_fake_clipboard(monkeypatch, cb)

    tool = vt.VoiceTool(recorder=FakeRecorder(), transcriber=lambda audio: "Async retry words.", with_ui=True)
    tool.light = FakeLight()
    tool.light.root = SimpleNamespace(destroy=lambda: None)
    tool.card = vt.ResultCard(FakeUiWidget())
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win())

    # Show the image-on-clipboard card via real with_ui=True path:
    ok, _ = tool._deliver_now_result("Async retry words.", 10, "dictation", dest=verified_win())
    assert ok is False
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    assert tool.card.win is not None

    # Clear the image and block inside paste() to test:
    # (a) Retry returns immediately on UI thread and executes paste() on a worker thread,
    # (b) Rapid second Retry click while first is in-flight is ignored (no duplicate paste),
    # (c) Concurrent _deliver_now_result from another thread is serialized & keeps _pasting True until BOTH finish!
    cb.data = {13: "Clean text"}
    cb.seq += 1

    entered = threading.Event()
    release = threading.Event()
    paste_threads = []
    pasting_flags = []
    overlap_detected = []
    in_paste = {"active": False}

    def slow_paste(text, should_continue=None, on_restore_failed=None):
        if in_paste["active"]:
            overlap_detected.append(text)
        in_paste["active"] = True
        try:
            paste_threads.append((text, threading.get_ident()))
            pasting_flags.append(tool._pasting)
            if text == "Async retry words.":
                entered.set()
                release.wait(timeout=2.0)
            return True
        finally:
            in_paste["active"] = False

    slow_paste._supports_should_continue = True
    slow_paste._supports_on_restore_failed = True
    monkeypatch.setattr(vt, "paste", slow_paste)

    retry_btn = next(
        b for f in tool.card.win.children for row in f.children for b in row.children if b.kw.get("text") == "Retry"
    )
    ui_tid = threading.get_ident()
    t0 = time.monotonic()
    retry_btn.kw["command"]()
    # Second rapid click while first Retry is running MUST be ignored by re-entrancy guard:
    retry_btn.kw["command"]()
    elapsed = time.monotonic() - t0
    assert elapsed < 0.3, f"Retry blocked the Tkinter UI thread for {elapsed:.2f}s!"
    assert entered.wait(timeout=1.0), "Retry did not execute paste() in background thread"
    assert tool._pasting is True

    # Launch a concurrent delivery from another thread while Retry is pasting:
    other_done = threading.Event()
    def other_delivery():
        tool._deliver_now_result("Concurrent dictation", 10, "dictation", dest=verified_win())
        other_done.set()

    other_th = threading.Thread(target=other_delivery, daemon=True)
    other_th.start()
    time.sleep(0.03)
    assert tool._pasting is True
    release.set()
    other_done.wait(timeout=2.0)
    if getattr(tool, "_retry_thread", None) is not None:
        tool._retry_thread.join(timeout=2.0)

    # Drain UI queue so Retry's close_if_token runs on UI thread:
    while not tool.ui.empty():
        tool.ui.get_nowait()()

    assert overlap_detected == [], f"Concurrent paste overlapped: {overlap_detected}"
    assert [t for t, _ in paste_threads].count("Async retry words.") == 1, "Double-click Retry duplicated paste!"
    retry_tid = next(tid for txt, tid in paste_threads if txt == "Async retry words.")
    assert retry_tid != ui_tid, "Retry ran paste() synchronously on the Tkinter UI thread!"
    assert all(pasting_flags)
    assert tool._pasting is False
    assert tool.card.win is None, "Old image card should close cleanly on UI thread after Retry succeeds"
    assert tool._pending_recovery == {}
    assert tool._active_copy_token is None


def test_rc10_n1_n2_timed_card_expiry_clears_tracking_and_teach_preserves_save_failure(monkeypatch, isolated_env):
    import win32gui

    # N1: 60s timed Copy card expiry clears _pending_recovery[token] and _active_copy_token!
    after_callbacks = []

    class FakeExpireWidget:
        def __init__(self, parent=None, **kw):
            self.parent, self.kw, self.children = parent, kw, []
            if parent is not None:
                parent.children.append(self)

        def pack(self, **kw): return self
        def configure(self, **kw): pass
        def overrideredirect(self, v): pass
        def attributes(self, *a): pass
        def update_idletasks(self): pass
        def update(self): pass
        def geometry(self, g): pass
        def winfo_reqwidth(self): return 320
        def winfo_reqheight(self): return 120
        def winfo_id(self): return 42
        def after(self, ms, fn): after_callbacks.append((ms, fn))
        def destroy(self): pass

    monkeypatch.setattr(vt, "tk", SimpleNamespace(Toplevel=FakeExpireWidget, Frame=FakeExpireWidget, Label=FakeExpireWidget, Button=FakeExpireWidget))
    monkeypatch.setattr(vt.screen_layout, "work_area_and_dpi", lambda: ((0, 0, 1920, 1040), 96))
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 10)
    monkeypatch.setattr(win32gui, "GetParent", lambda h: 0)
    monkeypatch.setattr(win32gui, "GetWindowLong", lambda h, i: 0)
    monkeypatch.setattr(win32gui, "SetWindowLong", lambda h, i, v: 0)
    monkeypatch.setattr(win32gui, "SetForegroundWindow", lambda h: None)

    tool = vt.VoiceTool(recorder=FakeRecorder(), transcriber=lambda audio: "Timed words.", with_ui=True)
    tool.light = FakeLight()
    tool.light.root = SimpleNamespace(destroy=lambda: None)
    tool.card = vt.ResultCard(FakeExpireWidget())
    tok = tool._next_card_token()
    tool._show_tracked_card(
        tok, "Not typed: you switched windows", "Body", seconds=60,
        buttons=[("Copy", lambda: True), ("Close", lambda: None)], recovery_text="Timed words.",
    )
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    assert tool._active_copy_token == tok
    assert tok in tool._pending_recovery
    assert len(after_callbacks) == 1 and after_callbacks[0][0] == 60000
    # Simulate 60s timer firing:
    after_callbacks[0][1]()
    assert tool.card.win is None
    assert tool._active_copy_token is None, "Expired timed card left stale _active_copy_token!"
    assert tool._pending_recovery == {}, "Expired timed card retained text in _pending_recovery!"

    # N2: _remember() preserves "Couldn't save" warning alongside image card when add_saved fails!
    tool_n2 = make_tool(monkeypatch)
    cb_n2 = FakeClipboard({2: 654321})
    wire_fake_clipboard(monkeypatch, cb_n2)
    monkeypatch.setattr(vt, "bring_to_front", lambda hwnd, tries=10: True)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)
    monkeypatch.setattr(corrections, "add_saved", lambda *a, **k: {"saved": False, "failed": True, "error": "disk full", "kept": None})
    ctx_n2 = dict(
        verified_win(selection_state=("selected", "0:9:orig")),
        selection="kubernets",
        selection_id=commands.selection_identity("kubernets"),
        selection_probe_id=commands.selection_identity("kubernets"),
    )
    monkeypatch.setattr(tool_n2, "_front_window", lambda: dict(ctx_n2))
    monkeypatch.setattr(tool_n2, "_recopy_selection", lambda target_pid=0, expected_probe=None, status=None: "kubernets")
    tool_n2._learn_typed("kubernets", "Kubernetes", 10, "kubernets", context=ctx_n2)

    assert tool_n2.cards
    title, body, buttons = tool_n2.cards[-1]
    assert title == "Couldn't save"
    assert IMAGE_CARD_MSG in body
    assert light_files.NOT_SAVED in body
    assert [lbl for lbl, _ in buttons] == ["Retry", "Replace clipboard", "Close"]
    assert tool_n2.card_seconds[-1] is None


def test_rc11_chrome_zero_gap_post_end_sentinel_and_fail_closed():
    """Chrome UIA <textarea> places collapsed end caret at a zero-gap post-end sentinel (rng.End > doc_rng.End)."""
    page_prefix = "PAGE_HEADER\n"
    page_suffix = "\nPAGE_FOOTER"
    off0 = len(page_prefix)

    # Coordinate space:
    #   [0 .. off0)               -> page_prefix
    #   [off0 .. doc_end)         -> field text (exact characters)
    #   doc_end                   -> doc_rng.End
    #   doc_end + sentinel_offset -> Chrome zero-gap post-end sentinel (default +1, zero chars between doc_end and sentinel)
    #   (doc_end + sentinel_offset ..) -> page_suffix
    # We use float-like or integer slots with an explicit zero-width sentinel slot at `doc_end + 1` (or multi-slot).
    state = {
        "field": "B" * 505,
        "gap_text": "",           # text returned for [doc_end .. sel_end]
        "sentinel_slots": 1,      # number of empty sentinel steps past doc_end (1 = Chrome's real zero-gap sentinel)
        "back_step_zero": False,  # simulate move_endpoint_by_unit returning 0
        "sel_start": None,
        "sel_end": None,
        "live_clones": set(),
        "doc_released": False,
    }

    def doc_end():
        return off0 + len(state["field"])

    class FakeChromeSentinelRange:
        def __init__(self, s, e, is_clone=False, is_doc=False):
            self.s, self.e = s, e
            self._is_clone = is_clone
            self._is_doc = is_doc
            self._released = False
            if is_clone:
                state["live_clones"].add(id(self))

        def clone(self):
            return FakeChromeSentinelRange(self.s, self.e, is_clone=True)

        def compare_endpoints(self, src_end, target, target_end):
            a = self.s if src_end == 0 else self.e
            b = target.s if target_end == 0 else target.e
            return -1 if a < b else (1 if a > b else 0)

        def move_endpoint_by_range(self, end_id, target, target_end):
            val = target.s if target_end == 0 else target.e
            if end_id == 0:
                self.s = val
            else:
                self.e = val

        def move_endpoint_by_unit(self, end_id, unit, count):
            if state["back_step_zero"] and int(count) < 0:
                return 0
            de = doc_end()
            total = de + state["sentinel_slots"] + len(page_suffix)
            cur = self.s if end_id == 0 else self.e
            c = int(count)
            # In real Chrome UIA, stepping 1 char backward from the zero-gap sentinel (de + 1)
            # steps directly to the last character inside doc_rng (de - 1), yielding moved = -1
            # and compare_endpoints(0, doc_rng, 1) == -1 (<= 0).
            # For multi-step past doc_end (sentinel_slots > 1), stepping -1 from de + 2 lands at de + 1 (> de).
            if c == -1 and cur == de + 1 and state["sentinel_slots"] == 1:
                nxt = max(0, de - 1)
                delta = -1
            elif c == -1 and state.get("force_back_to_doc"):
                nxt = max(0, de - 1)
                delta = -1
            else:
                nxt = max(0, min(total, cur + c))
                delta = nxt - cur
            if end_id == 0:
                self.s = nxt
            else:
                self.e = nxt
            return delta

        def get_text(self, max_units):
            assert 0 < max_units <= 16386, f"Unbounded get_text({max_units})"
            de = doc_end()
            s, e = self.s, self.e
            if e <= s:
                return ""
            parts = []
            # Prefix before field
            if s < off0:
                parts.append(page_prefix[max(0, s):min(off0, e)])
            # Field text [off0 .. de)
            if s < de and e > off0:
                parts.append(state["field"][max(0, s - off0):min(len(state["field"]), e - off0)])
            # Gap / sentinel region [de .. de + sentinel_slots)
            sent_end = de + state["sentinel_slots"]
            if s < sent_end and e > de:
                parts.append(state["gap_text"])
            # Page suffix [sent_end ..)
            if e > sent_end:
                parts.append(page_suffix[max(0, s - sent_end):e - sent_end])
            seg = "".join(parts)
            raw = seg.encode("utf-16-le", "surrogatepass")
            cut = min(len(raw), int(max_units) * 2)
            return raw[:cut].decode("utf-16-le", "surrogatepass")

        def release(self):
            self._released = True
            if self._is_clone:
                state["live_clones"].discard(id(self))
            if self._is_doc:
                state["doc_released"] = True

    def run_probe():
        state["live_clones"].clear()
        state["doc_released"] = False
        de = doc_end()
        sel_s = de + state["sentinel_slots"] if state["sel_start"] is None else state["sel_start"]
        sel_e = de + state["sentinel_slots"] if state["sel_end"] is None else state["sel_end"]
        snap = commands._query_uia_focus_from_objs(
            runtime_id=("uia", "chrome-sentinel-ta"),
            is_password=False,
            is_read_only=False,
            get_doc_range=lambda: FakeChromeSentinelRange(off0, de, is_doc=True),
            get_sel_ranges=lambda: [FakeChromeSentinelRange(sel_s, sel_e)],
        )
        assert state["doc_released"] is True, "doc_rng was not released!"
        assert not state["live_clones"], f"Leaked cloned COM ranges: {len(state['live_clones'])}"
        return snap

    # 1. "B" * 505 with Chrome zero-gap post-end collapsed caret -> ACCEPTED as caret:505:505:...
    state["field"] = "B" * 505
    state["gap_text"] = ""
    state["sentinel_slots"] = 1
    state["sel_start"] = state["sel_end"] = None
    snap505 = run_probe()
    assert snap505["selection_state"][0] == "none"
    assert snap505["selection_state"][1].startswith("caret:505:505:")
    assert snap505["caret_window"] == ("B" * 505, "")

    # 2. Exact 16,384 UTF-16 ("\U0001F680" + "A" * 16382) with zero-gap post-end sentinel -> ACCEPTED as caret:16384:16384:...
    state["field"] = "\U0001F680" + ("A" * 16382)
    snap16384 = run_probe()
    assert snap16384["selection_state"][0] == "none"
    assert snap16384["selection_state"][1].startswith("caret:16384:16384:")
    assert snap16384["caret_window"] == ("A" * 512, "")

    # 3. 16,385 UTF-16 ("\U0001F680" + "A" * 16383) with zero-gap post-end sentinel -> STILL REJECTED!
    state["field"] = "\U0001F680" + ("A" * 16383)
    snap16385 = run_probe()
    assert snap16385["selection_state"] == ("unreadable", None)

    # 4. Non-empty gap past doc_rng.End -> REJECTED!
    state["field"] = "B" * 505
    state["gap_text"] = "X"
    snap_nonempty = run_probe()
    assert snap_nonempty["selection_state"] == ("unreadable", None)
    state["gap_text"] = ""

    # 5. Multi-step past doc_rng.End (gap empty, but -1 char still > doc_rng.End) -> REJECTED!
    state["sentinel_slots"] = 2
    snap_multistep = run_probe()
    assert snap_multistep["selection_state"] == ("unreadable", None)
    state["sentinel_slots"] = 1

    # 5b. Back-step returning moved == 0 -> REJECTED!
    state["back_step_zero"] = True
    snap_zero_back = run_probe()
    assert snap_zero_back["selection_state"] == ("unreadable", None)
    state["back_step_zero"] = False

    # 6. Non-collapsed selection completely past doc_rng.End -> REJECTED (even if -1 step lands inside doc_rng)!
    de = doc_end()
    state["sentinel_slots"] = 2
    state["sel_start"], state["sel_end"] = de + 1, de + 2
    snap_past_sel = run_probe()
    assert snap_past_sel["selection_state"] == ("unreadable", None)
    state["force_back_to_doc"] = True
    snap_past_sel_back = run_probe()
    assert snap_past_sel_back["selection_state"] == ("unreadable", None)
    state["force_back_to_doc"] = False
    state["sentinel_slots"] = 1

    # 7. Selection from inside doc_rng to zero-gap post-end sentinel -> CLAMPED cleanly to [6, 11]!
    state["field"] = "Hello world"
    de = doc_end()
    state["sel_start"], state["sel_end"] = off0 + 6, de + 1
    snap_sel = run_probe()
    assert snap_sel["selection_state"][0] == "selected"
    assert snap_sel["selection_state"][1].startswith("6:11:")
    assert snap_sel["selection_probe_id"] == commands.selection_identity("world")

    # 8. Range starting before doc_rng.Start AND ending past doc_rng.End -> REJECTED!
    state["sel_start"], state["sel_end"] = off0 - 1, de + 1
    snap_before = run_probe()
    assert snap_before["selection_state"] == ("unreadable", None)


def test_rc12_1_successive_recoveries_and_interleaved_notice_keep_all_takes_in_memory(monkeypatch, isolated_env):
    import win32gui

    cb = FakeClipboard({2: 987654})
    wire_fake_clipboard(monkeypatch, cb)
    si = wire_fake_send_input(monkeypatch)
    tapped = []

    class RecordingKb:
        def pressed(self, k):
            class _Ctx:
                def __enter__(s): return s
                def __exit__(s, *e): return False
            return _Ctx()

        def tap(self, k):
            tapped.append(k)

    monkeypatch.setattr(vt.keyboard, "Controller", RecordingKb)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)

    # 1. History OFF: two distinct takes against different destinations + interleaved notice
    vt.CONFIG["keep_history"] = False
    tool = make_tool(monkeypatch)
    dest1 = verified_win(hwnd=10, title="Doc A - Notepad", selection_state=("none", "caret:0:0:a:a"))
    dest2 = verified_win(hwnd=20, title="Doc B - Chrome", selection_state=("none", "caret:0:0:b:b"))
    front = {"win": dest1}
    monkeypatch.setattr(tool, "_front_window", lambda: dict(front["win"]))

    ok1, _ = tool._deliver_now_result("first", 10, "dictation", dest=dest1)
    assert ok1 is False
    assert set(tool._pending_recovery.values()) == {"first"}

    # Interleave untracked notice (microphone warning): must NOT clear first take from memory!
    tool._card("No microphone", vt.MIC_TEXT, seconds=30)
    assert set(tool._pending_recovery.values()) == {"first"}

    # Second recovery arrives while first is unresolved:
    front["win"] = dest2
    ok2, _ = tool._deliver_now_result("second", 20, "dictation", dest=dest2)
    assert ok2 is False
    assert set(tool._pending_recovery.values()) == {"first", "second"}, (
        f"Second recovery discarded first take: {tool._pending_recovery!r}"
    )
    assert cb.data == {2: 987654}
    assert tapped == [] and si.calls == []
    assert not (isolated_env / "history.jsonl").exists()

    # Take 2's controls are visible on top and tied to dest2; closing or resolving Take 2 restores Take 1 on top!
    btns2 = button_map(tool.cards[-1])
    closed2 = []
    # Clear image while front is still dest1 -> Take 2 Retry MUST refuse wrong destination (stays tied to dest2)!
    cb.data = {13: "After screenshot"}
    cb.seq += 1
    front["win"] = dest1
    assert vt._run_card_action(lambda: closed2.append("c2"), btns2["Retry"]) is False
    assert tapped == []
    # Wait: if destination changed on Retry, Take 2 showed Copy card; either way resolving/closing Take 2 restores Take 1!
    btns2_after = button_map(tool.cards[-1])
    assert vt._run_card_action(lambda: closed2.append("c2_close"), btns2_after["Close"]) is not False
    assert set(tool._pending_recovery.values()) == {"first"}, (
        f"Resolving second recovery lost first take: {tool._pending_recovery!r}"
    )
    # First take MUST now be accessible again via tool.cards[-1] with its own controls bound to dest1:
    btns1 = button_map(tool.cards[-1])
    cb.data = {2: 555666}
    cb.seq += 1
    front["win"] = dest1
    closed1 = []
    assert vt._run_card_action(lambda: closed1.append("c1_ok"), btns1["Replace clipboard"]) is True
    assert cb.data.get(13) == "first"
    assert tool._pending_recovery == {}
    assert not (isolated_env / "history.jsonl").exists()

    # 2. Forced History failure + UI ResultCard interleaved notice + normal quit cleanup
    del vt.CONFIG["keep_history"]
    monkeypatch.setattr(vt.light_files, "append_history", lambda *a, **kw: (_ for _ in ()).throw(PermissionError("locked")))

    class FakeUiWidget:
        def __init__(self, parent=None, **kw):
            self.parent, self.kw, self.children = parent, kw, []
            if parent is not None:
                parent.children.append(self)
        def pack(self, **kw): return self
        def configure(self, **kw): pass
        def overrideredirect(self, v): pass
        def attributes(self, *a): pass
        def update_idletasks(self): pass
        def update(self): pass
        def geometry(self, g): pass
        def winfo_reqwidth(self): return 320
        def winfo_reqheight(self): return 120
        def winfo_id(self): return 42
        def after(self, ms, fn): self._after_cb = fn
        def destroy(self): pass

    monkeypatch.setattr(vt, "tk", SimpleNamespace(Toplevel=FakeUiWidget, Frame=FakeUiWidget, Label=FakeUiWidget, Button=FakeUiWidget))
    monkeypatch.setattr(vt.screen_layout, "work_area_and_dpi", lambda: ((0, 0, 1920, 1040), 96))
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 10)
    monkeypatch.setattr(win32gui, "GetParent", lambda h: 0)
    monkeypatch.setattr(win32gui, "GetWindowLong", lambda h, i: 0)
    monkeypatch.setattr(win32gui, "SetWindowLong", lambda h, i, v: 0)
    monkeypatch.setattr(win32gui, "SetForegroundWindow", lambda h: None)

    cb_ui = FakeClipboard({2: 888999})
    wire_fake_clipboard(monkeypatch, cb_ui)
    tool_ui = vt.VoiceTool(recorder=FakeRecorder(), transcriber=lambda audio: "Third take", with_ui=True)
    tool_ui.light = FakeLight()
    tool_ui.light.root = SimpleNamespace(destroy=lambda: None)
    tool_ui.light.window = SimpleNamespace(destroy=lambda: None)
    tool_ui.card = vt.ResultCard(FakeUiWidget())
    monkeypatch.setattr(tool_ui, "_front_window", lambda: dict(dest1))

    # Deliver with image on clipboard + forced History failure
    ok_a, _ = tool_ui._deliver_now_result("Unsaved third", 10, "dictation", dest=dest1, history_unsaved=True)
    assert ok_a is False
    while not tool_ui.ui.empty():
        tool_ui.ui.get_nowait()()
    tok_third = tool_ui.card._token
    assert tok_third is not None and set(tool_ui._pending_recovery.values()) == {"Unsaved third"}

    # Interleave untracked notice ("No microphone"): closes visually, then closing notice restores Take 3 card!
    tool_ui._card("No microphone", vt.MIC_TEXT, seconds=30)
    while not tool_ui.ui.empty():
        tool_ui.ui.get_nowait()()
    close_notice = next(
        b for f in tool_ui.card.win.children for row in f.children for b in row.children if b.kw.get("text") == "Close"
    )
    close_notice.kw["command"]()
    while not tool_ui.ui.empty():
        tool_ui.ui.get_nowait()()
    assert tool_ui.card.win is not None and tool_ui.card._token == tok_third
    assert set(tool_ui._pending_recovery.values()) == {"Unsaved third"}

    # Also test notice expiry (_after_cb) restores Take 3 card cleanly:
    tool_ui._card("No microphone", vt.MIC_TEXT, seconds=30)
    while not tool_ui.ui.empty():
        tool_ui.ui.get_nowait()()
    tool_ui.card.win._after_cb()
    while not tool_ui.ui.empty():
        tool_ui.ui.get_nowait()()
    assert tool_ui.card.win is not None and tool_ui.card._token == tok_third

    # Also test Second take arrives via UI, replacing/dismissing Take 4 restores Take 3, and _quit() clears ALL pending words:
    tool_ui._deliver_now_result("Unsaved fourth", 20, "dictation", dest=dest2, history_unsaved=True)
    while not tool_ui.ui.empty():
        tool_ui.ui.get_nowait()()
    assert set(tool_ui._pending_recovery.values()) == {"Unsaved third", "Unsaved fourth"}
    assert tool_ui.card._token != tok_third
    close_fourth = next(
        b for f in tool_ui.card.win.children for row in f.children for b in row.children if b.kw.get("text") == "Close"
    )
    close_fourth.kw["command"]()
    while not tool_ui.ui.empty():
        tool_ui.ui.get_nowait()()
    assert tool_ui.card.win is not None and tool_ui.card._token == tok_third
    assert set(tool_ui._pending_recovery.values()) == {"Unsaved third"}
    tool_ui._deliver_now_result("Unsaved fifth", 20, "dictation", dest=dest2, history_unsaved=True)
    while not tool_ui.ui.empty():
        tool_ui.ui.get_nowait()()
    assert set(tool_ui._pending_recovery.values()) == {"Unsaved third", "Unsaved fifth"}
    tool_ui._quit()
    assert tool_ui._pending_recovery == {}
    assert cb_ui.data == {2: 888999}


def test_rc12_2_close_and_replace_cancel_stalled_retry_through_pre_input_guard(monkeypatch, isolated_env):
    import win32gui

    class FakeUiWidget:
        def __init__(self, parent=None, **kw):
            self.parent, self.kw, self.children = parent, kw, []
            if parent is not None:
                parent.children.append(self)
        def pack(self, **kw): return self
        def configure(self, **kw): pass
        def overrideredirect(self, v): pass
        def attributes(self, *a): pass
        def update_idletasks(self): pass
        def update(self): pass
        def geometry(self, g): pass
        def winfo_reqwidth(self): return 320
        def winfo_reqheight(self): return 120
        def winfo_id(self): return 42
        def after(self, ms, fn): pass
        def destroy(self): pass

    monkeypatch.setattr(vt, "tk", SimpleNamespace(Toplevel=FakeUiWidget, Frame=FakeUiWidget, Label=FakeUiWidget, Button=FakeUiWidget))
    monkeypatch.setattr(vt.screen_layout, "work_area_and_dpi", lambda: ((0, 0, 1920, 1040), 96))
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 10)
    monkeypatch.setattr(win32gui, "GetParent", lambda h: 0)
    monkeypatch.setattr(win32gui, "GetWindowLong", lambda h, i: 0)
    monkeypatch.setattr(win32gui, "SetWindowLong", lambda h, i, v: 0)
    monkeypatch.setattr(win32gui, "SetForegroundWindow", lambda h: None)

    def _find_btn(card_win, label):
        return next(b for f in card_win.children for row in f.children for b in row.children if b.kw.get("text") == label)

    # Case A: Close invoked while Retry is stalled in clipboard_has_image(), with fake paste recording ONLY if should_continue() allows it!
    probe_entered = threading.Event()
    probe_release = threading.Event()
    has_img = {"val": True}
    pasted = []

    def gated_clip_has_img():
        probe_entered.set()
        if not probe_release.is_set() and gated_clip_has_img.wait_once:
            gated_clip_has_img.wait_once = False
            probe_release.wait(timeout=2.0)
        return has_img["val"]
    gated_clip_has_img.wait_once = False

    def checked_paste(text, should_continue=None, on_restore_failed=None):
        if gated_clip_has_img():
            return "clipboard_image"
        if should_continue is not None and not should_continue():
            return False
        pasted.append(text)
        return True
    checked_paste._supports_should_continue = True
    checked_paste._supports_on_restore_failed = True

    cb = FakeClipboard({2: 123})
    wire_fake_clipboard(monkeypatch, cb)
    monkeypatch.setattr(vt, "clipboard_has_image", gated_clip_has_img)
    monkeypatch.setattr(vt, "paste", checked_paste)

    vt.CONFIG["keep_history"] = False
    tool = vt.VoiceTool(recorder=FakeRecorder(), transcriber=lambda audio: "third", with_ui=True)
    tool.light = FakeLight()
    tool.light.root = SimpleNamespace(destroy=lambda: None)
    tool.card = vt.ResultCard(FakeUiWidget())
    monkeypatch.setattr(tool, "_front_window", lambda: verified_win())

    tool._deliver_now_result("third", 10, "dictation", dest=verified_win())
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    assert tool.card.win is not None

    gated_clip_has_img.wait_once = True
    probe_entered.clear()
    probe_release.clear()
    has_img["val"] = False
    _find_btn(tool.card.win, "Retry").kw["command"]()
    assert probe_entered.wait(timeout=1.0)
    # Invoke Close while Retry probe is stalled:
    _find_btn(tool.card.win, "Close").kw["command"]()
    assert tool._pending_recovery == {}
    assert tool.card.win is None
    probe_release.set()
    if getattr(tool, "_retry_thread", None) is not None:
        tool._retry_thread.join(timeout=2.0)
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    assert pasted == [], f"Stalled Retry pasted after Close: {pasted!r}"
    assert tool.card.win is None, "Cancelled Retry recreated card after Close!"
    assert tool._pending_recovery == {}

    # Case B: Replace clipboard invoked while Retry is stalled in clipboard_has_image() -> cancels Retry, keeps replaced text!
    pasted.clear()
    cb.data = {2: 456}
    cb.seq += 1
    has_img["val"] = True
    tool._deliver_now_result("fourth", 10, "dictation", dest=verified_win())
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    gated_clip_has_img.wait_once = True
    probe_entered.clear()
    probe_release.clear()
    _find_btn(tool.card.win, "Retry").kw["command"]()
    assert probe_entered.wait(timeout=1.0)
    has_img["val"] = False
    _find_btn(tool.card.win, "Replace clipboard").kw["command"]()
    assert cb.data.get(13) == "fourth"
    assert tool.card.win is None
    probe_release.set()
    if getattr(tool, "_retry_thread", None) is not None:
        tool._retry_thread.join(timeout=2.0)
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    assert pasted == [], f"Stalled Retry pasted after Replace clipboard: {pasted!r}"
    assert tool.card.win is None and tool._pending_recovery == {}

    # Case C: Close during post-probe wait / pre-input should_continue inside paste() blocks delivery and card recreation!
    pasted.clear()
    pre_input_entered = threading.Event()
    pre_input_release = threading.Event()

    def pre_input_paste(text, should_continue=None, on_restore_failed=None):
        if has_img["val"]:
            return "clipboard_image"
        pre_input_entered.set()
        pre_input_release.wait(timeout=2.0)
        if should_continue is not None and not should_continue():
            return False
        pasted.append(text)
        return True
    pre_input_paste._supports_should_continue = True
    pre_input_paste._supports_on_restore_failed = True
    monkeypatch.setattr(vt, "paste", pre_input_paste)

    cb.data = {2: 789}
    cb.seq += 1
    has_img["val"] = True
    tool._deliver_now_result("fifth", 10, "dictation", dest=verified_win())
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    has_img["val"] = False
    _find_btn(tool.card.win, "Retry").kw["command"]()
    assert pre_input_entered.wait(timeout=1.0)
    _find_btn(tool.card.win, "Close").kw["command"]()
    pre_input_release.set()
    if getattr(tool, "_retry_thread", None) is not None:
        tool._retry_thread.join(timeout=2.0)
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    assert pasted == [], f"Cancelled Retry bypassed pre-input should_continue guard: {pasted!r}"
    assert tool.card.win is None and tool._pending_recovery == {}

    # Case D: Failed Replace (clipboard locked) keeps card open and leaves image intact, then Retry succeeds cleanly!
    pasted.clear()
    cb.data = {2: 999}
    cb.seq += 1
    has_img["val"] = True
    tool._deliver_now_result("sixth", 10, "dictation", dest=verified_win())
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    cb.open_errors = [OSError("clipboard locked")] * 25
    _find_btn(tool.card.win, "Replace clipboard").kw["command"]()
    assert cb.data == {2: 999}
    assert tool.card.win is not None and set(tool._pending_recovery.values()) == {"sixth"}
    cb.open_errors.clear()
    cb.data = {13: "Clean again"}
    cb.seq += 1
    has_img["val"] = False
    _find_btn(tool.card.win, "Retry").kw["command"]()
    if getattr(tool, "_retry_thread", None) is not None:
        tool._retry_thread.join(timeout=2.0)
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    assert pasted == ["sixth"]
    assert tool.card.win is None and tool._pending_recovery == {}


def _make_fake_ui_tk(monkeypatch):
    import win32gui

    class FakeUiWidget:
        def __init__(self, parent=None, **kw):
            self.parent, self.kw, self.children = parent, kw, []
            if parent is not None:
                parent.children.append(self)
        def pack(self, **kw): return self
        def configure(self, **kw): pass
        def overrideredirect(self, v): pass
        def attributes(self, *a): pass
        def update_idletasks(self): pass
        def update(self): pass
        def geometry(self, g): pass
        def winfo_reqwidth(self): return 320
        def winfo_reqheight(self): return 120
        def winfo_id(self): return 42
        def after(self, ms, fn): self._after_cb = fn
        def destroy(self): pass

    monkeypatch.setattr(vt, "tk", SimpleNamespace(Toplevel=FakeUiWidget, Frame=FakeUiWidget, Label=FakeUiWidget, Button=FakeUiWidget))
    monkeypatch.setattr(vt.screen_layout, "work_area_and_dpi", lambda: ((0, 0, 1920, 1040), 96))
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 10)
    monkeypatch.setattr(win32gui, "GetParent", lambda h: 0)
    monkeypatch.setattr(win32gui, "GetWindowLong", lambda h, i: 0)
    monkeypatch.setattr(win32gui, "SetWindowLong", lambda h, i, v: 0)
    monkeypatch.setattr(win32gui, "SetForegroundWindow", lambda h: None)
    return FakeUiWidget


def _find_card_btn(card_win, label):
    return next(b for f in card_win.children for row in f.children for b in row.children if b.kw.get("text") == label)


def test_rc12_3_stalled_front_window_and_clipboard_open_cancel_real_paste_and_unicode(monkeypatch, isolated_env):
    """Real paste() and _send_unicode_text(): stalled _front_window() and _open_clipboard() must cancel on Close and Replace."""
    FakeUiWidget = _make_fake_ui_tk(monkeypatch)
    monkeypatch.setattr(vt, "_UNICODE_KEY_DELAY", 0.0)
    monkeypatch.setattr(vt.time, "sleep", lambda s: None)
    vt.CONFIG["keep_history"] = False

    def _run_unicode_stall_case(stall_on_call, action_label):
        cb = FakeClipboard({2: 111})
        wire_fake_clipboard(monkeypatch, cb)
        si = wire_fake_send_input(monkeypatch)
        taps = []

        class FakeController:
            def pressed(self, key):
                class _Ctx:
                    def __enter__(self_c): return self_c
                    def __exit__(self_c, *a): return False
                return _Ctx()
            def tap(self, key):
                taps.append(key)

        monkeypatch.setattr(vt.keyboard, "Controller", FakeController)

        tool = vt.VoiceTool(recorder=FakeRecorder(), transcriber=lambda audio: "AB", with_ui=True)
        tool.light = FakeLight()
        tool.light.root = SimpleNamespace(destroy=lambda: None)
        tool.light.window = SimpleNamespace(destroy=lambda: None)
        tool.card = vt.ResultCard(FakeUiWidget())

        probe_count = {"n": 0}
        stall_entered = threading.Event()
        stall_release = threading.Event()
        typed_progress = {"n": 0}

        def _front_win():
            idx = probe_count["n"]
            probe_count["n"] += 1
            if idx == stall_on_call:
                stall_entered.set()
                stall_release.wait(timeout=2.0)
            caret_pos = len(si.text()) if idx >= 2 else 0
            left_win = "" if caret_pos == 0 else si.text()
            return {
                **verified_win(hwnd=10, title="Notes", focus=100, field_id="field:notes", selection_state=("none", f"caret:{caret_pos}:10")),
                "caret_window": (left_win, ""),
            }

        monkeypatch.setattr(tool, "_front_window", _front_win)
        dest = {**verified_win(hwnd=10, title="Notes", focus=100, field_id="field:notes", selection_state=("none", "caret:0:10")), "caret_window": ("", "")}
        tool._deliver_now_result("AB", 10, "dictation", dest=dest)
        while not tool.ui.empty():
            tool.ui.get_nowait()()
        assert tool.card.win is not None

        # Clear image and put CF_HDROP (non-text fallback) so real vt.paste() calls real vt._send_unicode_text()
        probe_count["n"] = 0
        cb.data = {15: ("file.txt",)}
        cb.seq += 1
        _find_card_btn(tool.card.win, "Retry").kw["command"]()
        if stall_on_call is not None:
            assert stall_entered.wait(timeout=1.5), f"Stall call {stall_on_call} never reached"
        if action_label is not None:
            _find_card_btn(tool.card.win, action_label).kw["command"]()
            assert tool._pending_recovery == {}
            assert tool.card.win is None
        stall_release.set()
        if getattr(tool, "_retry_thread", None) is not None:
            tool._retry_thread.join(timeout=2.0)
        while not tool.ui.empty():
            tool.ui.get_nowait()()
        return si.text(), dict(cb.data), taps, tool.card.win, dict(tool._pending_recovery)

    # First verify baseline without cancellation emits full "AB"
    out_ok, _, _, card_ok, pend_ok = _run_unicode_stall_case(None, None)
    assert out_ok == "AB" and card_ok is None and pend_ok == {}

    # During _execute_retry -> paste() -> _send_unicode_text():
    # call 0: _deliver_now_result entry (L2591)
    # call 1: paste entry (L444 -> _can_paste)
    # call 2: _send_unicode_text early guard (L373 -> _can_paste)
    # call 3: _send_unicode_text inside _SEND_INPUT_LOCK before char 0 'A' (L383 -> _can_paste)
    # call 4: _send_unicode_text mid_check before char 1 'B' (L388 -> _can_continue_typing)
    assert _run_unicode_stall_case(2, "Close")[0] == ""
    assert _run_unicode_stall_case(2, "Replace clipboard")[0] == ""
    # Stalled inside _can_paste right before char 0 'A' (line 383 -> 2618): MUST emit 0 chars!
    out_c3, cb_c3, _, card_c3, pend_c3 = _run_unicode_stall_case(3, "Close")
    assert out_c3 == "" and card_c3 is None and pend_c3 == {}, f"Emitted {out_c3!r} on stalled _can_paste + Close"
    out_r3, cb_r3, _, card_r3, pend_r3 = _run_unicode_stall_case(3, "Replace clipboard")
    assert out_r3 == "" and cb_r3.get(13) == "AB" and card_r3 is None and pend_r3 == {}, f"Emitted {out_r3!r} on stalled _can_paste + Replace"
    # Stalled inside _can_continue_typing right before char 1 'B' (line 388 -> 2655): MUST NOT emit 'B'!
    out_c4, cb_c4, _, card_c4, pend_c4 = _run_unicode_stall_case(4, "Close")
    assert out_c4 == "A" and card_c4 is None and pend_c4 == {}, f"Emitted {out_c4!r} on stalled _can_continue_typing + Close"
    out_r4, cb_r4, _, card_r4, pend_r4 = _run_unicode_stall_case(4, "Replace clipboard")
    assert out_r4 == "A" and cb_r4.get(13) == "AB" and card_r4 is None and pend_r4 == {}, f"Emitted {out_r4!r} on stalled _can_continue_typing + Replace"

    # Ctrl+V route: stalled on final _front_window() INSIDE kb.pressed(ctrl) before kb.tap("v") (L712 -> 2618)
    for action_label in ("Close", "Replace clipboard"):
        cb = FakeClipboard({2: 222})
        wire_fake_clipboard(monkeypatch, cb)
        taps = []

        class FakeCtrl:
            def pressed(self, key):
                class _Ctx:
                    def __enter__(self_c): return self_c
                    def __exit__(self_c, *a): return False
                return _Ctx()
            def tap(self, key):
                taps.append(key)

        monkeypatch.setattr(vt.keyboard, "Controller", FakeCtrl)
        tool = vt.VoiceTool(recorder=FakeRecorder(), transcriber=lambda audio: "AB", with_ui=True)
        tool.light = FakeLight()
        tool.light.root = SimpleNamespace(destroy=lambda: None)
        tool.light.window = SimpleNamespace(destroy=lambda: None)
        tool.card = vt.ResultCard(FakeUiWidget())

        probe_n = {"n": 0}
        stall_in = threading.Event()
        stall_go = threading.Event()

        def _front_ctrl():
            idx = probe_n["n"]
            probe_n["n"] += 1
            # During Ctrl+V paste(): call 0=L2591, call 1=L444, call 2=L687, call 3=L702, call 4=L712 (inside kb.pressed(ctrl))
            if idx == 4:
                stall_in.set()
                stall_go.wait(timeout=2.0)
            return {**verified_win(hwnd=10, title="Notes", focus=100, field_id="field:notes", selection_state=("none", "caret:0:10")), "caret_window": ("", "")}

        monkeypatch.setattr(tool, "_front_window", _front_ctrl)
        dest = {**verified_win(hwnd=10, title="Notes", focus=100, field_id="field:notes", selection_state=("none", "caret:0:10")), "caret_window": ("", "")}
        tool._deliver_now_result("AB", 10, "dictation", dest=dest)
        while not tool.ui.empty():
            tool.ui.get_nowait()()
        probe_n["n"] = 0
        cb.data = {13: "Original"}
        cb.seq += 1
        _find_card_btn(tool.card.win, "Retry").kw["command"]()
        assert stall_in.wait(timeout=1.5)
        _find_card_btn(tool.card.win, action_label).kw["command"]()
        stall_go.set()
        if getattr(tool, "_retry_thread", None) is not None:
            tool._retry_thread.join(timeout=2.0)
        while not tool.ui.empty():
            tool.ui.get_nowait()()
        assert taps == [], f"Cancelled Retry sent Ctrl+V during {action_label}: {taps!r}"
        expected_clip = "Original" if action_label == "Close" else "AB"
        assert cb.data.get(13) == expected_clip
        assert tool.card.win is None and tool._pending_recovery == {}

    # Real paste() stalled in _open_clipboard(): Close and Replace MUST emit 0 EmptyClipboard() and 0 kb.tap("v")!
    for action_label in ("Close", "Replace clipboard"):
        cb = FakeClipboard({2: 333})
        wire_fake_clipboard(monkeypatch, cb)
        open_entered = threading.Event()
        open_release = threading.Event()
        orig_open = cb.open
        gate_open = {"active": False}

        def gated_open():
            if gate_open["active"] and tool._pasting:
                gate_open["active"] = False
                open_entered.set()
                open_release.wait(timeout=2.0)
            return orig_open()

        monkeypatch.setattr(vt.win32clipboard, "OpenClipboard", gated_open)
        taps = []
        monkeypatch.setattr(vt.keyboard, "Controller", lambda: SimpleNamespace(
            pressed=lambda k: SimpleNamespace(__enter__=lambda s: s, __exit__=lambda s, *a: False),
            tap=lambda k: taps.append(k),
        ))
        tool = vt.VoiceTool(recorder=FakeRecorder(), transcriber=lambda audio: "New words", with_ui=True)
        tool.light = FakeLight()
        tool.light.root = SimpleNamespace(destroy=lambda: None)
        tool.light.window = SimpleNamespace(destroy=lambda: None)
        tool.card = vt.ResultCard(FakeUiWidget())
        monkeypatch.setattr(tool, "_front_window", lambda: verified_win(hwnd=10, title="Notes", focus=100, field_id="field:notes"))
        tool._deliver_now_result("New words", 10, "dictation", dest=verified_win(hwnd=10, title="Notes", focus=100, field_id="field:notes"))
        while not tool.ui.empty():
            tool.ui.get_nowait()()
        cb.data = {13: "Keep me"}
        cb.seq += 1
        cb.empty_calls = 0
        gate_open["active"] = True
        _find_card_btn(tool.card.win, "Retry").kw["command"]()
        assert open_entered.wait(timeout=1.5)
        _find_card_btn(tool.card.win, action_label).kw["command"]()
        open_calls_before_release = cb.empty_calls
        open_release.set()
        if getattr(tool, "_retry_thread", None) is not None:
            tool._retry_thread.join(timeout=2.0)
        while not tool.ui.empty():
            tool.ui.get_nowait()()
        assert taps == []
        if action_label == "Close":
            assert cb.empty_calls == 0 and cb.data == {13: "Keep me"}
        else:
            assert cb.empty_calls == open_calls_before_release and cb.data.get(13) == "New words"
        assert tool.card.win is None and tool._pending_recovery == {}


def test_rc12_4_atomic_retry_card_replacement_and_restore_warning(monkeypatch, isolated_env):
    """Atomic Retry card replacement: no resurrection after Close/Replace/Quit or closing replacement, and cancelled restore failure warns without recovery words."""
    FakeUiWidget = _make_fake_ui_tk(monkeypatch)
    vt.CONFIG["keep_history"] = False

    # Case 1: Earlier take 1 stacked behind image take 2 -> Retry fails on switched window -> Close replacement card:
    # must restore take 1 cleanly and NEVER resurrect image take 2!
    cb = FakeClipboard({2: 444})
    wire_fake_clipboard(monkeypatch, cb)
    tool = vt.VoiceTool(recorder=FakeRecorder(), transcriber=lambda audio: "take", with_ui=True)
    tool.light = FakeLight()
    tool.light.root = SimpleNamespace(destroy=lambda: None)
    tool.light.window = SimpleNamespace(destroy=lambda: None)
    tool.card = vt.ResultCard(FakeUiWidget())

    dest1 = verified_win(hwnd=10, title="Notes", focus=100, field_id="field:notes")
    dest2 = verified_win(hwnd=20, title="Browser", focus=200, field_id="field:browser")
    monkeypatch.setattr(tool, "_front_window", lambda: dict(dest1))
    tool._deliver_now_result("Take 1 words", 10, "dictation", dest=dest1)
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    tok1 = tool.card._token

    monkeypatch.setattr(tool, "_front_window", lambda: dict(dest2))
    tool._deliver_now_result("Take 2 words", 20, "dictation", dest=dest2)
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    tok2 = tool.card._token
    assert tok2 != tok1 and set(tool._pending_recovery.values()) == {"Take 1 words", "Take 2 words"}

    # Now clipboard no longer has image, user switched back to dest1 (mismatch for take 2 -> Retry shows replacement card)
    cb.data = {13: "User clip"}
    cb.seq += 1
    monkeypatch.setattr(tool, "_front_window", lambda: dict(dest1))
    _find_card_btn(tool.card.win, "Retry").kw["command"]()
    if getattr(tool, "_retry_thread", None) is not None:
        tool._retry_thread.join(timeout=2.0)
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    # Replacement card is visible with tok_rep != tok2, and tok2 MUST already be gone from _tracked_cards & _pending_recovery!
    tok_rep = tool.card._token
    assert tok_rep not in (None, tok1, tok2)
    assert set(tool._pending_recovery.values()) == {"Take 1 words", "Take 2 words"}
    assert all(c["token"] != tok2 for c in tool._tracked_cards)
    _find_card_btn(tool.card.win, "Close").kw["command"]()
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    assert tool.card._token == tok1, f"Closing Retry replacement resurrected tok2 ({tok2}) instead of tok1 ({tok1})!"
    assert set(tool._pending_recovery.values()) == {"Take 1 words"}
    _find_card_btn(tool.card.win, "Close").kw["command"]()
    assert tool.card.win is None and tool._pending_recovery == {}

    # Case 2: Cancel right before _show_tracked_card on Retry failure -> cancelled Retry MUST NOT repopulate _pending_recovery or open a card!
    cb.data = {2: 555}
    cb.seq += 1
    monkeypatch.setattr(tool, "_front_window", lambda: dict(dest2))
    tool._deliver_now_result("Race words", 20, "dictation", dest=dest2)
    while not tool.ui.empty():
        tool.ui.get_nowait()()

    stall_show = threading.Event()
    go_show = threading.Event()
    orig_show = tool._show_tracked_card

    def gated_show(*a, **kw):
        if kw.get("replace_token") is not None or (len(a) > 1 and a[1] == "Not typed: you switched windows"):
            stall_show.set()
            go_show.wait(timeout=2.0)
        return orig_show(*a, **kw)

    monkeypatch.setattr(tool, "_show_tracked_card", gated_show)
    cb.data = {13: "Clean"}
    cb.seq += 1
    monkeypatch.setattr(tool, "_front_window", lambda: dict(dest1))
    _find_card_btn(tool.card.win, "Retry").kw["command"]()
    assert stall_show.wait(timeout=1.5)
    _find_card_btn(tool.card.win, "Close").kw["command"]()
    assert tool._pending_recovery == {} and tool.card.win is None
    go_show.set()
    if getattr(tool, "_retry_thread", None) is not None:
        tool._retry_thread.join(timeout=2.0)
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    assert tool.card.win is None and tool._pending_recovery == {}
    monkeypatch.setattr(tool, "_show_tracked_card", orig_show)

    # Case 3: Sync/async clipboard restore failure on cancelled Retry still warns "Clipboard wasn't restored" WITHOUT dismissed words!
    tool._deliver_now_result("Secret dismissed", 20, "dictation", dest=dest2)
    while not tool.ui.empty():
        tool.ui.get_nowait()()
    captured_cards = []
    orig_card = tool._card
    monkeypatch.setattr(tool, "_card", lambda *a, **kw: captured_cards.append((a, kw)))
    # Simulate _deliver_now_result calling on_restore_failed when paste() failed rollback right as Retry was cancelled
    cancel_flag = {"v": False}

    def paste_fail_rollback(txt, should_continue=None, on_restore_failed=None):
        cancel_flag["v"] = True
        if on_restore_failed is not None:
            on_restore_failed("format_error")
        return False

    paste_fail_rollback._supports_should_continue = True
    paste_fail_rollback._supports_on_restore_failed = True
    monkeypatch.setattr(vt, "paste", paste_fail_rollback)
    monkeypatch.setattr(tool, "_front_window", lambda: dict(dest2))
    tool._deliver_now_result("Secret dismissed", 20, "dictation", dest=dest2, show_card=False, cancel_check=lambda: cancel_flag["v"])
    assert any(a[0] == "Clipboard wasn't restored" for a, _ in captured_cards)
    for a, kw in captured_cards:
        assert "Secret dismissed" not in (a[1] if len(a) > 1 else "")
        assert all(lbl != "Copy" for lbl, _ in (kw.get("buttons") or ()))
    monkeypatch.setattr(tool, "_card", orig_card)
    tool._quit()
    assert tool._pending_recovery == {} and tool._tracked_cards == []


# ==============================================================================
# Shutdown & Stop Script Priority / Bounded Cleanup Regressions (22B fix)
# ==============================================================================

def test_rc12_5_shutdown_wm_close_concurrent_stop_and_worker_cleanup(monkeypatch, isolated_env):
    """Closing window / mainloop exit before UI tick must still run idempotent _quit(), clean tray/hooks, and wake workers."""
    import win32gui

    protocols = {}
    loop_destroyed = []
    icon_stops = []
    listener_stops = []
    mouse_stops = []
    card_closes = []
    app_closes = []
    log_msgs = []

    class FakeRoot:
        def __init__(self):
            self._alive = True
        def overrideredirect(self, v): pass
        def attributes(self, *a): pass
        def geometry(self, g): pass
        def update(self): pass
        def winfo_id(self): return 123
        def winfo_screenwidth(self): return 1920
        def winfo_screenheight(self): return 1080
        def after(self, ms, fn): pass
        def protocol(self, name, fn):
            protocols[name] = fn
        def mainloop(self):
            # Simulate WM_CLOSE destroying Tk root BEFORE ui queue drains _quit (race seen in 22B)
            self._alive = False
            loop_destroyed.append("exited_before_ui_tick")
        def destroy(self):
            if not self._alive:
                raise vt.tk.TclError("application has been destroyed")
            self._alive = False

    monkeypatch.setattr(vt, "tk", SimpleNamespace(Tk=FakeRoot, TclError=RuntimeError))
    monkeypatch.setattr(vt.mic_light, "MicWindow", lambda: SimpleNamespace(hwnd=456, visible=False, paint=lambda *a, **k: None, hide=lambda: None, destroy=lambda: None))
    monkeypatch.setattr(vt, "make_click_through", lambda r: None)
    monkeypatch.setattr(vt, "ResultCard", lambda r: SimpleNamespace(close=lambda: card_closes.append("closed")))
    monkeypatch.setattr(vt, "other_dictation_apps", lambda: None)
    monkeypatch.setattr(win32gui, "GetForegroundWindow", lambda: 10)
    monkeypatch.setattr(win32gui, "SetForegroundWindow", lambda h: None)
    monkeypatch.setattr(vt.log, "disabled", False)
    monkeypatch.setattr(vt.log, "info", lambda msg, *a: log_msgs.append(msg % a if a else msg))

    tool = vt.VoiceTool(recorder=FakeRecorder(), transcriber=lambda audio: "ok", with_ui=True)
    tool.DAILY_CHECK_SECONDS = 0.05
    tool.CLASH_CHECK_SECONDS = 0.05
    tool.listener = SimpleNamespace(stop=lambda: listener_stops.append("stopped"), is_alive=lambda: True)
    tool.mouse_hook = SimpleNamespace(stop=lambda: mouse_stops.append("stopped"))
    tool.icon = SimpleNamespace(stop=lambda: icon_stops.append("stopped"))
    tool.app_window = SimpleNamespace(close=lambda: (_ for _ in ()).throw(RuntimeError("ipc closed")) if False else app_closes.append("closed"))
    tool._start_tray = lambda: None

    # Also prove card_close raising does NOT skip icon.stop() or listener.stop() or light cleanup!
    monkeypatch.setattr(vt, "ResultCard", lambda r: SimpleNamespace(close=lambda: (_ for _ in ()).throw(RuntimeError("card boom"))))

    tool.run(hardware=True)
    assert "WM_DELETE_WINDOW" in protocols, "Tk root must register WM_DELETE_WINDOW to route CloseMainWindow into _quit!"
    assert "quit from the menu" in log_msgs, f"_quit() never ran when mainloop exited before ui tick! logs={log_msgs!r}"
    assert tool._quitting is True
    assert icon_stops == ["stopped"], "Tray icon stop must run so pystray non-daemon thread does not hang threading._shutdown!"
    assert listener_stops == ["stopped"] and mouse_stops == ["stopped"]
    if getattr(tool, "_worker_thread", None) is not None:
        tool._worker_thread.join(timeout=1.0)
        assert not tool._worker_thread.is_alive(), "Worker thread must wake and exit cleanly on shutdown!"
    # Calling _quit() again from protocol or concurrent thread must be strictly idempotent:
    protocols["WM_DELETE_WINDOW"]()
    tool._quit()
    assert log_msgs.count("quit from the menu") == 1
    assert icon_stops == ["stopped"]


def test_rc12_6_stop_scripts_give_stop_event_priority_allow_8s_plus_and_fail_on_forced_stop(tmp_path):
    """Exercise actual PowerShell stop blocks in Stop Chirpy.cmd, chirpy.iss, setup.ps1, and uninstall.ps1."""
    install_dir = tmp_path / "Chirpy"
    py_dir = install_dir / "python"
    py_dir.mkdir(parents=True)
    pyw = str(py_dir / "pythonw.exe")
    vt_py = str(install_dir / "voicetool.py")
    (py_dir / "pythonw.exe").write_bytes(b"exe")
    (install_dir / "voicetool.py").write_text("", encoding="utf-8")

    # Compute exact Local\Chirpy-Stop-<hex> matching smoketest / build
    norm = str(install_dir.resolve()).rstrip("\\/").lower().encode("utf-8")
    ev_name = "Local\\Chirpy-Stop-" + hashlib.sha256(norm).hexdigest()[:16]

    def _extract_full_stop_block(file_name):
        if file_name == "Stop Chirpy.cmd":
            text = (APP_DIR / "Stop Chirpy.cmd").read_text(encoding="utf-8")
            m = re.search(r'-Command\s+"(.+?)"\s*\r?\nif errorlevel', text, re.DOTALL)
            assert m
            return m.group(1).replace('""', '"')
        if file_name == "chirpy.iss":
            text = ISS_PATH.read_text(encoding="utf-8")
            m = re.search(r"'-NoProfile -Command \"(.+?)\"'\s*,", text, re.DOTALL)
            assert m
            return m.group(1).replace("''", "'").replace('""', '"')
        if file_name == "setup.ps1":
            text = (INSTALLER_DIR / "setup.ps1").read_text(encoding="utf-8")
            start = text.index("function Get-OwnedChirpy(")
            end = text.index("Say \"Installing Chirpy", start)
            return "$InstallDir = $here\n$stopDirs = @($here)\nfunction Refuse($m) { throw $m }\nfunction Say($m) { }\n" + text[start:end]
        if file_name == "uninstall.ps1":
            text = UNINSTALL_PS1_PATH.read_text(encoding="utf-8")
            start = text.index("function Get-OwnedChirpyProcesses")
            end = text.index("$link = Join-Path", start)
            return "$dir = $here\n$failed = New-Object System.Collections.Generic.List[string]\nfunction Add-Failure($x) { $script:failed.Add($x); throw ('ADD_FAILURE:' + $x) }\n" + text[start:end]
        raise ValueError(file_name)

    def _run_stop_scenario(file_name, *, exit_after_poll=None, exit_on_close=False, fail_cim=False, use_event=True):
        ps_body = _extract_full_stop_block(file_name)
        state_file = tmp_path / f"state_{file_name.replace(' ', '_')}_{exit_after_poll}_{exit_on_close}_{fail_cim}.json"
        driver = tmp_path / f"drv_{file_name.replace(' ', '_')}_{exit_after_poll}_{exit_on_close}_{fail_cim}.ps1"
        driver.write_text(
            f"""
$ErrorActionPreference = 'Stop'
$env:CHIRPY_FOLDER = '{str(install_dir).replace("'", "''")}'
$here = [IO.Path]::GetFullPath($env:CHIRPY_FOLDER.TrimEnd('\\'))
$global:StopTrace = [ordered]@{{
    polls = 0
    ev_seen_set = $false
    close_calls = 0
    close_at_poll = @()
    forced_pids = @()
    other_pids = @()
    alive = $true
    err = ''
}}
$evName = '{ev_name}'
$createdNew = $false
$stopEv = if ({'$true' if use_event else '$false'}) {{
    New-Object System.Threading.EventWaitHandle($false, [System.Threading.EventResetMode]::ManualReset, $evName, [ref]$createdNew)
}} else {{ $null }}
$exitPoll = {('' + str(exit_after_poll)) if exit_after_poll is not None else '999999'}
$exitOnClose = {'$true' if exit_on_close else '$false'}
$failCim = {'$true' if fail_cim else '$false'}

function Get-CimInstance {{
    param($ClassName)
    if ($failCim) {{ throw 'WMI unavailable' }}
    if ($stopEv -and $stopEv.WaitOne(0)) {{ $global:StopTrace.ev_seen_set = $true }}
    $global:StopTrace.polls++
    if ($global:StopTrace.ev_seen_set -and ($global:StopTrace.polls -ge $exitPoll)) {{
        $global:StopTrace.alive = $false
    }}
    $rows = New-Object System.Collections.ArrayList
    if ($global:StopTrace.alive) {{
        [void]$rows.Add([PSCustomObject]@{{
            Name = 'pythonw.exe'; ProcessId = 41111; CreationDate = '20261215170000'
            ExecutablePath = '{pyw.replace("'", "''")}'
            CommandLine = '"{pyw.replace("'", "''")}" -s -E "{vt_py.replace("'", "''")}"'
        }})
    }}
    [void]$rows.Add([PSCustomObject]@{{
        Name = 'python.exe'; ProcessId = 99999; CreationDate = '20261215170001'
        ExecutablePath = '{str(py_dir / "python.exe").replace("'", "''")}'
        CommandLine = '"{str(py_dir / "python.exe").replace("'", "''")}" "C:\\unrelated\\tool.py"'
    }})
    return @($rows)
}}
function Get-Process {{
    param($Id, $ErrorAction)
    if ($Id -ne 41111) {{
        $global:StopTrace.other_pids += $Id
        return $null
    }}
    $obj = [PSCustomObject]@{{ MainWindowHandle = [IntPtr]12345 }}
    Add-Member -InputObject $obj -MemberType ScriptMethod -Name CloseMainWindow -Value {{
        $global:StopTrace.close_calls++
        $global:StopTrace.close_at_poll += $global:StopTrace.polls
        if ($exitOnClose) {{ $global:StopTrace.alive = $false }}
        return $true
    }}
    return $obj
}}
function Stop-Process {{
    param($Id, [switch]$Force, $ErrorAction)
    $global:StopTrace.forced_pids += $Id
    if ($Id -eq 41111) {{ $global:StopTrace.alive = $false }}
}}
function Start-Sleep {{ param([int]$Seconds = 0, [int]$Milliseconds = 0) }}

$code = 0
try {{
    & {{ {ps_body} }}
    if ($LASTEXITCODE) {{ $code = $LASTEXITCODE }}
}} catch {{
    $global:StopTrace.err = $_.Exception.Message
    $code = 1
}} finally {{
    if ($stopEv) {{ $stopEv.Dispose() }}
    $global:StopTrace | ConvertTo-Json -Compress | Set-Content -LiteralPath '{str(state_file).replace("'", "''")}' -Encoding UTF8
}}
exit $code
""",
            encoding="utf-8",
        )
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(driver)],
            capture_output=True, text=True,
        )
        return proc.returncode, json.loads(state_file.read_text(encoding="utf-8-sig")), proc.stdout + proc.stderr

    for target_file in ("Stop Chirpy.cmd", "chirpy.iss", "setup.ps1", "uninstall.ps1"):
        # Case A: Delayed clean exit (60 polls ~ 9s, past old 4.5s timeout covering two 4s waits + teardown) -> MUST NOT force kill!
        rc_a, st_a, out_a = _run_stop_scenario(target_file, exit_after_poll=60, exit_on_close=False, use_event=True)
        assert rc_a == 0, f"{target_file} failed delayed clean exit (~9s): rc={rc_a} trace={st_a} out={out_a}"
        assert st_a["ev_seen_set"] is True
        assert st_a["forced_pids"] == [], f"{target_file} prematurely force-killed before two 4s waits finished: {st_a}"
        assert st_a["other_pids"] == []

        # Case B: Stop event exits quickly (within 4 polls < 1.5s) -> CloseMainWindow MUST NOT fire concurrently!
        rc_b, st_b, out_b = _run_stop_scenario(target_file, exit_after_poll=4, exit_on_close=False, use_event=True)
        assert rc_b == 0, f"{target_file}: {out_b}"
        assert st_b["close_calls"] == 0, f"{target_file} sent CloseMainWindow concurrently with stop event: {st_b}"
        assert st_b["forced_pids"] == []

        # Case B2: Stop event ignored -> CloseMainWindow waits for priority grace (>=10 polls) and then cleanly exits 0:
        rc_b2, st_b2, out_b2 = _run_stop_scenario(target_file, exit_after_poll=None, exit_on_close=True, use_event=True)
        assert rc_b2 == 0, f"{target_file}: {out_b2}"
        assert st_b2["close_calls"] >= 1 and min(st_b2["close_at_poll"]) >= 10, f"{target_file} closed window too early: {st_b2}"
        assert st_b2["forced_pids"] == []

        # Case C: Truly wedged process -> forces ONLY owned PID 41111 (never 99999) and reports forced fallback as unclean:
        rc_c, st_c, out_c = _run_stop_scenario(target_file, exit_after_poll=None, exit_on_close=False, use_event=True)
        assert st_c["forced_pids"] == [41111], f"{target_file} must force ONLY matching Chirpy PID: {st_c}"
        if target_file in ("Stop Chirpy.cmd", "chirpy.iss", "setup.ps1"):
            assert rc_c != 0, f"{target_file} reported exit 0 despite forced fallback kill!"
        else:
            assert "did not exit cleanly" in out_c.lower() or rc_c != 0

        # Case D: Uncertain identity (WMI query error) fails safe with non-zero / Add-Failure and zero kills:
        rc_d, st_d, _ = _run_stop_scenario(target_file, fail_cim=True, use_event=False)
        assert rc_d != 0 and st_d["forced_pids"] == []





