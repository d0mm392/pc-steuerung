"""Einmal anwenden: gespeicherte Werte setzen, Mainboard sichern, sauber enden (alles simuliert)."""
from mock import *
import importlib.machinery, importlib.util, json, tempfile
P = Path(__file__).resolve().parents[1]
l = importlib.machinery.SourceFileLoader("app", str(P / "led_steuerung.pyw"))
a = importlib.util.module_from_spec(importlib.util.spec_from_loader("app", l)); l.exec_module(a)
import hardware
befehle, gespeichert = [], []
class Kuehler(hardware.Cooler):
    def __init__(s): pass
    def close(s): pass
    def rpm(s): return 900, 2500
    def _send(s, *x): befehle.append(x)
class Hub:
    def rpm(s): return [0, 700, 0, 0]
    def set_channel(s, c, p): befehle.append(("hub", c, p))
    def close(s): pass
class Temp:
    def read(s): return 40
cfg = Path(tempfile.mkdtemp()) / "x.json"
cfg.write_text(json.dumps({"drehzahl": {"gehaeuse": {"modus": "fest", "fest": 0}, "pumpe": {"modus": "fest", "fest": 40}},
    "licht": {k: {"gesetzt": True, "farbe": "#ff0000"} for k in ("mainboard", "radiator", "tastatur")}}), "utf-8")
opt = dict(speed=dict(make_hub=Hub, make_cooler=Kuehler, make_gpu=Temp, make_cpu=Temp),
           lights=dict(port=16742, start_server=False, make_cooler=Kuehler, save_board=lambda: gespeichert.append(1)))
def lauf():
    befehle.clear(); log.clear(); t = time.time(); a.Api(cfg, **opt)._apply_once(); return time.time() - t
print("Dauer", round(lauf(), 1), "s")
assert befehle.count(("hub", 1, 0)) and (0x8A, 0, 40) in befehle and any(b[0] == 0x85 for b in befehle), befehle
assert not any(b[0] == 0x8A and b[2] > 40 for b in befehle), "Pumpe darf beim Beenden nicht hochdrehen"
assert {0, 2} <= {x[0] for x in log} and gespeichert == [1]
lauf(); assert gespeichert == [1], "unverändert wird nicht neu gespeichert"
print("Anwenden OK")
