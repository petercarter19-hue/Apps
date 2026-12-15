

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
_UIA_CARET_LEFT = 512
_UIA_CARET_RIGHT = 256
_UIA_OFFSET_CAP = 65536
_UIA_MAX_RAW_CHARS = 16384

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
_GWL_STYLE = -16
_ES_READONLY = 0x0800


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


class _ComTextRange:
    """Thin wrapper around an IUIAutomationTextRange COM pointer."""

    def __init__(self, ptr, oleaut32):
        self.ptr = ptr
        self.oleaut32 = oleaut32

    def clone(self):
        cloned = ctypes.c_void_p()
        fn = _com_vtable_fn(self.ptr, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
        if int(fn(self.ptr, ctypes.byref(cloned))) != 0 or not cloned.value:
            return None
        return _ComTextRange(cloned, self.oleaut32)

    def compare_endpoints(self, src_end, target, target_end):
        res = ctypes.c_int(0)
        fn = _com_vtable_fn(self.ptr, 5, ctypes.c_long, ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int))
        if int(fn(self.ptr, src_end, target.ptr, target_end, ctypes.byref(res))) != 0:
            raise RuntimeError("CompareEndpoints failed")
        return int(res.value)

    def move_endpoint_by_unit(self, end_id, unit, count):
        moved = ctypes.c_int(0)
        fn = _com_vtable_fn(self.ptr, 14, ctypes.c_long, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int))
        if int(fn(self.ptr, int(end_id), int(unit), int(count), ctypes.byref(moved))) != 0:
            raise RuntimeError("MoveEndpointByUnit failed")
        return int(moved.value)

    def move_endpoint_by_range(self, end_id, target, target_end):
        fn = _com_vtable_fn(self.ptr, 15, ctypes.c_long, ctypes.c_int, ctypes.c_void_p, ctypes.c_int)
        if int(fn(self.ptr, end_id, target.ptr, target_end)) != 0:
            raise RuntimeError("MoveEndpointByRange failed")

    def get_text(self, max_len=-1):
        bstr = ctypes.c_void_p()
        fn = _com_vtable_fn(self.ptr, 12, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))
        if int(fn(self.ptr, int(max_len), ctypes.byref(bstr))) != 0:
            return None
        return _read_bstr(bstr, self.oleaut32)

    def release(self):
        _com_release(self.ptr)
        self.ptr = None


def _u16_len(text):
    return len((text or "").encode("utf-16-le", "surrogatepass")) // 2


def _short_u16_hash(text):
    raw = (text or "").encode("utf-16-le", "surrogatepass")
    return len(raw) // 2, hashlib.sha256(raw).hexdigest()[:12]


def _read_bounded_u16_text(rng, max_units=_UIA_MAX_RAW_CHARS):
    txt = rng.get_text(max_units + 2)
    if txt is None:
        return None, None
    u16 = _u16_len(txt)
    if u16 > max_units:
        return None, None
    return txt, u16


def _doc_range_overshoots(doc_rng):
    if doc_rng is None or not hasattr(doc_rng, "move_endpoint_by_unit"):
        return False
    for is_backward in (True, False):
        probe = doc_rng.clone()
        if probe is None:
            continue
        try:
            if is_backward:
                probe.move_endpoint_by_range(1, doc_rng, 0)
                moved = probe.move_endpoint_by_unit(0, 0, -1)
                if moved < 0 and probe.compare_endpoints(0, doc_rng, 0) < 0:
                    return True
            else:
                probe.move_endpoint_by_range(0, doc_rng, 1)
                moved = probe.move_endpoint_by_unit(1, 0, 1)
                if moved > 0 and probe.compare_endpoints(1, doc_rng, 1) > 0:
                    return True
        except Exception:
            pass
        finally:
            if hasattr(probe, "release"):
                probe.release()
    return False


