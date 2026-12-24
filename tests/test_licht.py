from mock import *
import licht, hardware
radiator, gespeichert = [], []
class Kuehler(hardware.Cooler):
    def __init__(s): pass
    def close(s): pass
    def _send(s, *a): radiator.append(a)

L=licht.Lights({"ram":{"gesetzt":True,"farbe":"#00ff00"}},[0,3,0,0],".",port=16742,start_server=False,make_cooler=Kuehler,save_board=lambda:gespeichert.append(1)); L.start()
def warte(f):
    e=time.time()+12
    while not f():
        assert time.time()<e, (L.status, log[-3:]); time.sleep(.05)
warte(lambda:L.connected); warte(lambda:any(l[0]==1 for l in log)); time.sleep(.3)
assert {l[0] for l in log}=={1}, "nur gespeicherte Lichter beim Start"
assert [z[3] for z in DEV[4][3]]==[0,0,48,48,0,0,0,0]
log.clear(); L.set("tastatur",{"farbe":"#ff0000","helligkeit":50}); warte(lambda:len(log)>=2); d,p,x=log[0]
assert (d,p)==(2,1101); r=Reader(x[8:]); r.text(); v=r.get("i11I"); assert v[9]==2 and v[11]==1; assert log[1][2][6:]==b"\xff\0\0\0"
log.clear()
for k in licht.GROUPS: L.set(k,{"an":False})
time.sleep(1+licht.RAM_PAUSE); assert {l[0] for l in log}=={0,1,2,3,4} and radiator and all(not any(l[2][6:]) for l in log if l[1]==1050)
log.clear(); L.set("pumpe",{"an":True,"effekt":"Meteor","farbe":"#0040ff","helligkeit":100}); time.sleep(.4)
r=Reader(log[-1][2][8:]); assert r.text()=="Meteor"; r.get("i11I"); assert r.colors()==[(0,64,255)]*4
L.set_fans([1,3,0,0]); time.sleep(.6); assert [z[3] for z in DEV[4][3]][:4]==[16,16,48,48]
def sende(key, **v):
    log.clear(); L.set(key, {"an": True, **v}); time.sleep(.4)
    r = Reader(next(x for d, p, x in log if p == 1101)[8:]); return r.text(), r.get("i11I")
assert sende("mainboard", effekt="Eine Farbe")[0] == "Static"
assert sende("tastatur", effekt="Breathing", tempo=100)[1][8] == 0 and sende("tastatur", tempo=0)[1][8] == 4
assert sende("pumpe", effekt="Meteor", tempo=100)[1][8] == 4
assert not L.assume_fans({1}); L.fans, L.fans_set = [0]*4, False; assert L.assume_fans({1}) and L.fans == [0, 3, 0, 0]
time.sleep(.5); log.clear(); L.set("luefter", {"an": True, "effekt": "Runway", "helligkeit": 0}); time.sleep(.4)
assert not any(next(x for d, p, x in log if p == 1050)[6:]), "Helligkeit 0 muss aus sein"
L.set("luefter", {"helligkeit": 100}); time.sleep(.3); log.clear(); L.set_fans([0, 0, 0, 0]); time.sleep(.6)
assert any(p == 1050 and len(x) > 6 and not any(x[6:]) for d, p, x in log) and DEV[4][3][2][3] == 0
assert not L.assume_fans({1}), "eine bewusste 0 bleibt"
def rad(**v): L.set("radiator", {"an": True, **v}); time.sleep(.3); return radiator[-1]
assert rad(effekt="Eine Farbe", farbe="#a000ff", helligkeit=100, tempo=50) == (0x85, 3, 4, 2, *[160, 0, 255]*4, 0, 0, 0, 0, 24)
assert rad(helligkeit=0)[17] == 1 and rad(helligkeit=100, an=False)[17] == 1
assert rad(effekt="Meteor", helligkeit=50, tempo=100)[1:4] == (6, 2, 4)
assert L.state()["radiator"]["gefunden"] and L.connected
assert L.state()["tastatur"]["gefunden"]; L.set("mainboard", {"an": True, "farbe": "#112233"}); L.finish(5); assert gespeichert == [1]
L.finish(5); assert gespeichert == [1], "ohne Änderung nicht erneut speichern"
L.set("mainboard", {"farbe": "#445566"}); L.finish(5); assert gespeichert == [1, 1] and L.board_saved["farbe"] == "#445566"
t=time.monotonic(); L._send("ram"); L.close(); assert time.monotonic()-t>=licht.SETTLE, "OpenRGB braucht Zeit zum Schreiben"
import openrgb_client as oc
class Fang(oc.Client):
    def __init__(self): self.log=[]
    def send(self,*a): self.log.append(a)
puls=oc.Mode("Color Pulse",1,oc.HAS_MODE_COLOR,0,0,0,0,2,2,0,0,0,2,[(9,9,9),(9,9,9)])
Fang().set_mode(oc.Device(0,1,"RAM",[puls]),"Color Pulse",(0,208,255),50,100)
assert puls.colors==[(0,208,255),(0,0,0)], "zwei gleiche Farben wären ein stehendes Licht"
ddr=lambda *namen: oc.Device(0,1,"Corsair Vengeance RGB DDR5",[oc.Mode(n,0,0,0,0,0,0,0,0,0,0,0,0,[]) for n in namen])
R=licht.Lights({"ram":{"gesetzt":True,"effekt":"Color Pulse"}},[],".",start_server=False); zeiten=[]
class Merker:
    def set_mode(self,d,effekt,*a): zeiten.append((time.monotonic(),effekt))
R.client=Merker(); R.devices=[ddr("Direct","Custom"),ddr("Direct","Custom")]
assert not R.ram_stuck(); R._send("ram"); R.lights["ram"]["effekt"]="Rainbow"; R._send("ram")
assert [e for _,e in zeiten]==["Color Pulse"]*2+["Rainbow"]*2
assert zeiten[1][0]-zeiten[0][0]>=licht.STICK_PAUSE-.02 and zeiten[2][0]-zeiten[1][0]>=licht.RAM_PAUSE-.02, "RAM braucht Pausen"
R.devices=[ddr("Custom")]; assert R.ram_stuck()
print("Licht OK")
