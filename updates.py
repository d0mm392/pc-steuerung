"""Updates aus den öffentlichen GitHub-Releases, ohne Anmeldung."""
import hashlib
import json
import re
import shutil
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from version import REPO, VERSION


def number(text):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    if not m:
        raise ValueError(f"Unbekannte Versionsnummer: {text}")
    return tuple(map(int, m.groups()))


def fetch(url, timeout):
    request = urllib.request.Request(url, headers={"User-Agent": "PC-Steuerung"})
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as e:
        text = {404: "Keine Version gefunden.", 403: "GitHub ist gerade ausgelastet. Bitte später noch einmal versuchen."}
        raise RuntimeError(text.get(e.code, f"GitHub-Fehler {e.code}")) from e
    except OSError as e:
        raise RuntimeError("GitHub ist nicht erreichbar. Bitte Internetverbindung prüfen.") from e


def check():
    """Neueste Version als dict, oder None, wenn die installierte aktuell ist."""
    with fetch(f"https://api.github.com/repos/{REPO}/releases/latest", 30) as r:
        release = json.load(r)
    if number(release["tag_name"]) <= number(VERSION):
        return None
    asset = next((a for a in release["assets"] if a["name"].lower().endswith(".exe")), None)
    if not asset:
        raise RuntimeError("Die neue Version enthält keine Setup-Datei.")
    return {"tag": release["tag_name"], "name": Path(asset["name"]).name, "url": asset["browser_download_url"],
            "digest": asset.get("digest") or ""}


def download(update):
    if not update["url"].startswith(f"https://github.com/{REPO}/releases/download/"):
        raise RuntimeError("Unerwartete Download-Adresse. Update abgebrochen.")
    folder = Path(tempfile.mkdtemp(prefix="pc-steuerung-update-"))
    setup = folder / update["name"]
    with fetch(update["url"], 60) as r, setup.open("wb") as f:
        shutil.copyfileobj(r, f)
    if "sha256:" + hashlib.sha256(setup.read_bytes()).hexdigest() != update["digest"]:
        shutil.rmtree(folder, ignore_errors=True)
        raise RuntimeError("Prüfsumme der Setup-Datei stimmt nicht. Update abgebrochen.")
    return setup
