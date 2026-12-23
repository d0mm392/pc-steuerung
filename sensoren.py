"""Temperaturen und Lüfteranschlüsse beliebiger PCs über LibreHardwareMonitor (nutzt PawnIO)."""
import re
import sys
from pathlib import Path

import clr  # schon beim Programmstart laden: Fenster und Regelung brauchen es gleichzeitig

# RAM wird hier bewusst nicht abgefragt: OpenRGB nutzt denselben Bus für die RAM-Beleuchtung.
NAMES = [(r"^CPU Fan", "CPU-Lüfter"), (r"^(Chassis|Case) Fan", "Gehäuselüfter"), (r"^System Fan", "Systemlüfter"),
         (r"^(AIO|Water) Pump", "Wasserpumpe"), (r"^Pump( Fan)?", "Pumpe"), (r"^Fan", "Lüfter"), (r"#", "")]


def german(name):
    for pattern, text in NAMES:
        name = re.sub(pattern, text, name)
    return name


def kind(name):
    """Pumpen und CPU-Lüfter dürfen nie ganz stehen bleiben."""
    if re.search(r"pump|aio|water", name, re.I):
        return "pumpe"
    return "radiator" if re.search(r"cpu|radiator", name, re.I) else "gehaeuse"


class Sensors:
    def __init__(self, folder):
        folder = Path(folder)
        if not (folder / "LibreHardwareMonitorLib.dll").exists():
            raise OSError("LibreHardwareMonitor fehlt")
        if str(folder) not in sys.path:
            sys.path.insert(0, str(folder))
        clr.AddReference("LibreHardwareMonitorLib")
        from LibreHardwareMonitor.Hardware import Computer
        self.computer = Computer()
        self.computer.IsCpuEnabled = self.computer.IsGpuEnabled = True
        self.computer.IsMotherboardEnabled = self.computer.IsControllerEnabled = True
        self.computer.Open()
        self.controls, self.tick = {}, False

    def _walk(self):
        for hw in self.computer.Hardware:
            hw.Update()
            yield hw
            for sub in hw.SubHardware:
                sub.Update()
                yield sub

    def read(self):
        cpu, gpu, fans = {}, [], []
        for hw in self._walk():
            art = str(hw.HardwareType)
            values = [(str(s.SensorType), str(s.Name), s) for s in hw.Sensors]
            if art == "Cpu":
                cpu.update({n: s.Value for t, n, s in values
                            if t == "Temperature" and "Distance" not in n and s.Value and 0 < s.Value < 125})
            elif art.startswith("Gpu"):
                gpu += [s.Value for t, n, s in values
                        if t == "Temperature" and n == "GPU Core" and s.Value and 0 < s.Value < 125]
            else:
                speed = {str(s.Identifier): s.Value for t, n, s in values if t == "Fan"}
                for t, n, s in values:
                    if t == "Control" and s.Control is not None:
                        key = str(s.Identifier)
                        self.controls[key] = s.Control
                        fans.append({"id": key, "titel": german(n), "art": kind(n), "leistung": s.Value,
                                     "rpm": speed.get(key.replace("/control/", "/fan/"))})
        best = next((v for n, v in cpu.items() if re.search(r"Tctl|Package", n)), max(cpu.values(), default=None))
        return {"cpu": best, "gpu": max(gpu, default=None), "luefter": fans}

    def set(self, key, percent):
        # Winziger Wechsel, damit der Wert auch nach dem Energiesparmodus neu geschrieben wird.
        self.tick = not self.tick
        self.controls[key].SetSoftware(min(100.0, percent + (0.01 if self.tick else 0.0)))

    def release(self, key):
        self.controls[key].SetDefault()

    def close(self):
        """Gibt alle Anschlüsse an das BIOS zurück. Beim normalen Beenden wird das nicht aufgerufen."""
        self.computer.Close()
