"""Drehzahlen (Lian Li, direkt per USB) und Temperaturen (AMD-Treiber), nur Standardbibliothek.

Protokollwissen aus lewisgibson/FanControl.LianLi und sgtaziz/lian-li-linux.
"""
import ctypes as C
import os
import re
from ctypes import wintypes as W
from pathlib import Path

PUMP_MIN = 30  # gemessen: darunter bleibt die Pumpe ohnehin bei rund 2180 U/min
RPM_MAX = 6000

hid = C.WinDLL("hid")
setup = C.WinDLL("setupapi", use_last_error=True)
k32 = C.WinDLL("kernel32", use_last_error=True)
INVALID = C.c_void_p(-1).value


class GUID(C.Structure):
    _fields_ = [("a", W.DWORD), ("b", W.WORD), ("c", W.WORD), ("d", C.c_ubyte * 8)]


class InterfaceData(C.Structure):
    _fields_ = [("size", W.DWORD), ("guid", GUID), ("flags", W.DWORD), ("reserved", C.c_void_p)]


class Caps(C.Structure):
    _fields_ = [("usage", W.USHORT), ("usage_page", W.USHORT), ("input_len", W.USHORT),
                ("output_len", W.USHORT), ("feature_len", W.USHORT), ("rest", W.USHORT * 27)]


class Overlapped(C.Structure):
    _fields_ = [("internal", C.c_void_p), ("internal_high", C.c_void_p), ("offset", W.DWORD),
                ("offset_high", W.DWORD), ("event", W.HANDLE)]


setup.SetupDiGetClassDevsW.restype = C.c_void_p
setup.SetupDiGetClassDevsW.argtypes = [C.POINTER(GUID), W.LPCWSTR, W.HWND, W.DWORD]
setup.SetupDiEnumDeviceInterfaces.argtypes = [
    C.c_void_p, C.c_void_p, C.POINTER(GUID), W.DWORD, C.POINTER(InterfaceData)]
setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [
    C.c_void_p, C.POINTER(InterfaceData), C.c_void_p, W.DWORD, C.POINTER(W.DWORD), C.c_void_p]
setup.SetupDiDestroyDeviceInfoList.argtypes = [C.c_void_p]
k32.CreateFileW.restype = C.c_void_p
k32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p, W.DWORD, W.DWORD, C.c_void_p]
k32.CreateEventW.restype = C.c_void_p
k32.CreateEventW.argtypes = [C.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR]
k32.CloseHandle.argtypes = [C.c_void_p]
k32.WaitForSingleObject.argtypes = [C.c_void_p, W.DWORD]
for _f in (k32.ReadFile, k32.WriteFile):
    _f.argtypes = [C.c_void_p, C.c_void_p, W.DWORD, C.c_void_p, C.POINTER(Overlapped)]
k32.GetOverlappedResult.argtypes = [C.c_void_p, C.POINTER(Overlapped), C.POINTER(W.DWORD), W.BOOL]
k32.CancelIoEx.argtypes = [C.c_void_p, C.POINTER(Overlapped)]
hid.HidD_GetPreparsedData.argtypes = [C.c_void_p, C.POINTER(C.c_void_p)]
hid.HidD_FreePreparsedData.argtypes = [C.c_void_p]
hid.HidP_GetCaps.argtypes = [C.c_void_p, C.POINTER(Caps)]
for _n in ("HidD_SetFeature", "HidD_GetInputReport"):
    _f = getattr(hid, _n)
    _f.argtypes, _f.restype = [C.c_void_p, C.c_void_p, W.ULONG], C.c_ubyte
hid.HidD_FlushQueue.argtypes = [C.c_void_p]


def hid_paths(vid, pid):
    guid = GUID()
    hid.HidD_GetHidGuid(C.byref(guid))
    info = setup.SetupDiGetClassDevsW(C.byref(guid), None, None, 0x12)  # vorhanden + Interface
    result, i = [], 0
    data = InterfaceData(size=C.sizeof(InterfaceData))
    while setup.SetupDiEnumDeviceInterfaces(info, None, C.byref(guid), i, C.byref(data)):
        i += 1
        need = W.DWORD()
        setup.SetupDiGetDeviceInterfaceDetailW(info, C.byref(data), None, 0, C.byref(need), None)
        buf = C.create_string_buffer(need.value + 2)
        C.cast(buf, C.POINTER(W.DWORD))[0] = 8 if C.sizeof(C.c_void_p) == 8 else 6
        if setup.SetupDiGetDeviceInterfaceDetailW(info, C.byref(data), buf, need, None, None):
            path = C.wstring_at(C.addressof(buf) + 4)
            if f"vid_{vid:04x}&pid_{pid:04x}" in path.lower():
                result.append(path)
    setup.SetupDiDestroyDeviceInfoList(info)
    return result


