"""Kleiner OpenRGB-SDK-Client (Protokoll 4), nur Standardbibliothek."""
import re
import socket
import struct
from dataclasses import dataclass, field

PROTOCOL = 4
REQ_COUNT, REQ_DATA, REQ_PROTOCOL, SET_NAME = 0, 1, 40, 50
RESIZE_ZONE, UPDATE_LEDS, SET_CUSTOM, UPDATE_MODE = 1000, 1050, 1100, 1101

HAS_SPEED, HAS_BRIGHTNESS = 1 << 0, 1 << 4
HAS_PER_LED, HAS_MODE_COLOR = 1 << 5, 1 << 6
COLORS_PER_LED, COLORS_MODE = 1, 2


@dataclass
class Mode:
    name: str
    value: int
    flags: int
    speed_min: int
    speed_max: int
    bright_min: int
    bright_max: int
    colors_min: int
    colors_max: int
    speed: int
    brightness: int
    direction: int
    color_mode: int
    colors: list

    def pack(self):
        out = pack_str(self.name) + struct.pack(
            "<i11I", self.value, self.flags, self.speed_min, self.speed_max,
            self.bright_min, self.bright_max, self.colors_min, self.colors_max,
            self.speed, self.brightness, self.direction, self.color_mode)
        return out + pack_colors(self.colors)


@dataclass
class Zone:
    name: str
    leds_min: int
    leds_max: int
    count: int


@dataclass
class Device:
    index: int
    type: int
    name: str
    modes: list = field(default_factory=list)
    zones: list = field(default_factory=list)
    led_count: int = 0

    @property
    def group(self):
        n = self.name.lower()
        if self.type == 0:
            return "mainboard"
        if self.type == 1:
            return "ram"
        if self.type in (5, 18):
            return "tastatur"
        if self.type in (2, 6):
            return {2: "grafikkarte", 6: "maus"}[self.type]
        if re.search(r"trinity|ga ?ii|galahad", n):
            return "pumpe"
        if re.search(r"sl.?infinity", n):
            return "luefter"
        return "kuehlung" if self.type == 3 else "sonstige"


def pack_str(s):
    b = s.encode("utf-8") + b"\0"
    return struct.pack("<H", len(b)) + b


def pack_colors(colors):
    return struct.pack("<H", len(colors)) + b"".join(bytes((*c, 0)) for c in colors)


class Reader:
    def __init__(self, data):
        self.data, self.pos = data, 0

    def get(self, fmt):
        v = struct.unpack_from("<" + fmt, self.data, self.pos)
        self.pos += struct.calcsize("<" + fmt)
        return v if len(v) > 1 else v[0]

    def raw(self, n):
        if self.pos + n > len(self.data):
            raise ValueError("Unvollständige Gerätedaten")
        self.pos += n
        return self.data[self.pos - n:self.pos]

    def text(self):
        return self.raw(self.get("H")).split(b"\0")[0].decode("utf-8", "replace")

    def colors(self):
        return [tuple(self.raw(4)[:3]) for _ in range(self.get("H"))]


def parse_device(index, data):
    r = Reader(data)
    r.get("I")  # data_size
    dev = Device(index, r.get("i"), r.text())
    for _ in range(5):  # Hersteller, Beschreibung, Version, Seriennummer, Ort
        r.text()
    n_modes, _active = r.get("H"), r.get("i")
    for _ in range(n_modes):
        name = r.text()
        dev.modes.append(Mode(name, *r.get("i11I"), r.colors()))
    for _ in range(r.get("H")):
        name = r.text()
        _type, lo, hi, count = r.get("i3I")
        r.raw(r.get("H"))  # Matrix
        for _ in range(r.get("H")):  # Segmente
            r.text()
            r.get("i2I")
        dev.zones.append(Zone(name, lo, hi, count))
    dev.led_count = r.get("H")
    return dev


