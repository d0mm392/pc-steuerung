"""Beleuchtung über OpenRGB: Verbindung, Einstellungen, Hintergrund-Warteschlange."""
import queue
import socket
import subprocess
import threading
import time
from pathlib import Path

import hardware
from openrgb_client import Client, scale

GROUPS = {"luefter": "Gehäuselüfter", "radiator": "Radiatorlüfter", "ram": "RAM", "pumpe": "Wasserpumpe",
          "mainboard": "Mainboard", "grafikkarte": "Grafikkarte", "tastatur": "Tastatur", "maus": "Maus",
          "kuehlung": "Weitere Lüfter", "sonstige": "Weitere Geräte"}
SETTLE = 2.5  # Sekunden, die OpenRGB nach dem letzten Auftrag zum Schreiben bekommt
RAM_PAUSE, STICK_PAUSE = 1.5, 0.5  # RAM speichert Effekte dauerhaft; zu schnelle Wechsel hängen ihn auf
OPEN_END = 60  # LEDs je Anschluss, dessen Länge niemand kennt; überzählige bleiben wirkungslos
STATIC = "Eine Farbe"
RADIATOR_MODES = {STATIC: 3, "Rainbow": 1, "Rainbow Morph": 2, "Breathing Color": 4, "Runway": 5,
                  "Meteor": 6, "Vortex": 7, "Crossing Over": 8, "Tai Chi": 9,
                  "Colorful Starry Night": 10, "Static Starry Night": 11, "Big Bang": 13,
                  "Colors Morph": 15}
LEDS_PER_FAN = 16
USUAL_FANS = 3  # Annahme je Anschluss, solange nichts eingetragen ist
DEFAULT = {"an": True, "farbe": "#0071E3", "effekt": STATIC, "helligkeit": 100,
           "tempo": 50, "gesetzt": False}


def rgb(hexcolor):
    return tuple(int(hexcolor[i:i + 2], 16) for i in (1, 3, 5))


def port_open(port):
    try:
        socket.create_connection(("127.0.0.1", port), 0.5).close()
        return True
    except OSError:
        return False


