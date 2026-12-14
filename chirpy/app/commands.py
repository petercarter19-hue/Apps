

import ctypes
import ctypes.wintypes as wintypes
import hashlib
import json
import queue
import re
import subprocess
import threading
import time
from pathlib import Path

import win32api
import win32clipboard
import win32con
import win32gui
import win32process
from pynput import keyboard

from spelling import americanize

HERE = Path(__file__).resolve().parent

NO_COPY_APPS = {"windowsterminal.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe", "wezterm-gui.exe",
                "alacritty.exe", "mintty.exe", "code.exe", "cursor.exe", "putty.exe", "openconsole.exe"}

SELECTION_LIMIT = 12000

_SMTO_ABORTIFHUNG = 0x0002
_SMTO_BLOCK = 0x0001
_EM_GETSEL = 0x00B0
_EM_GETPASSWORDCHAR = 0x00D2
_WM_GETTEXT = 0x000D
_WM_GETTEXTLENGTH = 0x000E


class _GuiThreadInfo(ctypes.Structure):

    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT)]

def _thread_focus(thread_id):

    info = _GuiThreadInfo()
    info.cbSize = ctypes.sizeof(info)
    if ctypes.windll.user32.GetGUIThreadInfo(thread_id, ctypes.byref(info)):
        return int(info.hwndFocus or 0)
    return 0

def focus_control(hwnd):

    if not hwnd:
        return 0
    try:
        thread_id, _ = win32process.GetWindowThreadProcessId(hwnd)
        focus = _thread_focus(thread_id)
        if not focus and hwnd == win32gui.GetForegroundWindow():
            focus = _thread_focus(0)
        return focus
    except Exception:
        return 0


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _make_guid(d1, d2, d3, d4):
    return _GUID(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4))


_CLSID_CUIAUTOMATION = _make_guid(0xFF48DBA4, 0x60EF, 0x4201, (0xAA, 0x87, 0x54, 0x10, 0x3E, 0xEF, 0x59, 0x4E))
_IID_IUIAUTOMATION = _make_guid(0x30CBE57D, 0xD9D0, 0x452A, (0xAB, 0x13, 0x7A, 0xC5, 0xAC, 0x48, 0x25, 0xEE))
_IID_IUIA_VALUE = _make_guid(0xA94CD8B1, 0x0844, 0x4CD6, (0x9D, 0x2D, 0x64, 0x05, 0x37, 0xAB, 0x39, 0xE9))
_IID_IUIA_TEXT = _make_guid(0x32EBA289, 0x3583, 0x42C9, (0x9C, 0x59, 0x3B, 0x6D, 0x9A, 0x1E, 0x9B, 0x6A))

_UIA_VALUE_PATTERN_ID = 10002
_UIA_TEXT_PATTERN_ID = 10014


def _com_vtable_fn(ptr, slot, restype, *argtypes):
    vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[slot])


def _com_release(ptr):
    if ptr and getattr(ptr, "value", None):
        try:
            _com_vtable_fn(ptr, 2, ctypes.c_ulong)(ptr)
        except Exception:
            pass


def _read_bstr(bstr_ptr, oleaut32):
    if not bstr_ptr or not bstr_ptr.value:
        return ""
    try:
        length = int(oleaut32.SysStringLen(bstr_ptr))
        return ctypes.wstring_at(bstr_ptr.value, length) if length > 0 else ""
    except Exception:
        return None
    finally:
        try:
            oleaut32.SysFreeString(bstr_ptr)
        except Exception:
            pass


