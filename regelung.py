"""Drehzahlregelung: Profile, Schutzfunktionen und Regelschleife."""
import threading
import time
import winreg

import hardware

CURVES = {  # Temperatur in °C -> Lüfterleistung in %
    "leise": [(45, 30), (65, 45), (80, 75), (88, 100)],
    "ausgeglichen": [(40, 40), (60, 55), (75, 80), (85, 100)],
    "leistung": [(40, 55), (60, 75), (75, 100)],
}
ZONES = {"pumpe": "Pumpe", "radiator": "Radiatorlüfter", "gehaeuse": "Gehäuselüfter"}
DEFAULTS = {"pumpe": ("ausgeglichen", 80), "radiator": ("ausgeglichen", 60),
            "gehaeuse": ("ausgeglichen", 50)}
FALLBACK = {"pumpe": 90, "radiator": 75, "gehaeuse": 65}  # Automatik ohne CPU-Temperatur
HEAT_GUARD = [(70, 0), (80, 50), (92, 100)]  # Mindestleistung bei "Fest", je nach Temperatur
BLIND_MIN = 20  # Lüfter bei "Fest", solange keine CPU-Temperatur da ist
EXIT_MIN = {"pumpe": 50, "radiator": 45, "gehaeuse": 35}  # nach dem Beenden, ohne Temperaturaufsicht
CPU_ALARM, GPU_ALARM = 92, 90
PUMP_STALL = 1000  # U/min
INTERVAL, REAPPLY = 2, 30
GPU = "grafikkarte"
GPU_CURVES = {  # Hotspot in °C -> Lüfter in %; die Karte regelt danach selbst
    "leise": [(40, 15), (65, 30), (78, 45), (90, 70), (100, 100)],
    "ausgeglichen": [(40, 20), (60, 35), (75, 52), (88, 80), (98, 100)],
    "leistung": [(40, 30), (55, 50), (68, 70), (80, 90), (90, 100)],
}
BIOS = "bios"  # Mainboard-Anschluss nicht anfassen
HOLD = 60  # wenn das BIOS erst nach einem Neustart wieder übernehmen kann


def boot_id():
    """Zählt bei jedem Windows-Start hoch."""
    path = r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management\PrefetchParameters"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return winreg.QueryValueEx(key, "BootId")[0]
    except OSError:
        return None


def off():
    raise OSError("Nicht eingerichtet")


def on_curve(curve, temp):
    if temp <= curve[0][0]:
        return curve[0][1]
    for (t0, p0), (t1, p1) in zip(curve, curve[1:]):
        if temp <= t1:
            return p0 + (p1 - p0) * (temp - t0) / (t1 - t0)
    return curve[-1][1]


def target(zone, mode, fixed, cpu, gpu, pump_stalled=False):
    """Sollwert in Prozent. Sicherheit geht vor der gewählten Einstellung."""
    if pump_stalled or (cpu or 0) >= CPU_ALARM or (zone == "gehaeuse" and (gpu or 0) >= GPU_ALARM):
        return 100
    if mode not in CURVES:
        hottest = max(cpu or 0, gpu or 0) if zone == "gehaeuse" else cpu or 0
        value = max(fixed, on_curve(HEAT_GUARD, hottest), BLIND_MIN if cpu is None else 0)
    elif cpu is None:
        value = FALLBACK[zone]
    else:
        value = on_curve(CURVES[mode], cpu)
        if zone == "gehaeuse" and gpu is not None:
            value = max(value, on_curve(CURVES[mode], gpu))
        if zone == "pumpe":  # Pumpe arbeitet nur im Bereich 30-100 %
            value = 30 + value * 0.7
    low = hardware.PUMP_MIN if zone == "pumpe" else 0
    return max(low, min(100, round(value)))