class Lights:
    def __init__(self, saved, fans, folder, port=6742, start_server=True, fans_set=False,
                 make_cooler=hardware.Cooler, save_board=hardware.save_mainboard, board_saved=None):
        self.save_board, self.board_saved = save_board, board_saved  # zuletzt im Board gespeichert
        self.board_sent = None
        self.sent_at = self.ram_at = float("-inf")  # letzter Auftrag an OpenRGB, an den RAM
        self.lights = {k: {**DEFAULT, **saved.get(k, {})} for k in GROUPS}
        self.fans = (list(fans or []) + [0] * 4)[:4]  # Lüfter je Hub-Anschluss
        self.fans_set = fans_set or any(self.fans)  # sonst wird die Anzahl angenommen
        self.folder, self.port, self.start_server = Path(folder), port, start_server
        self.server = self.client = self.cooler = None
        self.make_cooler, self.radiator_found = make_cooler, False
        self.devices, self.status, self.connected = [], "Startet", False
        self.jobs, self.latest, self.lock = queue.Queue(), {}, threading.Lock()

    def start(self):
        threading.Thread(target=self._worker, daemon=True).start()
        self.connect()

    def _worker(self):
        while True:
            key = self.jobs.get()
            with self.lock:
                job = self.latest.pop(key, None)
            if job is None:
                continue
            try:
                job()
            except Exception as e:
                self._drop()
                self.status = f"Verbindung zu OpenRGB verloren: {e}"

    def _send_radiator(self):
        """Radiatorlüfter hängen an der Wasserkühlung, OpenRGB kennt ihre LEDs nicht."""
        v = self.lights["radiator"]
        try:
            if self.cooler is None:
                self.cooler = self.make_cooler()
            self.radiator_found = True
            if v["gesetzt"]:
                static, level = v["effekt"] == STATIC, v["helligkeit"]
                self.cooler.set_fan_light(
                    RADIATOR_MODES.get(v["effekt"], 3), scale(rgb(v["farbe"]), level if static else 100),
                    4 if static else max(1, round(level / 25)), round(v["tempo"] / 25),
                    off=not v["an"] or not level)
        except OSError:
            if self.cooler:
                self.cooler.close()
            self.cooler, self.radiator_found = None, False

    def _submit(self, key, job):  # je Schlüssel zählt nur der neueste Auftrag
        with self.lock:
            self.latest[key] = job
        self.jobs.put(key)

    def _drop(self):
        if self.client:
            self.client.close()
        self.client, self.devices, self.connected = None, [], False

    def connect(self):
        self._submit("radiator", self._send_radiator)
        self._submit("verbinden", self._connect)

    def _connect(self):
        self._drop()
        if not port_open(self.port):
            exe = next(self.folder.glob("OpenRGB*/*/OpenRGB.exe"), None) or \
                next(self.folder.glob("OpenRGB*/OpenRGB.exe"), None)
            if not (exe and self.start_server):
                self.status = "OpenRGB nicht gefunden"
                return
            self.status = "OpenRGB startet"
            self.server = subprocess.Popen(
                [str(exe), "--server", "--noautoconnect"], cwd=exe.parent,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW)
        self.status = "Geräte werden gesucht"
        last, stable, end = None, 0, time.monotonic() + 40
        while time.monotonic() < end:  # warten, bis die Geräteliste stehen bleibt
            try:
                client = Client(port=self.port)
            except OSError:
                time.sleep(1)
                continue
            devices = client.devices()
            names = [d.name for d in devices]
            stable = stable + 1 if names and names == last else 0
            last = names
            if stable >= (4 if self.server else 1):
                self.client, self.devices = client, devices
                self._resize()
                self.connected, self.status = True, "Beleuchtung verbunden"
                for key in GROUPS:
                    if key != "radiator" and self.lights[key]["gesetzt"]:
                        self._send(key)
                return
            client.close()
            time.sleep(1)
        self.status = "Keine LED-Geräte gefunden"

    def _resize(self):
        changed = False
        for d in self.of("luefter"):
            if any(self.fans[i // 2] * LEDS_PER_FAN < z.count for i, z in enumerate(d.zones[:8])):
                self.client.set_static(d, (0, 0, 0))  # wegfallende LEDs vorher ausschalten
            for i, z in enumerate(d.zones[:8]):  # je Anschluss zwei LED-Kanäle
                want = min(self.fans[i // 2] * LEDS_PER_FAN, z.leds_max)
                if want != z.count:
                    self.client.resize_zone(d, i, want)
                    changed = True
        for d in self.of("mainboard") + self.of("kuehlung"):
            for i, z in enumerate(d.zones):
                if not z.count and z.leds_max:
                    self.client.resize_zone(d, i, min(OPEN_END, z.leds_max))
                    changed = True
        if changed:
            self.devices = self.client.devices()

    def of(self, key):
        return [d for d in self.devices if d.group == key]

    def usable(self, key):
        return self.radiator_found if key == "radiator" else any(d.led_count for d in self.of(key))

    def others(self):
        """Geräte, die nicht schon als RAM, Mainboard, Grafikkarte oder Lüfterregelung auftauchen."""
        return [d for d in self.devices if d.group in ("tastatur", "maus", "kuehlung", "sonstige")]

    def title(self, device):
        return GROUPS[device.group]

    def ram_stuck(self):
        """Corsair-DDR5 ohne "Direct": der Lichtchip läuft vermutlich nur im Notbetrieb."""
        return any("corsair" in d.name.lower() and "ddr5" in d.name.lower()
                   and "Direct" not in [m.name for m in d.modes] for d in self.of("ram"))

    def _send(self, key):
        if key == "ram":  # erst warten, dann den neuesten Stand senden
            time.sleep(max(0, self.ram_at + RAM_PAUSE - time.monotonic()))
        v = dict(self.lights[key])
        self.sent_at = time.monotonic()
        if key == "mainboard" and self.of(key):
            self.board_sent = dict(v)
        for n, d in enumerate(self.of(key)):
            if key == "ram" and n:
                time.sleep(STICK_PAUSE)
            if not v["an"] or not v["helligkeit"]:
                self.client.set_static(d, (0, 0, 0))
            elif v["effekt"] == STATIC:
                self.client.set_static(d, rgb(v["farbe"]), v["helligkeit"])
            else:
                self.client.set_mode(d, v["effekt"], rgb(v["farbe"]), v["tempo"], v["helligkeit"])
        self.sent_at = time.monotonic()
        if key == "ram":
            self.ram_at = self.sent_at

    def set(self, key, values):
        self.lights[key].update({k: v for k, v in values.items() if k in DEFAULT}, gesetzt=True)
        if key == "radiator":
            self._submit(key, self._send_radiator)
        elif self.connected:
            self._submit(key, lambda: self._send(key))

    def set_fans(self, fans):
        self.fans_set = True
        self.fans = [max(0, min(6, int(n))) for n in fans][:4]
        if self.connected:
            def job():
                self._resize()
                self._send("luefter")
            self._submit("anzahl", job)

    def assume_fans(self, ports):
        """Für Anschlüsse mit drehenden Lüftern eine übliche Anzahl annehmen."""
        if self.fans_set or not ports:
            return False
        self.set_fans([USUAL_FANS if i in ports else 0 for i in range(4)])
        return True

    def state(self):
        out = {}
        for key, title in GROUPS.items():
            devices, modes = self.of(key), []
            for d in devices:
                modes += [m.name for m in d.modes
                          if m.name not in modes and m.name not in ("Off", "Direct", "Custom", "Static")]
            leds = sum(d.led_count for d in devices)
            if not devices:
                info = "Nicht gefunden" if self.connected else "Nicht verbunden"
            elif not leds:
                info = "Anzahl unten eintragen"
            else:
                info = " · ".join(dict.fromkeys(d.name.strip() for d in devices))
            out[key] = {**self.lights[key], "titel": title, "info": info,
                        "gefunden": bool(devices), "effekte": [STATIC] + modes}
            if key == "grafikkarte" and not devices:
                out[key]["info"] = "Nicht direkt steuerbar"
        found = self.radiator_found
        out["radiator"].update(info="Lian Li Galahad II" if found else "Nicht gefunden",
                               gefunden=found, effekte=list(RADIATOR_MODES))
        return out

    def finish(self, timeout):
        """Warten, bis alle Aufträge gesendet sind, dann das Mainboard dauerhaft speichern."""
        done = threading.Event()

        def job():
            # Nur bei Änderungen speichern, das schont den Speicher des Boards.
            if self.board_sent and self.board_sent != self.board_saved:
                try:
                    self.save_board()
                except OSError:  # kein ASRock-Board: nichts zu speichern
                    pass
                self.board_saved = self.board_sent
        self._submit("speichern", job)
        self._submit("ende", done.set)
        done.wait(timeout)

    def close(self):
        # OpenRGB bestätigt nichts und schreibt im Hintergrund; zu früh beendet, fehlen Farben,
        # und beim RAM bräche die Übertragung mittendrin ab.
        time.sleep(max(0, self.sent_at + SETTLE - time.monotonic()))
        self._drop()
        if self.cooler:
            self.cooler.close()
        if self.server:
            self.server.terminate()
            self.server.wait(5)
