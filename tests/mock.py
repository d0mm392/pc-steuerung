"""Simulierter OpenRGB-Server mit nachgebildeten Geräten."""
import socket, struct, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from openrgb_client import *

def mode(n, flags, nc=0): return Mode(n, 7, flags, 0, 4, 0, 4, nc, nc, 2, 4, 0, 2 if nc else 1, [(0,0,0)]*nc)
DEV = [
 [0, "ASRock X870E Taichi", [mode("Direct", 32), mode("Static", 32), mode("Breathing", 1|16|64, 1)], [["ARGB Header", 0, 120, 0], ["PCB", 5, 5, 5]]],
 [1, "Corsair Vengeance RGB DDR5", [mode("Direct", 32)], [["DRAM", 10, 10, 10]]],
 [5, "Akko 2.4G", [mode("Direct", 176), mode("Breathing", 49)], [["Keyboard", 1, 1, 1]]],
 [3, "Lian Li GA II Trinity", [mode("Direct", 32), mode("Meteor", 1|16|64, 4)], [["GAII Trinity", 2, 2, 2]]],
 [3, "Lian Li Uni Hub - SL Infinity", [mode("Custom", 32), mode("Runway", 1|16|64, 2)], [[f"Channel {i+1}", 0, 96, 0] for i in range(8)]],
]
log = []
def blob(d):
    b = struct.pack("<i", d[0]) + pack_str(d[1]) + b"".join(pack_str("x") for _ in range(5))
    b += struct.pack("<Hi", len(d[2]), 0) + b"".join(m.pack() for m in d[2]) + struct.pack("<H", len(d[3]))
    for z in d[3]: b += pack_str(z[0]) + struct.pack("<i3I", 1, *z[1:]) + struct.pack("<HH", 0, 0)
    n = sum(z[3] for z in d[3])
    b += struct.pack("<H", n) + b"".join(pack_str("L") + struct.pack("<I", 0) for _ in range(n)) + pack_colors([(0,0,0)]*n)
    return struct.pack("<I", len(b)+4) + b
def serve(c):
    def ex(n):
        b = b""
        while len(b) < n:
            p = c.recv(n-len(b))
            if not p: raise EOFError
            b += p
        return b
    def rep(d, p, x): c.sendall(b"ORGB" + struct.pack("<3I", d, p, len(x)) + x)
    try:
        while True:
            h = ex(16); d, p, n = struct.unpack("<3I", h[4:]); x = ex(n)
            if p == 40: rep(0, 40, struct.pack("<I", 6))
            elif p == 0: rep(0, 100, b""); rep(0, 0, struct.pack("<I", len(DEV)))
            elif p == 1: rep(d, 1, blob(DEV[d]))
            elif p == 1000: z, s = struct.unpack("<ii", x); DEV[d][3][z][3] = s
            else:
                if p in (1050, 1101): assert struct.unpack_from("<I", x)[0] == n, "data_size"
                (p >= 1000) and log.append((d, p, x))
    except (EOFError, OSError): pass
srv = socket.create_server(("127.0.0.1", 16742))
def acc():
    while True: threading.Thread(target=serve, args=(srv.accept()[0],), daemon=True).start()
threading.Thread(target=acc, daemon=True).start()