def _read_clamped_doc_span(rng, end_id, doc_rng, is_backward):
    if doc_rng is None:
        return None, None
    clone = doc_rng.clone()
    if clone is None:
        return None, None
    try:
        if rng.compare_endpoints(end_id, doc_rng, 0) < 0 or rng.compare_endpoints(end_id, doc_rng, 1) > 0:
            return None, None
        if is_backward:
            clone.move_endpoint_by_range(1, rng, end_id)
        else:
            clone.move_endpoint_by_range(0, rng, end_id)
        return _read_bounded_u16_text(clone)
    except Exception:
        return None, None
    finally:
        if hasattr(clone, "release"):
            clone.release()


def _measure_bounded_offset(rng, end_id, doc_rng, is_backward):
    if doc_rng is None:
        return None
    clone = rng.clone()
    if clone is None:
        return None
    try:
        if rng.compare_endpoints(end_id, doc_rng, 0) < 0 or rng.compare_endpoints(end_id, doc_rng, 1) > 0:
            return None
        if is_backward:
            clone.move_endpoint_by_range(1, rng, end_id)
            moved = clone.move_endpoint_by_unit(0, 0, -(_UIA_OFFSET_CAP + 1))
            cmp_start = clone.compare_endpoints(0, doc_rng, 0)
            if cmp_start < 0:
                clone.move_endpoint_by_range(0, doc_rng, 0)
                _, u16 = _read_bounded_u16_text(clone)
                return u16
            if moved < -_UIA_OFFSET_CAP or cmp_start != 0:
                return None
            return abs(moved)
        clone.move_endpoint_by_range(0, rng, end_id)
        moved = clone.move_endpoint_by_unit(1, 0, _UIA_OFFSET_CAP + 1)
        cmp_end = clone.compare_endpoints(1, doc_rng, 1)
        if cmp_end > 0:
            clone.move_endpoint_by_range(1, doc_rng, 1)
            _, u16 = _read_bounded_u16_text(clone)
            return u16
        if moved > _UIA_OFFSET_CAP or cmp_end != 0:
            return None
        return moved
    except Exception:
        return None
    finally:
        if hasattr(clone, "release"):
            clone.release()


def _read_bounded_window_side(rng, is_left, doc_rng=None):
    if doc_rng is None:
        return None
    clone = rng.clone()
    if clone is None:
        return None
    try:
        limit = _UIA_CARET_LEFT if is_left else _UIA_CARET_RIGHT
        if is_left:
            if rng.compare_endpoints(0, doc_rng, 0) < 0 or rng.compare_endpoints(0, doc_rng, 1) > 0:
                return None
            clone.move_endpoint_by_range(1, rng, 0)
            moved = clone.move_endpoint_by_unit(0, 0, -(limit + 1))
            if moved < -limit:
                clone.move_endpoint_by_unit(0, 0, 1)
            if clone.compare_endpoints(0, doc_rng, 0) < 0:
                clone.move_endpoint_by_range(0, doc_rng, 0)
        else:
            if rng.compare_endpoints(1, doc_rng, 0) < 0 or rng.compare_endpoints(1, doc_rng, 1) > 0:
                return None
            clone.move_endpoint_by_range(0, rng, 1)
            moved = clone.move_endpoint_by_unit(1, 0, limit + 1)
            if moved > limit:
                clone.move_endpoint_by_unit(1, 0, -1)
            if clone.compare_endpoints(1, doc_rng, 1) > 0:
                clone.move_endpoint_by_range(1, doc_rng, 1)
        read_cap = limit * 4 + 16
        txt = clone.get_text(read_cap)
        if txt is None or len(txt) >= read_cap or _u16_len(txt) >= read_cap:
            return None
        txt = txt[-limit:] if is_left else txt[:limit]
        return moved, txt
    except Exception:
        return None
    finally:
        if hasattr(clone, "release"):
            clone.release()


