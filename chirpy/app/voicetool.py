

try:
    import light_start
    light_start.install()
except Exception:
    light_start = None
import ctypes
import hashlib
import json
import os
import logging
import logging.handlers
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import wave
import winsound
from ctypes import wintypes
from pathlib import Path

import numpy as np
import onnx_asr
import sounddevice as sd
import win32api
import win32clipboard
import win32con
import win32event
import winerror
from pynput import keyboard

import commands
import corrections
import light_files
import light_keys
import usual_words
usual_words.LOCK = light_keys._LOCK
import mic_light
import screen_layout
import settings_window

try:
    from pynput._util.win32 import SystemHook
    _SUPPRESS = SystemHook.SuppressException
except Exception:
    class _SUPPRESS(Exception):
        pass

HERE = Path(__file__).resolve().parent
CONFIG = light_keys.read_settings(HERE / "config.json")
_NOTICE = {"text": None}
light_keys.on_problem = lambda text, detail: (log.warning(detail), _NOTICE.update(text=text))
MIC_TEXT = ("Chirpy couldn't open a microphone, so nothing was recorded. Plug in a microphone and try again. If one is "
            "plugged in, open Windows Settings, then Privacy & security, then Microphone, and turn on microphone access "
            "and \"Let desktop apps access your microphone\".")
RATE = 16000
MAX_CHUNK_SECONDS = 25
LLKHF_INJECTED = 0x10
MASK_VK = 0xE8
VK_LCONTROL = 0xA2
ALTGR_CTRL_SCAN = 0x21D
LLMHF_INJECTED = 0x01
MOUSE_USED = (0x201, 0x204, 0x207, 0x20B, 0x20A, 0x20E)
CTRL_KEYS = ("ctrl", "ctrl_l", "ctrl_r")
CTRL_MIC_DELAY_SECONDS = 0.15

log = logging.getLogger("voicetool")
log.setLevel(logging.INFO)
_handler = logging.handlers.RotatingFileHandler(HERE / "voicetool.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8",
                                               delay=True)
_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
_early = logging.handlers.MemoryHandler(10_000, flushLevel=logging.CRITICAL + 1)
log.addHandler(_early)
if sys.stdout:
    log.addHandler(logging.StreamHandler(sys.stdout))

logging.getLogger("pynput").setLevel(logging.WARNING)
logging.getLogger("pynput").addHandler(_handler)

HOOK_MISSED_PRESS_SECONDS = 0.4
HOOK_MISSED_RELEASE_SECONDS = 0.3
WATCH_EVERY_SECONDS = 0.05
LOOP_STUCK_SECONDS = 3.0

_BEEP_DIR = Path(os.environ.get("TEMP", HERE)) / "voicetool-sounds"
_BEEP_DIR = Path(os.environ.get("TEMP", HERE)) / "voicetool-light-sounds"

def _soft_tone_file(tones, volume):

    name = "_".join(f"{f}-{d}" for f, d in tones) + f"_v{int(volume * 100)}.wav"
    path = _BEEP_DIR / name
    if not path.exists():
        _BEEP_DIR.mkdir(parents=True, exist_ok=True)
        rate, parts = 22050, []
        for f, d in tones:
            t = np.arange(int(rate * d / 1000)) / rate
            tone = np.sin(2 * np.pi * f * t)
            fade = np.minimum(1, np.minimum(t, t[-1] - t) / 0.012) if len(t) else t
            parts += [tone * fade * volume, np.zeros(int(rate * 0.025))]
        audio = (np.concatenate(parts) * 32767).astype(np.int16)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(audio.tobytes())
    return str(path)

def beep(*tones):
    if not CONFIG.get("beeps", True):
        return
    try:
        winsound.PlaySound(_soft_tone_file(tones, float(CONFIG.get("beep_volume", 0.12))),
                           winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception:
        pass

def known_words():
    path = HERE / "words.txt"
    if not path.exists():
        return []
    return [w.strip() for w in path.read_text(encoding="utf-8").splitlines() if w.strip() and not w.startswith("#")]

def spell_words(text, words):

    for word in sorted(words, key=len, reverse=True):
        pattern = r"(?<!\w)" + r"\s+".join(map(re.escape, word.split())) + r"(?!\w)"
        text = re.sub(pattern, lambda m, word=word: word, text, flags=re.IGNORECASE)
    return text

def find_mic():
    want = CONFIG.get("mic_name_contains", "").lower()
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0 and d["hostapi"] == 0 and want and want in d["name"].lower():
            return i
    return None

class Recorder:
    def __init__(self):
        self.device = find_mic()
        self.frames = []
        self.stream = None
        self.level = 0.0

    def _audio(self, data, frames, when, status):
        self.frames.append(data.copy())
        self.level = float(np.sqrt((data ** 2).mean()))

    def start(self):
        self.frames = []
        self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", device=self.device, callback=self._audio)
        self.stream.start()

    def stop(self):
        if self.stream is None:
            return np.zeros(0, np.float32)
        self.stream.stop()
        self.stream.close()
        self.stream = None
        self.level = 0.0
        return np.concatenate(self.frames)[:, 0] if self.frames else np.zeros(0, np.float32)

class Transcriber:
    def __init__(self):
        t = time.perf_counter()
        self.model = onnx_asr.load_model(CONFIG["speech_model"], HERE / CONFIG["speech_model_path"], quantization="int8")
        self.model.recognize(np.zeros(RATE, np.float32), sample_rate=RATE)
        log.info("speech model ready in %.1fs", time.perf_counter() - t)

    def __call__(self, audio):
        text = " ".join(t for t in (self.model.recognize(c, sample_rate=RATE).strip() for c in split_at_pauses(audio)) if t)
        return " ".join(text.replace("<unk>", " ").split())

def split_at_pauses(audio):
    chunks, step = [], RATE // 10
    while len(audio) > MAX_CHUNK_SECONDS * RATE:
        lo, hi = 15 * RATE, MAX_CHUNK_SECONDS * RATE
        window = audio[lo:hi][: (hi - lo) // step * step].reshape(-1, step)
        cut = lo + int(np.argmin((window ** 2).mean(axis=1))) * step + step // 2
        chunks.append(audio[:cut])
        audio = audio[cut:]
    chunks.append(audio)
    return chunks

_cf_exclude = win32clipboard.RegisterClipboardFormat("ExcludeClipboardContentFromMonitorProcessing")
_cf_no_history = win32clipboard.RegisterClipboardFormat("CanIncludeInClipboardHistory")
_cf_paste_owner = win32clipboard.RegisterClipboardFormat("ChirpyTemporaryPasteOwner")
_cf_png = win32clipboard.RegisterClipboardFormat("PNG")
_SEND_INPUT_LOCK = threading.RLock()
_IMAGE_CLIPBOARD_FORMATS = {2, 3, 6, 8, 14, 17} | ({_cf_png} if _cf_png else set())  # CF_BITMAP, CF_METAFILEPICT, CF_TIFF, CF_DIB, CF_ENHMETAFILE, CF_DIBV5, PNG
_NON_TEXT_CLIPBOARD_FORMATS = _IMAGE_CLIPBOARD_FORMATS | {15}  # plus CF_HDROP
IMAGE_CLIPBOARD_TITLE = "Not typed: clipboard has an image"
IMAGE_CLIPBOARD_BODY = "Your clipboard still has an image. You can try again or replace it with your words."
RELEASE_WAIT_SECONDS = 60.0
RELEASE_POLL_SECONDS = 0.02
RESTORE_RETRY_DELAYS = (0.25, 0.5, 1.0, 2.0, 2.0)

def _open_clipboard():
    for _ in range(20):
        try:
            win32clipboard.OpenClipboard()
            return
        except Exception:
            time.sleep(0.02)
    win32clipboard.OpenClipboard()

def _clipboard_has_image_available():
    for fmt in _IMAGE_CLIPBOARD_FORMATS:
        try:
            if win32clipboard.IsClipboardFormatAvailable(fmt):
                return True
        except Exception:
            pass
    return False

def _open_clipboard_has_image():
    fmt = win32clipboard.EnumClipboardFormats(0)
    while fmt:
        if fmt in _IMAGE_CLIPBOARD_FORMATS:
            return True
        fmt = win32clipboard.EnumClipboardFormats(fmt)
    return False

def clipboard_has_image():
    try:
        _open_clipboard()
    except Exception:
        return _clipboard_has_image_available()
    try:
        return _open_clipboard_has_image()
    except Exception:
        return _clipboard_has_image_available()
    finally:
        try:
            win32clipboard.CloseClipboard()
        except Exception:
            pass

def _snapshot_open_clipboard():
    saved = []
    fmt = win32clipboard.EnumClipboardFormats(0)
    while fmt:
        if fmt in _NON_TEXT_CLIPBOARD_FORMATS:
            return None
        try:
            data = win32clipboard.GetClipboardData(fmt)
        except Exception:
            return None
        if not isinstance(data, (bytes, str)):
            return None
        saved.append((fmt, data))
        fmt = win32clipboard.EnumClipboardFormats(fmt)
    return saved

def save_clipboard():
    _open_clipboard()
    try:
        return _snapshot_open_clipboard()
    finally:
        win32clipboard.CloseClipboard()

def restore_clipboard(saved, expected_seq=None, expected_pid=0):
    _open_clipboard()
    failed_formats = []
    try:
        if expected_seq is not None and win32clipboard.GetClipboardSequenceNumber() != expected_seq:
            return False
        if expected_pid:
            owner_pid = commands._clipboard_owner_pid()
            if not owner_pid or owner_pid != expected_pid:
                return False
        win32clipboard.EmptyClipboard()
        for fmt, data in saved:
            try:
                win32clipboard.SetClipboardData(fmt, data)
            except Exception as e:
                failed_formats.append(fmt)
                log.warning("clipboard format %s restore failed: %s", fmt, e)
        return not failed_formats
    finally:
        win32clipboard.CloseClipboard()

restore_clipboard._supports_expected_seq = True

def set_clipboard_text(text, allow_replace_image=False):
    try:
        _open_clipboard()
    except Exception:
        return False
    emptied = False
    backup = None
    try:
        backup = _snapshot_open_clipboard()
        if backup is None and not allow_replace_image:
            log.warning("could not copy text safely: existing clipboard contents could not be backed up")
            return False
        win32clipboard.EmptyClipboard()
        emptied = True
        win32clipboard.SetClipboardText(text, win32con.CF_UNICODETEXT)

        for fmt in (_cf_exclude, _cf_no_history):
            try:
                win32clipboard.SetClipboardData(fmt, b"\x00\x00\x00\x00")
            except Exception as e:
                log.warning("clipboard history opt-out skipped: %s", e)
        return True
    except Exception as e:
        log.warning("could not copy text to clipboard: %s", e)
        if emptied and backup is not None:
            try:
                win32clipboard.EmptyClipboard()
                for fmt, data in backup:
                    win32clipboard.SetClipboardData(fmt, data)
            except Exception as restore_err:
                log.warning("could not restore clipboard after failed Copy: %s", restore_err)
        return False
    finally:
        try:
            win32clipboard.CloseClipboard()
        except Exception:
            pass

_SYNTHETIC_CTRL_DEPTH = 0

class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]

class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]

_UNICODE_CHUNK_SIZE = 16
_UNICODE_KEY_DELAY = 0.002


def _char_unicode_events(ch):
    """Build SendInput KEYBDINPUT events (keydown + keyup) for one normalized character."""
    if ch == "\n":
        vk_ret = getattr(win32con, "VK_RETURN", 0x0D)
        return [
            _INPUT(type=1, u=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk_ret, wScan=0, dwFlags=0, time=0, dwExtraInfo=0))),
            _INPUT(type=1, u=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk_ret, wScan=0, dwFlags=0x0002, time=0, dwExtraInfo=0))),
        ]
    utf16 = ch.encode("utf-16-le")
    units = [int.from_bytes(utf16[j:j + 2], "little") for j in range(0, len(utf16), 2)]
    events = [
        _INPUT(type=1, u=_INPUT_UNION(ki=_KEYBDINPUT(wVk=0, wScan=u, dwFlags=0x0004, time=0, dwExtraInfo=0)))
        for u in units
    ]
    events.extend(
        _INPUT(type=1, u=_INPUT_UNION(ki=_KEYBDINPUT(wVk=0, wScan=u, dwFlags=0x0006, time=0, dwExtraInfo=0)))
        for u in units
    )
    return events


def _send_unicode_text(text, should_continue=None):
    """Fallback typing via SendInput KEYEVENTF_UNICODE without touching the clipboard."""
    is_cancelled_fn = getattr(should_continue, "_is_cancelled", None)
    input_lock = getattr(should_continue, "_input_lock", None)
    if (should_continue is not None and not should_continue()) or (is_cancelled_fn is not None and is_cancelled_fn()):
        return False
    if not text:
        return True
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    user32 = ctypes.windll.user32
    mid_check = getattr(should_continue, "_after_start", should_continue)
    accepts_so_far = bool(getattr(mid_check, "_accepts_so_far", False))
    emitted = 0
    with _SEND_INPUT_LOCK:
        if (should_continue is not None and not should_continue()) or (is_cancelled_fn is not None and is_cancelled_fn()):
            return False
        pos = 0
        while pos < len(normalized):
            if emitted > 0 and mid_check is not None:
                ok_mid = mid_check(normalized[:pos]) if accepts_so_far else mid_check()
                if not ok_mid:
                    return "paste_partial"
            events = _char_unicode_events(normalized[pos])
            arr = (_INPUT * len(events))(*events)
            if input_lock is not None:
                with input_lock:
                    if is_cancelled_fn is not None and is_cancelled_fn():
                        return "paste_partial" if emitted else False
                    sent = user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
            else:
                if is_cancelled_fn is not None and is_cancelled_fn():
                    return "paste_partial" if emitted else False
                sent = user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
            pos += 1
            if sent != len(events):
                return "paste_unconfirmed" if (emitted or sent > 0) else False
            emitted += 1
            if pos < len(normalized):
                time.sleep(_UNICODE_KEY_DELAY)
    return True


def clear_pending_restore_state():
    lock = paste.__dict__.setdefault("_pending_lock", threading.Lock())
    with lock:
        paste.__dict__.setdefault("_pending_restores", set()).clear()
        paste.__dict__.setdefault("_pending_events", {}).clear()
        paste.__dict__.setdefault("_failed_restores", {}).clear()
        paste.__dict__.setdefault("_active_pastes", {}).clear()