class HidDevice:
    def __init__(self, vid, pid, usage_page=None):
        self.handle = None
        for path in hid_paths(vid, pid):
            handle = k32.CreateFileW(path, 0xC0000000, 3, None, 3, 0x40000000, None)
            if handle in (None, INVALID):
                continue
            pre, caps = C.c_void_p(), Caps()
            if hid.HidD_GetPreparsedData(handle, C.byref(pre)):
                hid.HidP_GetCaps(pre, C.byref(caps))
                hid.HidD_FreePreparsedData(pre)
            if caps.feature_len + caps.output_len and usage_page in (None, caps.usage_page):
                self.handle, self.caps = handle, caps
                return
            k32.CloseHandle(handle)
        raise OSError(f"USB-Gerät {vid:04X}:{pid:04X} nicht erreichbar")

    def close(self):
        if self.handle:
            k32.CloseHandle(self.handle)
            self.handle = None

    def feature(self, data):
        buf = C.create_string_buffer(bytes(data), max(self.caps.feature_len, len(data)))
        if not hid.HidD_SetFeature(self.handle, buf, len(buf)):
            raise OSError("USB-Befehl abgelehnt")

    def input_report(self, report_id):
        buf = C.create_string_buffer(bytes([report_id]), max(self.caps.input_len, 65))
        if not hid.HidD_GetInputReport(self.handle, buf, len(buf)):
            raise OSError("USB-Lesefehler")
        return buf.raw

    def _io(self, func, buf, timeout):
        ov = Overlapped(event=k32.CreateEventW(None, True, False, None))
        done = W.DWORD()
        try:
            if not func(self.handle, buf, len(buf), None, C.byref(ov)) and C.get_last_error() != 997:
                raise OSError("USB-Übertragung fehlgeschlagen")
            if k32.WaitForSingleObject(ov.event, timeout):
                k32.CancelIoEx(self.handle, C.byref(ov))
                k32.GetOverlappedResult(self.handle, C.byref(ov), C.byref(done), True)
                raise TimeoutError("USB-Gerät antwortet nicht")
            if not k32.GetOverlappedResult(self.handle, C.byref(ov), C.byref(done), False):
                raise OSError("USB-Übertragung fehlgeschlagen")
        finally:
            k32.CloseHandle(ov.event)
        return buf.raw[:done.value]

    def write(self, data):
        buf = C.create_string_buffer(bytes(data), max(self.caps.output_len, len(data)))
        self._io(k32.WriteFile, buf, 500)

    def read(self, timeout=300):
        return self._io(k32.ReadFile, C.create_string_buffer(self.caps.input_len), timeout)

    def flush(self):
        hid.HidD_FlushQueue(self.handle)


def clamp(v, lo, hi):
    return max(lo, min(hi, int(v)))


def be16(b, i):
    return b[i] << 8 | b[i + 1]


class FanHub:
    """Lian Li SL-Infinity, 4 Lüftergruppen."""
    CHANNELS = 4

    def __init__(self):
        self.dev = HidDevice(0x0CF2, 0xA102)

    def close(self):
        self.dev.close()

    def rpm(self):
        self.dev.feature([0xE0, 0x50, 0])
        r = self.dev.input_report(0xE0)
        values = [be16(r, 1 + 2 * c) for c in range(self.CHANNELS)]
        return [v if v <= RPM_MAX else None for v in values]

    def set_channel(self, ch, percent):
        if not 0 <= ch < self.CHANNELS:
            raise ValueError("Ungültiger Lüfterkanal")
        self.dev.feature([0xE0, 0x10, 98, 0x10 << ch, 0, 0])  # selbst regeln statt Mainboard
        duty = clamp(percent, 10, 100) if percent > 0 else 1  # 1 = Stillstand
        self.dev.feature([0xE0, 0x20 + ch, 0, duty])

    def follow_mainboard(self, ch):
        self.dev.feature([0xE0, 0x10, 98, 0x11 << ch, 0, 0])


