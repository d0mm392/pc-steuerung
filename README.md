# PC-Steuerung

Beleuchtung und Drehzahlen in einem Programm, für Windows 10 und 11. Es erkennt selbst, was im PC steckt und was davon steuerbar ist.

- **Beleuchtung:** alles, was [OpenRGB](https://openrgb.org) unterstützt (RAM, Mainboard, Lüfter, Grafikkarte, Tastatur, Maus).
- **Drehzahl:** Lüfteranschlüsse am Mainboard über LibreHardwareMonitor, dazu Lian Li SL-Infinity Hub und Lian Li Galahad II Trinity per USB, und die Lüfterkurve von AMD-Grafikkarten (Overdrive 8). NVIDIA-Lüfter werden nicht verstellt.
- **Sicherheit:** Mainboard-Lüfter regelt das BIOS, bis man selbst etwas anderes wählt. Bei Hitze wird automatisch hochgeregelt.

Echt getestet ist das Programm bisher nur auf einem PC. Nutzung auf eigene Gefahr.

## Installieren
Unter „Releases“ die neueste `PC-Steuerung-Setup-x.y.z.exe` laden und starten.

## Neue Version veröffentlichen
1. Änderungen machen und die Nummer in `version.py` erhöhen.
2. Committen, dann `git tag v1.0.1` und `git push origin main v1.0.1`.
3. GitHub testet, baut das Setup und legt das Release an. Im Programm erscheint es über „Nach Updates suchen“.

Das Programm lädt Updates direkt aus den Releases und prüft ihre Prüfsumme.
Fehlersuche: `PC-Steuerung.exe --pruefen bericht.json` schreibt die erkannte Hardware in eine Datei.

## Aufbau
| Datei | Aufgabe |
|---|---|
| `led_steuerung.pyw` | Start, Fenster, Schnittstelle zur Oberfläche |
| `regelung.py` | Profile, Schutzfunktionen, Regelschleife |
| `hardware.py` | USB-Befehle für Lüfter und Pumpe, Temperaturen |
| `erkennung.py`, `sensoren.py` | Hardware-Erkennung, Temperaturen, Mainboard-Lüfter |
| `licht.py`, `openrgb_client.py` | Beleuchtung über OpenRGB |
| `updates.py`, `version.py` | Updates und Versionsnummer |
| `ui/` | Oberfläche |
| `bau/` | Fremdprogramme holen, Setup |

Aus dem Quelltext starten: `bau/holen.ps1` ausführen, `pip install pywebview pythonnet`, dann `led_steuerung.pyw`.
Einstellungen liegen in `%APPDATA%\PC-Steuerung`.
