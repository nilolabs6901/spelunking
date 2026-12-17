"""Which processes are using audio, read from Core Audio.

macOS 14.2 and later keep a list of the processes known to the audio system,
with whether each is capturing or playing. Reading it needs no permission and
captures nothing. Values are read when asked, never listened for.

This module imports on any machine. Away from a Mac, and on a macOS without
the list, `read_users` returns an empty list.
"""

from __future__ import annotations

import ctypes
import sys

from ..voice.micwatch import AudioUser

_COREAUDIO = "/System/Library/Frameworks/CoreAudio.framework/CoreAudio"
_COREFOUNDATION = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"


def _code(text: str) -> int:
    """A four-letter code as the number Core Audio uses."""
    return int.from_bytes(text.encode("ascii"), "big")


SYSTEM_OBJECT = 1
SCOPE_GLOBAL = _code("glob")
ELEMENT_MAIN = 0
PROCESS_OBJECT_LIST = _code("prs#")   # kAudioHardwarePropertyProcessObjectList
PROCESS_PID = _code("ppid")           # kAudioProcessPropertyPID
PROCESS_BUNDLE_ID = _code("pbid")     # kAudioProcessPropertyBundleID
PROCESS_RUNNING_INPUT = _code("piri")   # kAudioProcessPropertyIsRunningInput
PROCESS_RUNNING_OUTPUT = _code("piro")  # kAudioProcessPropertyIsRunningOutput
_UTF8 = 0x08000100
_MAX_PROCESSES = 4096


class _Address(ctypes.Structure):
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]


_libraries = None


def _load():
    """(CoreAudio, CoreFoundation), or None when this is not a Mac."""
    global _libraries
    if _libraries is None:
        if sys.platform != "darwin":
            _libraries = False
        else:
            try:
                audio = ctypes.CDLL(_COREAUDIO)
                foundation = ctypes.CDLL(_COREFOUNDATION)
                audio.AudioObjectGetPropertyDataSize.argtypes = [
                    ctypes.c_uint32, ctypes.POINTER(_Address), ctypes.c_uint32, ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_uint32),
                ]
                audio.AudioObjectGetPropertyDataSize.restype = ctypes.c_int32
                audio.AudioObjectGetPropertyData.argtypes = [
                    ctypes.c_uint32, ctypes.POINTER(_Address), ctypes.c_uint32, ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p,
                ]
                audio.AudioObjectGetPropertyData.restype = ctypes.c_int32
                foundation.CFStringGetLength.argtypes = [ctypes.c_void_p]
                foundation.CFStringGetLength.restype = ctypes.c_long
                foundation.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
                foundation.CFStringGetCString.restype = ctypes.c_bool
                foundation.CFRelease.argtypes = [ctypes.c_void_p]
                foundation.CFRelease.restype = None
                _libraries = (audio, foundation)
            except (OSError, AttributeError):
                _libraries = False
    return _libraries or None


def _read(audio, object_id: int, selector: int, value) -> bool:
    """Read one property into `value`. False when the object does not have it."""
    address = _Address(selector, SCOPE_GLOBAL, ELEMENT_MAIN)
    size = ctypes.c_uint32(ctypes.sizeof(value))
    status = audio.AudioObjectGetPropertyData(
        object_id, ctypes.byref(address), 0, None, ctypes.byref(size), ctypes.byref(value))
    return status == 0


def _text(foundation, string_ref: int) -> str:
    """The text of a CFString the caller owns. Releases it."""
    try:
        size = foundation.CFStringGetLength(string_ref) * 4 + 1
        buffer = ctypes.create_string_buffer(size)
        if not foundation.CFStringGetCString(string_ref, buffer, size, _UTF8):
            return ""
        return buffer.value.decode("utf-8", "replace")
    finally:
        foundation.CFRelease(string_ref)


def read_users() -> list[AudioUser]:
    """Every process the audio system knows, with whether it is capturing or playing right now."""
    libraries = _load()
    if libraries is None:
        return []
    audio, foundation = libraries
    address = _Address(PROCESS_OBJECT_LIST, SCOPE_GLOBAL, ELEMENT_MAIN)
    size = ctypes.c_uint32(0)
    if audio.AudioObjectGetPropertyDataSize(SYSTEM_OBJECT, ctypes.byref(address), 0, None, ctypes.byref(size)) != 0:
        return []   # a macOS without the process list
    count = min(size.value // ctypes.sizeof(ctypes.c_uint32), _MAX_PROCESSES)
    if count <= 0:
        return []
    objects = (ctypes.c_uint32 * count)()
    size = ctypes.c_uint32(ctypes.sizeof(objects))
    if audio.AudioObjectGetPropertyData(
            SYSTEM_OBJECT, ctypes.byref(address), 0, None, ctypes.byref(size), ctypes.byref(objects)) != 0:
        return []
    count = min(count, size.value // ctypes.sizeof(ctypes.c_uint32))
    users = []
    for object_id in list(objects)[:count]:
        pid = ctypes.c_int32(0)
        if not _read(audio, object_id, PROCESS_PID, pid) or pid.value <= 0:
            continue   # it went away between the list and this read
        capturing, playing = ctypes.c_uint32(0), ctypes.c_uint32(0)
        _read(audio, object_id, PROCESS_RUNNING_INPUT, capturing)
        _read(audio, object_id, PROCESS_RUNNING_OUTPUT, playing)
        name = ctypes.c_void_p(None)
        bundle_id = ""
        if _read(audio, object_id, PROCESS_BUNDLE_ID, name) and name.value:
            bundle_id = _text(foundation, name.value)
        users.append(AudioUser(pid.value, bundle_id, bool(capturing.value), bool(playing.value)))
    return users