class Cooler:
    """Lian Li Galahad II Trinity: Pumpe und Radiatorlüfter."""

    def __init__(self):
        self.dev = HidDevice(0x0416, 0x7373, 0xFF1B)

    def close(self):
        self.dev.close()

    def _send(self, command, *payload):
        self.dev.write(bytes([1, command, 0, 0, 0, len(payload), *payload]).ljust(64, b"\0"))

    def rpm(self):
        """(Radiatorlüfter, Pumpe)"""
        self.dev.flush()
        self._send(0x81)
        for _ in range(6):  # Quittungen anderer Befehle überspringen
            r = self.dev.read()
            if r[:2] == b"\x01\x81" and len(r) >= 10:
                return tuple(v if v <= RPM_MAX else None for v in (be16(r, 6), be16(r, 8)))
        raise TimeoutError("Pumpe antwortet nicht")

    def set_pump(self, percent):
        self._send(0x8A, 0, clamp(percent, PUMP_MIN, 100))

    def set_fan(self, percent):
        self._send(0x8B, 0, clamp(percent, 0, 100))

    def set_fan_light(self, mode, color, brightness=4, speed=2, off=False):
        """LEDs der Radiatorlüfter; brightness und speed in Stufen 0-4."""
        self._send(0x85, mode, brightness, speed, *(list(color) * 4), 0, int(off), 0, 0, 24)


class AdapterInfo(C.Structure):
    _fields_ = [("size", C.c_int), ("index", C.c_int), ("udid", C.c_char * 256), ("bus", C.c_int),
                ("device", C.c_int), ("function", C.c_int), ("vendor", C.c_int),
                ("name", C.c_char * 256), ("display", C.c_char * 256), ("present", C.c_int),
                ("exist", C.c_int), ("driver", C.c_char * 256), ("driver_ext", C.c_char * 256),
                ("pnp", C.c_char * 256), ("os_index", C.c_int)]


class PmLog(C.Structure):
    _fields_ = [("size", C.c_int), ("sensors", (C.c_int * 2) * 256)]


ALLOC = C.CFUNCTYPE(C.c_void_p, C.c_int)
_msvcrt = C.cdll.msvcrt
_msvcrt.malloc.restype, _msvcrt.malloc.argtypes = C.c_void_p, [C.c_size_t]


def save_mainboard():
    """Aktuelle LED-Einstellung dauerhaft im ASRock-Board speichern (macht OpenRGB nicht)."""
    dev = HidDevice(0x26CE, 0x01A2)
    try:
        dev.write(bytes([0, 0x12]).ljust(65, b"\0"))
    finally:
        dev.close()


class Od8Init(C.Structure):
    _fields_ = [(n, C.c_int) for n in ("feature", "low", "high", "default")]


class Od8Item(C.Structure):
    _fields_ = [(n, C.c_int) for n in ("value", "requested", "reset")]


class Od8Set(C.Structure):
    _fields_ = [("count", C.c_int), ("items", Od8Item * 77)]


class Od8Current(C.Structure):
    _fields_ = [("count", C.c_int), ("items", C.c_int * 77)]


class GpuTemp:
    """GPU-Temperatur aus dem AMD-Grafiktreiber, ohne Adminrechte."""
    EDGE = 8

    def __init__(self):
        self.adl = C.CDLL("atiadlxx.dll")
        self.alloc = ALLOC(lambda n: _msvcrt.malloc(n))
        self.ctx = C.c_void_p()
        if self.adl.ADL2_Main_Control_Create(self.alloc, 1, C.byref(self.ctx)):
            raise OSError("AMD-Treiber nicht erreichbar")
        n = C.c_int()
        self.adl.ADL2_Adapter_NumberOfAdapters_Get(self.ctx, C.byref(n))
        infos = (AdapterInfo * n.value)()
        self.adl.ADL2_Adapter_AdapterInfo_Get(self.ctx, infos, C.sizeof(infos))
        self.adapters = {}
        for a in infos:
            self.adapters.setdefault(a.bus, (a.index, a.name.decode("mbcs", "replace")))

    def sensors(self, index):
        log = PmLog()
        if self.adl.ADL2_New_QueryPMLogData_Get(self.ctx, index, C.byref(log)):
            return {}
        return {i: s[1] for i, s in enumerate(log.sensors) if s[0]}

    def read(self):
        for index, name in self.adapters.values():
            if re.search(r"RX|Pro W", name):
                t = self.sensors(index).get(self.EDGE)
                return t if t and 0 < t < 125 else None
        return None