def _read_uia_runtime_id(elem, oleaut32):
    psa = ctypes.c_void_p()
    try:
        fn = _com_vtable_fn(elem, 4, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
        if int(fn(elem, ctypes.byref(psa))) != 0 or not psa.value:
            return ""
        if int(oleaut32.SafeArrayGetDim(psa)) != 1:
            return ""
        lb, ub = ctypes.c_long(), ctypes.c_long()
        if int(oleaut32.SafeArrayGetLBound(psa, 1, ctypes.byref(lb))) != 0:
            return ""
        if int(oleaut32.SafeArrayGetUBound(psa, 1, ctypes.byref(ub))) != 0:
            return ""
        count = ub.value - lb.value + 1
        if count <= 0 or count > 64:
            return ""
        out = []
        for idx in range(lb.value, ub.value + 1):
            i = ctypes.c_long(idx)
            val = ctypes.c_int()
            if int(oleaut32.SafeArrayGetElement(psa, ctypes.byref(i), ctypes.byref(val))) != 0:
                return ""
            out.append(int(val.value))
        return tuple(out)
    except Exception:
        return ""
    finally:
        if psa.value:
            try:
                oleaut32.SafeArrayDestroy(psa)
            except Exception:
                pass


def _query_uia_focus_direct(uia_ptr, oleaut32):
    """Read focused element RuntimeId, password/read-only flags, and TextPattern selection state."""
    out = {}
    elem = ctypes.c_void_p()
    try:
        get_focus = _com_vtable_fn(uia_ptr, 8, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
        if int(get_focus(uia_ptr, ctypes.byref(elem))) != 0 or not elem.value:
            return out
        rid = _read_uia_runtime_id(elem, oleaut32)
        if rid != "":
            out["field_id"] = rid
        pw = wintypes.BOOL(0)
        get_pw = _com_vtable_fn(elem, 35, ctypes.c_long, ctypes.POINTER(wintypes.BOOL))
        if int(get_pw(elem, ctypes.byref(pw))) == 0:
            out["is_password"] = bool(pw.value)
        vp = ctypes.c_void_p()
        get_pat = _com_vtable_fn(elem, 14, ctypes.c_long, ctypes.c_int, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
        if int(get_pat(elem, _UIA_VALUE_PATTERN_ID, ctypes.byref(_IID_IUIA_VALUE), ctypes.byref(vp))) == 0 and vp.value:
            try:
                ro = wintypes.BOOL(0)
                get_ro = _com_vtable_fn(vp, 5, ctypes.c_long, ctypes.POINTER(wintypes.BOOL))
                if int(get_ro(vp, ctypes.byref(ro))) == 0:
                    out["is_read_only"] = bool(ro.value)
            finally:
                _com_release(vp)
        tp = ctypes.c_void_p()
        if int(get_pat(elem, _UIA_TEXT_PATTERN_ID, ctypes.byref(_IID_IUIA_TEXT), ctypes.byref(tp))) == 0 and tp.value:
            ranges = ctypes.c_void_p()
            try:
                get_sel = _com_vtable_fn(tp, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
                if int(get_sel(tp, ctypes.byref(ranges))) != 0 or not ranges.value:
                    out["selection_state"] = ("unreadable", None)
                else:
                    try:
                        cnt = ctypes.c_int(0)
                        get_len = _com_vtable_fn(ranges, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))
                        if int(get_len(ranges, ctypes.byref(cnt))) != 0:
                            out["selection_state"] = ("unreadable", None)
                        elif cnt.value <= 0:
                            out["selection_state"] = ("none", None)
                        else:
                            get_el = _com_vtable_fn(ranges, 4, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))
                            sigs = []
                            unreadable = False
                            nonempty = False
                            for idx in range(min(int(cnt.value), 32)):
                                rng = ctypes.c_void_p()
                                if int(get_el(ranges, idx, ctypes.byref(rng))) != 0 or not rng.value:
                                    unreadable = True
                                    break
                                try:
                                    cmp_res = ctypes.c_int(0)
                                    cmp_fn = _com_vtable_fn(rng, 5, ctypes.c_long, ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int))
                                    if int(cmp_fn(rng, 0, rng, 1, ctypes.byref(cmp_res))) != 0:
                                        unreadable = True
                                        break
                                    if cmp_res.value == 0:
                                        continue
                                    nonempty = True
                                    if out.get("is_password"):
                                        sigs.append(None)
                                        continue
                                    bstr = ctypes.c_void_p()
                                    get_txt = _com_vtable_fn(rng, 12, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))
                                    if int(get_txt(rng, SELECTION_LIMIT, ctypes.byref(bstr))) == 0:
                                        txt = _read_bstr(bstr, oleaut32)
                                        if txt is None:
                                            sigs.append(None)
                                        else:
                                            sigs.append(selection_identity(txt) if txt.strip() else f"ws:{len(txt)}")
                                    else:
                                        sigs.append(None)
                                finally:
                                    _com_release(rng)
                            if unreadable:
                                out["selection_state"] = ("unreadable", None)
                            elif not nonempty:
                                out["selection_state"] = ("none", None)
                            elif any(s is None for s in sigs) or int(cnt.value) > 32:
                                out["selection_state"] = ("selected", None)
                            else:
                                combined = sigs[0] if len(sigs) == 1 else f"{len(sigs)}:" + "|".join(sigs)
                                out["selection_state"] = ("selected", combined)
                    finally:
                        _com_release(ranges)
            finally:
                _com_release(tp)
    except Exception:
        pass
    finally:
        _com_release(elem)
    return out


