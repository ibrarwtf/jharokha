"""A video capture device (an HDMI capture card, a webcam) through Media Foundation's
source reader, by ctypes: no viewer window, so it works from any session, SSH included.
One thread owns the device and its COM objects; a frame is asked for and handed back."""

from __future__ import annotations

import ctypes
import queue
import threading
import uuid
from collections.abc import Callable
from ctypes import POINTER, byref, c_void_p, wintypes
from typing import Any

from jharokha.core.device import Mode

_ole32 = ctypes.windll.ole32
_mfplat = ctypes.windll.mfplat
_mf = ctypes.windll.mf
_mfreadwrite = ctypes.windll.mfreadwrite


class _GUID(ctypes.Structure):
    _fields_ = [("raw", ctypes.c_ubyte * 16)]


def _guid(s: str) -> _GUID:
    g = _GUID()
    ctypes.memmove(byref(g), uuid.UUID(s).bytes_le, 16)
    return g


def _fourcc(g: _GUID) -> str:
    """A video subtype's name: its first four bytes are a FOURCC (or a D3D format number)."""
    raw = bytes(g.raw[:4])
    if all(32 < b < 127 for b in raw):
        return raw.decode("ascii").strip()
    return {22: "RGB32", 20: "RGB24", 21: "ARGB32"}.get(int.from_bytes(raw, "little"), raw.hex())


# mfidl.h, mfapi.h, mfreadwrite.h
_SOURCE_TYPE = _guid("c60ac5fe-252a-478f-a0ef-bc8fa5f7cad3")
_SOURCE_TYPE_VIDCAP = _guid("8ac3587a-4ae7-42d8-99e0-0a6013eef90f")
_FRIENDLY_NAME = _guid("60d0e559-52f8-4fa2-bbce-acdb34a8ec01")
_IID_MEDIA_SOURCE = _guid("279a808d-aec7-40c8-9c6b-a6b492c78a66")
_IID_2D_BUFFER = _guid("7dc9d5f9-9ed9-44ec-9bbf-0600bb589fbb")
_MT_MAJOR_TYPE = _guid("48eba18e-f8c9-4687-bf11-0a74c9f96a8f")
_MT_SUBTYPE = _guid("f7e34c9a-42e8-4714-b74b-cb29d72c35e5")
_MT_FRAME_SIZE = _guid("1652c33d-d6b2-4012-b834-72030849a37d")
_MT_FRAME_RATE = _guid("c459a2e8-3d2c-4e44-b132-fee5156c7bb0")
_MT_DEFAULT_STRIDE = _guid("644b4e48-1e02-4516-b0eb-c01ca9d49ac6")
_VIDEO = _guid("73646976-0000-0010-8000-00aa00389b71")
_RGB32 = _guid("00000016-0000-0010-8000-00aa00389b71")
_ENABLE_VIDEO_PROCESSING = _guid("fb394f3d-ccf1-42ee-bbb3-f9b845d5681d")

_MF_VERSION = 0x00020070
_MFSTARTUP_NOSOCKET = 1
_FIRST_VIDEO_STREAM = 0xFFFFFFFC
_ALL_STREAMS = 0xFFFFFFFE
_READERF_ERROR, _READERF_END = 0x1, 0x2
_E_NO_MORE_TYPES = 0xC00D36B9
_COINIT_MULTITHREADED = 0

# Method numbers in each interface's vtable (IUnknown is 0-2).
_RELEASE = 2
_ATTR_GET_UINT32, _ATTR_GET_UINT64, _ATTR_GET_GUID = 7, 8, 10
_ATTR_GET_ALLOCATED_STRING = 13
_ATTR_SET_UINT32, _ATTR_SET_UINT64, _ATTR_SET_GUID = 21, 22, 24
_ACTIVATE_OBJECT, _ACTIVATE_SHUTDOWN = 33, 34
_SOURCE_SHUTDOWN = 12
_READER_SET_STREAM_SELECTION, _READER_NATIVE_TYPE, _READER_CURRENT_TYPE = 4, 5, 6
_READER_SET_CURRENT_TYPE, _READER_READ_SAMPLE, _READER_FLUSH = 7, 9, 10
_SAMPLE_CONTIGUOUS = 41
_BUFFER_LOCK, _BUFFER_UNLOCK = 3, 4
_QUERY_INTERFACE = 0
_2D_LOCK, _2D_UNLOCK = 3, 4