def wait_pending_restores(timeout=2.5, consume_failures=False):
    lock = paste.__dict__.setdefault("_pending_lock", threading.Lock())
    events_map = paste.__dict__.setdefault("_pending_events", {})
    failed_map = paste.__dict__.setdefault("_failed_restores", {})
    active_map = paste.__dict__.setdefault("_active_pastes", {})
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        with lock:
            events = list(active_map.values()) + list(events_map.values())
        if not events:
            break
        progressed = False
        for ev in events:
            if ev.is_set():
                continue
            rem = deadline - time.monotonic()
            if rem <= 0:
                break
            ev.wait(rem)
            progressed = True
        if not progressed or time.monotonic() >= deadline:
            break
    with lock:
        remaining = list(events_map.keys()) + list(active_map.keys())
        failed = dict(failed_map)
        if consume_failures and not remaining:
            failed_map.clear()
    return (not remaining) and (not failed)


def paste(text, should_continue=None, on_restore_failed=None):
    global _SYNTHETIC_CTRL_DEPTH
    is_cancelled_fn = getattr(should_continue, "_is_cancelled", None)
    input_lock = getattr(should_continue, "_input_lock", None)
    if (should_continue is not None and not should_continue()) or (is_cancelled_fn is not None and is_cancelled_fn()):
        return False
    owner_token = os.urandom(16)
    pending = paste.__dict__.setdefault("_pending_restores", set())
    pending_lock = paste.__dict__.setdefault("_pending_lock", threading.Lock())
    pending_events = paste.__dict__.setdefault("_pending_events", {})
    failed_restores = paste.__dict__.setdefault("_failed_restores", {})
    active_pastes = paste.__dict__.setdefault("_active_pastes", {})
    saved = []
    ours = None
    partial_ours = None
    ownership_unverified = False

    def owns_open_clipboard():
        try:
            if not win32clipboard.IsClipboardFormatAvailable(_cf_paste_owner):
                return False
            raw = win32clipboard.GetClipboardData(_cf_paste_owner)
        except Exception:
            return False
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw[:len(owner_token)]) == owner_token
        return raw == owner_token

    def try_mark_owner():
        try:
            win32clipboard.SetClipboardData(_cf_paste_owner, owner_token)
            return True
        except Exception as e:
            log.warning("clipboard ownership marker write failed: %s", e)
            return False

    def restore_open():
        win32clipboard.EmptyClipboard()
        failed_formats = []
        for fmt, data in saved:
            try:
                win32clipboard.SetClipboardData(fmt, data)
            except Exception as e:
                failed_formats.append(fmt)
                log.warning("clipboard format %s restore failed: %s", fmt, e)
        return not failed_formats

    def restore_once_status():
        nonlocal ours, partial_ours, ownership_unverified
        if ownership_unverified:
            return False, "locked"
        try:
            _open_clipboard()
        except Exception:
            return False, "locked"
        pre_seq = None
        changed = False
        ok = False
        partial_marked = False
        reason = "locked"
        try:
            cur_seq = win32clipboard.GetClipboardSequenceNumber()
            expected_seq = ours if partial_ours is None else partial_ours
            still_ours = expected_seq is not None and owns_open_clipboard() and cur_seq == expected_seq
            if not still_ours:
                with pending_lock:
                    failed_restores.pop(owner_token, None)
                return True, None
            pre_seq = cur_seq
            changed = True
            ok = restore_open()
            if not ok:
                partial_marked = try_mark_owner()
                if not partial_marked:
                    ownership_unverified = True
            reason = None if ok else "format_error"
            return ok, reason
        except Exception:
            if changed:
                partial_marked = try_mark_owner()
                if not partial_marked:
                    ownership_unverified = True
            return False, "format_error" if changed else "locked"
        finally:
            try:
                win32clipboard.CloseClipboard()
            except Exception:
                pass
            if changed:
                post_seq = win32clipboard.GetClipboardSequenceNumber()
                ours = post_seq
                if not ok:
                    if partial_marked and pre_seq is not None and post_seq != pre_seq:
                        partial_ours = post_seq
                    else:
                        partial_ours = None
                        ownership_unverified = True

    def notify_restore_failure(reason):
        if on_restore_failed is not None:
            try:
                on_restore_failed(reason)
            except Exception:
                log.exception("clipboard restore failure notification failed")

    def schedule_retry(reason_default="locked"):
        if ownership_unverified:
            with pending_lock:
                failed_restores[owner_token] = reason_default
            log.warning("clipboard restoration aborted: ownership could not be verified after rollback error")
            notify_restore_failure(reason_default)
            return
        ev = threading.Event()
        with pending_lock:
            pending.add(owner_token)
            pending_events[owner_token] = ev

        def retry_restore():
            restored = False
            last_reason = reason_default
            try:
                for delay in RESTORE_RETRY_DELAYS:
                    time.sleep(delay)
                    if ownership_unverified:
                        break
                    res, reason = restore_once_status()
                    if res:
                        restored = True
                        return
                    if reason:
                        last_reason = reason
                with pending_lock:
                    failed_restores[owner_token] = last_reason
                log.warning("clipboard restoration stayed blocked or incomplete after retries (%s)", last_reason)
                notify_restore_failure(last_reason)
            finally:
                if not restored:
                    with pending_lock:
                        failed_restores.setdefault(owner_token, last_reason)
                with pending_lock:
                    pending.discard(owner_token)
                    done = pending_events.pop(owner_token, None)
                if done is not None:
                    done.set()

        threading.Thread(target=retry_restore, name="chirpy-clipboard-restore", daemon=True).start()

    active_ev = threading.Event()
    with pending_lock:
        active_pastes[owner_token] = active_ev
    try:
        try:
            _open_clipboard()
        except Exception:
            if is_cancelled_fn is not None and is_cancelled_fn():
                return False
            if _clipboard_has_image_available():
                return "clipboard_image"
            return _send_unicode_text(text, should_continue=should_continue)
        installed = False
        needs_restore = False
        restore_reason = "locked"
        has_image = False
        use_unicode_fallback = False
        aborted_cancelled = False
        rollback_marked = False
        try:
            if is_cancelled_fn is not None and is_cancelled_fn():
                aborted_cancelled = True
            elif _open_clipboard_has_image():
                has_image = True
            else:
                with pending_lock:
                    cur_owner = (win32clipboard.GetClipboardData(_cf_paste_owner)
                                 if win32clipboard.IsClipboardFormatAvailable(_cf_paste_owner) else None)
                    if isinstance(cur_owner, (bytes, bytearray)) and len(cur_owner) >= len(owner_token):
                        cur_owner = bytes(cur_owner[:len(owner_token)])
                    busy = cur_owner is not None and (cur_owner in pending or cur_owner in failed_restores or cur_owner in active_pastes)
                if busy:
                    use_unicode_fallback = True
                else:
                    fmt = win32clipboard.EnumClipboardFormats(0)
                    while fmt:
                        if fmt in _NON_TEXT_CLIPBOARD_FORMATS:
                            use_unicode_fallback = True
                            break
                        try:
                            data = win32clipboard.GetClipboardData(fmt)
                        except Exception:
                            use_unicode_fallback = True
                            break
                        if not isinstance(data, (bytes, str)):
                            use_unicode_fallback = True
                            break
                        saved.append((fmt, data))
                        fmt = win32clipboard.EnumClipboardFormats(fmt)
                    if is_cancelled_fn is not None and is_cancelled_fn():
                        aborted_cancelled = True
                    elif not use_unicode_fallback:
                        setup_seq = win32clipboard.GetClipboardSequenceNumber()
                        win32clipboard.EmptyClipboard()
                        try:
                            win32clipboard.SetClipboardData(_cf_paste_owner, owner_token)
                            win32clipboard.SetClipboardText(text, win32con.CF_UNICODETEXT)
                            for fmt in (_cf_exclude, _cf_no_history):
                                try:
                                    win32clipboard.SetClipboardData(fmt, b"\x00\x00\x00\x00")
                                except Exception as e:
                                    log.warning("clipboard history opt-out skipped: %s", e)
                            installed = True
                        except Exception:
                            try:
                                needs_restore = not restore_open()
                                if needs_restore:
                                    restore_reason = "format_error"
                                    rollback_marked = try_mark_owner()
                                    if not rollback_marked:
                                        ownership_unverified = True
                                    post = win32clipboard.GetClipboardSequenceNumber()
                                    if rollback_marked and post != setup_seq:
                                        partial_ours = post
                            except Exception:
                                needs_restore = True
                                restore_reason = "locked"
                                rollback_marked = try_mark_owner()
                                if not rollback_marked:
                                    ownership_unverified = True
        finally:
            try:
                win32clipboard.CloseClipboard()
            except Exception:
                pass
            if installed:
                ours = win32clipboard.GetClipboardSequenceNumber()
            elif needs_restore:
                if rollback_marked and partial_ours is not None:
                    partial_ours = win32clipboard.GetClipboardSequenceNumber()
                else:
                    partial_ours = None
                    ownership_unverified = True
        if aborted_cancelled:
            return False
        if has_image:
            return "clipboard_image"
        if use_unicode_fallback:
            return _send_unicode_text(text, should_continue=should_continue)
        if not installed:
            if needs_restore:
                schedule_retry(restore_reason)
            return "clipboard_unchanged"

        sent = False
        attempted = False
        aborted_competing = False
        try:
            with _SEND_INPUT_LOCK:
                if (should_continue is not None and not should_continue()) or (is_cancelled_fn is not None and is_cancelled_fn()):
                    pass
                else:
                    try:
                        _open_clipboard()
                    except Exception:
                        still_ours = False
                    else:
                        try:
                            still_ours = owns_open_clipboard() and win32clipboard.GetClipboardSequenceNumber() == ours
                        finally:
                            win32clipboard.CloseClipboard()
                    if not still_ours:
                        log.warning("paste aborted before sending Ctrl+V: clipboard changed externally")
                        aborted_competing = True
                    elif (should_continue is not None and not should_continue()) or (is_cancelled_fn is not None and is_cancelled_fn()):
                        pass
                    elif win32clipboard.GetClipboardSequenceNumber() != ours:
                        log.warning("paste aborted before sending Ctrl+V: clipboard changed externally")
                        aborted_competing = True
                    else:
                        kb = keyboard.Controller()
                        with kb.pressed(keyboard.Key.ctrl):
                            _SYNTHETIC_CTRL_DEPTH += 1
                            try:
                                if should_continue is not None and not should_continue():
                                    pass
                                else:
                                    def _commit_paste():
                                        nonlocal attempted, sent, aborted_competing
                                        if is_cancelled_fn is not None and is_cancelled_fn():
                                            return
                                        if win32clipboard.GetClipboardSequenceNumber() != ours:
                                            log.warning("paste aborted before sending Ctrl+V: clipboard changed externally")
                                            aborted_competing = True
                                            return
                                        attempted = True
                                        kb.tap("v")
                                        sent = True
                                    if input_lock is not None:
                                        with input_lock:
                                            _commit_paste()
                                    else:
                                        _commit_paste()
                            finally:
                                _SYNTHETIC_CTRL_DEPTH -= 1
            if sent:
                time.sleep(1.0)
        except Exception:
            log.exception("paste input failed")
        finally:
            restored_now, restore_reason = restore_once_status()
            needs_restore = not restored_now
        if needs_restore:
            schedule_retry(restore_reason or "locked")
            if sent:
                return "restore_pending"
        if aborted_competing:
            return "clipboard_unchanged"
        if attempted and not sent:
            return "paste_unconfirmed"
        return sent
    finally:
        with pending_lock:
            active_pastes.pop(owner_token, None)
        active_ev.set()

paste._supports_should_continue = True
paste._supports_on_restore_failed = True

def make_click_through(root):

    import win32gui
    hwnd = win32gui.GetParent(root.winfo_id()) or root.winfo_id()
    style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, style | win32con.WS_EX_NOACTIVATE
                           | win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_LAYERED)

class Light:

    LOOKS = mic_light.LOOKS
    RECORDING = ("listening", "handsfree", "command", "command_handsfree")
    VOICE_GAIN = 12.0
    FALL = 0.82

    def __init__(self, root, previous=None):
        import win32gui
        self.root, self.state, self.shown, self.level = root, None, None, 0.0
        self.error_until = 0.0
        self._placed = None
        self._last_monitor = None
        self._glow, self._painted = 0.0, None
        self._ever_shown = False
        root.overrideredirect(True)
        root.attributes("-alpha", 0.0)
        root.geometry(screen_layout.tk_geometry(1, 1, 0, 0))
        root.update()
        make_click_through(root)
        self.painter = mic_light.MicPainter()
        try:
            self.window = mic_light.MicWindow()
        except Exception:
            log.exception("could not make the light's window; VoiceTool carries on without it")
            self.window = None

        if previous and win32gui.GetForegroundWindow() != previous:
            try:
                win32gui.SetForegroundWindow(previous)
            except Exception as e:
                log.info("could not hand focus back: %s", e)

    def set(self, state):

        if state == "error":
            self.error_until = time.monotonic() + 1.5
            state = None
        self.state = state

    def _monitor(self):

        found = None
        try:
            found = screen_layout.foreground_monitor()
        except Exception as e:
            log.info("could not ask which monitor is in front: %s", e)
        if found is None:
            found = self._last_monitor
        if found is None:
            try:
                found = screen_layout.primary_monitor()
            except Exception:
                found = ((0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()), screen_layout.BASE_DPI)
        self._last_monitor = found
        return found

    def draw(self):
        state = self.state
        if state is None and time.monotonic() < self.error_until:
            state = "error"
        if not CONFIG.get("show_light", True) or self.window is None:
            state = None
        if state is None:
            if self.shown is not None and self.window is not None:
                self.window.hide()
            self.shown, self._painted, self._glow = None, None, 0.0
            return
        if state != self.shown:
            work, dpi = self._monitor()
            self._placed = mic_light.geometry(work, dpi) + (dpi,)
            self.shown = state
        side, x, y, dpi = self._placed
        heard = min(1.0, self.level * self.VOICE_GAIN) if state in self.RECORDING or state == "meeting" else 0.0
        self._glow = max(heard, self._glow * self.FALL)
        now = time.monotonic()
        spin = mic_light.MicPainter.spin_index(now) if self.LOOKS[state][2] == "spin" else 0
        key = (state, x, y, dpi, mic_light.MicPainter.level_step(self._glow), spin)
        if key != self._painted:
            self.window.paint(self.painter.frame(state, dpi, self._glow, now), x, y, now)
            if self._painted is None and not self._ever_shown:
                self._ever_shown = True
                log.info("light shown for the first time: %s at (%d, %d), %d dpi", state, x, y, dpi)
            self._painted = key

def strip_punctuation(text):
    return re.sub(r"^[\W_]+|[\W_]+$", "", text.strip())

def keep_punctuation(selection, fix):

    m = re.match(r"^(\s*[\W_]*)(.*?)([\W_]*\s*)$", selection, re.S)
    return (m.group(1) + fix + m.group(3)) if m and selection else fix