class _UiaWorker:
    """Lazy single-threaded MTA COM worker so UIA probes have a strict bounded wait."""

    def __init__(self):
        self._lock = threading.Lock()
        self._req = None
        self._thread = None

    def _ensure_started(self):
        if self._req is not None:
            return
        self._req = queue.Queue(maxsize=16)
        self._thread = threading.Thread(target=self._run, name="chirpy-uia-probe", daemon=True)
        self._thread.start()

    def _run(self):
        ole32 = ctypes.windll.ole32
        oleaut32 = ctypes.windll.oleaut32
        ole32.CoInitializeEx(None, 0)
        uia = ctypes.c_void_p()
        try:
            ole32.CoCreateInstance.argtypes = (
                ctypes.POINTER(_GUID),
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(_GUID),
                ctypes.POINTER(ctypes.c_void_p),
            )
            ole32.CoCreateInstance.restype = ctypes.c_long
            hr = int(ole32.CoCreateInstance(
                ctypes.byref(_CLSID_CUIAUTOMATION), None, 0x1, ctypes.byref(_IID_IUIAUTOMATION), ctypes.byref(uia)
            ))
            if hr != 0:
                uia = ctypes.c_void_p()
        except Exception:
            uia = ctypes.c_void_p()
        try:
            while True:
                done, box = self._req.get()
                try:
                    if uia.value:
                        box["data"] = _query_uia_focus_direct(uia, oleaut32)
                except Exception:
                    pass
                finally:
                    done.set()
        finally:
            _com_release(uia)
            try:
                ole32.CoUninitialize()
            except Exception:
                pass

    def probe(self, timeout=0.12):
        with self._lock:
            self._ensure_started()
            done = threading.Event()
            box = {"data": {}}
            try:
                self._req.put_nowait((done, box))
            except queue.Full:
                return {"field_id": "__timeout__", "selection_state": ("unreadable", None)}
        if not done.wait(timeout):
            return {"field_id": "__timeout__", "selection_state": ("unreadable", None)}
        return box["data"]


_UIA_WORKER = _UiaWorker()


def _native_edit_snapshot(focus_hwnd):
    """Query native Win32 Edit field identity, selection offsets/digest, and password state."""
    if not focus_hwnd:
        return {}
    try:
        user32 = ctypes.windll.user32
        buf = ctypes.create_unicode_buffer(64)
        if not user32.GetClassNameW(wintypes.HWND(focus_hwnd), buf, 64) or buf.value.lower() != "edit":
            return {}
        field_id = ("win32_edit", int(focus_hwnd))
        send = user32.SendMessageTimeoutW
        result = ctypes.c_size_t()
        start, end = wintypes.DWORD(0), wintypes.DWORD(0)
        if not send(wintypes.HWND(focus_hwnd), _EM_GETSEL, ctypes.byref(start), ctypes.byref(end),
                    _SMTO_ABORTIFHUNG | _SMTO_BLOCK, 30, ctypes.byref(result)):
            return {"field_id": field_id, "selection_state": ("unreadable", None)}
        pw_res = ctypes.c_size_t()
        is_pw = False
        if send(wintypes.HWND(focus_hwnd), _EM_GETPASSWORDCHAR, 0, 0,
                _SMTO_ABORTIFHUNG | _SMTO_BLOCK, 30, ctypes.byref(pw_res)):
            is_pw = bool(pw_res.value)
        s, e = int(start.value), int(end.value)
        if s == e:
            return {"field_id": field_id, "selection_state": ("none", None), "is_password": is_pw}
        lo, hi = min(s, e), max(s, e)
        if is_pw:
            return {"field_id": field_id, "selection_state": ("selected", None), "is_password": True}
        len_res = ctypes.c_size_t()
        if not send(wintypes.HWND(focus_hwnd), _WM_GETTEXTLENGTH, 0, 0,
                    _SMTO_ABORTIFHUNG | _SMTO_BLOCK, 30, ctypes.byref(len_res)):
            return {"field_id": field_id, "selection_state": ("selected", f"span:{lo}:{hi}"), "is_password": False}
        total = int(len_res.value)
        if total > 65536 or hi > total:
            return {"field_id": field_id, "selection_state": ("selected", f"span:{lo}:{hi}"), "is_password": False}
        txt_buf = ctypes.create_unicode_buffer(total + 1)
        if not send(wintypes.HWND(focus_hwnd), _WM_GETTEXT, total + 1, ctypes.cast(txt_buf, ctypes.c_void_p),
                    _SMTO_ABORTIFHUNG | _SMTO_BLOCK, 30, ctypes.byref(result)):
            return {"field_id": field_id, "selection_state": ("selected", f"span:{lo}:{hi}"), "is_password": False}
        chosen = txt_buf.value[lo:hi]
        digest = selection_identity(chosen) if chosen.strip() else f"ws:{len(chosen)}"
        return {"field_id": field_id, "selection_state": ("selected", f"{lo}:{hi}:{digest}"), "is_password": False}
    except Exception:
        return {}