# How long a frame may take to come: a card with no signal sends none.
READ_TIMEOUT_S = 5.0
OPEN_TIMEOUT_S = 15.0
IDLE_S = 30.0  # the device is let go after this long without a read


class DeviceError(RuntimeError):
    """kind: not_found, busy (another program holds the device), no_signal (no frame came),
    bad_mode (no mode of the size asked for), closed (let go: open it again), failed
    (anything else Media Foundation refused)."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def _method(ptr: c_void_p, index: int, *argtypes: Any) -> Callable[..., int]:
    vtbl = ctypes.cast(ptr, POINTER(POINTER(c_void_p)))[0]
    proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, *argtypes)
    fn = proto(vtbl[index])
    return lambda *a: fn(ptr, *a)


def _release(ptr: c_void_p | None) -> None:
    if ptr:
        vtbl = ctypes.cast(ptr, POINTER(POINTER(c_void_p)))[0]
        ctypes.WINFUNCTYPE(wintypes.ULONG, c_void_p)(vtbl[_RELEASE])(ptr)


def _hr(e: OSError) -> int:
    return (e.winerror or 0) & 0xFFFFFFFF


def _string(attrs: c_void_p, key: _GUID) -> str:
    out, n = ctypes.c_wchar_p(), wintypes.UINT()
    get = _method(
        attrs,
        _ATTR_GET_ALLOCATED_STRING,
        POINTER(_GUID),
        POINTER(ctypes.c_wchar_p),
        POINTER(wintypes.UINT),
    )
    get(byref(key), byref(out), byref(n))
    try:
        return out.value or ""
    finally:
        _ole32.CoTaskMemFree(out)


def _u64(attrs: c_void_p, key: _GUID) -> tuple[int, int]:
    v = ctypes.c_uint64()
    _method(attrs, _ATTR_GET_UINT64, POINTER(_GUID), POINTER(ctypes.c_uint64))(byref(key), byref(v))
    return v.value >> 32, v.value & 0xFFFFFFFF


def _activates() -> list[tuple[c_void_p, str]]:
    """The video capture devices as (IMFActivate, friendly name); the caller releases them."""
    attrs = c_void_p()
    _mfplat.MFCreateAttributes(byref(attrs), 1)
    try:
        set_guid = _method(attrs, _ATTR_SET_GUID, POINTER(_GUID), POINTER(_GUID))
        set_guid(byref(_SOURCE_TYPE), byref(_SOURCE_TYPE_VIDCAP))
        arr, count = POINTER(c_void_p)(), wintypes.UINT()
        _mf.MFEnumDeviceSources(attrs, byref(arr), byref(count))
    finally:
        _release(attrs)
    try:
        return [
            (c_void_p(arr[i]), _string(c_void_p(arr[i]), _FRIENDLY_NAME))
            for i in range(count.value)
        ]
    finally:
        if arr:
            _ole32.CoTaskMemFree(arr)


_started = threading.Lock()
_mf_started = False


def _start() -> None:
    """COM's multithreaded apartment on the calling thread, and Media Foundation once per
    process. Neither is ever shut down: when the last thread that joined the apartment
    leaves it, Windows tears it down under the WinRT OCR engine living there, which then
    crashes the process at its next call."""
    global _mf_started
    _ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
    with _started:
        if not _mf_started:
            _mfplat.MFStartup(_MF_VERSION, _MFSTARTUP_NOSOCKET)
            _mf_started = True


def devices() -> list[str]:
    """The friendly names of the video capture devices present."""
    out: list[str] = []

    def run() -> None:
        _start()
        for act, name in _activates():
            out.append(name)
            _release(act)

    t = threading.Thread(target=run, daemon=True, name="jharokha-devices")
    t.start()
    t.join(OPEN_TIMEOUT_S)
    return out


class Reader:
    """The device whose name holds name_part, opened in the mode choose() picks among its
    own (core.device), its frames converted to BGRA by Media Foundation (an MJPEG mode is
    decoded there). read() gives the next frame the device sends after the call."""

    def __init__(self, name_part: str, choose: Callable[[list[Mode]], Mode]) -> None:
        self.name = ""
        self.modes: list[Mode] = []
        self.mode: Mode | None = None
        self._choose = choose
        self._requests: queue.Queue[tuple[str, queue.Queue[Any]] | None] = queue.Queue()
        self._source = c_void_p()
        self._busy = threading.Lock()  # one read in flight; a stuck one is not queued behind
        self._state = threading.Lock()
        self.closed = False  # the thread ended: idle too long, or close()
        opened: queue.Queue[Any] = queue.Queue()
        self._thread = threading.Thread(
            target=self._run, args=(name_part, opened), daemon=True, name="jharokha-device"
        )
        self._thread.start()
        try:
            got = opened.get(timeout=OPEN_TIMEOUT_S)
        except queue.Empty:
            msg = f"'{name_part}' did not open in {OPEN_TIMEOUT_S:g} s"
            raise DeviceError("failed", msg) from None
        if isinstance(got, Exception):
            raise got

    def read(self, timeout_s: float = READ_TIMEOUT_S) -> tuple[int, int, bytes]:
        """(width, height, BGRA top-down) of a frame sent after this call. DeviceError
        closed when the device was let go (open a new Reader)."""
        if not self._busy.acquire(timeout=timeout_s):
            raise DeviceError(
                "no_signal", f"'{self.name}' has sent no frame since the last read asked for one"
            )
        reply: queue.Queue[Any] = queue.Queue()
        with self._state:
            if self.closed:
                self._busy.release()
                raise DeviceError("closed", f"'{self.name}' was let go")
            self._requests.put(("read", reply))
        try:
            got = reply.get(timeout=timeout_s)
        except queue.Empty:
            # The thread is still waiting on the device; the lock stays held until it returns.
            threading.Thread(target=self._unlock_after, args=(reply,), daemon=True).start()
            raise DeviceError(
                "no_signal", f"'{self.name}' sent no frame in {timeout_s:g} s"
            ) from None
        self._busy.release()
        if isinstance(got, Exception):
            raise got
        return got

    def _unlock_after(self, reply: queue.Queue[Any]) -> None:
        reply.get()
        self._busy.release()

    def close(self) -> None:
        with self._state:
            self.closed = True
            self._requests.put(None)
        if self._busy.locked() and self._source:
            # A read blocked on a device that stopped sending: shutting the source ends it.
            try:
                _method(self._source, _SOURCE_SHUTDOWN)()
            except OSError:
                pass
        self._thread.join(2.0)

    # The device's thread

    def _run(self, name_part: str, opened: queue.Queue[Any]) -> None:
        _start()
        reader = c_void_p()
        try:
            try:
                reader = self._open(name_part)
            except DeviceError as e:
                opened.put(e)
                return
            except OSError as e:
                opened.put(_error(e, self.name or name_part))
                return
            except Exception as e:  # noqa: BLE001 - whatever it is, the opener must hear it
                opened.put(DeviceError("failed", f"'{name_part}': {e}"))
                return
            opened.put(True)
            while (req := self._next()) is not None:
                _, reply = req
                try:
                    reply.put(self._read(reader))
                except DeviceError as e:
                    reply.put(e)
                except OSError as e:
                    reply.put(_error(e, self.name))
        finally:
            with self._state:
                self.closed = True
            _release(reader)
            if self._source:
                try:
                    _method(self._source, _SOURCE_SHUTDOWN)()
                except OSError:
                    pass
                _release(self._source)
                self._source = c_void_p()

    def _next(self) -> tuple[str, queue.Queue[Any]] | None:
        """The next request; None to close, also after IDLE_S without one: a device held
        open keeps every other program (a viewer for a person) from it."""
        while True:
            try:
                return self._requests.get(timeout=IDLE_S)
            except queue.Empty:
                with self._state:
                    if self._requests.empty():
                        self.closed = True
                        return None

    def _open(self, name_part: str) -> c_void_p:
        found = _activates()
        try:
            names = [n for _, n in found]
            match = [(a, n) for a, n in found if name_part.lower() in n.lower()]
            if not match:
                listed = ", ".join(repr(n) for n in names) or "none"
                raise DeviceError(
                    "not_found",
                    f"no video capture device named like '{name_part}'. Devices: {listed}.",
                )
            act, self.name = match[0]
            src = c_void_p()
            _method(act, _ACTIVATE_OBJECT, POINTER(_GUID), POINTER(c_void_p))(
                byref(_IID_MEDIA_SOURCE), byref(src)
            )
            self._source = src
        finally:
            for a, _ in found:
                _release(a)
        attrs = c_void_p()
        _mfplat.MFCreateAttributes(byref(attrs), 1)
        reader = c_void_p()
        try:
            set_u32 = _method(attrs, _ATTR_SET_UINT32, POINTER(_GUID), wintypes.UINT)
            set_u32(byref(_ENABLE_VIDEO_PROCESSING), 1)
            _mfreadwrite.MFCreateSourceReaderFromMediaSource(src, attrs, byref(reader))
        finally:
            _release(attrs)
        self.modes, natives = self._modes(reader)
        if not self.modes:
            _release(reader)
            raise DeviceError("failed", f"'{self.name}' offers no video mode")
        try:
            self.mode = self._choose(self.modes)
        except ValueError as e:
            _release(reader)
            for n in natives:
                _release(n)
            raise DeviceError("bad_mode", f"'{self.name}': {e}") from None
        native = natives[self.modes.index(self.mode)]
        try:
            select = _method(reader, _READER_SET_STREAM_SELECTION, wintypes.DWORD, wintypes.BOOL)
            select(_ALL_STREAMS, False)
            select(_FIRST_VIDEO_STREAM, True)
            set_type = _method(
                reader, _READER_SET_CURRENT_TYPE, wintypes.DWORD, POINTER(wintypes.DWORD), c_void_p
            )
            set_type(_FIRST_VIDEO_STREAM, None, native)
            out = c_void_p()
            _mfplat.MFCreateMediaType(byref(out))
            try:
                sg = _method(out, _ATTR_SET_GUID, POINTER(_GUID), POINTER(_GUID))
                sg(byref(_MT_MAJOR_TYPE), byref(_VIDEO))
                sg(byref(_MT_SUBTYPE), byref(_RGB32))
                size = (self.mode.width << 32) | self.mode.height
                _method(out, _ATTR_SET_UINT64, POINTER(_GUID), ctypes.c_uint64)(
                    byref(_MT_FRAME_SIZE), size
                )
                set_type(_FIRST_VIDEO_STREAM, None, out)
            finally:
                _release(out)
        finally:
            for n in natives:
                _release(n)
        return reader

    def _modes(self, reader: c_void_p) -> tuple[list[Mode], list[c_void_p]]:
        get = _method(
            reader, _READER_NATIVE_TYPE, wintypes.DWORD, wintypes.DWORD, POINTER(c_void_p)
        )
        modes: list[Mode] = []
        natives: list[c_void_p] = []
        i = 0
        while True:
            t = c_void_p()
            try:
                get(_FIRST_VIDEO_STREAM, i, byref(t))
            except OSError as e:
                if _hr(e) == _E_NO_MORE_TYPES:
                    break
                raise
            i += 1
            sub = _GUID()
            _method(t, _ATTR_GET_GUID, POINTER(_GUID), POINTER(_GUID))(
                byref(_MT_SUBTYPE), byref(sub)
            )
            w, h = _u64(t, _MT_FRAME_SIZE)
            try:
                num, den = _u64(t, _MT_FRAME_RATE)
                fps = num / den if den else 0.0
            except OSError:
                fps = 0.0
            modes.append(Mode(w, h, round(fps, 2), _fourcc(sub)))
            natives.append(t)
        return modes, natives

    def _read(self, reader: c_void_p) -> tuple[int, int, bytes]:
        assert self.mode is not None
        _method(reader, _READER_FLUSH, wintypes.DWORD)(_FIRST_VIDEO_STREAM)
        read = _method(
            reader,
            _READER_READ_SAMPLE,
            wintypes.DWORD,
            wintypes.DWORD,
            POINTER(wintypes.DWORD),
            POINTER(wintypes.DWORD),
            POINTER(ctypes.c_longlong),
            POINTER(c_void_p),
        )
        while True:
            idx, flags, ts, sample = (
                wintypes.DWORD(),
                wintypes.DWORD(),
                ctypes.c_longlong(),
                c_void_p(),
            )
            read(_FIRST_VIDEO_STREAM, 0, byref(idx), byref(flags), byref(ts), byref(sample))
            if flags.value & (_READERF_ERROR | _READERF_END):
                _release(sample)
                raise DeviceError("no_signal", f"'{self.name}' stopped sending frames")
            if sample:
                try:
                    return self._pixels(reader, sample)
                finally:
                    _release(sample)

    def _pixels(self, reader: c_void_p, sample: c_void_p) -> tuple[int, int, bytes]:
        assert self.mode is not None
        w, h = self.mode.width, self.mode.height
        buf = c_void_p()
        _method(sample, _SAMPLE_CONTIGUOUS, POINTER(c_void_p))(byref(buf))
        try:
            two = c_void_p()
            try:
                _method(buf, _QUERY_INTERFACE, POINTER(_GUID), POINTER(c_void_p))(
                    byref(_IID_2D_BUFFER), byref(two)
                )
            except OSError:
                two = c_void_p()
            if two:
                try:
                    scan0, pitch = c_void_p(), wintypes.LONG()
                    _method(two, _2D_LOCK, POINTER(c_void_p), POINTER(wintypes.LONG))(
                        byref(scan0), byref(pitch)
                    )
                    try:
                        return w, h, _rows(scan0.value or 0, pitch.value, w, h)
                    finally:
                        _method(two, _2D_UNLOCK)()
                finally:
                    _release(two)
            data, maxlen, cur = c_void_p(), wintypes.DWORD(), wintypes.DWORD()
            _method(
                buf,
                _BUFFER_LOCK,
                POINTER(c_void_p),
                POINTER(wintypes.DWORD),
                POINTER(wintypes.DWORD),
            )(byref(data), byref(maxlen), byref(cur))
            try:
                stride = self._stride(reader, w)
                start = (data.value or 0) + (0 if stride > 0 else -stride * (h - 1))
                return w, h, _rows(start, stride, w, h)
            finally:
                _method(buf, _BUFFER_UNLOCK)()
        finally:
            _release(buf)

    def _stride(self, reader: c_void_p, w: int) -> int:
        t = c_void_p()
        _method(reader, _READER_CURRENT_TYPE, wintypes.DWORD, POINTER(c_void_p))(
            _FIRST_VIDEO_STREAM, byref(t)
        )
        try:
            v = wintypes.UINT()
            _method(t, _ATTR_GET_UINT32, POINTER(_GUID), POINTER(wintypes.UINT))(
                byref(_MT_DEFAULT_STRIDE), byref(v)
            )
            return ctypes.c_int32(v.value).value
        except OSError:
            return w * 4
        finally:
            _release(t)


def _rows(scan0: int, pitch: int, w: int, h: int) -> bytes:
    """h rows of w BGRA pixels from scan0 (the top row), pitch bytes apart (negative for a
    bottom-up buffer)."""
    row = w * 4
    if pitch == row:
        return ctypes.string_at(scan0, row * h)
    return b"".join(ctypes.string_at(scan0 + y * pitch, row) for y in range(h))


# HRESULTs a device held by another program, or gone, answers with.
_BUSY = {
    0xC00D3704,  # MF_E_HW_MFT_FAILED_START_STREAMING
    0xC00D3E85,  # MF_E_VIDEO_RECORDING_DEVICE_INVALIDATED
    0xC00D3E86,  # MF_E_VIDEO_RECORDING_DEVICE_PREEMPTED
    0x80070020,  # ERROR_SHARING_VIOLATION
    0x800700AA,  # ERROR_BUSY
}


def _error(e: OSError, name: str) -> DeviceError:
    hr = _hr(e)
    if hr in _BUSY:
        return DeviceError("busy", f"'{name}' is in use by another program (0x{hr:08X})")
    return DeviceError("failed", f"Media Foundation refused '{name}' (0x{hr:08X})")