def _clamp_zero_gap_doc_end(rng, doc_rng):
    """Clamp Chrome UIA's zero-gap post-end <textarea> sentinel cleanly back to doc_rng.End."""
    gap = doc_rng.clone()
    if gap is None:
        return None
    try:
        gap.move_endpoint_by_range(0, doc_rng, 1)
        gap.move_endpoint_by_range(1, rng, 1)
        if gap.get_text(2) != "":
            return None
    except Exception:
        return None
    finally:
        if hasattr(gap, "release"):
            gap.release()

    if hasattr(rng, "move_endpoint_by_unit"):
        back = rng.clone()
        if back is None:
            return None
        try:
            back.move_endpoint_by_range(0, rng, 1)
            back.move_endpoint_by_range(1, rng, 1)
            moved = back.move_endpoint_by_unit(0, 0, -1)
            if not (moved < 0 and back.compare_endpoints(0, doc_rng, 1) <= 0):
                return None
        except Exception:
            return None
        finally:
            if hasattr(back, "release"):
                back.release()

    if rng.compare_endpoints(0, doc_rng, 1) > 0:
        if rng.compare_endpoints(0, rng, 1) != 0:
            return None
        clamped = doc_rng.clone()
        if clamped is None:
            return None
        try:
            clamped.move_endpoint_by_range(0, doc_rng, 1)
            return clamped
        except Exception:
            if hasattr(clamped, "release"):
                clamped.release()
            return None

    clamped = rng.clone()
    if clamped is None:
        return None
    try:
        clamped.move_endpoint_by_range(1, doc_rng, 1)
        return clamped
    except Exception:
        if hasattr(clamped, "release"):
            clamped.release()
        return None