def bring_to_front(hwnd, tries=10):

    import win32gui
    for _ in range(tries):
        if win32gui.GetForegroundWindow() == hwnd:
            return True
        try:
            win32api.keybd_event(MASK_VK, 0, 0, 0)
            win32api.keybd_event(MASK_VK, 0, win32con.KEYEVENTF_KEYUP, 0)
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
        time.sleep(0.05)
    return win32gui.GetForegroundWindow() == hwnd

class TeachWindow:

    BG, FG, FIELD = "#1f1f23", "#f2f2f2", "#2c2c33"

    def __init__(self, root, heard, target, on_save):
        import win32gui
        self.target, self.on_save, self.selection = target, on_save, heard
        work, dpi = screen_layout.work_area_and_dpi()

        def s(n):
            return screen_layout.scaled(n, dpi)
        win = self.win = tk.Toplevel(root)
        win.title("Teach Chirpy a word")
        win.attributes("-topmost", True)
        win.configure(bg=self.BG, padx=s(16), pady=s(12))
        win.resizable(False, False)
        tk.Label(win, text="Teach Chirpy a word", fg="#6fe6d6", bg=self.BG, font=("Segoe UI Semibold", 11)).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, s(8)))
        self.heard = tk.StringVar(value=strip_punctuation(heard))
        self.meant = tk.StringVar()
        for row, (label, var) in enumerate((("It wrote", self.heard), ("You meant", self.meant)), start=1):
            tk.Label(win, text=label, fg="#a0a0a8", bg=self.BG, font=("Segoe UI", 10)).grid(row=row, column=0, sticky="w", padx=(0, s(10)))
            entry = tk.Entry(win, textvariable=var, width=32, bg=self.FIELD, fg=self.FG, insertbackground=self.FG,
                             relief="flat", font=("Segoe UI", 11))
            entry.grid(row=row, column=1, pady=s(4), ipady=s(4))
            if var is self.meant:
                self.meant_entry = entry
        tk.Label(win, text="Leave “It wrote” empty to just add the word to your list.   Enter = save · Esc = cancel",
                 fg="#7c7c86", bg=self.BG, font=("Segoe UI", 9)).grid(row=3, column=0, columnspan=2, sticky="w", pady=(s(8), 0))
        if not self.heard.get():
            for footer in win.grid_slaves(row=3):
                footer.grid_configure(row=4)
            tk.Label(win, text=light_keys.teach_hint(light_keys.resolve(CONFIG)[1]), fg="#f5c26b", bg=self.BG,
                     font=("Segoe UI", 10), justify="left", anchor="w", wraplength=s(380)).grid(
                row=3, column=0, columnspan=2, sticky="w", pady=(s(8), 0))
        win.bind("<Return>", lambda e: self.save())
        win.bind("<Escape>", lambda e: self.cancel())
        win.protocol("WM_DELETE_WINDOW", self.cancel)
        win.update_idletasks()
        x, y = screen_layout.centered_above_bottom(work, dpi, win.winfo_reqwidth(), win.winfo_reqheight())
        win.geometry(screen_layout.tk_position(x, y))
        win.deiconify()
        win.lift()
        win.focus_force()
        self.meant_entry.focus_set()
        try:
            win32gui.SetForegroundWindow(win32gui.GetParent(win.winfo_id()) or win.winfo_id())
        except Exception:
            pass

    def save(self):
        heard, meant = self.heard.get().strip(), self.meant.get().strip()
        self.win.destroy()
        if meant:

            selection = self.selection if strip_punctuation(self.selection) == heard else heard
            threading.Thread(target=self.on_save, args=(heard, meant, self.target, selection), daemon=True).start()
        else:
            self.cancel()

    def cancel(self):
        try:
            self.win.destroy()
        except Exception:
            pass
        threading.Thread(target=bring_to_front, args=(self.target,), daemon=True).start()

def _run_card_action(close_fn, action):
    """Run a ResultCard button callback and keep the card open if Copy/action returns False or fails."""
    try:
        res = action()
    except Exception:
        log.exception("result card button action failed")
        return False
    if res is not False:
        close_fn()
    return res


def _card_button_action_keeps_open_on_false():
    closed = []
    res_fail = _run_card_action(lambda: closed.append("closed"), lambda: False)
    if res_fail is not False or closed:
        return False
    res_ok = _run_card_action(lambda: closed.append("closed"), lambda: True)
    return res_ok is True and closed == ["closed"]


class ResultCard:

    BG = "#1f1f23"

    def __init__(self, root):
        self.root = root
        self.win = None
        self._token = None

    def show(self, title, body, buttons=None, seconds=60, on_expire=None, token=None, on_close=None):

        import win32gui
        previous = win32gui.GetForegroundWindow()
        self.close()
        work, dpi = screen_layout.work_area_and_dpi()

        def s(n):
            return screen_layout.scaled(n, dpi)
        win = self.win = tk.Toplevel(self.root)
        self._token = token
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=self.BG)
        frame = tk.Frame(win, bg=self.BG, padx=s(14), pady=s(10))
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text=title, fg="#6fe6d6", bg=self.BG, font=("Segoe UI Semibold", 10), anchor="w").pack(fill="x")
        tk.Label(frame, text=body, fg="#f2f2f2", bg=self.BG, font=("Segoe UI", 10), justify="left", anchor="w",
                 wraplength=s(400)).pack(fill="x", pady=(s(4), s(8)))
        row = tk.Frame(frame, bg=self.BG)
        row.pack(fill="x")
        def close_this(shown=win, cb=on_close):
            if self.win is shown:
                self.close()
                if cb is not None:
                    try:
                        cb()
                    except Exception:
                        log.exception("result card close callback failed")
        if buttons:
            actions = [
                (label, (lambda a=action, c=close_this: (c(), a())) if label == "Close" else (lambda a=action, c=close_this: _run_card_action(c, a)))
                for label, action in reversed(buttons)
            ]
        else:
            actions = [("Close", close_this), ("Copy", lambda c=close_this: _run_card_action(c, lambda: set_clipboard_text(body)))]
        for label, action in actions:
            tk.Button(row, text=label, command=action, relief="flat", bg="#33333a", fg="#f2f2f2", padx=s(10),
                      activebackground="#44444c", activeforeground="#ffffff", font=("Segoe UI", 9)).pack(side="right", padx=(s(6), 0))
        win.update_idletasks()
        w, h, x, y = screen_layout.corner_geometry(work, dpi, win.winfo_reqwidth(), win.winfo_reqheight(), min_width=320)
        win.geometry(screen_layout.tk_geometry(w, h, x, y))
        win.update()
        hwnd = win32gui.GetParent(win.winfo_id()) or win.winfo_id()
        style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, style | win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW)
        if previous and win32gui.GetForegroundWindow() != previous:
            try:
                win32gui.SetForegroundWindow(previous)
            except Exception:
                pass
        if seconds is not None and seconds > 0:
            def _expire_this(shown=win, cb=on_expire):
                if self.win is shown:
                    self.close()
                    if cb is not None:
                        try:
                            cb()
                        except Exception:
                            log.exception("result card expire callback failed")
            win.after(int(seconds * 1000), _expire_this)

    def close_if_token(self, token):
        if self.win is not None and self._token == token:
            self.close()

    def close(self):
        if self.win is not None:
            try:
                self.win.destroy()
            except Exception:
                pass
            self.win = None
        self._token = None

IDLE, HOLDING, TAP_WAIT, LOCKED, TEACH = "idle", "holding", "tap_wait", "locked", "teach"

class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

