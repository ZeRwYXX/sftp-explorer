import os
import json
import base64
import ctypes
import uuid
from ctypes import wintypes
from pathlib import Path
from . import APP_NAME

LEGACY_SESSIONS_FILE = Path.home() / ".sftp_explorer_sessions.json"


def data_dir():
    d = os.environ.get("SFTPX_DATA_DIR")
    p = Path(d) if d else Path(os.environ.get("APPDATA", str(Path.home()))) / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def _read_json(path, default):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default
    return default


def _write_json(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(func, raw):
    buf = ctypes.create_string_buffer(raw, len(raw))
    src = _Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    if not func(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("DPAPI a échoué")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(out.pbData, ctypes.c_void_p))


def protect(text):
    if not text:
        return ""
    raw = _dpapi(ctypes.windll.crypt32.CryptProtectData, text.encode("utf-8"))
    return "dpapi:" + base64.b64encode(raw).decode("ascii")


def unprotect(value):
    if not value:
        return ""
    if not value.startswith("dpapi:"):
        return value
    try:
        raw = _dpapi(ctypes.windll.crypt32.CryptUnprotectData, base64.b64decode(value[6:]))
        return raw.decode("utf-8")
    except Exception:
        return ""


SESSION_DEFAULTS = {
    "name": "", "protocol": "sftp", "host": "", "port": "2022", "user": "", "pwd": "",
    "auth": "password", "keyFile": "", "drive": "P", "path": "/",
    "autoConnect": False, "autoReconnect": True,
    "cacheMode": "off", "readOnly": False,
    # network = lecteur réseau (\\server\…) · local = lecteur local (disque fixe) · folder = dossier local
    "mountType": "network", "folder": "",
}
CACHE_MODES = ("off", "minimal", "writes", "full")
MOUNT_TYPES = ("network", "local", "folder")
PROTOCOLS = ("sftp", "ftp", "ftps")


def new_id():
    return uuid.uuid4().hex[:12]


def normalize_session(s):
    out = dict(SESSION_DEFAULTS)
    out.update({k: v for k, v in s.items() if k in SESSION_DEFAULTS})
    out["id"] = s.get("id") or new_id()
    out["port"] = str(out["port"] or "22")
    out["drive"] = (str(out["drive"] or "P").strip().upper().rstrip(":") or "P")[:1]
    out["path"] = out["path"] or "/"
    if out["cacheMode"] not in CACHE_MODES:
        out["cacheMode"] = "off"
    if out["auth"] not in ("password", "key"):
        out["auth"] = "password"
    if out["protocol"] not in PROTOCOLS:
        out["protocol"] = "sftp"
    if out["protocol"] != "sftp":
        out["auth"] = "password"
    if out["mountType"] not in MOUNT_TYPES:
        out["mountType"] = "network"
    out["folder"] = str(out["folder"] or "").strip().strip('"')
    return out


def _sessions_file():
    return data_dir() / "sessions.json"


def _import_legacy():
    """Reprend les sessions de l'ancienne version (fichier laissé intact)."""
    old = _read_json(LEGACY_SESSIONS_FILE, {})
    out = []
    if isinstance(old, dict):
        for name, s in old.items():
            if not isinstance(s, dict):
                continue
            s = dict(s)
            s["name"] = name
            s["pwd"] = protect(s.get("pwd", ""))
            out.append(normalize_session(s))
    return out


def load_sessions():
    f = _sessions_file()
    if not f.exists():
        sessions = _import_legacy()
        if sessions:
            save_sessions(sessions)
        return sessions
    return [normalize_session(s) for s in _read_json(f, []) if isinstance(s, dict)]


def save_sessions(sessions):
    _write_json(_sessions_file(), sessions)


SETTINGS_DEFAULTS = {
    "startMinimized": True, "closeToTray": True, "disconnectOnQuit": True,
    "notifications": True, "openOnMount": False, "startupDelay": 5,
    "accent": "violet", "geometry": "", "trayHintShown": False,
}


def load_settings():
    out = dict(SETTINGS_DEFAULTS)
    data = _read_json(data_dir() / "settings.json", {})
    if isinstance(data, dict):
        out.update({k: v for k, v in data.items() if k in SETTINGS_DEFAULTS})
    return out


def save_settings(settings):
    _write_json(data_dir() / "settings.json", settings)


def load_mounts():
    data = _read_json(data_dir() / "mounts.json", {})
    return data if isinstance(data, dict) else {}


def save_mounts(mounts):
    _write_json(data_dir() / "mounts.json", mounts)