def _query_uia_focus_from_objs(runtime_id="", is_password=None, is_read_only=None, get_doc_range=None, get_sel_ranges=None):
    """Build verified UIA field identity, editability, caret offset, and full range selection state."""
    out = {}
    if runtime_id != "":
        out["field_id"] = runtime_id
    if is_password is not None:
        out["is_password"] = bool(is_password)
    ro_val = is_read_only() if callable(is_read_only) else is_read_only
    if ro_val is not None:
        out["is_read_only"] = bool(ro_val)
    if get_sel_ranges is None:
        return out
    try:
        ranges = get_sel_ranges()
    except Exception:
        out["selection_state"] = ("unreadable", None)
        return out
    if ranges is None:
        return out
    if len(ranges) <= 0:
        out["selection_state"] = ("none", None) if out.get("is_password") else ("unreadable", None)
        return out

    doc_rng = None
    if get_doc_range is not None:
        try:
            doc_rng = get_doc_range()
        except Exception:
            doc_rng = None
    clamped_ranges = []
    try:
        doc_overshoots = False if out.get("is_password") else _doc_range_overshoots(doc_rng)
        sigs = []
        selected_texts = []
        unreadable = False
        nonempty = False
        first_collapsed = None
        for rng in ranges[:32]:
            if rng is None:
                unreadable = True
                break
            try:
                if doc_rng is not None and rng.compare_endpoints(0, doc_rng, 0) >= 0 and rng.compare_endpoints(1, doc_rng, 1) > 0:
                    clamped = _clamp_zero_gap_doc_end(rng, doc_rng)
                    if clamped is None:
                        unreadable = True
                        break
                    clamped_ranges.append(clamped)
                    rng = clamped
                if doc_rng is not None and (rng.compare_endpoints(0, doc_rng, 0) < 0 or rng.compare_endpoints(1, doc_rng, 1) > 0):
                    unreadable = True
                    break
                if rng.compare_endpoints(0, rng, 1) == 0:
                    if first_collapsed is None:
                        first_collapsed = rng
                    continue
                nonempty = True
                if out.get("is_password"):
                    sigs.append(None)
                    continue
                txt, sel_u16 = _read_bounded_u16_text(rng)
                if txt is None:
                    sigs.append(None)
                    continue
                if hasattr(rng, "move_endpoint_by_unit"):
                    if doc_overshoots:
                        prefix_txt, lo = _read_clamped_doc_span(rng, 0, doc_rng, is_backward=True)
                        if prefix_txt is None or lo is None:
                            sigs.append(None)
                            continue
                        _, p_hash = _short_u16_hash(prefix_txt[-_UIA_CARET_LEFT:])
                    else:
                        lo = _measure_bounded_offset(rng, 0, doc_rng, is_backward=True)
                        left_win = _read_bounded_window_side(rng, is_left=True, doc_rng=doc_rng)
                        if lo is None or left_win is None:
                            sigs.append(None)
                            continue
                        _, p_hash = _short_u16_hash(left_win[1])
                else:
                    if doc_rng is None:
                        sigs.append(None)
                        continue
                    prefix_rng = doc_rng.clone()
                    if prefix_rng is None:
                        sigs.append(None)
                        continue
                    try:
                        prefix_rng.move_endpoint_by_range(1, rng, 0)
                        prefix_txt, _ = _read_bounded_u16_text(prefix_rng)
                    finally:
                        if hasattr(prefix_rng, "release"):
                            prefix_rng.release()
                    if prefix_txt is None:
                        sigs.append(None)
                        continue
                    lo, p_hash = _short_u16_hash(prefix_txt)
                sel_id = selection_identity(txt)
                sigs.append(f"{lo}:{lo + sel_u16}:{p_hash}:{sel_id}")
                selected_texts.append((txt, sel_id))
            except Exception:
                unreadable = True
                break
        if unreadable:
            out["selection_state"] = ("unreadable", None)
        elif not nonempty:
            if out.get("is_password"):
                out["selection_state"] = ("none", None)
            elif first_collapsed is not None and hasattr(first_collapsed, "move_endpoint_by_unit"):
                if doc_overshoots:
                    prefix_txt, pos = _read_clamped_doc_span(first_collapsed, 0, doc_rng, is_backward=True)
                    suffix_txt, end_rem = _read_clamped_doc_span(first_collapsed, 0, doc_rng, is_backward=False)
                    if prefix_txt is None or suffix_txt is None or pos is None or end_rem is None:
                        out["selection_state"] = ("unreadable", None)
                    else:
                        left_txt = prefix_txt[-_UIA_CARET_LEFT:]
                        right_txt = suffix_txt[:_UIA_CARET_RIGHT]
                        _, l_hash = _short_u16_hash(left_txt)
                        _, r_hash = _short_u16_hash(right_txt)
                        out["selection_state"] = ("none", f"caret:{pos}:{pos + end_rem}:{l_hash}:{r_hash}")
                        out["caret_window"] = (left_txt, right_txt)
                else:
                    pos = _measure_bounded_offset(first_collapsed, 0, doc_rng, is_backward=True)
                    end_rem = _measure_bounded_offset(first_collapsed, 0, doc_rng, is_backward=False)
                    left_win = _read_bounded_window_side(first_collapsed, is_left=True, doc_rng=doc_rng)
                    right_win = _read_bounded_window_side(first_collapsed, is_left=False, doc_rng=doc_rng)
                    if pos is None or end_rem is None or left_win is None or right_win is None:
                        out["selection_state"] = ("unreadable", None)
                    else:
                        _, left_txt = left_win
                        _, right_txt = right_win
                        _, l_hash = _short_u16_hash(left_txt)
                        _, r_hash = _short_u16_hash(right_txt)
                        out["selection_state"] = ("none", f"caret:{pos}:{pos + end_rem}:{l_hash}:{r_hash}")
                        out["caret_window"] = (left_txt, right_txt)
            elif first_collapsed is not None and doc_rng is not None:
                prefix_rng = doc_rng.clone()
                if prefix_rng is None:
                    out["selection_state"] = ("unreadable", None)
                else:
                    try:
                        prefix_rng.move_endpoint_by_range(1, first_collapsed, 0)
                        prefix_txt, _ = _read_bounded_u16_text(prefix_rng)
                        doc_txt, _ = _read_bounded_u16_text(doc_rng)
                        if prefix_txt is None or doc_txt is None:
                            out["selection_state"] = ("unreadable", None)
                        else:
                            pos, p_hash = _short_u16_hash(prefix_txt)
                            doc_len, d_hash = _short_u16_hash(doc_txt)
                            out["selection_state"] = ("none", f"caret:{pos}:{doc_len}:{p_hash}:{d_hash}")
                    except Exception:
                        out["selection_state"] = ("unreadable", None)
                    finally:
                        if hasattr(prefix_rng, "release"):
                            prefix_rng.release()
            else:
                out["selection_state"] = ("unreadable", None)
        elif any(s is None for s in sigs) or len(ranges) > 32:
            out["selection_state"] = ("selected", None)
        else:
            combined = sigs[0] if len(sigs) == 1 else f"{len(sigs)}:" + "|".join(sigs)
            out["selection_state"] = ("selected", combined)
            if len(selected_texts) == 1 and selected_texts[0][0].strip():
                out["selection_probe_id"] = selected_texts[0][1]
    finally:
        for cr in clamped_ranges:
            if hasattr(cr, "release"):
                cr.release()
        if doc_rng is not None and hasattr(doc_rng, "release"):
            doc_rng.release()
    return out


