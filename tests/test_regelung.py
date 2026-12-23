import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import regelung as r, hardware as h, time
T=r.target
assert T("pumpe","fest",0,50,50)==30 and T("radiator","fest",0,50,50)==0 and T("gehaeuse","fest",0,50,50)==0
assert T("radiator","fest",0,80,50)==50 and T("gehaeuse","fest",0,50,80)==50 and T("radiator","fest",0,None,50)==20
class Dev:
    def __init__(s): s.f=[]
    def feature(s,d): s.f.append(d)
    def write(s,d): s.f.append(d)
hb=h.FanHub.__new__(h.FanHub); hb.dev=Dev(); hb.set_channel(1,0); assert hb.dev.f[-1]==[0xE0,0x21,0,1]
hb.set_channel(1,5); assert hb.dev.f[-1][3]==10
cl=h.Cooler.__new__(h.Cooler); cl.dev=Dev(); cl.set_pump(0); assert cl.dev.f[-1][6:8]==bytes([0,30])
assert T("pumpe","fest",60,95,50)==100 and T("gehaeuse","fest",30,50,95)==100 and T("radiator","fest",30,50,50,True)==100
assert T("radiator","leise",0,None,50)==75 and T("pumpe","leise",0,None,50)==90
assert T("radiator","ausgeglichen",0,50,None)==48 and T("gehaeuse","leise",0,45,80)==75
for m in r.CURVES:
    v=[T(z,m,0,t,t) for z in r.ZONES for t in range(20,110)]; assert min(v)>=20 and max(v)==100
    for z in r.ZONES: w=[T(z,m,0,t,t) for t in range(20,110)]; assert w==sorted(w),(m,z)
assert h.CpuTemp.decode(int((55.5+49)/.125)<<21|0x80000)==55.5 and h.CpuTemp.decode(0) is None
class Hub:
    def __init__(s): s.log=[]; s.fail=False
    def rpm(s):
        if s.fail: raise OSError("weg")
        return [0,900,0,0]
    def set_channel(s,c,p): s.log.append((c,p))
    def close(s): pass
class Cool(Hub):
    p=2800
    def rpm(s): return (1200,s.p)
    def set_pump(s,p): s.log.append(("p",p))
    def set_fan(s,p): s.log.append(("f",p))
class Temp:
    v=50
    def read(s): return s.v
hub,co,cpu,gpu=Hub(),Cool(),Temp(),Temp()
s=r.SpeedControl({}, ".", lambda:hub, lambda:co, lambda:gpu, lambda:cpu)
s.step(); assert ("p",63) in co.log and (1,48) in hub.log and s.active=={1}, (co.log,hub.log)
n=len(co.log); s.step(); assert len(co.log)==n
cpu.v=95; s.step(); assert co.log[-2:]==[("p",100),("f",100)]
cpu.v=50; s.step(); assert s.duty["radiator"]>85
co.p=200; s.step(); s.step(); assert s.duty=={"pumpe":100,"radiator":100,"gehaeuse":100} and "Pumpe" in s.warnings()[0]
co.p=2800; hub.fail=True; s.step(); assert "hub" in s.errors
hub.fail=False; s.retry.clear(); s.step(); s.step(); assert "hub" not in s.errors and hub.log[-1][0]==3
s.set("pumpe","fest",60); s.smooth.clear(); s.step(); assert s.duty["pumpe"]==60
s.set("gehaeuse","fest",0); s.step(); s.close()
assert ("p",60) in co.log[-2:] and hub.log[-1]==(3,0), "Beenden behält die Einstellung"
print("Regelung OK")
import updates as u
assert u.number("v1.10.0") > u.number("1.9.9") and u.number(u.VERSION)
print("Version OK")
KEY, CPUF = "/lpc/x/control/0", "/lpc/x/control/1"
class Sens:
    def __init__(s): s.log=[]
    def read(s): return {"cpu":50,"gpu":60,"luefter":[dict(id=KEY,titel="Lüfter 1",art="gehaeuse",rpm=700,leistung=30),dict(id=CPUF,titel="CPU-Lüfter 1",art="radiator",rpm=800,leistung=30),dict(id="/lpc/x/control/2",titel="Lüfter 3",art="gehaeuse",rpm=0,leistung=30)]}
    def set(s,k,p): s.log.append((k,p))
    def release(s,k): s.log.append((k,"bios"))
def neu(modes, held=None):
    x=Sens(); return x, r.SpeedControl(modes,".",r.off,r.off,r.off,r.off,make_sensors=lambda:x,held=held)
x,s=neu({}); s.step(); assert s.temps=={"cpu":50,"gpu":60} and not x.log, "ohne Auswahl wird nichts verstellt"
assert [z["id"] for z in s.zones()]==[KEY,CPUF] and s.free==["Lüfter 3"] and not s.warnings()
s.close(); assert not x.log
x,s=neu({}); s.step(); s.set(CPUF,"fest",0); s.set(KEY,"fest",0); s.step(); assert (CPUF,30) in x.log and (KEY,0) in x.log
s.set(KEY,"bios",0); s.step(); assert x.log[-1]==(KEY,"bios") and s.memory()["anschluesse"]==[CPUF]
s.set(KEY,"leise",0); s.step(); s.close(); assert (KEY,"bios")==x.log[-1] or (KEY,"bios") in x.log[-2:]; assert (CPUF,30) in x.log[-2:]
m=s.memory(); assert m["anschluesse"]==[CPUF]
x,s=neu({CPUF:{"modus":"fest","fest":40}}, m); s.step(); s.set(CPUF,"bios",0); s.step(); assert x.log[-1]==(CPUF,r.HOLD), "alter BIOS-Wert unbekannt: sicher weiterlaufen"
x,s=neu({}, {"start":-1,"anschluesse":[CPUF]}); assert not s.held
print("Mainboard OK")
class Karte:
    name, speeds = "AMD Radeon RX 9070 XT", (15,100)
    def __init__(s): s.log=[]
    def read(s): return 1700,49
    def set_curve(s,p,stop): s.log.append((p,stop))
    def release(s): s.log.append("treiber")
    def close(s): pass
def karte(modes, held=None):
    x=Karte(); return x, r.SpeedControl(modes,".",r.off,r.off,r.off,r.off,make_gpu_fan=lambda:x,held=held)
for m in (*r.GPU_CURVES,"fest"):
    for f in (0,15,60,100):
        p,_=r.gpu_curve(m,f); assert len(p)==5 and p==sorted(p) and [q[1] for q in p]==sorted(q[1] for q in p) and p[-1][1]==100 and p[-1][0]<=100,(m,f)
x,s=karte({}); s.step(); assert not x.log and s.zones()[0]["id"]==r.GPU, "ohne Auswahl unberührt"
s.set(r.GPU,"leise",50); s.step(); s.step(); assert x.log==[(r.GPU_CURVES["leise"],True)] and not s.warnings()
s.close(); assert len(x.log)==1 and s.memory()["anschluesse"]==[r.GPU], "Kurve bleibt nach dem Beenden"
x,s=karte({r.GPU:{"modus":"bios","fest":50}}, s.memory()); s.step(); s.step(); assert x.log==["treiber"] and not s.memory()["anschluesse"]
print("Grafikkarte OK")