class KeyboardHook(threading.Thread):

    _c, _w = ctypes, wintypes
    _DATA = _KBDLLHOOKSTRUCT
    HOOK_ID = 13
    THREAD_NAME = "keyboard hook"
    _PROC = _c.WINFUNCTYPE(_c.c_ssize_t, _c.c_int, _w.WPARAM, _w.LPARAM)
    _user32 = _c.WinDLL("user32", use_last_error=True)
    _kernel32 = _c.WinDLL("kernel32")
    _SetHook = _user32.SetWindowsHookExW
    _SetHook.argtypes = (_c.c_int, _PROC, _w.HINSTANCE, _w.DWORD)
    _SetHook.restype = _w.HHOOK
    _Unhook = _user32.UnhookWindowsHookEx
    _Unhook.argtypes = (_w.HHOOK,)

    _CallNext = _c.PyDLL("user32").CallNextHookEx
    _CallNext.argtypes = (_w.HHOOK, _c.c_int, _w.WPARAM, _w.LPARAM)
    _CallNext.restype = _c.c_ssize_t
    _PostThreadMessage = _user32.PostThreadMessageW
    _PostThreadMessage.argtypes = (_w.DWORD, _w.UINT, _w.WPARAM, _w.LPARAM)

    def __init__(self, on_key):
        super().__init__(daemon=True, name=self.THREAD_NAME)
        self.on_key = on_key
        self.installed = False
        self.handle = None
        self.error = 0
        self._thread_id = None
        self._ready = threading.Event()
        self._proc = self._PROC(self._callback)

    def suppress_event(self):
        raise _SUPPRESS()

    def _callback(self, code, wparam, lparam):
        if code == 0:
            try:
                self.on_key(wparam, self._c.cast(lparam, self._c.POINTER(self._DATA)).contents)
            except _SUPPRESS:
                return 1
            except Exception:
                pass
        return self._CallNext(None, code, wparam, lparam)

    def run(self):
        k32 = self._kernel32
        self._thread_id = k32.GetCurrentThreadId()
        k32.SetThreadPriority(k32.GetCurrentThread(), 2)
        msg = self._w.MSG()
        self._user32.PeekMessageW(self._c.byref(msg), None, 0, 0, 0)
        hook = self._SetHook(self.HOOK_ID, self._proc, None, 0)
        self.handle = hook
        self.installed = bool(hook)
        self.error = 0 if hook else self._c.get_last_error()
        self._ready.set()
        if not hook:
            return
        try:
            while self._user32.GetMessageW(self._c.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            self._Unhook(hook)

    def wait(self, timeout=5):
        return self._ready.wait(timeout)

    def stop(self):
        self._ready.wait(5)
        if self._thread_id:
            self._PostThreadMessage(self._thread_id, 0x0012, 0, 0)

class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

class MouseHook(KeyboardHook):

    _DATA = _MSLLHOOKSTRUCT
    HOOK_ID = 14
    THREAD_NAME = "mouse hook"

class Capture:

    def __init__(self):
        self.context = None

class Job:

    def __init__(self, t, target=None, dest=None):
        self.name = t.name
        self.pressed_at = t.pressed_at
        self.app = dict(t.app or {})
        self.capture = t.capture
        self.target = target
        self.dest = dict(dest or {})

    @property
    def context(self):
        return self.capture.context

    @property
    def looks(self):
        return ("listening", "handsfree") if self.name == "dictate" else ("command", "command_handsfree")

class Trigger:

    def __init__(self, name, key_name, let_through):
        self.name = name
        self.vk = getattr(keyboard.Key, key_name).value.vk

        self.ctrl = key_name in CTRL_KEYS
        self.masks_lone_press = not self.ctrl
        self.pending = None

        self.let_through = let_through or self.ctrl

        self.mic_delay = CTRL_MIC_DELAY_SECONDS if self.ctrl else 0.0
        self.mic_on = False
        self.state = IDLE
        self.key_down = False
        self.pressed_at = 0.0
        self.tap_deadline = 0.0
        self.swallow_release = False
        self.cued = False
        self.hook_down = False
        self.hook_alone = False

        self.missed_down_since = None
        self.missed_up_since = None
        self.hook_at = 0.0

        self.capture = Capture()
        self.capturing = False
        self.app = {}

    @property
    def context(self):
        return self.capture.context

    @context.setter
    def context(self, value):
        self.capture.context = value

    @property
    def looks(self):
        return ("listening", "handsfree") if self.name == "dictate" else ("command", "command_handsfree")

def make_trigger(name, key_id):

    spec = light_keys.KEYS[key_id]
    trigger = Trigger(name, key_id, spec.let_through)
    trigger.let_through = spec.let_through
    trigger.masks_lone_press = spec.masks
    trigger.language = spec.language
    trigger.teach_with = None
    trigger.chord = None
    trigger.gen = 0
    return trigger

class VoiceTool:
    def __init__(self, recorder=None, transcriber=None, cleaner=None, with_ui=True):

        self._keys_gen = 0
        self.triggers, self._shared = {}, {}
        self._build_keys()
        self.clash = light_keys.KeyClash()
        self.clash_probe = None
        self.active = None
        self.events = queue.Queue()
        self.jobs = queue.Queue()
        self.ui = queue.Queue()
        self.recorder = recorder or Recorder()
        self.transcribe = transcriber or Transcriber()
        self._busy_lock = threading.Lock()
        self._timers = set()
        self.mouse_hook = None
        self.with_ui = with_ui
        self.light = None
        self.card = None
        self.icon = None
        self.listener = None
        self.settings = None
        self.app_window = None
        self.test_mode = False
        self._hook_gen = 0
        self._last_tick = None
        self._stuck_logged = False
        self._quitting = False
        self._last_restore_failed = None
        self._last_restore_failed_token = None
        self._last_restore_pending = False
        self._hook_restarted_at = float("-inf")
        self._physical_ctrl_vks = set()
        self._card_lock = threading.RLock()
        self._delivery_lock = threading.Lock()
        self._pasting_lock = threading.Lock()
        self._pasting_count = 0
        self._pasting_override = False
        self._retry_thread = None
        self._card_token_seq = 0
        self._active_copy_token = None
        self._pending_recovery = {}
        self._tracked_cards = []
        self._quit_lock = threading.RLock()
        self._quit_started = False
        self._quit_done = False
        self._quit_thread_id = None
        self._quit_done_ev = threading.Event()
        self._stop_ev = threading.Event()
        self._worker_thread = None
        self._watch_threads = []

    def _filter(self, msg, data):
        try:
            return self._key_event(msg, data)
        except _SUPPRESS:
            raise
        except Exception:

            log.exception("keyboard hook error (the key was passed on)")
            return True

    def _key_event(self, msg, data):
        if data.flags & LLKHF_INJECTED:
            return True
        if data.vkCode == VK_LCONTROL and data.scanCode == ALTGR_CTRL_SCAN:
            return True
        down = msg in (win32con.WM_KEYDOWN, win32con.WM_SYSKEYDOWN)
        if data.vkCode in (win32con.VK_CONTROL, 0xA2, 0xA3):
            if down:
                self._physical_ctrl_vks.add(data.vkCode)
            else:
                self._physical_ctrl_vks.discard(data.vkCode)
                if data.vkCode == win32con.VK_CONTROL:
                    self._physical_ctrl_vks.clear()
        trigger = self.triggers.get(data.vkCode)
        if trigger and not (CONFIG.get("enabled", True) and CONFIG.get(f"{trigger.name}_enabled", True)):
            trigger = None
        if trigger is None and CONFIG.get("enabled", True) and CONFIG.get("typed_fix", True):
            trigger = self._shared.get(data.vkCode)
        if trigger:
            trigger.hook_at = time.monotonic()
            self.events.put(("trigger", trigger, down, trigger.hook_at))
            if not trigger.let_through:
                self.listener.suppress_event()
            if down:
                if not trigger.hook_down:
                    trigger.hook_down, trigger.hook_alone = True, True
                    if ((trigger.name == "teach" or trigger.teach_with is not None) and trigger.language
                            and trigger.let_through and CONFIG.get("typed_fix", True)
                            and win32api.GetAsyncKeyState(win32con.VK_SHIFT) & 0x8000):
                        win32api.keybd_event(trigger.vk, 0, 0, 0)
                        win32api.keybd_event(MASK_VK, 0, 0, 0)
                        win32api.keybd_event(MASK_VK, 0, win32con.KEYEVENTF_KEYUP, 0)
                        self.listener.suppress_event()
            else:
                trigger.hook_down = False
                if trigger.hook_alone and trigger.masks_lone_press:

                    win32api.keybd_event(MASK_VK, 0, 0, 0)
                    win32api.keybd_event(MASK_VK, 0, win32con.KEYEVENTF_KEYUP, 0)
                    win32api.keybd_event(trigger.vk, 0, win32con.KEYEVENTF_KEYUP, 0)
                    self.listener.suppress_event()
        elif down:
            for t in self.triggers.values():
                t.hook_alone = False
            self.events.put(("other", None, data.vkCode, time.monotonic()))
        return False

    def run(self, hardware=True):

        import win32gui
        previous = win32gui.GetForegroundWindow()
        root = tk.Tk()
        root.protocol("WM_DELETE_WINDOW", self._quit)

        root.report_callback_exception = lambda kind, value, tb: log.error(
            "window callback failed", exc_info=(kind, value, tb))
        self.light = Light(root, previous)
        self.card = ResultCard(root)
        self._worker_thread = threading.Thread(target=self._worker, daemon=True, name="worker")
        self._worker_thread.start()
        self._watch_threads = []
        if hardware:
            self._install_hook()
            for target_fn, tname in (
                (self._watch_keys, "key watchdog"),
                (self._watch_daily, "daily watch"),
                (self._watch_clash, "key clash watch"),
            ):
                th = threading.Thread(target=target_fn, daemon=True, name=tname)
                th.start()
                self._watch_threads.append(th)
            self.clash_probe = other_dictation_apps
            log.info("ready: hold %s to talk; double-tap to lock on, tap again to stop", light_keys.resolve(CONFIG)[0])
            beep((880, 60), (1320, 60))
            if light_start:
                light_start.started()
        if hardware:
            self._start_tray()
        root.after(30, self._tick)
        try:
            root.mainloop()
        finally:
            self._quit()

    def _install_hook(self):

        gen = self._hook_gen + 1
        old = self.listener
        self._physical_ctrl_vks.clear()
        heard = []

        def on_key(msg, data):
            if gen != self._hook_gen:
                return True
            if not heard:
                heard.append(True)
                log.info("keyboard hook is hearing keys")
            return self._filter(msg, data)

        listener = KeyboardHook(on_key)
        listener.start()
        if not listener.wait() or not listener.installed:
            log.error("Windows refused the keyboard hook (error %s)", listener.error)
            self._clash_say(self.clash.seen(light_keys.resolve(CONFIG)[0], None, hook_ok=False))
        self.listener = listener
        self._hook_gen = gen
        if old is not None:
            try:
                old.stop()
            except Exception:
                log.exception("could not stop the old keyboard hook")

    def _watch_keys(self):
        stop_ev = getattr(self, "_stop_ev", None)
        while not self._quitting:
            if stop_ev is not None:
                stop_ev.wait(WATCH_EVERY_SECONDS)
            else:
                time.sleep(WATCH_EVERY_SECONDS)
            if self._quitting:
                return
            try:
                self._check_keys(time.monotonic(), lambda vk: bool(win32api.GetAsyncKeyState(vk) & 0x8000))
            except Exception:
                log.exception("keyboard watchdog check failed")
                if stop_ev is not None:
                    stop_ev.wait(5)
                else:
                    time.sleep(5)

    def _check_keys(self, now, key_is_down):

        if self._quitting:
            return
        if self.listener is not None and not self.listener.is_alive() and now - self._hook_restarted_at >= 2:
            self._hook_restarted_at = now
            log.warning("keyboard hook had stopped; re-installing it")
            self._install_hook()
            log.info("keyboard hook re-installed")
        for t in self.triggers.values():
            enabled = CONFIG.get("enabled", True) and CONFIG.get(f"{t.name}_enabled", True)

            if not enabled or not t.let_through:
                t.missed_down_since = t.missed_up_since = None
                continue
            down = key_is_down(t.vk)
            if down and t.vk == VK_LCONTROL and key_is_down(win32con.VK_RMENU):
                down = False
            if down and not t.hook_down:

                t.missed_up_since = None
                if t.missed_down_since is None:
                    t.missed_down_since = now
                elif t.missed_down_since != -1 and now - t.missed_down_since >= HOOK_MISSED_PRESS_SECONDS:
                    t.missed_down_since = -1
                    log.warning("keyboard hook missed a %s press (in %s); re-installing it", t.name,
                                self._front_window().get("app") or "?")
                    self._clash_missed(t)
                    self._install_hook()
                    log.info("keyboard hook re-installed")
            elif not down and t.hook_down and now - t.hook_at >= HOOK_MISSED_RELEASE_SECONDS:

                t.missed_down_since = None
                if t.missed_up_since is None:
                    t.missed_up_since = now
                elif now - t.missed_up_since >= HOOK_MISSED_RELEASE_SECONDS:
                    since, t.missed_up_since = t.missed_up_since, None
                    t.hook_down = False
                    self.events.put(("trigger", t, False, since))
                    log.warning("keyboard hook missed a %s release (in %s); handled it and re-installing the hook",
                                t.name, self._front_window().get("app") or "?")
                    self._clash_missed(t)
                    self._install_hook()
                    log.info("keyboard hook re-installed")
            elif not down:
                t.missed_down_since = None
                if not t.hook_down:
                    t.missed_up_since = None
            else:
                t.missed_up_since = None
                if t.missed_down_since != -1:
                    t.missed_down_since = None
        stuck = 0.0 if self._last_tick is None else now - self._last_tick
        if stuck >= LOOP_STUCK_SECONDS and not self._stuck_logged:
            self._stuck_logged = True
            import traceback
            frame = sys._current_frames().get(threading.main_thread().ident)
            where = "".join(traceback.format_stack(frame)[-6:]) if frame is not None else "?"
            log.warning("the window loop has been stuck for %.1fs (keys wait until it's free); it is in:\n%s", stuck, where)
        elif stuck < LOOP_STUCK_SECONDS and self._stuck_logged:
            self._stuck_logged = False
            log.info("the window loop is running again")

    def _icon_image(self, paused=False):
        return settings_window.icon_image(paused)

    def _refresh_icon(self):
        if getattr(self, "icon", None) is not None:
            self.icon.icon = self._icon_image(not CONFIG.get("enabled", True))
            self.icon.title = self._tooltip()
            self.icon.update_menu()

    def _start_tray(self):
        try:
            import pystray
        except Exception:
            log.warning("tray icon unavailable (pystray not installed)")
            self.icon = None
            return
        ask = self.ui.put
        menu = pystray.Menu(
            pystray.MenuItem("Open Chirpy", lambda: ask(self._open_app), default=True),
            pystray.MenuItem("Settings", lambda: ask(self._open_settings)),
            pystray.MenuItem("Pause", lambda: ask(lambda: self._pause(CONFIG.get("enabled", True))),
                             checked=lambda item: not CONFIG.get("enabled", True)),
            pystray.MenuItem("Send feedback", lambda: ask(self._send_feedback)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Chirpy", lambda: ask(self._quit)),
        )
        self.icon = pystray.Icon("VoiceTool", self._icon_image(not CONFIG.get("enabled", True)), self._tooltip(), menu)
        self.icon.run_detached()

    def _send_feedback(self):

        url = light_keys.feedback_link(light_keys.feedback_url(CONFIG), light_keys.app_version(HERE))
        try:
            os.startfile(url)
        except Exception:
            log.exception("could not open the feedback page")
            self._card("Send feedback", "Chirpy couldn't open your browser. You can write to us at " + light_keys.feedback_url(CONFIG), seconds=30)

    def _tooltip(self):
        if not CONFIG.get("enabled", True):
            return "Chirpy: paused"
        return f"Chirpy: hold {light_keys.label(light_keys.resolve(CONFIG)[0])} to talk"

    def _open_app(self, page="home"):

        try:
            if self.app_window is None:
                import app_window_win
                import ui_api
                api = ui_api.API(WinHost(self), CONFIG, settings_window.save)
                mode = {"hidden": "hidden", "1": True}.get(os.environ.get("VOICETOOL_TEST_WINDOW", ""), self.test_mode)
                python = os.environ.get("VOICETOOL_TEST_WINDOW_PYTHON") if self.test_mode else None
                self.app_window = app_window_win.AppWindow(
                    api, log, on_failed=lambda reason: self.ui.put(lambda: self._window_failed(reason)), test_mode=mode,
                    python=python)
            self.app_window.show(page)
        except Exception:
            log.exception("could not open the app window")
            self._open_settings_tk()

    def _open_settings(self):
        self._open_app("settings")

    def _window_failed(self, reason):
        log.error("the app window did not start (%s); opening the simple settings window", reason[:200])
        self._open_settings_tk()

    def _open_settings_tk(self):

        if self.settings is not None and self.settings.win.winfo_exists():
            self.settings.win.deiconify()
            self.settings.win.lift()
            self.settings.win.focus_force()
            return
        self.settings = settings_window.SettingsWindow(self.light.root, CONFIG, {
            "quit": self._quit,
            "paused": lambda paused: self._pause(paused, from_settings=True),
        })

    def _pause(self, paused, from_settings=False):
        if not from_settings:
            settings_window.save(CONFIG, {"enabled": not paused})
            if self.settings is not None and self.settings.win.winfo_exists():
                self.settings.pause.set(paused)
        if self.active is not None:
            self._drop(self.active)
        log.info("paused" if paused else "resumed")
        self._refresh_icon()

    def _quit(self):
        quit_lock = getattr(self, "_quit_lock", None)
        done_ev = getattr(self, "_quit_done_ev", None)
        if quit_lock is not None:
            if not quit_lock.acquire(blocking=False):
                if getattr(self, "_quit_thread_id", None) == threading.get_ident():
                    return
                if done_ev is not None:
                    done_ev.wait(timeout=10.0)
                return
        else:
            if getattr(self, "_quit_started", False):
                return
        try:
            if getattr(self, "_quit_started", False):
                return
            self._quit_started = True
            self._quit_thread_id = threading.get_ident()
            log.info("quit from the menu")
            self._quitting = True
            stop_ev = getattr(self, "_stop_ev", None)
            if stop_ev is not None:
                stop_ev.set()
            with self._card_lock:
                cancels = [c.get("cancel") for c in self.__dict__.get("_tracked_cards", []) if c.get("cancel") is not None]
                self.__dict__.setdefault("_tracked_cards", []).clear()
                self._pending_recovery.clear()
                self._active_copy_token = None
            for cancel_fn in cancels:
                try:
                    cancel_fn()
                except Exception:
                    pass
            if getattr(self, "active", None) is not None:
                try:
                    self._drop(self.active)
                except Exception:
                    log.exception("could not stop active recording during quit")
            for _ in range(200):
                if not self._pasting:
                    break
                time.sleep(0.02)
            if not wait_pending_restores(timeout=4.0, consume_failures=True):
                log.warning("clipboard restoration failed or was still pending when Chirpy quit")
                if not getattr(self, "_quit_restore_warned", False):
                    self._quit_restore_warned = True
                    try:
                        notice("Chirpy could not put your earlier clipboard back before closing.")
                    except Exception:
                        log.exception("could not show the clipboard-restore warning on quit")
            try:
                self.jobs.put_nowait(None)
            except Exception:
                pass
            for th, t_lim in (
                (getattr(self, "_worker_thread", None), 1.5),
                (getattr(self, "_retry_thread", None), 1.5),
            ) + tuple((w, 0.5) for w in getattr(self, "_watch_threads", ())):
                if th is not None and getattr(th, "is_alive", lambda: False)() and th is not threading.current_thread():
                    try:
                        th.join(timeout=t_lim)
                    except Exception:
                        pass
            for name, fn in (
                ("card", lambda: self.card.close() if self.card is not None else None),
                ("mouse_hook", lambda: (self.mouse_hook.stop(), self.mouse_hook.join(timeout=1.0) if hasattr(self.mouse_hook, "join") else None) if self.mouse_hook is not None else None),
                ("listener", lambda: (self.listener.stop(), self.listener.join(timeout=1.0) if hasattr(self.listener, "join") else None) if self.listener is not None else None),
                ("app_window", lambda: self.app_window.close() if self.app_window is not None else None),
                ("icon", lambda: self.icon.stop() if self.icon is not None else None),
            ):
                try:
                    fn()
                except Exception:
                    log.exception("cleanup step %s failed during quit", name)
            if self.light is not None:
                for attr in ("window", "root"):
                    obj = getattr(self.light, attr, None)
                    if obj is not None:
                        try:
                            obj.destroy()
                        except Exception:
                            pass
            self._quit_done = True
            if done_ev is not None:
                done_ev.set()
        finally:
            self._quit_thread_id = None
            if quit_lock is not None:
                quit_lock.release()

    def _light(self, state):
        if self.light is not None:
            self.light.set(state)

    def _card(self, title, body, seconds=60, speak=False, buttons=None, on_expire=None, token=None):

        if self.with_ui:
            on_close = None
            if token is None and on_expire is None:
                on_expire = self._restore_top_tracked_card
                on_close = self._restore_top_tracked_card
            self.ui.put(lambda: self.card.show(title, body, buttons=buttons, seconds=seconds, on_expire=on_expire, token=token, on_close=on_close))

    def _tick(self):
        self._last_tick = time.monotonic()
        try:
            self._tick_once()
        except Exception:
            if not self._quitting:
                log.exception("window loop step failed")
        finally:

            try:
                self.light.root.after(30, self._tick)
            except tk.TclError:
                pass

    def _tick_once(self):
        try:
            while True:
                kind, trigger, value, at = self.events.get_nowait()
                self._handle(kind, trigger, value, at)
        except queue.Empty:
            pass
        except Exception:
            log.exception("key handling failed")
        try:
            while True:
                self.ui.get_nowait()()
        except queue.Empty:
            pass
        except Exception:
            log.exception("window update failed")
        now = time.monotonic()
        t = self.active
        if t is not None and t.state == HOLDING and not t.mic_on and now - t.pressed_at >= t.mic_delay:
            if not self._open_mic(t):
                self._drop(t)
                t = self.active
        self._watch_mouse()
        if t is not None and t.state == TAP_WAIT and now > t.tap_deadline and not t.key_down:
            self._drop(t)
        elif t is not None and t.state == HOLDING and not t.cued and now - t.pressed_at >= CONFIG["hold_seconds"]:

            t.cued = True
            log.info("%s key held: listening", t.name)
            self.light.set(t.looks[0])
            beep((880, 40) if t.name == "dictate" else (740, 40))
        self.light.level = self.recorder.level
        self.light.draw()

    def _watch_mouse(self):

        t = self.active
        want = t is not None and t.ctrl and t.key_down
        if want and self.mouse_hook is None:
            self.mouse_hook = hook = MouseHook(self._mouse_event)
            hook.start()
        elif not want and self.mouse_hook is not None:
            hook, self.mouse_hook = self.mouse_hook, None
            hook.stop()

    def _mouse_event(self, msg, data):

        if msg in MOUSE_USED and not data.flags & LLMHF_INJECTED:
            self.events.put(("mouse", None, msg, time.monotonic()))
        return False

    def _open_mic(self, t):

        try:
            self.recorder.start()
        except Exception:
            log.exception("could not open the microphone")
            beep((300, 300))
            self._card("No microphone", MIC_TEXT, seconds=30)
            return False
        t.mic_on = True
        return True

    def _drop(self, t, quietly=True):
        self.recorder.stop()
        t.mic_on = False
        t.pending = None
        t.state = IDLE
        t.swallow_release = t.key_down
        self.active = None
        self._light(None)
        if not quietly:
            log.info("cancelled")
            beep((400, 120))

    def _shortcut_used(self, t):

        if t.state in (HOLDING, TEACH):
            self._drop(t)
        elif t.pending == "lock":
            self._drop(t)
        elif t.pending == "stop":
            t.pending = None

    def _handle(self, kind, trigger, value, at):
        t = self.active
        if kind == "mouse":
            if t is not None and t.ctrl and t.key_down:
                self._shortcut_used(t)
            return
        if kind == "other":
            if t is None:
                return
            if value == win32con.VK_ESCAPE and t.state in (HOLDING, LOCKED, TAP_WAIT) and (t.mic_on or not t.ctrl):
                self._drop(t, quietly=False)
            else:
                self._shortcut_used(t)
            return
        t, down = trigger, value
        if t.gen != self._keys_gen:
            return
        if t.name == "teach":
            self._teach_key(t, down)
            return
        if t.teach_with is not None and self._chord(t, down):
            return
        if self.active is not None and self.active is not t:
            if down and not t.key_down:
                log.info("%s key ignored: the %s key is still %s", t.name, self.active.name, self.active.state)
            t.key_down = down
            return
        if down:
            if t.key_down:
                return
            t.key_down = True
            if t.ctrl and t.state in (LOCKED, TAP_WAIT):
                t.pending = "stop" if t.state == LOCKED else "lock"
            elif t.state == LOCKED:
                self._finish(t)
                t.swallow_release = True
            elif t.state == TAP_WAIT:
                t.swallow_release = True
                self._hands_free_on(t)
            elif (t.state == IDLE and t.name == "command" and CONFIG.get("typed_fix", True)
                  and win32api.GetAsyncKeyState(win32con.VK_SHIFT) & 0x8000):
                t.state, t.capture, t.capturing = TEACH, Capture(), False
                self.active = t
            elif t.state == IDLE:

                if t.mic_delay <= 0 and not self._open_mic(t):
                    return
                t.state, t.pressed_at, t.cued = HOLDING, at, False
                t.capture, t.capturing = Capture(), False
                t.app = self._front_window() if t.name == "dictate" else {}
                self.active = t
        else:
            t.key_down = False
            pending, t.pending = t.pending, None
            if pending == "stop":
                self._finish(t)
                return
            if pending == "lock":
                if not t.mic_on and not self._open_mic(t):
                    self._drop(t)
                    return
                self._hands_free_on(t)
                if t.name == "command" and not t.capturing:
                    t.capturing = True
                    threading.Thread(target=self._capture, args=(t, t.capture), daemon=True).start()
                return
            if t.swallow_release:
                t.swallow_release = False
                return
            if t.state == TEACH:
                t.state = IDLE
                self.active = None
                threading.Thread(target=self._teach, args=(t,), daemon=True).start()
                return
            if t.state != HOLDING:
                return

            held = (t.mic_on or not t.ctrl) and at - t.pressed_at >= CONFIG["hold_seconds"]
            if t.name == "command" and not t.capturing and (held or not t.ctrl):
                t.capturing = True
                threading.Thread(target=self._capture, args=(t, t.capture), daemon=True).start()
            if held:
                self._finish(t)
            else:
                t.state = TAP_WAIT
                t.tap_deadline = at + CONFIG["double_tap_seconds"]

    DAILY_CHECK_SECONDS = 1.5

    @property
    def _pasting(self):
        lock = getattr(self, "_pasting_lock", None)
        if lock is None:
            return bool(getattr(self, "_pasting_override", False))
        with lock:
            return bool(self._pasting_override or self._pasting_count > 0)

    @_pasting.setter
    def _pasting(self, value):
        lock = getattr(self, "_pasting_lock", None)
        if lock is None:
            self._pasting_override = bool(value)
            return
        with lock:
            self._pasting_override = bool(value)

    def _begin_pasting(self):
        with self._pasting_lock:
            self._pasting_count += 1

    def _end_pasting(self):
        with self._pasting_lock:
            self._pasting_count = max(0, self._pasting_count - 1)

    def _watch_daily(self, check=None, every=None):
        stop_ev = getattr(self, "_stop_ev", None)
        check = check or daily_running
        while not self._quitting:
            try:
                if check():
                    self.ui.put(self._step_aside)
                    return
            except Exception:
                log.exception("could not check for the everyday VoiceTool")
            wait_s = every or self.DAILY_CHECK_SECONDS
            if stop_ev is not None:
                stop_ev.wait(wait_s)
            else:
                time.sleep(wait_s)

    def _step_aside(self):

        log.warning("the everyday VoiceTool started; Chirpy is stepping aside and closing")
        self._quitting = True
        if self.active is not None:
            self._drop(self.active)
        for _ in range(200):
            if not self._pasting:
                break
            time.sleep(0.02)
        restored = wait_pending_restores(timeout=4.0, consume_failures=True)
        msg = DAILY_STARTED_TEXT if restored else (
            DAILY_STARTED_TEXT + " Chirpy could not put your earlier clipboard back before closing."
        )
        if not restored:
            self._quit_restore_warned = True
        try:
            notice(msg)
        except Exception:
            log.exception("could not show the stepping-aside message")
        self._quit()

    CLASH_CHECK_SECONDS = 1.5

    def _clash_say(self, words):

        if not words:
            return
        log.warning("another app is using the hold key; told the person (%s)", light_keys.resolve(CONFIG)[0])
        self._card(light_keys.CLASH_TITLE, words, seconds=60,
                   buttons=[(light_keys.CLASH_BUTTON, self._open_settings), ("Close", lambda: None)])

    def _clash_check(self):

        probe = self.clash_probe
        if probe is not None:
            self._clash_say(self.clash.seen(light_keys.resolve(CONFIG)[0], probe()))

    def _watch_clash(self, every=None):
        stop_ev = getattr(self, "_stop_ev", None)
        while not self._quitting:
            try:
                self._clash_check()
            except Exception:
                log.exception("could not check for another dictation app")
            wait_s = every or self.CLASH_CHECK_SECONDS
            if stop_ev is not None:
                stop_ev.wait(wait_s)
            else:
                time.sleep(wait_s)

    def _clash_missed(self, t):

        if t.name == "dictate":
            self._clash_say(self.clash.missed(light_keys.resolve(CONFIG)[0], time.monotonic()))

    def _build_keys(self):

        dictate_key, teach_key = light_keys.resolve(CONFIG)
        self._keys_gen += 1
        dictate = make_trigger("dictate", dictate_key)
        teach = make_trigger("teach", teach_key)
        teach.masks_lone_press = False
        dictate.gen = teach.gen = self._keys_gen
        triggers, shared = {dictate.vk: dictate}, {}
        if teach.vk == dictate.vk:
            dictate.teach_with = teach
            shared = {teach.vk: teach}
        else:
            triggers[teach.vk] = teach
        self._shared = shared
        self.triggers = triggers

    def _apply_keys(self):

        if self.active is not None:
            self._drop(self.active)
        self._build_keys()
        dictate_key, teach_key = light_keys.resolve(CONFIG)
        log.info("keys changed: dictate %s, teach Shift + %s", dictate_key, teach_key)
        self._refresh_icon()
        try:
            self._clash_check()
        except Exception:
            log.exception("could not check for another dictation app")

    def _chord(self, t, down):

        teach = t.teach_with
        if down:
            if t.chord:
                return True
            if t.key_down or not win32api.GetAsyncKeyState(win32con.VK_SHIFT) & 0x8000:
                return False
            if t.state == TAP_WAIT:
                self._drop(t)
            elif t.state != IDLE:
                return False
            if self.active is not None and self.active is not t:
                return False
            if not CONFIG.get("typed_fix", True):
                t.chord = "ignored"
                return True
            t.chord = "teach"
            self._teach_key(teach, True)
            return True
        chord, t.chord = t.chord, None
        if chord == "teach":
            self._teach_key(teach, False)
        return bool(chord)

    def _teach_key(self, t, down):

        if self.active is not None and self.active is not t:
            t.key_down = down
            return
        if down:
            if t.key_down:
                return
            t.key_down = True
            if (t.state == IDLE and CONFIG.get("enabled", True) and CONFIG.get("typed_fix", True)
                    and win32api.GetAsyncKeyState(win32con.VK_SHIFT) & 0x8000):
                t.state, t.capture, t.capturing = TEACH, Capture(), False
                self.active = t
            return
        t.key_down = False
        t.swallow_release = False
        if t.state == TEACH:
            t.state = IDLE
            self.active = None
            threading.Thread(target=self._teach, args=(t,), daemon=True).start()

    def _hands_free_on(self, t):

        t.state = LOCKED
        self._light(t.looks[1])
        log.info("%s hands-free on", t.name)
        beep((1320, 50), (1320, 50))

    @staticmethod
    def _front_window(include_field=True):
        try:
            return commands.window_info() if include_field else commands.window_info(include_field=False)
        except TypeError:
            return commands.window_info()
        except Exception:
            return {}

    def _capture(self, t, box=None):

        box = box or t.capture
        try:
            time.sleep(0.05)
            box.context = commands.capture_context(_open_clipboard, save_clipboard, restore_clipboard)
        except Exception:
            log.exception("could not read the screen context")
            box.context = {}

    def _teach(self, t):

        initial = self._front_window() or {}
        target = initial.get("hwnd") or 0
        for _ in range(50):
            if not (win32api.GetAsyncKeyState(win32con.VK_SHIFT) & 0x8000) and not self._triggers_or_modifiers_held():
                break
            time.sleep(0.02)
        if (win32api.GetAsyncKeyState(win32con.VK_SHIFT) & 0x8000) or self._triggers_or_modifiers_held():
            context = {}
        else:
            now = self._front_window() or {}
            if not target or now.get("hwnd") != target or self._destination_problem(initial, now) is not None:
                context = {}
            else:
                self._capture(t)
                raw_ctx = dict(t.context or {})
                after_capture = self._front_window() or {}
                probe_id = initial.get("selection_probe_id") or raw_ctx.get("selection_probe_id")
                captured_id = raw_ctx.get("selection_id")
                if (raw_ctx.get("hwnd") != target
                        or after_capture.get("hwnd") != target
                        or raw_ctx.get("restore_failed")
                        or self._destination_problem(initial, raw_ctx) is not None
                        or self._destination_problem(initial, after_capture) is not None
                        or (probe_id and captured_id and probe_id != captured_id)):
                    context = {}
                    if raw_ctx.get("restore_failed") and not self._quitting:
                        self._card("Clipboard wasn't restored",
                                   "Windows couldn't put your earlier clipboard back.",
                                   seconds=60, buttons=[("Close", lambda: None)])
                else:
                    context = raw_ctx
                    for key in ("field_id", "selection_state", "is_password", "is_read_only", "selection_probe_id"):
                        if key not in context and key in now:
                            context[key] = now[key]
        selection = context.get("selection", "")
        self.ui.put(lambda: TeachWindow(self.light.root, selection, target,
                                        lambda heard, meant, target, selection: self._learn_typed(heard, meant, target, selection, context)))

    def _learn_typed(self, heard, meant, target, selection, context=None):

        context = context or {}
        captured = context.get("selection", "")
        want_replace = bool(heard) and bool(target)
        can_replace = (
            want_replace
            and commands.has_selection(context)
            and bool(context.get("selection_id"))
            and strip_punctuation(captured) == heard
        )
        recovery_text = keep_punctuation(selection, meant) if want_replace else None
        blocked = None
        image_retry = None
        if can_replace:
            if not self._wait_for_release(None):
                if not self._quitting:
                    blocked = ("Not replaced: key still held",
                               "Your fix wasn't typed because a key was still held down.")
            elif bring_to_front(target):
                time.sleep(0.1)
                ok, card_info = self._deliver_now_result(
                    recovery_text, target, "fix", context, show_card=False, kept="Copy the corrected text here.")
                if not ok:
                    blocked = card_info
                    if card_info and card_info[0] == IMAGE_CLIPBOARD_TITLE:
                        image_retry = (recovery_text, target, "fix", context, None, "Copy the corrected text here.")
            else:
                log.warning("couldn't switch back to the app; fix learned but not pasted")
                blocked = ("Not replaced: couldn't switch back",
                           "Chirpy couldn't switch back to your app, so it didn't replace the text.")
        elif want_replace:
            bring_to_front(target)
            blocked = ("Not replaced: selection wasn't verified",
                       "Chirpy saved your fix without replacing text because it couldn't verify the selection.",
                       "Chirpy didn't replace the text because it couldn't verify the selection.")
        self._remember(
            heard, meant, "typed fix",
            recovery=(blocked, recovery_text) if blocked and recovery_text else None,
            image_retry=image_retry,
        )

    def _remember(self, heard, meant, source, recovery=None, image_retry=None):

        heard = strip_punctuation(heard)
        card_title, card_body = None, None
        if heard:
            recent = corrections.last_dictation_text(HERE / "history.jsonl") if usual_words.history_on(CONFIG) else ""
            match = corrections.around(heard, meant, recent)
            result = corrections.add_saved(heard, meant, source, match=match)
            if result["saved"]:
                if match:
                    body = "From now on, " + corrections.context_summary({"match": match})
                else:
                    body = f"From now on, “{heard}” becomes “{meant}”."
                if len(meant.split()) <= 3:
                    word = corrections.remember_word(meant)
                    if not word["saved"]:
                        body += f" Chirpy couldn't add “{meant}” to your word list."
                if result["kept"]:
                    body += " " + light_files.kept_note(result["kept"])
                log.info("learned a fix (%s): %r -> %r", source, heard, meant)
                card_title, card_body = "Learned", body
            elif result["failed"]:
                log.warning("a fix was not saved: %s", result["error"])
                card_title, card_body = "Couldn't save", light_files.NOT_SAVED
        elif meant:
            word = corrections.remember_word(meant)
            if word["saved"]:
                log.info("added word: %r", meant)
                card_title = "Learned"
                card_body = f"“{meant}” added to your word list." + (" " + light_files.kept_note(word["kept"]) if word["kept"] else "")
            else:
                log.warning("a word was not saved: %s", word["error"])
                card_title, card_body = "Couldn't save", light_files.NOT_SAVED
        if image_retry is not None and recovery is not None:
            _, copy_text = recovery
            r_text, r_target, r_what, r_replacing, r_dest, r_kept = image_retry
            self._show_image_clipboard_card(
                self._next_card_token(),
                r_text,
                r_target,
                r_what,
                replacing=r_replacing,
                dest=r_dest,
                kept=r_kept,
                copy_text=copy_text,
                title=card_title if card_title == "Couldn't save" else None,
                extra_note=card_body if card_title == "Couldn't save" else None,
            )
        elif recovery is not None:
            blocked, copy_text = recovery
            title = card_title if card_title == "Couldn't save" else blocked[0]
            lead = blocked[2] if (card_title == "Couldn't save" and len(blocked) >= 3) else blocked[1]
            parts = [lead]
            if card_body:
                parts.append(card_body)
            parts.append("Copy the corrected text here.")
            self._show_tracked_card(
                self._next_card_token(),
                title,
                " ".join(parts),
                seconds=None if card_title == "Couldn't save" else 60,
                buttons=[("Copy", lambda txt=copy_text: set_clipboard_text(txt)), ("Close", lambda: None)],
                recovery_text=copy_text,
            )
        elif card_title:
            self._card(card_title, card_body)

    def _finish(self, t):
        audio = self.recorder.stop()
        t.mic_on = False
        t.state = IDLE
        self.active = None
        beep((660, 40))
        peak = float(np.abs(audio).max()) if len(audio) else 0.0
        if len(audio) > RATE * 0.3 and peak < CONFIG.get("min_peak", 0.005):
            log.info("%.1fs audio too quiet (peak %.4f), skipped", len(audio) / RATE, peak)
            self._light(None)
            if len(audio) >= RATE * 2:

                try:
                    sd._terminate()
                    sd._initialize()
                    self.recorder.device = find_mic()
                    log.info("microphone list refreshed after a silent try (device %s)", self.recorder.device)
                except Exception as e:
                    log.warning("microphone refresh failed: %s", e)
                self._card("Didn't hear you", "Your microphone came through almost silent, so I reconnected to it. "
                           "Please try again. If it happens again, check the mic is plugged in and not muted, "
                           "and speak into the end of it.", seconds=12)
            elif len(audio) >= RATE * 0.7:
                self._card("Didn't hear you", "Your microphone is coming through almost silent, so nothing was typed. "
                           "Check it's plugged in and not muted, and speak into the end of the mic.", seconds=10)
        elif len(audio) > RATE * 0.3:
            self._light("working" if t.name == "dictate" else "thinking")

            dest = self._front_window() or {}
            self.jobs.put((Job(t, target=dest.get("hwnd"), dest=dest), audio))
        else:
            held = time.monotonic() - t.pressed_at
            if held >= 1.0:
                log.warning("key held %.1fs but the microphone gave only %.2fs of sound; nothing typed",
                            held, len(audio) / RATE)
            self._light(None)

    def _worker(self):
        while not self._quitting:
            item = self.jobs.get()
            if item is None or self._quitting:
                return
            t, audio = item
            try:
                self._dictate(t, audio)
            except Exception:
                log.exception("%s failed", t.name)
                self._light("error")
                beep((300, 300))

    def _triggers_or_modifiers_held(self):
        if any(x.key_down for x in self.triggers.values()):
            return True
        if getattr(self, "_physical_ctrl_vks", None):
            return True
        held_vks = {win32con.VK_SHIFT, win32con.VK_MENU, win32con.VK_LWIN, win32con.VK_RWIN}
        if _SYNTHETIC_CTRL_DEPTH == 0:
            held_vks.add(win32con.VK_CONTROL)
        held_vks.update(self.triggers.keys())
        return any(bool(win32api.GetAsyncKeyState(vk) & 0x8000) for vk in held_vks)

    def _wait_for_release(self, t):

        deadline = time.monotonic() + float(RELEASE_WAIT_SECONDS)
        poll = max(0.001, float(RELEASE_POLL_SECONDS))
        while True:
            if self._quitting:
                return False
            if not self._triggers_or_modifiers_held():
                return True
            rem = deadline - time.monotonic()
            if rem <= 0:
                return False
            time.sleep(min(poll, rem))

    @staticmethod
    def _recopy_selection(target_pid=0, expected_probe=None, status=None):
        kwargs = {"target_pid": target_pid}
        if expected_probe is not None:
            kwargs["expected_probe"] = expected_probe
        if status is not None:
            kwargs["status"] = status
        return commands.selected_text(_open_clipboard, save_clipboard, restore_clipboard, **kwargs)

    def _window_problem(self, context, now):

        if "title" in context and "title" in now and context["title"] != now["title"]:
            return "changed"
        before, after = context.get("focus") or 0, now.get("focus") or 0
        if before and after and before != after:
            return "changed"
        if "title" not in context or "title" not in now or bool(before) != bool(after):
            return "unchecked"
        return None

    def _field_problem(self, context, now):

        fid_before = context.get("field_id")
        fid_after = now.get("field_id")
        if not fid_before or fid_before == "__timeout__" or not fid_after or fid_after == "__timeout__":
            return "unchecked"
        if fid_after != fid_before:
            return "changed"
        if now.get("is_password") is True and context.get("is_password") is not True:
            return "changed"
        if now.get("is_read_only") is True or context.get("is_read_only") is True:
            return "changed"
        return None

    @staticmethod
    def _has_verified_caret(state, is_password=False):
        if not isinstance(state, tuple) or len(state) != 2:
            return False
        kind, tok = state
        if kind == "unreadable":
            return False
        if is_password:
            return kind == "none" and tok is None
        if kind == "none":
            return isinstance(tok, str) and bool(tok) and not tok.startswith("doc:")
        if kind == "selected":
            return isinstance(tok, str) and bool(tok)
        return False

    def _destination_problem(self, context, now):

        problem = self._window_problem(context, now) or self._field_problem(context, now)
        if problem:
            return problem
        sel_before = context.get("selection_state")
        sel_after = now.get("selection_state")
        is_pw = bool(context.get("is_password") or now.get("is_password"))
        if not self._has_verified_caret(sel_before, is_password=is_pw):
            return "unchecked"
        if not self._has_verified_caret(sel_after, is_password=is_pw):
            return "unchecked"
        if sel_before != sel_after:
            return "changed"
        return None

    def _selection_problem(self, context, now, recopy=True):

        try:
            if context.get("selection_cut"):
                return "too long"
            if (context.get("app") or "").lower() in commands.NO_COPY_APPS or (now.get("app") or "").lower() in commands.NO_COPY_APPS:
                return "unchecked"
            problem = self._window_problem(context, now) or self._field_problem(context, now)
            if problem or not context.get("selection_id"):
                return problem or "unchecked"
            sel_before = context.get("selection_state")
            sel_after = now.get("selection_state")
            if sel_before is not None:
                if sel_after is None or sel_after == ("unreadable", None) or sel_after == ("none", None):
                    return "unchecked" if sel_after in (None, ("unreadable", None)) else "changed"
                if isinstance(sel_after, tuple) and sel_after[0] == "selected" and not sel_after[1]:
                    return "unchecked"
                if sel_after != sel_before:
                    return "changed"
            elif sel_after in (("none", None), ("unreadable", None)) or (
                isinstance(sel_after, tuple) and sel_after[0] == "selected" and not sel_after[1]
            ):
                return "changed" if sel_after == ("none", None) else "unchecked"
            if not recopy:
                return None
            target_pid = context.get("pid") or now.get("pid") or 0
            expected_probe = context.get("selection_probe_id") or context.get("selection_id")
            recopy_st = {}
            try:
                again = self._recopy_selection(target_pid=target_pid, expected_probe=expected_probe, status=recopy_st)
            except TypeError:
                try:
                    again = self._recopy_selection(target_pid=target_pid)
                except TypeError:
                    again = self._recopy_selection()
            if recopy_st.get("restored") is False:
                self._last_restore_failed = "recopy"
                return "restore_failed"
            if not (again or "").strip():
                return "unchecked"
            return None if commands.selection_identity(again) == context["selection_id"] else "changed"
        except Exception:
            log.exception("could not check that the selection is unchanged")
            return "unchecked"

    def _next_card_token(self):
        with self._card_lock:
            self._card_token_seq = getattr(self, "_card_token_seq", 0) + 1
            return self._card_token_seq

    def _clear_pending_recovery(self, token=None):
        with self._card_lock:
            pending = getattr(self, "_pending_recovery", None)
            if pending is None:
                return
            if token is None:
                pending.clear()
            else:
                pending.pop(token, None)

    def _show_card_entry(self, entry):
        if getattr(self._card, "__func__", None) is VoiceTool._card:
            if self.with_ui:
                def _render_if_top():
                    if self.card is None:
                        return
                    with self._card_lock:
                        cards = self.__dict__.get("_tracked_cards", [])
                        if self._quitting or not cards or cards[-1]["token"] != entry["token"]:
                            return
                    self.card.show(
                        entry["title"],
                        entry["body"],
                        buttons=entry["buttons"],
                        seconds=entry["seconds"],
                        on_expire=lambda tok=entry["token"]: self._release_card_token(tok),
                        token=entry["token"],
                    )
                self.ui.put(_render_if_top)
        else:
            self._card(entry["title"], entry["body"], seconds=entry["seconds"], buttons=entry["buttons"])

    def _restore_top_tracked_card(self):
        if self._quitting:
            return
        with self._card_lock:
            cards = self.__dict__.setdefault("_tracked_cards", [])
            top = dict(cards[-1]) if cards else None
            self._active_copy_token = top["token"] if top is not None else None
        if top is not None:
            self._show_card_entry(top)

    def _drop_tracked_token(self, tok):
        with self._card_lock:
            self._clear_pending_recovery(tok)
            cards = self.__dict__.setdefault("_tracked_cards", [])
            cards[:] = [c for c in cards if c["token"] != tok]
            self._active_copy_token = cards[-1]["token"] if cards else None

    def _release_card_token(self, tok):
        with self._card_lock:
            self._clear_pending_recovery(tok)
            cards = self.__dict__.setdefault("_tracked_cards", [])
            removed = any(c["token"] == tok for c in cards)
            cards[:] = [c for c in cards if c["token"] != tok]
            top = dict(cards[-1]) if (removed and cards and not self._quitting) else None
            self._active_copy_token = top["token"] if top is not None else (cards[-1]["token"] if cards else None)
        if top is not None:
            self._show_card_entry(top)

    def _wrap_tracked_buttons(self, token, buttons):
        wrapped = []
        for label, action in (buttons or ()):
            if label in ("Copy", "Replace clipboard"):
                def _wrapped_copy(fn=action, tok=token):
                    res = fn()
                    if res is not False:
                        self._release_card_token(tok)
                    return res
                wrapped.append((label, _wrapped_copy))
            elif label == "Retry":
                def _wrapped_retry(fn=action, tok=token):
                    res = fn()
                    if res is True:
                        self._release_card_token(tok)
                    return res
                wrapped.append((label, _wrapped_retry))
            elif label == "Close":
                def _wrapped_close(fn=action, tok=token):
                    res = fn()
                    self._release_card_token(tok)
                    return res
                wrapped.append((label, _wrapped_close))
            else:
                wrapped.append((label, action))
        return wrapped

    def _show_tracked_card(self, token, title, body, buttons=None, seconds=60, preserve_other_copy=False, recovery_text=None, cancel_fn=None, cancel_check=None, replace_token=None):
        with self._card_lock:
            if self._quitting or (cancel_check is not None and cancel_check()):
                return False
            cards = self.__dict__.setdefault("_tracked_cards", [])
            if replace_token is not None:
                for old in cards:
                    if old["token"] == replace_token and old.get("cancel") is not None:
                        try:
                            old["cancel"]()
                        except Exception:
                            pass
                self._clear_pending_recovery(replace_token)
                cards[:] = [c for c in cards if c["token"] != replace_token]
                if getattr(self, "_active_copy_token", None) == replace_token:
                    self._active_copy_token = cards[-1]["token"] if cards else None
            active = getattr(self, "_active_copy_token", None)
            other_active = active not in (None, token) or any(c["token"] != token for c in cards)
            has_recovery = any(label in ("Copy", "Replace clipboard", "Retry") for label, _ in (buttons or ()))
            if preserve_other_copy and other_active:
                if recovery_text is None or not has_recovery:
                    log.warning("preserved active recovery card instead of overwriting with %s", title)
                    return False
                wrapped = self._wrap_tracked_buttons(token, buttons)
                entry = {
                    "token": token,
                    "title": title,
                    "body": body,
                    "seconds": seconds,
                    "buttons": wrapped,
                    "cancel": cancel_fn,
                }
                cards[:] = [c for c in cards if c["token"] != token]
                if cards:
                    cards.insert(len(cards) - 1, entry)
                else:
                    cards.append(entry)
                self._pending_recovery[token] = recovery_text
                log.warning("saved recovery words behind active recovery card for %s", title)
                return True
            wrapped = self._wrap_tracked_buttons(token, buttons)
            entry = {
                "token": token,
                "title": title,
                "body": body,
                "seconds": seconds,
                "buttons": wrapped,
                "cancel": cancel_fn,
            }
            if has_recovery:
                cards[:] = [c for c in cards if c["token"] != token]
                cards.append(entry)
                self._active_copy_token = token
                if recovery_text is not None:
                    self._pending_recovery[token] = recovery_text
            else:
                self._clear_pending_recovery(token)
                cards[:] = [c for c in cards if c["token"] != token]
                self._active_copy_token = cards[-1]["token"] if cards else None
                entry = None
        if entry is not None:
            self._show_card_entry(entry)
        else:
            self._card(title, body, seconds=seconds, buttons=wrapped)
        return True

    def _show_image_clipboard_card(self, token, text, target, what, replacing=None, dest=None,
                                   kept="It's saved in History, or copy it here.", copy_text=None,
                                   history_unsaved=False, on_retry_typed=None, title=None, extra_note=None):
        shown_text = text if copy_text is None else copy_text
        card_title = title or IMAGE_CLIPBOARD_TITLE
        card_body = f"{IMAGE_CLIPBOARD_BODY} {extra_note}".strip() if extra_note else IMAGE_CLIPBOARD_BODY
        retry_lock = threading.RLock()
        retry_state = {"active": False, "cancelled": False, "replacing": False}

        def _is_retry_cancelled():
            with retry_lock:
                return retry_state["cancelled"] or retry_state["replacing"]

        _is_retry_cancelled._input_lock = retry_lock

        def _cancel_retry():
            with self._card_lock:
                with retry_lock:
                    retry_state["cancelled"] = True

        def _execute_retry():
            succeeded = False
            try:
                if _is_retry_cancelled() or self._quitting or self._triggers_or_modifiers_held() or clipboard_has_image():
                    return False
                if _is_retry_cancelled() or self._quitting or self._triggers_or_modifiers_held():
                    return False
                retry_token = self._next_card_token()
                ok_retry, _ = self._deliver_now_result(
                    text, target, what, replacing=replacing, kept=kept, dest=dest, copy_text=copy_text,
                    show_card=True, history_unsaved=history_unsaved, card_token=retry_token,
                    on_retry_typed=on_retry_typed, _from_image_retry=True, cancel_check=_is_retry_cancelled,
                    replace_token=token,
                )
                if ok_retry:
                    succeeded = True
                    _cancel_retry()
                    self._release_card_token(token)
                    if on_retry_typed is not None:
                        on_retry_typed(retry_token)
                    return True
                return False
            finally:
                with self._card_lock:
                    with retry_lock:
                        if succeeded:
                            retry_state["cancelled"] = True
                        retry_state["active"] = False

        def _retry():
            with retry_lock:
                if retry_state["active"] or retry_state["cancelled"] or retry_state["replacing"]:
                    return False
                if self._quitting or self._triggers_or_modifiers_held():
                    return False
                retry_state["active"] = True
            if self.with_ui:
                def _run_bg():
                    ok = _execute_retry()
                    if ok and self.card is not None:
                        self.ui.put(lambda tok=token: self.card.close_if_token(tok))
                th = threading.Thread(target=_run_bg, name="chirpy-retry-delivery", daemon=True)
                self._retry_thread = th
                th.start()
                return False
            return _execute_retry()

        def _replace_clipboard():
            with self._card_lock:
                with retry_lock:
                    if retry_state["cancelled"] or retry_state["replacing"]:
                        return False
                    retry_state["replacing"] = True
            res = False
            try:
                res = set_clipboard_text(shown_text, allow_replace_image=True)
            finally:
                with self._card_lock:
                    with retry_lock:
                        if res is not False:
                            retry_state["cancelled"] = True
                        retry_state["replacing"] = False
            return res

        def _close_card():
            _cancel_retry()

        self._show_tracked_card(
            token,
            card_title,
            card_body,
            seconds=None,
            buttons=[("Retry", _retry), ("Replace clipboard", _replace_clipboard), ("Close", _close_card)],
            recovery_text=shown_text,
            cancel_fn=_cancel_retry,
        )

    def _recovery_seconds(self, history_unsaved=False):
        return None if (history_unsaved or not usual_words.history_on(CONFIG)) else 60

    def _deliver(self, t, text, target, what, replacing=None, dest=None, kept="It's saved in History, or copy it here.", copy_text=None, history_unsaved=False, card_token=None, on_retry_typed=None):

        token = card_token or self._next_card_token()
        if not self._wait_for_release(t):
            if self._quitting:
                log.info("%s not typed: Chirpy is closing", what)
                return False
            log.warning("%s not typed: trigger or modifier key stayed held past timeout", what)
            shown_text = text if copy_text is None else copy_text
            self._show_tracked_card(
                token,
                "Not typed: key still held",
                f"Your {what} wasn't typed because a key was still held down. " + kept,
                seconds=self._recovery_seconds(history_unsaved),
                buttons=[("Copy", lambda txt=shown_text: set_clipboard_text(txt)), ("Close", lambda: None)],
                recovery_text=shown_text,
            )
            return False
        return self._deliver_now(
            text, target, what, replacing, kept=kept, dest=dest, copy_text=copy_text,
            history_unsaved=history_unsaved, card_token=token, on_retry_typed=on_retry_typed,
        )

    def _delivery_problem(self, target, now, what, replacing, recopy=True, dest=None):

        here = now.get("hwnd")
        if not target or not here:
            log.warning("%s not typed: couldn't tell which window it belongs in", what)
            return ("Not typed: unknown window",
                    f"Chirpy couldn't tell which window your {what} was meant for, so it wasn't typed. " if not target else
                    f"Chirpy couldn't tell which window you're in now, so your {what} wasn't typed. ")
        if here != target:
            log.warning("%s not typed: the window in front changed while it was being written", what)
            return "Not typed: you switched windows", f"Your {what} wasn't typed into the window you're in now. "
        if replacing:
            problem = self._selection_problem(replacing, now, recopy)
            if problem:
                log.warning("%s not typed over the selection: %s", what, problem)
                if problem == "restore_failed":
                    return ("Clipboard wasn't restored",
                            f"Your {what} wasn't put over the selection because Windows couldn't put your earlier clipboard back. ")
                if problem == "changed":
                    return ("Not replaced: the selection changed",
                            f"The text you had selected has changed, so your {what} wasn't put over what's selected now. ")
                if problem == "too long":
                    return ("Not replaced: the selection was too long",
                            f"Only the first part of what you had selected could be used for your {what}, so it wasn't put "
                            "over the whole selection. ")
                return ("Not replaced: couldn't check the selection",
                        f"Chirpy couldn't check that your selected text is still the same, so your {what} wasn't put over it. ")
        elif dest:
            problem = self._destination_problem(dest, now)
            if problem:
                log.warning("%s not typed: destination box or selection %s", what, problem)
                return ("Not typed: the active box changed",
                        f"Your {what} wasn't typed because the active box or cursor changed. ")
        return None

    def _deliver_now(self, text, target, what, replacing=None, kept="It's saved in History, or copy it here.", dest=None, copy_text=None, history_unsaved=False, card_token=None, on_retry_typed=None):
        ok, _ = self._deliver_now_result(
            text, target, what, replacing=replacing, kept=kept, dest=dest, copy_text=copy_text,
            show_card=True, history_unsaved=history_unsaved, card_token=card_token,
            on_retry_typed=on_retry_typed,
        )
        return ok

    def _deliver_now_result(self, text, target, what, replacing=None, kept="It's saved in History, or copy it here.", dest=None, copy_text=None, show_card=True, history_unsaved=False, card_token=None, on_retry_typed=None, _from_image_retry=False, cancel_check=None, replace_token=None):

        input_lock = getattr(cancel_check, "_input_lock", None)

        def _cancelled():
            return self._quitting or (cancel_check is not None and cancel_check())

        if _cancelled():
            return False, None
        shown_text = text if copy_text is None else copy_text
        token = card_token or self._next_card_token()
        recovery_seconds = self._recovery_seconds(history_unsaved)
        problem = self._delivery_problem(target, self._front_window() or {}, what, replacing, dest=dest)
        if problem is None and replacing:

            problem = self._delivery_problem(target, self._front_window() or {}, what, replacing, recopy=False, dest=dest)
        if _cancelled():
            return False, None
        if problem:
            if show_card:
                self._show_tracked_card(
                    token,
                    problem[0],
                    problem[1] + kept,
                    seconds=recovery_seconds,
                    buttons=[("Copy", lambda txt=shown_text: set_clipboard_text(txt)), ("Close", lambda: None)],
                    recovery_text=shown_text,
                    cancel_check=cancel_check,
                    replace_token=replace_token,
                )
            return False, (problem[0], problem[1].rstrip())
        if _cancelled():
            log.info("%s not typed: Chirpy is closing", what)
            return False, None

        abort_problem = [None]
        baseline = replacing or dest

        def _can_paste():
            if _cancelled() or self._triggers_or_modifiers_held():
                return False
            front = self._front_window() or {}
            if _cancelled() or self._triggers_or_modifiers_held():
                return False
            p = self._delivery_problem(target, front, what, replacing, recopy=False, dest=dest)
            if _cancelled() or self._triggers_or_modifiers_held():
                return False
            if p is not None:
                abort_problem[0] = p
                return False
            if _cancelled() or self._triggers_or_modifiers_held():
                return False
            return True

        def _parse_caret(sel_state, probe_dict=None):
            if not isinstance(sel_state, tuple) or len(sel_state) != 2:
                return None
            kind, tok = sel_state
            if not isinstance(tok, str):
                return None
            if kind == "none" and tok.startswith("caret:"):
                parts = tok.split(":")
                if len(parts) >= 2 and parts[1].isdigit():
                    win_ctx = (probe_dict or {}).get("caret_window")
                    if (isinstance(win_ctx, tuple) and len(win_ctx) == 2
                            and isinstance(win_ctx[0], str) and isinstance(win_ctx[1], str)):
                        return ("strict_win", int(parts[1]), win_ctx)
                    return ("strict", int(parts[1]))
            if kind == "selected" and ":" in tok:
                parts = tok.split(":")
                if parts[0].isdigit():
                    return ("selected_start", int(parts[0]))
            if kind == "none" and ":" in tok:
                parts = tok.split(":")
                if parts[0].isdigit():
                    return ("legacy", int(parts[0]))
            return None

        base_caret = _parse_caret(baseline.get("selection_state"), baseline) if baseline else None
        last_seen_caret = [base_caret[1] if base_caret is not None else 0]
        last_seen_win_k = [0]

        def _can_continue_typing(so_far=""):
            if _cancelled() or self._triggers_or_modifiers_held():
                return False
            now = self._front_window() or {}
            if _cancelled() or self._triggers_or_modifiers_held():
                return False
            here = now.get("hwnd")
            if not target or not here or here != target:
                return False
            if baseline:
                if "title" not in baseline or "title" not in now:
                    return False
                before, after = baseline.get("focus") or 0, now.get("focus") or 0
                if before and after and before != after:
                    return False
                if bool(before) != bool(after):
                    return False
                if self._field_problem(baseline, now) is not None:
                    return False
                # Only require exact window title when no distinct field_id was verified
                if not baseline.get("field_id"):
                    base_t, now_t = baseline["title"], now["title"]
                    if base_t != now_t and now_t != "*" + base_t:
                        return False
                sel_after = now.get("selection_state")
                if not isinstance(sel_after, tuple) or sel_after == ("unreadable", None) or sel_after[0] != "none":
                    return False
                is_pw = bool(baseline.get("is_password") or now.get("is_password"))
                if not is_pw and base_caret is None:
                    return False
                if so_far and base_caret is not None:
                    now_caret = _parse_caret(sel_after, now)
                    if now_caret is None:
                        return False
                    u16_lf = len(so_far.encode("utf-16-le", "surrogatepass")) // 2
                    u16_crlf = len(so_far.replace("\n", "\r\n").encode("utf-16-le", "surrogatepass")) // 2
                    min_emitted = len(so_far)
                    max_emitted = max(u16_lf, u16_crlf, len(so_far))
                    max_allowed = base_caret[1] + max_emitted
                    if now_caret[1] < last_seen_caret[0] or now_caret[1] > max_allowed:
                        return False
                    last_seen_caret[0] = now_caret[1]
                    if min_emitted - (now_caret[1] - base_caret[1]) > 16:
                        return False
                    if base_caret[0] == "strict_win" and now_caret[0] == "strict_win":
                        base_left, base_right = base_caret[2]
                        now_left, now_right = now_caret[2]
                        if now_right != base_right and not (base_left == "" and base_right == "\ufffc" and now_right == ""):
                            return False
                        variants = [so_far]
                        crlf = so_far.replace("\n", "\r\n")
                        if crlf != so_far:
                            variants.append(crlf)
                        matched_k = None
                        for var in variants:
                            lo_k = max(last_seen_win_k[0], len(var) - 16)
                            for k in range(len(var), lo_k - 1, -1):
                                if (base_left + var[:k])[-commands._UIA_CARET_LEFT:] == now_left:
                                    matched_k = k
                                    break
                            if matched_k is not None:
                                break
                        if matched_k is None:
                            return False
                        last_seen_win_k[0] = max(last_seen_win_k[0], matched_k)
            if _cancelled() or self._triggers_or_modifiers_held():
                return False
            return True

        _can_continue_typing._accepts_so_far = True
        _can_continue_typing._is_cancelled = _cancelled
        _can_continue_typing._input_lock = input_lock
        _can_paste._after_start = _can_continue_typing
        _can_paste._is_cancelled = _cancelled
        _can_paste._input_lock = input_lock

        delivery_state = {
            "done": False,
            "typed": False,
            "recovery_shown": False,
            "restore_failed": None,
            "card_title": None,
            "card_body": None,
        }

        def _on_restore_failed(reason):
            with self._card_lock:
                self._last_restore_failed = reason
                self._last_restore_failed_token = token
                delivery_state["restore_failed"] = reason
                done_now = delivery_state["done"]
                typed_now = delivery_state["typed"]
                body_now = delivery_state["card_body"] or f"Your {what} couldn't be typed cleanly in place right now."
            if self._quitting or not done_now:
                return
            if not typed_now and cancel_check is not None and cancel_check():
                self._card(
                    "Clipboard wasn't restored",
                    "Windows couldn't put your earlier clipboard back.",
                    seconds=60,
                    buttons=[("Close", lambda: None)],
                )
                return
            if typed_now:
                if history_unsaved:
                    self._show_tracked_card(
                        token,
                        "Clipboard wasn't restored",
                        "Chirpy typed your words, but couldn't save them to History and Windows couldn't put your earlier clipboard back. You can copy them here.",
                        seconds=None,
                        buttons=[("Copy", lambda txt=shown_text: set_clipboard_text(txt)), ("Close", lambda: None)],
                        preserve_other_copy=True,
                        recovery_text=shown_text,
                    )
                else:
                    self._show_tracked_card(
                        token,
                        "Clipboard wasn't restored",
                        "Chirpy typed your words, but Windows couldn't put your earlier clipboard back.",
                        seconds=60,
                        buttons=[("Close", lambda: None)],
                        preserve_other_copy=True,
                    )
            else:
                self._show_tracked_card(
                    token,
                    "Clipboard wasn't restored",
                    f"{body_now} Windows couldn't put your earlier clipboard back. {kept}".strip(),
                    seconds=recovery_seconds,
                    buttons=[("Copy", lambda txt=shown_text: set_clipboard_text(txt)), ("Close", lambda: None)],
                    preserve_other_copy=True,
                    recovery_text=shown_text,
                )

        with self._delivery_lock:
            if _cancelled():
                return False, None
            self._begin_pasting()
            with self._card_lock:
                self._last_restore_failed = None
                self._last_restore_pending = False
            ok = False
            try:
                if getattr(paste, "_supports_on_restore_failed", False):
                    ok = paste(text, should_continue=_can_paste, on_restore_failed=_on_restore_failed)
                elif getattr(paste, "_supports_should_continue", False):
                    ok = paste(text, should_continue=_can_paste)
                else:
                    if _can_paste():
                        if input_lock is not None:
                            with input_lock:
                                if not _cancelled():
                                    paste(text)
                                    ok = True
                        elif not _cancelled():
                            paste(text)
                            ok = True
            except Exception:
                log.exception("%s paste failed", what)
                ok = False
            finally:
                self._end_pasting()
            if ok is True or ok == "restore_pending":
                with self._card_lock:
                    delivery_state["typed"] = True
                    delivery_state["done"] = True
                    self._last_restore_pending = (ok == "restore_pending")
                    restore_failed_now = delivery_state["restore_failed"]
                if restore_failed_now and not self._quitting:
                    if history_unsaved:
                        self._show_tracked_card(
                            token,
                            "Clipboard wasn't restored",
                            "Chirpy typed your words, but couldn't save them to History and Windows couldn't put your earlier clipboard back. You can copy them here.",
                            seconds=None,
                            buttons=[("Copy", lambda txt=shown_text: set_clipboard_text(txt)), ("Close", lambda: None)],
                            recovery_text=shown_text,
                        )
                    else:
                        self._show_tracked_card(
                            token,
                            "Clipboard wasn't restored",
                            "Chirpy typed your words, but Windows couldn't put your earlier clipboard back.",
                            seconds=60,
                            buttons=[("Close", lambda: None)],
                            preserve_other_copy=True,
                        )
                return True, None
            if ok == "clipboard_image":
                with self._card_lock:
                    delivery_state["done"] = True
                log.warning("%s paused: clipboard has an image", what)
                if not self._quitting and show_card and not _from_image_retry and not (cancel_check is not None and cancel_check()):
                    self._show_image_clipboard_card(
                        token, text, target, what, replacing=replacing, dest=dest, kept=kept,
                        copy_text=copy_text, history_unsaved=history_unsaved, on_retry_typed=on_retry_typed,
                    )
                return False, (IMAGE_CLIPBOARD_TITLE, IMAGE_CLIPBOARD_BODY)
            if cancel_check is not None and cancel_check():
                with self._card_lock:
                    delivery_state["done"] = True
                    restore_failed_now = delivery_state["restore_failed"]
                if restore_failed_now and not self._quitting:
                    self._card(
                        "Clipboard wasn't restored",
                        "Windows couldn't put your earlier clipboard back.",
                        seconds=60,
                        buttons=[("Close", lambda: None)],
                    )
                return False, None
            if ok == "paste_partial":
                title = "Cleaned text ready"
                body = "Typing stopped partway because the active box changed or couldn't be verified. Check the text box before copying."
            elif ok == "paste_unconfirmed":
                title, body = "Cleaned text ready", "Check the text box before copying. Windows did not confirm the paste."
            elif abort_problem[0] is not None:
                p = abort_problem[0]
                title, body = p[0], p[1].rstrip()
            else:
                title, body = "Cleaned text ready", f"Your {what} couldn't be typed cleanly in place right now."
            with self._card_lock:
                delivery_state["card_title"] = title
                delivery_state["card_body"] = body
                delivery_state["done"] = True
                restore_failed_now = delivery_state["restore_failed"]
            full_body = f"{body} {kept}".strip() if not body.endswith(" ") else f"{body}{kept}"
            if restore_failed_now:
                title = "Clipboard wasn't restored"
                full_body = f"{body} Windows couldn't put your earlier clipboard back. {kept}".strip()
            if not self._quitting and show_card:
                delivery_state["recovery_shown"] = True
                self._show_tracked_card(
                    token,
                    title,
                    full_body,
                    seconds=recovery_seconds,
                    buttons=[("Copy", lambda txt=shown_text: set_clipboard_text(txt)), ("Close", lambda: None)],
                    recovery_text=shown_text,
                    cancel_check=cancel_check,
                    replace_token=replace_token,
                )
            return False, (title, body)

    @staticmethod
    def _target(t, context=None):

        if context and context.get("selection") and context.get("hwnd"):
            return context["hwnd"]
        return getattr(t, "target", None) or (context or {}).get("hwnd") or (getattr(t, "app", None) or {}).get("hwnd")

    def _done(self, ok=True):
        if self.jobs.empty() and self.active is None:
            self._light(None if ok else "error")

    def _history(self, entry):
        if not usual_words.history_on(CONFIG):
            return "disabled"
        entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
        try:
            light_files.append_history(HERE / "history.jsonl", json.dumps(entry) + "\n")
        except OSError as e:
            log.warning("could not save dictation to History: %s", e)
            return "failed"
        return "saved"

    def _dictate(self, t, audio):

        t0 = time.perf_counter()
        raw = self.transcribe(audio)
        t1 = time.perf_counter()
        text, fixes = corrections.apply_counted(raw)
        keep = usual_words.history_on(CONFIG)

        text, usual = usual_words.apply(corrections.USUAL, text, after=usual_words.after(CONFIG), on=keep, fixes=corrections.apply_counted,
                                        protect=corrections.protected_words() | usual_words.words_of(known_words()))
        text = spell_words(text, known_words())
        app = t.app or {}
        log.info("%.1fs audio (peak %.3f) | speech %.2fs | %d words",
                 len(audio) / RATE, float(np.abs(audio).max()), t1 - t0, len(text.split()))

        history_status = self._history({"raw": raw, "text": text, "app": app.get("app") or "", "fixes": fixes, **({"usual": usual} if usual else {})})
        if history_status == "saved":
            kept = "It's saved in History, or copy it here."
        elif history_status == "disabled":
            kept = "You can copy it here."
        else:
            kept = "Couldn't save to History. You can copy it here."
        dest = dict(getattr(t, "dest", None) or {})
        target = self._target(t, dest)
        last = getattr(self, "_last_insert", None)
        before = last["text"] if last and last["hwnd"] == target and time.monotonic() - last["at"] <= light_keys.CONTINUE_SECONDS else ""
        typing = light_keys.continue_dictation(text, before)
        delivery_token = self._next_card_token()
        history_unsaved = (history_status == "failed")

        def _after_typed(tok=delivery_token):
            self._last_insert = {"hwnd": target, "text": typing, "at": time.monotonic()}
            with self._card_lock:
                restore_failed_for_tok = getattr(self, "_last_restore_failed_token", None) == tok
            if history_unsaved and not self._quitting and not restore_failed_for_tok:
                self._show_tracked_card(
                    tok,
                    "Couldn't save to History",
                    "Chirpy typed your words, but couldn't save them to History. You can copy them here.",
                    seconds=None,
                    buttons=[("Copy", lambda txt=text: set_clipboard_text(txt)), ("Close", lambda: None)],
                    recovery_text=text,
                )

        typed = bool(text) and self._deliver(
            t, typing, target, "dictation", dest=dest, kept=kept, copy_text=text,
            history_unsaved=history_unsaved, card_token=delivery_token,
            on_retry_typed=_after_typed,
        )
        if typed:
            _after_typed()
        self._done(typed or not text)
        usual_words.count_dictation(corrections.USUAL, text, history=HERE / "history.jsonl", on=keep and history_status == "saved", changed=bool(usual))

class WinHost:

    def __init__(self, tool):
        self.tool = tool
        self._signed_in = (0.0, False)

    def computer_name(self):
        return os.environ.get("COMPUTERNAME") or "This PC"

    def paused(self, paused):
        self.tool.ui.put(lambda: self.tool._pause(paused, from_settings=True))

    def settings_notice(self):
        return _NOTICE["text"] or ""

    def notice_seen(self):
        _NOTICE["text"] = None

    def send_feedback(self):
        self.tool._send_feedback()

    def startup_enabled(self):
        return settings_window.startup_enabled()

    def set_startup(self, on):
        settings_window.set_startup(on)

    def open_path(self, path):
        os.startfile(str(path))

    def copy_text(self, text):
        return bool(set_clipboard_text(text))

    def quit(self):
        self.tool.ui.put(self.tool._quit)

    def theme(self):
        import app_window_win
        return app_window_win.windows_theme()

    def theme_changed(self, theme):
        window = self.tool.app_window
        if window is not None:
            window.set_theme(theme)

    def keys_changed(self):
        self.tool.ui.put(self.tool._apply_keys)

OPEN_SETTINGS_EVENT = "VoiceToolLight-open-settings"
MUTEX_NAME = "VoiceToolLight-single-instance"
DAILY_MUTEX = "VoiceTool-single-instance"
COMPLETE_MUTEX = r"Local\VoiceTool.Complete.Running"
DAILY_RUNNING_TEXT = ("Your everyday VoiceTool is running, and both can't listen for keys at once. "
                      "Quit VoiceTool from its icon by the clock, then start Chirpy again.")

def daily_running():

    try:
        handle = win32event.OpenMutex(0x00100000, False, DAILY_MUTEX)
    except Exception:
        return False
    try:
        win32api.CloseHandle(handle)
    except Exception:
        pass
    return True

def other_dictation_apps():

    try:
        handle = win32event.OpenMutex(0x00100000, False, COMPLETE_MUTEX)
    except Exception:
        return []
    try:
        win32api.CloseHandle(handle)
    except Exception:
        pass
    return ["another dictation app"]

def tell(text):
    ctypes.windll.user32.MessageBoxW(None, text, "Chirpy", 0x40 | 0x10000)

DAILY_STARTED_TEXT = ("Your everyday VoiceTool started, so Chirpy stepped aside and closed: both can't listen "
                      "for keys at once. To use Chirpy, quit the everyday VoiceTool, then start Chirpy again.")

def notice(text):

    pythonw = Path(sys.executable).with_name("pythonw.exe")
    code = ("import ctypes, sys; ctypes.windll.user32.MessageBoxW(None, sys.argv[1], 'Chirpy', 0x40 | 0x10000)")
    subprocess.Popen([str(pythonw), "-s", "-E", "-c", code, text], creationflags=subprocess.CREATE_NO_WINDOW)

class _TestRecorder:

    device = None
    level = 0.0

    def start(self):
        pass

    def stop(self):
        return np.zeros(0, np.float32)

def hide_console_windows():

    original = subprocess.Popen.__init__
    if getattr(original, "hides_console", False):
        return

    def init(self, *args, **kwargs):
        if not kwargs.get("creationflags") and len(args) < 14:
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        original(self, *args, **kwargs)
    init.hides_console = True
    subprocess.Popen.__init__ = init

def _open_log():

    log.removeHandler(_early)
    log.addHandler(_handler)
    _early.setTarget(_handler)
    _early.close()

def _start_settings():

    problem, notice = light_keys.start(HERE / "config.json", CONFIG)
    left = light_files.cleanup(HERE)
    if left:
        log.warning("removed a temporary file a cut-off save left: " + ", ".join(left))
    if problem:
        log.warning(problem)
    _NOTICE["text"] = notice

def stop_event_name(install_dir=HERE):
    norm = str(Path(install_dir).resolve()).rstrip("\\/").lower().encode("utf-8")
    return "Local\\Chirpy-Stop-" + hashlib.sha256(norm).hexdigest()[:16]


def main():
    hide_console_windows()
    screen_layout.make_dpi_aware()

    test = os.environ.get("VOICETOOL_TEST") == "1"
    suffix = os.environ.get("VOICETOOL_INSTANCE", "") or ("test" if test else "")
    mutex_name = MUTEX_NAME + (f"-{suffix}" if suffix else "")
    event_name = OPEN_SETTINGS_EVENT + (f"-{suffix}" if suffix else "")
    quit_event_name = stop_event_name(HERE) + (f"-{suffix}" if suffix else "")
    if test:
        os.environ.setdefault("VOICETOOL_TASK", "VoiceTool-test-none")
        light_keys.force(CONFIG, beeps=False)

    show_window = "--settings" in sys.argv
    if not test and daily_running():
        log.warning("not started: the everyday VoiceTool is running")
        tell(DAILY_RUNNING_TEXT)
        return
    mutex = win32event.CreateMutex(None, False, mutex_name)
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        if show_window:
            try:
                import ctypes
                ctypes.windll.user32.AllowSetForegroundWindow(-1)
                win32event.SetEvent(win32event.OpenEvent(win32event.EVENT_MODIFY_STATE, False, event_name))
            except Exception:
                log.exception("could not reach the running VoiceTool")
        else:
            log.info("already running")
        return
    _open_log()
    if not test:

        try:
            import win32process
            win32process.SetPriorityClass(win32api.GetCurrentProcess(), win32process.ABOVE_NORMAL_PRIORITY_CLASS)
        except Exception as e:
            log.warning("could not raise priority: %s", e)
    tool = None
    requested = threading.Event()
    stop_requested = threading.Event()

    def wait_for_requests(event):
        while True:
            win32event.WaitForSingleObject(event, win32event.INFINITE)
            if tool is not None:
                tool.ui.put(tool._open_app)
            else:
                requested.set()

    def wait_for_stop(stop_ev):
        win32event.WaitForSingleObject(stop_ev, win32event.INFINITE)
        stop_requested.set()
        t_now = tool
        if t_now is not None:
            try:
                t_now.ui.put(t_now._quit)
            except Exception:
                pass

    try:

        event = win32event.CreateEvent(None, False, False, event_name)
        stop_ev = win32event.CreateEvent(None, True, False, quit_event_name)
        threading.Thread(target=wait_for_requests, args=(event,), daemon=True).start()
        threading.Thread(target=wait_for_stop, args=(stop_ev,), daemon=True).start()
        _start_settings()
        if test:
            time.sleep(float(os.environ.get("VOICETOOL_TEST_START_DELAY", "0")))
            tool = VoiceTool(recorder=_TestRecorder(), transcriber=lambda audio: "")
            tool.test_mode = True
        else:
            tool = VoiceTool()
        if stop_requested.is_set():
            tool.ui.put(tool._quit)
        elif show_window or requested.is_set():
            tool.ui.put(tool._open_app)
        tool.run(hardware=not test)
    except Exception:
        log.exception("VoiceTool stopped")
        raise
    finally:
        if tool is not None and not getattr(tool, "_quit_started", True):
            try:
                tool._quit()
            except Exception:
                log.exception("shutdown cleanup failed")
        del mutex

if __name__ == "__main__":
    main()