def _query_uia_focus_direct(uia_ptr, oleaut32):
    """Read focused element RuntimeId, password/read-only flags, and exact TextPattern state."""
    elem = ctypes.c_void_p()
    try:
        get_focus = _com_vtable_fn(uia_ptr, 8, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
        if int(get_focus(uia_ptr, ctypes.byref(elem))) != 0 or not elem.value:
            return {}
        rid = _read_uia_runtime_id(elem, oleaut32)
        pw_val = None
        pw = wintypes.BOOL(0)
        get_pw = _com_vtable_fn(elem, 35, ctypes.c_long, ctypes.POINTER(wintypes.BOOL))
        if int(get_pw(elem, ctypes.byref(pw))) == 0:
            pw_val = bool(pw.value)
        ro_val = None
        vp = ctypes.c_void_p()
        get_pat = _com_vtable_fn(elem, 14, ctypes.c_long, ctypes.c_int, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p))
        if int(get_pat(elem, _UIA_VALUE_PATTERN_ID, ctypes.byref(_IID_IUIA_VALUE), ctypes.byref(vp))) == 0 and vp.value:
            try:
                ro = wintypes.BOOL(0)
                get_ro = _com_vtable_fn(vp, 5, ctypes.c_long, ctypes.POINTER(wintypes.BOOL))
                if int(get_ro(vp, ctypes.byref(ro))) == 0:
                    ro_val = bool(ro.value)
            finally:
                _com_release(vp)
        tp = ctypes.c_void_p()
        if int(get_pat(elem, _UIA_TEXT_PATTERN_ID, ctypes.byref(_IID_IUIA_TEXT), ctypes.byref(tp))) == 0 and tp.value:
            owned_ranges = []
            try:
                def get_doc_range():
                    dr = ctypes.c_void_p()
                    get_doc = _com_vtable_fn(tp, 7, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
                    if int(get_doc(tp, ctypes.byref(dr))) != 0 or not dr.value:
                        return None
                    return _ComTextRange(dr, oleaut32)

                def get_sel_ranges():
                    ranges = ctypes.c_void_p()
                    get_sel = _com_vtable_fn(tp, 5, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
                    if int(get_sel(tp, ctypes.byref(ranges))) != 0 or not ranges.value:
                        raise RuntimeError("GetSelection failed")
                    try:
                        cnt = ctypes.c_int(0)
                        get_len = _com_vtable_fn(ranges, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int))
                        if int(get_len(ranges, ctypes.byref(cnt))) != 0:
                            raise RuntimeError("Length failed")
                        if cnt.value <= 0:
                            return []
                        get_el = _com_vtable_fn(ranges, 4, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))
                        out_ranges = []
                        for idx in range(min(int(cnt.value), 33)):
                            rng = ctypes.c_void_p()
                            if int(get_el(ranges, idx, ctypes.byref(rng))) != 0 or not rng.value:
                                raise RuntimeError("GetElement failed")
                            wrapped = _ComTextRange(rng, oleaut32)
                            owned_ranges.append(wrapped)
                            out_ranges.append(wrapped)
                        return out_ranges
                    finally:
                        _com_release(ranges)

                return _query_uia_focus_from_objs(
                    runtime_id=rid,
                    is_password=pw_val,
                    is_read_only=ro_val,
                    get_doc_range=get_doc_range,
                    get_sel_ranges=get_sel_ranges,
                )
            finally:
                for wr in owned_ranges:
                    wr.release()
                _com_release(tp)
        return _query_uia_focus_from_objs(runtime_id=rid, is_password=pw_val, is_read_only=ro_val)
    except Exception:
        return {}
    finally:
        _com_release(elem)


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
    """Query native Win32 Edit field identity, UTF-16 caret/selection offsets & digest, password and read-only state."""
    if not focus_hwnd:
        return {}
    try:
        user32 = ctypes.windll.user32
        buf = ctypes.create_unicode_buffer(64)
        if not user32.GetClassNameW(wintypes.HWND(focus_hwnd), buf, 64) or buf.value.lower() != "edit":
            return {}
        field_id = ("win32_edit", int(focus_hwnd))
        is_ro = False
        if hasattr(user32, "GetWindowLongW"):
            try:
                is_ro = bool(int(user32.GetWindowLongW(wintypes.HWND(focus_hwnd), _GWL_STYLE)) & _ES_READONLY)
            except Exception:
                is_ro = False
        send = user32.SendMessageTimeoutW
        result = ctypes.c_size_t()
        start, end = wintypes.DWORD(0), wintypes.DWORD(0)
        if not send(wintypes.HWND(focus_hwnd), _EM_GETSEL, ctypes.byref(start), ctypes.byref(end),
                    _SMTO_ABORTIFHUNG | _SMTO_BLOCK, 30, ctypes.byref(result)):
            return {"field_id": field_id, "selection_state": ("unreadable", None), "is_read_only": is_ro}
        pw_res = ctypes.c_size_t()
        is_pw = False
        if send(wintypes.HWND(focus_hwnd), _EM_GETPASSWORDCHAR, 0, 0,
                _SMTO_ABORTIFHUNG | _SMTO_BLOCK, 30, ctypes.byref(pw_res)):
            is_pw = bool(pw_res.value)
        s, e = int(start.value), int(end.value)
        lo, hi = min(s, e), max(s, e)
        if is_pw:
            if lo == hi:
                return {"field_id": field_id, "selection_state": ("none", None), "is_password": True, "is_read_only": is_ro}
            return {"field_id": field_id, "selection_state": ("selected", None), "is_password": True, "is_read_only": is_ro}
        len_res = ctypes.c_size_t()
        if not send(wintypes.HWND(focus_hwnd), _WM_GETTEXTLENGTH, 0, 0,
                    _SMTO_ABORTIFHUNG | _SMTO_BLOCK, 30, ctypes.byref(len_res)):
            return {"field_id": field_id, "selection_state": ("unreadable", None), "is_password": False, "is_read_only": is_ro}
        total = int(len_res.value)
        if total > 65536 or hi > total:
            return {"field_id": field_id, "selection_state": ("unreadable", None), "is_password": False, "is_read_only": is_ro}
        txt_buf = (ctypes.c_uint16 * (total + 1))()
        if not send(wintypes.HWND(focus_hwnd), _WM_GETTEXT, total + 1, ctypes.cast(txt_buf, ctypes.c_void_p),
                    _SMTO_ABORTIFHUNG | _SMTO_BLOCK, 30, ctypes.byref(result)):
            return {"field_id": field_id, "selection_state": ("unreadable", None), "is_password": False, "is_read_only": is_ro}
        units = list(txt_buf)
        if 0 in units:
            units = units[:units.index(0)]
        raw_u16 = b"".join(int(u).to_bytes(2, "little") for u in units)
        if hi * 2 > len(raw_u16):
            return {"field_id": field_id, "selection_state": ("unreadable", None), "is_password": False, "is_read_only": is_ro}
        p_hash = hashlib.sha256(raw_u16[:lo * 2]).hexdigest()[:12]
        if lo == hi:
            d_hash = hashlib.sha256(raw_u16).hexdigest()[:12]
            return {
                "field_id": field_id,
                "selection_state": ("none", f"caret:{lo}:{len(raw_u16) // 2}:{p_hash}:{d_hash}"),
                "is_password": False,
                "is_read_only": is_ro,
            }
        chosen = raw_u16[lo * 2 : hi * 2].decode("utf-16-le", "surrogatepass")
        sel_id = selection_identity(chosen)
        out = {
            "field_id": field_id,
            "selection_state": ("selected", f"{lo}:{hi}:{p_hash}:{sel_id}"),
            "is_password": False,
            "is_read_only": is_ro,
        }
        if chosen.strip():
            out["selection_probe_id"] = sel_id
        return out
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

