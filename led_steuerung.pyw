"""PC-Steuerung: Beleuchtung und Drehzahlen ohne L-Connect."""
import ctypes
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import webview

from licht import GROUPS, Lights
from hardware import GpuFan
from regelung import BIOS, CURVES, GPU, SpeedControl
from sensoren import Sensors
from version import VERSION
import erkennung
import updates

FROZEN = getattr(sys, "frozen", False)
HERE = Path(__file__).resolve().parent  # Oberfläche
BASE = Path(sys.executable).parent if FROZEN else HERE  # OpenRGB und PawnIO
CONFIG = Path(os.environ["APPDATA"]) / "PC-Steuerung" / "einstellungen.json"
TASK = "PC-Steuerung"


def is_admin():
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


class Api:
    """Von der Oberfläche aufrufbare Funktionen."""

    def __init__(self, config=CONFIG, **options):
        self._config = config
        try:
            saved = json.loads(config.read_text("utf-8"))
        except OSError:
            saved = {}
        except ValueError:  # beschädigt: aufheben statt überschreiben
            saved = {}
            config.replace(config.with_suffix(".defekt"))
        self._speed = SpeedControl(saved.get("drehzahl", {}), BASE / "PawnIO",
                                   known=saved.get("usb_geraete", []), held=saved.get("verstellt"),
                                   **options.get("speed", {"make_sensors": lambda: Sensors(BASE / "LHM"),
                                                           "make_gpu_fan": GpuFan}))
        self._lights = Lights(saved.get("licht", {}), saved.get("luefter_anzahl"), BASE,
                              board_saved=saved.get("mainboard_gespeichert"),
                              fans_set=saved.get("luefter_gesetzt", False),
                              **options.get("lights", {}))
        self._lock = threading.Lock()
        self._folded = bool(saved.get("eingeklappt"))
        self._rivals, self._inventory, self._saved_memory = [], None, None
        self._programs = erkennung.programs(BASE)
        self._window = self._setup = None
        self._stop = threading.Event()

    def _start(self):
        self._speed.start()
        self._lights.start()
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        while not self._stop.is_set():
            self._rivals = erkennung.rivals()
            if self._inventory is None:
                self._inventory = erkennung.inventory()
            memory = (self._speed.memory(), sorted(self._speed.known))
            if self._lights.assume_fans(self._speed.active) or memory != self._saved_memory:
                self._save()
            self._stop.wait(15 if self._speed.active else 3)

    def _save(self):
        with self._lock:
            self._saved_memory = (self._speed.memory(), sorted(self._speed.known))
            data = {"eingeklappt": self._folded, "usb_geraete": self._saved_memory[1], "verstellt": self._saved_memory[0], "drehzahl": self._speed.modes, "licht": self._lights.lights,
                    "luefter_anzahl": self._lights.fans, "luefter_gesetzt": self._lights.fans_set,
                    "mainboard_gespeichert": self._lights.board_saved}
            self._config.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._config.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(json.dumps(data, indent=2, ensure_ascii=False))
                f.flush()
                os.fsync(f.fileno())  # sonst kann die Datei nach einem Absturz leer sein
            tmp.replace(self._config)

    def _close(self, timeout=8):
        self._stop.set()
        self._speed.close()
        self._lights.finish(timeout)
        self._save()
        self._lights.close()

    def _apply_once(self):
        """Nach dem Hochfahren: gespeicherte Werte einmal setzen und wieder beenden."""
        self._speed.step()
        self._lights.start()
        self._close(60)

    def state(self):
        s, light = self._speed, self._lights
        warnings = s.warnings()
        for name in self._rivals:
            warnings.insert(0, f"{name} läuft noch und kann diese Einstellungen überschreiben. Bitte beenden.")
        if light.ram_stuck():
            warnings.append("Der RAM meldet nur eingeschränkten Betrieb. Falls sein Licht nicht reagiert: PC herunterfahren, "
                            "eine Minute vom Strom trennen und neu starten.")
        missing = [p["name"] for p in self._programs if not p["ok"]]
        if missing:
            warnings.append("Es fehlt: " + ", ".join(missing) + ". Bitte das Setup noch einmal ausführen.")
        return {
            "temps": s.temps, "warnungen": warnings,
            "drehzahl": {z["id"]: {**s.mode(z["id"]), **z, "soll": s.duty.get(z["id"])} for z in s.zones()},
            "hardware": erkennung.overview(self._inventory or {}, s, light), "programme": self._programs,
            "eingeklappt": self._folded, "hub": "hub" in s.known, "anschluesse": [i + 1 for i in sorted(s.active)],
            "licht": light.state(), "luefter_anzahl": light.fans,
            "verbunden": light.connected, "status": light.status}

    def set_speed(self, zone, mode, fixed):
        board = zone in self._speed.board or zone == GPU
        if (zone in self._speed.modes or board) and (mode in CURVES or mode == "fest" or (board and mode == BIOS)):
            self._speed.set(zone, mode, fixed)
            self._save()

    def set_light(self, key, values):
        for k in (GROUPS if key == "alle" else [key]):
            if key != "alle" or self._lights.usable(k) or self._lights.lights[k]["gesetzt"]:
                self._lights.set(k, values)
        self._save()

    def set_folded(self, closed):
        self._folded = bool(closed)
        self._save()

    def set_fans(self, fans):
        self._lights.set_fans(fans)
        self._save()

    def connect(self):
        self._inventory = None
        self._programs = erkennung.programs(BASE)
        self._lights.connect()

    def version(self):
        return VERSION

    def check_update(self):
        try:
            found = updates.check()
        except Exception as e:
            return {"fehler": str(e)}
        return {"neu": found["tag"].lstrip("v")} if found else {"aktuell": True}

    def install_update(self):
        """Setup laden und prüfen; gestartet wird es erst nach dem sauberen Beenden."""
        try:
            found = updates.check()
            if not found:
                return {"aktuell": True}
            self._setup = updates.download(found)
        except Exception as e:
            return {"fehler": str(e)}
        threading.Timer(0.5, self._window.destroy).start()
        return {"startet": True}

    def autostart(self):
        r = subprocess.run(["schtasks", "/query", "/tn", TASK], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        return r.returncode == 0

    def set_autostart(self, on):
        """Geplante Aufgabe bei Anmeldung, mit Adminrechten und ohne Nachfrage."""
        if on:
            q = lambda text: "'" + str(text).replace("'", "''") + "'"
            args = "--anwenden"
            if not FROZEN:
                args = f'"{Path(__file__).resolve()}" ' + args
            script = (
                f"$a = New-ScheduledTaskAction -Execute {q(sys.executable)} "
                f"-Argument {q(args)}; "
                "$u = [Security.Principal.WindowsIdentity]::GetCurrent().Name; "
                "$t = New-ScheduledTaskTrigger -AtLogOn -User $u; "
                "$p = New-ScheduledTaskPrincipal -UserId $u -RunLevel Highest -LogonType Interactive; "
                # Ohne diese Angaben beendet Windows die Aufgabe nach 72 Stunden.
                "$s = New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -AllowStartIfOnBatteries "
                "-DontStopIfGoingOnBatteries; "
                f"Register-ScheduledTask -Force -TaskName {q(TASK)} -Action $a -Trigger $t -Principal $p -Settings $s")
            cmd = ["powershell", "-NoProfile", "-Command", script]
        else:
            cmd = ["schtasks", "/delete", "/f", "/tn", TASK]
        subprocess.run(cmd, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return self.autostart()


def report(path):
    """Prüflauf ohne Fenster: schreibt die erkannte Hardware in eine Datei."""
    out = {"version": VERSION, "ok": False, "programme": erkennung.programs(BASE)}
    try:
        out["hardware"] = erkennung.inventory()
        out["sensoren"] = Sensors(BASE / "LHM").read()
        out["ok"] = True
    except Exception as e:
        out["fehler"] = repr(e)
    Path(path).write_text(json.dumps(out, indent=2, ensure_ascii=False), "utf-8")


def main():
    if "--pruefen" in sys.argv[:-1]:
        return report(sys.argv[-1])
    if not FROZEN and not is_admin() and "--ohne-admin" not in sys.argv:
        args = subprocess.list2cmdline([str(Path(__file__).resolve()), *sys.argv[1:]])
        if ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, args, str(HERE), 1) > 32:
            return
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    mutex = k32.CreateMutexW(None, False, "PC-Steuerung-Einzelinstanz")
    if ctypes.get_last_error() in (5, 183):  # läuft schon
        ctypes.windll.user32.MessageBoxW(None, "Die PC-Steuerung läuft bereits.", TASK, 0x40)
        return
    api = Api()
    if {"--anwenden", "--minimiert"} & set(sys.argv):  # --minimiert: Autostart älterer Versionen
        api._apply_once()
        k32.CloseHandle(mutex)
        return
    api._window = webview.create_window(TASK, str(HERE / "ui" / "index.html"), js_api=api, width=1040, height=900,
                          min_size=(760, 560))
    api._start()
    try:
        webview.start()
    finally:
        api._close()
        k32.CloseHandle(mutex)
    if api._setup:
        subprocess.Popen([str(api._setup), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NEUSTART=1"])


if __name__ == "__main__":
    main()