class Client:
    def __init__(self, host="127.0.0.1", port=6742, timeout=5):
        self.sock = socket.create_connection((host, port), timeout)
        try:
            self.send(0, REQ_PROTOCOL, struct.pack("<I", PROTOCOL))
            server = struct.unpack("<I", self.receive(REQ_PROTOCOL))[0]
            if server < PROTOCOL:
                raise ConnectionError("OpenRGB ist zu alt, bitte Version 1.1 verwenden")
            self.send(0, SET_NAME, b"LED-Steuerung\0")
        except Exception:
            self.close()
            raise

    def close(self):
        self.sock.close()

    def send(self, dev, packet, data=b""):
        self.sock.sendall(b"ORGB" + struct.pack("<3I", dev, packet, len(data)) + data)

    def _exact(self, n):
        buf = b""
        while len(buf) < n:
            part = self.sock.recv(n - len(buf))
            if not part:
                raise ConnectionError("Verbindung zu OpenRGB getrennt")
            buf += part
        return buf

    def receive(self, wanted):
        while True:  # unaufgeforderte Meldungen des Servers überspringen
            head = self._exact(16)
            if head[:4] != b"ORGB":
                raise ConnectionError("Unerwartete Antwort von OpenRGB")
            _dev, packet, size = struct.unpack("<3I", head[4:])
            data = self._exact(size)
            if packet == wanted:
                return data

    def devices(self):
        self.send(0, REQ_COUNT)
        count = struct.unpack_from("<I", self.receive(REQ_COUNT))[0]
        result = []
        for i in range(count):
            self.send(i, REQ_DATA, struct.pack("<I", PROTOCOL))
            result.append(parse_device(i, self.receive(REQ_DATA)))
        return result

    def resize_zone(self, dev, zone, size):
        self.send(dev.index, RESIZE_ZONE, struct.pack("<ii", zone, size))

    def set_leds(self, dev, color):
        body = pack_colors([color] * dev.led_count)
        self.send(dev.index, UPDATE_LEDS, struct.pack("<I", len(body) + 4) + body)

    def set_static(self, dev, color, brightness=100):
        names = [m.name for m in dev.modes]
        order = ("Direct", "Custom", "Static")
        if dev.group == "mainboard":  # ASRock vertauscht in "Direct" Rot und Grün
            order = order[::-1]
        name = next((n for n in order if n in names), None)
        if name:
            self.set_mode(dev, name, color, 50, brightness)
        else:
            self.send(dev.index, SET_CUSTOM)
            self.set_leds(dev, scale(color, brightness))

    def set_mode(self, dev, name, color, speed, brightness):
        """speed und brightness sind Prozentwerte."""
        idx = next((i for i, m in enumerate(dev.modes) if m.name == name), None)
        if idx is None:
            return
        m = dev.modes[idx]
        if re.search(r"akko|epomaker|attack shark", dev.name, re.I):  # Royuan-Tastaturen: kleiner Wert = schnell
            speed = 100 - speed
        if m.flags & HAS_SPEED:  # speed_min kann größer als speed_max sein
            m.speed = round(m.speed_min + (m.speed_max - m.speed_min) * speed / 100)
        dimmed = color
        if m.flags & HAS_BRIGHTNESS:
            m.brightness = round(m.bright_min + (m.bright_max - m.bright_min) * brightness / 100)
        else:
            dimmed = scale(color, brightness)
        if m.flags & HAS_MODE_COLOR:
            m.color_mode = COLORS_MODE
            m.colors = [dimmed] * max(len(m.colors), m.colors_min, 1)
            if m.colors_min == 2:  # Wechsel zwischen zwei Farben: mit gleicher Farbe bewegt sich nichts
                m.colors[1::2] = [(0, 0, 0)] * len(m.colors[1::2])
        elif m.flags & HAS_PER_LED:
            m.color_mode = COLORS_PER_LED
        body = struct.pack("<i", idx) + m.pack()
        self.send(dev.index, UPDATE_MODE, struct.pack("<I", len(body) + 4) + body)
        if m.color_mode == COLORS_PER_LED:
            self.set_leds(dev, dimmed)


def scale(color, percent):
    return tuple(round(c * percent / 100) for c in color)