def selected_text(open_clipboard, save_clipboard, restore_clipboard, target_pid=0, expected_probe=None, status=None):

    if status is not None:
        status.clear()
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
        if status is not None:
            status["incomplete_snapshot"] = saved is None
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
                first_text = None
                open_clipboard()
                try:
                    owner_pid = _clipboard_owner_pid()
                    if not target_pid or not owner_pid or owner_pid != target_pid:
                        competing = True
                    elif not win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                        competing = True
                    else:
                        first_text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                        if expected_probe and (not (first_text or "").strip() or selection_identity(first_text) != expected_probe):
                            competing = True
                finally:
                    win32clipboard.CloseClipboard()
                if competing:
                    break
                time.sleep(0.03)
                open_clipboard()
                try:
                    copy_seq = win32clipboard.GetClipboardSequenceNumber()
                    owner_pid = _clipboard_owner_pid()
                    if not target_pid or not owner_pid or owner_pid != target_pid:
                        competing = True
                    elif not win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                        competing = True
                    else:
                        text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                        if copy_seq != cur and first_text is not None and text != first_text:
                            competing = True
                finally:
                    win32clipboard.CloseClipboard()
                break
        if not competing and copy_seq is not None:
            if not (text or "").strip():
                competing = True
            elif expected_probe and selection_identity(text) != expected_probe:
                competing = True
    finally:
        now_seq = win32clipboard.GetClipboardSequenceNumber()
        restored = True
        if not competing and copy_seq is not None and now_seq == copy_seq:
            try:
                if getattr(restore_clipboard, "_supports_expected_seq", False):
                    res = restore_clipboard(saved, expected_seq=copy_seq, expected_pid=target_pid)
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
                    res = restore_clipboard(saved) if still_ours else False
                restored = bool(res)
            except Exception:
                restored = False
        if status is not None:
            status["competing"] = competing
            status["restored"] = restored

    return text if (not competing and text.strip()) else ""

def selection_identity(text):

    whole = text or ""
    return f"{len(whole)}:{hashlib.sha256(whole.encode('utf-8', 'surrogatepass')).hexdigest()}"

def has_selection(context):

    return bool((context or {}).get("selection") or (context or {}).get("selection_id"))

def capture_context(open_clipboard, save_clipboard, restore_clipboard):
    info = window_info()
    info["selection"] = ""
    sel_state = info.get("selection_state")
    if (isinstance(sel_state, tuple) and sel_state[0] == "none") or info.get("is_read_only") is True:
        return info
    if info["app"].lower() not in NO_COPY_APPS:
        try:
            st = {}
            copied = selected_text(
                open_clipboard,
                save_clipboard,
                restore_clipboard,
                target_pid=info.get("pid") or 0,
                expected_probe=info.get("selection_probe_id"),
                status=st,
            )
            if st.get("restored") is False:
                info["restore_failed"] = True
            chosen = copied[:SELECTION_LIMIT]
            info["selection"] = chosen if chosen.strip() else ""
            if copied.strip():
                info["selection_id"] = selection_identity(copied)
                info["selection_cut"] = len(copied) > SELECTION_LIMIT
        except Exception:
            pass
    return info