class GpuFan:
    """Eigene Lüfterkurve der AMD-Karte (Overdrive 8). Die Karte regelt damit selbst weiter,
    auch ohne dieses Programm. Nach einem Neustart gilt wieder die Kurve des Treibers."""
    COUNT, ZERO_RPM, CURVE, HAS_CURVE = 77, 15, 19, 1 << 13

    def __init__(self):
        self.gpu = GpuTemp()
        self.adl, self.ctx = self.gpu.adl, self.gpu.ctx
        for self.index, self.name in self.gpu.adapters.values():
            if re.search(r"RX|Pro W", self.name) and self._limits():
                return
        self.close()
        raise OSError("Keine AMD-Grafikkarte mit einstellbarer Lüfterkurve")

    def close(self):
        self.adl.ADL2_Main_Control_Destroy(self.ctx)

    def _limits(self):
        caps, n, items = C.c_int(), C.c_int(self.COUNT), C.POINTER(Od8Init)()
        if self.adl.ADL2_Overdrive8_Init_SettingX2_Get(
                self.ctx, self.index, C.byref(caps), C.byref(n), C.byref(items)) or not items:
            return False
        try:
            if not caps.value & self.HAS_CURVE or n.value < self.CURVE + 10:
                return False
            temp, speed = items[self.CURVE], items[self.CURVE + 1]
            self.temps, self.speeds = (temp.low, temp.high), (speed.low, speed.high)
            return speed.high == 100 and 0 <= speed.low < 50 and temp.high >= 95
        finally:
            _msvcrt.free(C.cast(items, C.c_void_p))

    def current(self):
        n, items = C.c_int(self.COUNT), C.POINTER(C.c_int)()
        if self.adl.ADL2_Overdrive8_Current_SettingX2_Get(self.ctx, self.index, C.byref(n), C.byref(items)):
            raise OSError("Lüfterkurve der Grafikkarte nicht lesbar")
        try:
            return items[:n.value]
        finally:
            _msvcrt.free(C.cast(items, C.c_void_p))

    def _write(self, values, reset=0):
        new, out = Od8Set(count=self.COUNT), Od8Current(count=self.COUNT)
        for i, value in values.items():
            new.items[i] = Od8Item(value, 1, reset)
        if self.adl.ADL2_Overdrive8_Setting_Set(self.ctx, self.index, C.byref(new), C.byref(out)):
            raise OSError("Grafiktreiber hat die Lüfterkurve abgelehnt")

    def set_curve(self, points, may_stop):
        """Fünf Punkte (°C, %). may_stop: Lüfter dürfen bei kühler Karte stehen."""
        values = {self.ZERO_RPM: int(may_stop)}
        for i, (temp, speed) in enumerate(points):
            values[self.CURVE + 2 * i] = max(self.temps[0], min(self.temps[1], round(temp)))
            values[self.CURVE + 2 * i + 1] = max(self.speeds[0], min(100, round(speed)))
        now = self.current()
        if all(now[i] == v for i, v in values.items()):
            return
        self._write(values)
        now = self.current()
        if any(now[i] != v for i, v in values.items()):
            raise OSError("Grafiktreiber hat die Lüfterkurve nicht übernommen")

    def release(self):
        self._write({i: 0 for i in (self.ZERO_RPM, *range(self.CURVE, self.CURVE + 10))}, reset=1)

    def read(self):
        """(U/min, Prozent)"""
        s = self.gpu.sensors(self.index)
        return s.get(14), s.get(15)


class CpuTemp:
    """Tctl/Tdie des Ryzen über PawnIO (braucht Adminrechte und das Modul AMDFamily17.bin)."""
    REGISTER = 0x00059800

    def __init__(self, folder):
        blob = (Path(folder) / "AMDFamily17.bin").read_bytes()
        lib = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PawnIO" / "PawnIOLib.dll"
        self.lib = C.WinDLL(str(lib))
        self.lib.pawnio_load.argtypes = [C.c_void_p, C.c_char_p, C.c_size_t]
        self.lib.pawnio_execute.argtypes = [
            C.c_void_p, C.c_char_p, C.POINTER(C.c_uint64), C.c_size_t,
            C.POINTER(C.c_uint64), C.c_size_t, C.POINTER(C.c_size_t)]
        self.lib.pawnio_close.argtypes = [C.c_void_p]
        self.handle = C.c_void_p()
        if self.lib.pawnio_open(C.byref(self.handle)):
            raise PermissionError("PawnIO nicht erreichbar (Adminrechte nötig)")
        if self.lib.pawnio_load(self.handle, blob, len(blob)):
            self.lib.pawnio_close(self.handle)
            raise OSError("PawnIO-Modul nicht ladbar")

    @staticmethod
    def decode(raw):
        t = (raw >> 21) * 0.125
        if raw & 0x80000 or raw & 0x30000 == 0x30000:
            t -= 49
        return t if 0 < t < 125 else None

    def read(self):
        arg, out, n = C.c_uint64(self.REGISTER), C.c_uint64(), C.c_size_t()
        if self.lib.pawnio_execute(self.handle, b"ioctl_read_smn", C.byref(arg), 1,
                                   C.byref(out), 1, C.byref(n)):
            return None
        return self.decode(out.value)
