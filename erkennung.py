"""Hardware-Erkennung: Was steckt im PC, und was davon ist steuerbar?"""
import json
import os
import subprocess
from pathlib import Path

QUERY = r"""[Console]::OutputEncoding=[Text.Encoding]::UTF8
@{cpu=@(Get-CimInstance Win32_Processor | % Name)
board=@(Get-CimInstance Win32_BaseBoard | % { "$($_.Manufacturer) $($_.Product)" })
gpu=@(Get-CimInstance Win32_VideoController | ? PNPDeviceID -like 'PCI*' | % Name)
ram=@(Get-CimInstance Win32_PhysicalMemory | % { @{firma="$($_.Manufacturer)";teil="$($_.PartNumber)";gb=[math]::Round($_.Capacity/1GB);mhz=$_.ConfiguredClockSpeed} })
} | ConvertTo-Json -Depth 4 -Compress"""
RIVALS = {"l-connect": "L-Connect", "icue.exe": "iCUE", "fancontrol.exe": "FanControl",
          "signalrgb.exe": "SignalRGB", "nzxt cam.exe": "NZXT CAM"}


def inventory():
    """Einmalige Abfrage bei Windows, dauert etwa eine Sekunde."""
    r = subprocess.run(["powershell", "-NoProfile", "-Command", QUERY], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {}


def rivals():
    out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                         errors="replace", creationflags=subprocess.CREATE_NO_WINDOW).stdout.lower()
    return [name for key, name in RIVALS.items() if key in out]


def programs(base):
    pawn = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PawnIO" / "PawnIOLib.dll"
    found = {"OpenRGB (Beleuchtung)": any(Path(base).glob("OpenRGB*/**/OpenRGB.exe")),
             "LibreHardwareMonitor (Sensoren und Lüfter)": (Path(base) / "LHM" / "LibreHardwareMonitorLib.dll").exists(),
             "PawnIO (Treiber)": pawn.exists()}
    return [{"name": n, "ok": ok} for n, ok in found.items()]


def overview(inv, speed, lights):
    """Zeilen für die Oberfläche: Art, Name, Zusatz und was steuerbar ist."""
    rows = []

    def add(art, name, info="", *can):
        rows.append({"art": art, "name": " ".join(str(name).split()), "info": info, "kann": list(can)})

    def light(*groups):
        return ["Licht"] if any(lights.usable(g) for g in groups) else []

    for name in inv.get("cpu", []):
        add("Prozessor", name, "Temperatur lesbar" if speed.temps["cpu"] is not None else "Keine Temperatur")
    sticks = {}
    for r in inv.get("ram", []):
        firm = "" if r["firma"].strip().lower() in ("", "unknown") else r["firma"].strip() + " "
        key = (firm + r["teil"], r["gb"], r["mhz"])
        sticks[key] = sticks.get(key, 0) + 1
    for (name, gb, mhz), n in sticks.items():
        add("Arbeitsspeicher", f"{n} × {name}", f"je {gb} GB, {mhz} MHz", *light("ram"))
    for name in inv.get("board", []):
        add("Mainboard", name, "", *light("mainboard"))
    for name in inv.get("gpu", []):
        add("Grafikkarte", name, "", *(["Drehzahl"] if name == speed.card else []))
    for d in lights.of("grafikkarte"):
        add("Grafikkarte", d.name, "Beleuchtung", "Licht")
    for zone in speed.zones():
        if zone["id"] == "grafikkarte":
            continue
        add("Pumpe" if zone["art"] == "pumpe" else "Lüfter", zone["titel"], zone["ort"], "Drehzahl",
            *(light(zone["licht"]) if zone.get("licht") else []))
    for d in lights.others():
        add(lights.title(d), d.name, "", *(["Licht"] if d.led_count else []))
    if speed.free:
        add("Anschlüsse", ", ".join(speed.free), "Kein Lüfter mit Drehzahlsignal erkannt")
    return rows