def gpu_curve(mode, fixed):
    """(Kurve, dürfen die Lüfter bei kühler Karte stehen). Auch "Fest" steigt bei Hitze auf 100 %."""
    if mode in GPU_CURVES:
        return GPU_CURVES[mode], mode != "leistung"
    return [(30, fixed), (60, fixed), (85, fixed), (93, max(fixed, 75)), (100, 100)], False


class SpeedControl:
    def __init__(self, saved, module_dir, make_hub=hardware.FanHub, make_cooler=hardware.Cooler,
                 make_gpu=hardware.GpuTemp, make_cpu=None, make_sensors=off, make_gpu_fan=off, known=(), held=None):
        self.modes = {z: dict(modus=saved.get(z, {}).get("modus", DEFAULTS[z][0]),
                              fest=saved.get(z, {}).get("fest", DEFAULTS[z][1])) for z in ZONES}
        # Anschlüsse am Mainboard: Schlüssel beginnen mit "/", ohne Auswahl regelt das BIOS.
        self.modes.update({k: {"modus": m.get("modus", BIOS), "fest": m.get("fest", 50)}
                           for k, m in saved.items() if k.startswith("/") or k == GPU})
        self.card, self.card_rpm, self.card_min = None, None, 15
        self.known = set(known)  # USB-Geräte, die schon einmal da waren: "cooler", "hub"
        self.board, self.spinning, self.touched = {}, set(), set()
        self.boot, held = boot_id(), held or {}
        # Seit dem letzten Start verstellte Anschlüsse kennen ihren BIOS-Wert nicht mehr.
        self.held = set(held.get("anschluesse", [])) if held.get("start") == self.boot else set()
        self.makers = {"hub": make_hub, "cooler": make_cooler, "gpu": make_gpu, "sensoren": make_sensors, "gpufan": make_gpu_fan,
                       "cpu": make_cpu or (lambda: hardware.CpuTemp(module_dir))}
        self.parts, self.retry, self.errors = {}, {}, {}
        self.lock = threading.Lock()
        self.wake, self.stop_event = threading.Event(), threading.Event()
        self.temps = {"cpu": None, "gpu": None}
        self.smooth = {}
        self.rpm = {"pumpe": None, "radiator": None, "kanaele": [None] * 4}
        self.duty, self.applied = {}, {}
        self.active = set()  # Hub-Kanäle, an denen sich etwas dreht
        self.stalled = 0
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        while not self.stop_event.is_set():
            self.step()
            self.wake.wait(INTERVAL)
            self.wake.clear()

    def set(self, zone, mode, fixed):
        with self.lock:
            self.modes[zone] = {"modus": mode, "fest": max(0, min(100, int(fixed)))}
        self.wake.set()

    def _use(self, name, func):
        """func(Gerät) ausführen; bei Fehlern Gerät schließen und später neu öffnen."""
        now = time.monotonic()
        if name not in self.parts:
            if now < self.retry.get(name, 0):
                return None
            try:
                self.parts[name] = self.makers[name]()
            except Exception as e:
                self.errors[name], self.retry[name] = str(e), now + 5
                return None
        try:
            result = func(self.parts[name])
            self.errors.pop(name, None)
            if name in ("cooler", "hub"):
                self.known.add(name)
            return result
        except Exception as e:
            part = self.parts.pop(name)
            if hasattr(part, "close"):
                part.close()
            self.errors[name], self.retry[name] = str(e), now + 1
            self.applied = {}
            return None

    def _filter(self, name, value):
        """Anstieg sofort, Abkühlung geglättet, damit die Lüfter nicht pendeln."""
        old = self.smooth.get(name)
        if value is not None and old is not None and value < old:
            value = old + (value - old) * 0.15
        self.smooth[name] = value
        return value

    def step(self):
        for name in ("cpu", "gpu"):
            self.temps[name] = self._use(name, lambda p: p.read())
        seen = self._use("sensoren", lambda p: p.read()) or {"cpu": None, "gpu": None, "luefter": []}
        if self.temps["cpu"] is None:
            self.temps["cpu"] = seen["cpu"]
        self.temps["gpu"] = max((t for t in (self.temps["gpu"], seen["gpu"]) if t is not None), default=None)
        self.board = {f["id"]: f for f in seen["luefter"]}
        self.spinning |= {k for k, f in self.board.items() if f["rpm"]}
        cpu, gpu = (self._filter(n, self.temps[n]) for n in ("cpu", "gpu"))
        fan_pump = self._use("cooler", lambda c: c.rpm())
        self.rpm["radiator"], self.rpm["pumpe"] = fan_pump or (None, None)
        self.rpm["kanaele"] = self._use("hub", lambda h: h.rpm()) or [None] * 4
        self.active |= {i for i, r in enumerate(self.rpm["kanaele"]) if r}
        pump = self.rpm["pumpe"]
        if pump is not None:
            self.stalled = self.stalled + 1 if pump < PUMP_STALL else 0
        with self.lock:
            modes = {z: dict(m) for z, m in self.modes.items()}
        self._step_gpu(modes.get(GPU, {"modus": BIOS}))
        for zone, m in modes.items():
            if zone == GPU:
                continue
            art = zone
            if zone.startswith("/"):
                if zone not in self.board or m["modus"] == BIOS:
                    self.duty[zone] = None
                    continue
                art = self.board[zone]["art"]
            value = target(art, m["modus"], m["fest"], cpu, gpu, self.stalled >= 2)
            self.duty[zone] = max(value, self.low(zone))
        self._apply()

    def _step_gpu(self, m):
        def read(fan):
            self.card, self.card_min = fan.name, fan.speeds[0]
            return fan.read()
        seen = self._use("gpufan", read)
        self.card_rpm = seen[0] if seen else None
        if not seen:
            return
        wanted = (m["modus"], m.get("fest"))
        if m["modus"] == BIOS:
            if GPU in self.touched | self.held and self._use("gpufan", lambda f: (f.release(),)):
                self.touched.discard(GPU)
                self.held.discard(GPU)
                self.applied.pop(GPU, None)
            return
        old, at = self.applied.get(GPU, (None, 0))
        if old != wanted or time.monotonic() - at >= REAPPLY:
            self.touched.add(GPU)
            if self._use("gpufan", lambda f: (f.set_curve(*gpu_curve(*wanted)),)):
                self.applied[GPU] = (wanted, time.monotonic())

    def low(self, zone):
        """Untergrenze: Pumpen und CPU-Lüfter am Mainboard bleiben nie stehen."""
        return 30 if zone in self.board and self.board[zone]["art"] != "gehaeuse" else 0

    def _apply(self):
        for zone, percent in self.duty.items():
            if percent is None:
                if zone in self.touched:
                    self._release(zone)
                continue
            old, at = self.applied.get(zone, (None, 0))
            if old == percent and time.monotonic() - at < REAPPLY:
                continue
            if zone == "gehaeuse":
                # Alle vier Anschlüsse stellen, auch einen gerade stehenden Lüfter.
                ok = self._use("hub", lambda h: [h.set_channel(c, percent) for c in range(4)])
            elif zone.startswith("/"):
                self.touched.add(zone)
                ok = self._use("sensoren", lambda p: (p.set(zone, percent),))
            elif zone == "pumpe":
                ok = self._use("cooler", lambda c: (c.set_pump(percent),))
            else:
                ok = self._use("cooler", lambda c: (c.set_fan(percent),))
            if ok is not None:
                self.applied[zone] = (percent, time.monotonic())

    def _release(self, zone):
        """An das BIOS zurückgeben, oder sicher laufen lassen, wenn dessen Wert nicht mehr bekannt ist."""
        if zone in self.held:
            ok = self._use("sensoren", lambda p: (p.set(zone, HOLD),))
        else:
            ok = self._use("sensoren", lambda p: (p.release(zone),))
        if ok is not None:
            self.touched.discard(zone)
            self.applied.pop(zone, None)

    def memory(self):
        """Für die Einstellungen: welche Anschlüsse seit dem Windows-Start verstellt sind."""
        return {"start": self.boot, "anschluesse": sorted(self.held | self.touched)}

    def zones(self):
        """Alles, was auf diesem PC wirklich geregelt werden kann."""
        out = []
        parts = {"pumpe": ("cooler", "pumpe"), "radiator": ("cooler", "radiator"), "gehaeuse": ("hub", "luefter")}
        fans = [self.rpm["kanaele"][i] or 0 for i in sorted(self.active)]
        for zone, title in ZONES.items():
            part, light = parts[zone]
            if part in self.known:
                out.append({"id": zone, "titel": title, "art": zone, "licht": light, "bios": False, "min": 30 if zone == "pumpe" else 0,
                            "ort": "Wasserkühlung per USB" if part == "cooler" else "Lian Li Hub",
                            "rpm": max(fans, default=None) if zone == "gehaeuse" else self.rpm[zone]})
        for key, f in list(self.board.items()):
            if key in self.spinning or self.modes.get(key, {}).get("modus", BIOS) != BIOS:
                wait = key in self.held and self.modes.get(key, {}).get("modus", BIOS) == BIOS
                out.append({"id": key, "titel": f["titel"], "art": f["art"], "bios": True, "min": self.low(key),
                            "ort": "BIOS übernimmt nach dem Neustart" if wait else "Am Mainboard", "rpm": f["rpm"]})
        if self.card:
            out.append({"id": GPU, "titel": "Grafikkarte", "art": "gehaeuse", "bios": True, "automatik": "Treiber",
                        "min": self.card_min, "ort": "Regelt sich selbst", "rpm": self.card_rpm})
        return out

    @property
    def free(self):
        return [f["titel"] for k, f in list(self.board.items()) if k not in self.spinning]

    def mode(self, zone):
        return self.modes.get(zone, {"modus": BIOS, "fest": 50})

    def warnings(self):
        out = []
        if self.card and "gpufan" in self.errors:
            out.append("Lüfter der Grafikkarte: " + self.errors["gpufan"])
        if self.stalled >= 2:
            out.append("Pumpe dreht zu langsam. Alles läuft auf 100 %. Bitte PC prüfen.")
        if (self.temps["cpu"] or 0) >= CPU_ALARM:
            out.append("CPU sehr heiß. Alles läuft auf 100 %.")
        if "cooler" in self.errors and "cooler" in self.known:
            out.append("Wasserkühlung per USB nicht erreichbar: " + self.errors["cooler"])
        if "hub" in self.errors and "hub" in self.known:
            out.append("Lüfter-Hub per USB nicht erreichbar: " + self.errors["hub"])
        if self.temps["cpu"] is None and any(
                self.mode(z["id"])["modus"] in CURVES for z in self.zones() if z["id"] != GPU):
            out.append("Keine CPU-Temperatur. Die Profile laufen deshalb mit fester, sicherer Drehzahl.")
        return out

    def close(self):
        """Werte hinterlassen, die das Gerät allein weiterfährt: möglichst die zuletzt eingestellten."""
        self.stop_event.set()
        self.wake.set()
        if self.thread:
            self.thread.join(6)
        for z, m in self.modes.items():
            if z == GPU:  # die Kurve steckt in der Karte und läuft weiter
                continue
            if z.startswith("/"):
                if self.duty.get(z) is None:
                    continue
                if m["modus"] == "fest":  # bleibt bis zum Neustart so stehen
                    self.duty[z] = max(self.duty[z], self.low(z))
                elif z in self.held:
                    self.duty[z] = max(self.duty[z], HOLD)
                else:  # Profil: ab jetzt regelt wieder das BIOS
                    self.duty[z] = None
                continue
            if m["modus"] == "fest":
                low = 30 if z == "radiator" else 0
            else:
                low = EXIT_MIN[z]
            self.duty[z] = max(self.duty.get(z, FALLBACK[z]), low)
        self.applied, self.retry = {}, {}
        self._apply()