def probe_field(focus_hwnd=0):
    """Return same-window field identity and selection state without touching the clipboard."""
    snap = _native_edit_snapshot(focus_hwnd)
    if snap:
        return snap
    return _UIA_WORKER.probe()


def _clipboard_owner_pid():
    try:
        if hasattr(win32clipboard, "GetClipboardOwner"):
            owner = win32clipboard.GetClipboardOwner()
        else:
            owner = ctypes.windll.user32.GetClipboardOwner()
        if not owner:
            return 0
        _, pid = win32process.GetWindowThreadProcessId(owner)
        return int(pid or 0)
    except Exception:
        return 0


def window_info(include_field=True):

    hwnd = win32gui.GetForegroundWindow()
    title = win32gui.GetWindowText(hwnd)
    app, pid = "", 0
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        app = Path(win32process.GetModuleFileNameEx(handle, 0)).name
    except Exception:
        pass
    focus = focus_control(hwnd)
    info = {"app": app, "bundle": "", "title": title, "pid": pid, "hwnd": hwnd, "focus": focus}
    if include_field and hwnd:
        info.update(probe_field(focus))
    return info

def selected_text(open_clipboard, save_clipboard, restore_clipboard, target_pid=0):

    if not target_pid:
        try:
            fg = win32gui.GetForegroundWindow()
            if fg:
                _, target_pid = win32process.GetWindowThreadProcessId(fg)
        except Exception:
            target_pid = 0
    if not target_pid:
        return ""
    open_clipboard()
    try:
        before = win32clipboard.GetClipboardSequenceNumber()
    finally:
        win32clipboard.CloseClipboard()
    saved = save_clipboard()
    if saved is None or win32clipboard.GetClipboardSequenceNumber() != before:
        return ""
    kb = keyboard.Controller()
    copy_seq = None
    competing = False
    text = ""
    try:
        with kb.pressed(keyboard.Key.ctrl):
            if win32clipboard.GetClipboardSequenceNumber() != before:
                competing = True
                return ""
            kb.tap("c")
        for _ in range(15):
            time.sleep(0.02)
            cur = win32clipboard.GetClipboardSequenceNumber()
            if cur != before:
                time.sleep(0.03)
                open_clipboard()
                try:
                    copy_seq = win32clipboard.GetClipboardSequenceNumber()
                    owner_pid = _clipboard_owner_pid()
                    if not target_pid or not owner_pid or owner_pid != target_pid:
                        competing = True
                    elif win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                        text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                finally:
                    win32clipboard.CloseClipboard()
                break
    finally:
        now_seq = win32clipboard.GetClipboardSequenceNumber()
        if not competing and copy_seq is not None and now_seq == copy_seq:
            if getattr(restore_clipboard, "_supports_expected_seq", False):
                restore_clipboard(saved, expected_seq=copy_seq, expected_pid=target_pid)
            else:
                open_clipboard()
                try:
                    owner_pid = _clipboard_owner_pid()
                    still_ours = (
                        win32clipboard.GetClipboardSequenceNumber() == copy_seq
                        and bool(target_pid and owner_pid and owner_pid == target_pid)
                    )
                finally:
                    win32clipboard.CloseClipboard()
                if still_ours:
                    restore_clipboard(saved)

    return text if (not competing and text.strip()) else ""

def selection_identity(text):

    whole = (text or "").strip()
    return f"{len(whole)}:{hashlib.sha256(whole.encode('utf-8', 'surrogatepass')).hexdigest()}"

def has_selection(context):

    return bool((context or {}).get("selection") or (context or {}).get("selection_id"))

def capture_context(open_clipboard, save_clipboard, restore_clipboard):
    info = window_info()
    info["selection"] = ""
    if info.get("selection_state") == ("none", None):
        return info
    if info["app"].lower() not in NO_COPY_APPS:
        try:
            copied = selected_text(open_clipboard, save_clipboard, restore_clipboard, target_pid=info.get("pid") or 0)
            chosen = copied[:SELECTION_LIMIT]
            info["selection"] = chosen if chosen.strip() else ""
            if copied.strip():
                info["selection_id"] = selection_identity(copied)
                info["selection_cut"] = bool(copied[SELECTION_LIMIT:].strip())
        except Exception:
            pass
    return info

