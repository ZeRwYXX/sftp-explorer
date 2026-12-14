import sys, subprocess, shutil, time, os, re, socket, tempfile, ctypes
from pathlib import Path

NO_WINDOW = subprocess.CREATE_NO_WINDOW
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "SFTPExplorer"
LEGACY_RUN_PREFIX = "SFTPExplorer_"
REMOTE = "sx"

# --- Dépendances --------------------------------------------------------------
WINFSP_DIRS = [r"C:\Program Files (x86)\WinFsp\bin", r"C:\Program Files\WinFsp\bin"]


def winfsp_dir():
    for d in WINFSP_DIRS:
        if any(Path(d).glob("winfsp-*.dll")):
            return d
    return None


def winfsp_available():
    return bool(winfsp_dir())


def find_rclone():
    found = shutil.which("rclone")
    if found:
        return found
    lapp = os.environ.get("LOCALAPPDATA", "")
    if Path(r"C:\Program Files\rclone\rclone.exe").exists():
        return r"C:\Program Files\rclone\rclone.exe"
    pkg = Path(lapp) / "Microsoft" / "WinGet" / "Packages"
    if pkg.exists():
        for d in pkg.iterdir():
            if d.is_dir() and "rclone" in d.name.lower():
                for exe in d.rglob("rclone.exe"):
                    return str(exe)
    return None


def rclone_available():
    return bool(find_rclone())


def rclone_version():
    rc = find_rclone()
    if not rc:
        return ""
    try:
        r = subprocess.run([rc, "version"], capture_output=True, text=True,
                           timeout=10, creationflags=NO_WINDOW)
        return r.stdout.splitlines()[0].replace("rclone", "").strip()
    except Exception:
        return ""


def _winget(pkg):
    r = subprocess.run(["winget", "install", "--id", pkg, "-e",
                        "--accept-source-agreements", "--accept-package-agreements", "--silent"],
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    return r.returncode == 0 or "already installed" in r.stdout.lower()


def ensure_deps(cb=lambda m: None):
    if not winfsp_available(): cb("Installation de WinFsp…"); _winget("WinFsp.WinFsp"); time.sleep(3)
    if not rclone_available(): cb("Installation de Rclone…"); _winget("Rclone.Rclone")
    return winfsp_available() and rclone_available()


# --- Utilitaires --------------------------------------------------------------
def clean_host(h):
    h = (h or "").strip()
    for p in ("sftp://", "ftp://", "ssh://", "http://", "https://"):
        if h.startswith(p): h = h[len(p):]
    return h.rstrip("/")


def rclone_obscure(pwd):
    rc = find_rclone()
    if not rc:
        return None, "rclone introuvable."
    try:
        r = subprocess.run([rc, "obscure", pwd], capture_output=True, text=True,
                           creationflags=NO_WINDOW)
        return r.stdout.strip(), None
    except Exception as e: return None, str(e)


def check_drive(drive):
    d = drive.upper()
    try:
        if Path(f"{d}:\\").exists(): return True
    except Exception: pass
    try:
        r = subprocess.run(["net", "use"], capture_output=True, text=True, creationflags=NO_WINDOW)
        if f"{d}:" in r.stdout.upper(): return True
    except Exception: pass
    try:
        r = subprocess.run(["fsutil", "fsinfo", "drives"], capture_output=True, text=True,
                           creationflags=NO_WINDOW)
        if f"{d}:\\" in r.stdout.upper(): return True
    except Exception: return False
    return False


def used_drives():
    mask = ctypes.windll.kernel32.GetLogicalDrives()
    return [chr(65 + i) for i in range(26) if mask & (1 << i)]


# --- Cible du montage : lettre de lecteur ou dossier local ---------------------
FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def default_folder(name):
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name or "").strip(" .") or "SFTP"
    return str(Path.home() / "SFTP" / safe)


def mount_target(sess):
    """'P:' pour un lecteur, chemin absolu pour un montage dans un dossier."""
    if sess.get("mountType") == "folder":
        raw = sess.get("folder") or default_folder(sess.get("name"))
        return os.path.abspath(os.path.expandvars(os.path.expanduser(raw)))
    return (sess.get("drive") or "P").strip().upper().rstrip(":")[:1] + ":"


def is_folder_target(target):
    return not (len(target) == 2 and target[1] == ":")


def target_label(target):
    return f"Dossier {target}" if is_folder_target(target) else f"Lecteur {target}"


def _is_reparse(path):
    try: return bool(os.lstat(path).st_file_attributes & FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError: return False


def target_present(target):
    """Le montage est-il visible ? (lettre présente / dossier devenu point de montage)."""
    if not target:
        return False
    if is_folder_target(target):
        if not _is_reparse(target):
            return False
        try: return os.path.isdir(target)
        except OSError: return False
    return check_drive(target[0])


def _prepare_folder(target):
    """WinFsp crée lui-même le point de montage : le dossier ne doit pas exister."""
    p = Path(target)
    if len(p.parts) < 2:
        return "Choisissez un dossier, pas la racine d'un disque."
    try: p.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e: return f"Impossible de créer {p.parent} : {e}"
    if os.path.lexists(target):
        if target_present(target):
            return f"Le dossier {target} est déjà un montage actif."
        try:
            if _is_reparse(target) or (p.is_dir() and not any(p.iterdir())):
                os.rmdir(target)  # ancien point de montage ou dossier vide : on le libère
            else:
                return f"Le dossier {target} existe déjà et n'est pas vide."
        except Exception as e:
            return f"Impossible de libérer {target} : {e}"
    return None


def _cleanup_folder(target):
    """Retire le point de montage resté orphelin après l'arrêt de rclone."""
    for _ in range(10):
        if not os.path.lexists(target):
            return
        try:
            if _is_reparse(target) or (os.path.isdir(target) and not os.listdir(target)):
                os.rmdir(target)
            return
        except OSError:
            time.sleep(0.3)


def probe(host, port, timeout=6):
    """Test TCP + bannière SSH. Renvoie (ok, latence_ms, bannière_ou_erreur)."""
    t0 = time.perf_counter()
    try:
        with socket.create_connection((clean_host(host), int(port)), timeout=timeout) as sock:
            ms = int((time.perf_counter() - t0) * 1000)
            sock.settimeout(3)
            try: banner = sock.recv(128).decode("ascii", "replace").strip().splitlines()[0]
            except Exception: banner = ""
            return True, ms, banner
    except Exception as e:
        return False, 0, str(e)


# --- rclone -------------------------------------------------------------------
def _rclone_env(sess, pwd):
    """Configuration du remote passée par variables d'environnement (rien sur le disque)."""
    env = os.environ.copy()
    wf = winfsp_dir()
    if wf: env["PATH"] = wf + os.pathsep + env.get("PATH", "")
    proto = sess.get("protocol") or "sftp"
    conf = {"HOST": clean_host(sess.get("host", "")),
            "PORT": str(sess.get("port", "22")), "USER": sess.get("user", "")}
    if proto == "sftp":
        conf.update(TYPE="sftp", MD5SUM_COMMAND="none", SHA1SUM_COMMAND="none",
                    DISABLE_CONCURRENT_READS="true", SHELL_TYPE="none", SET_MODTIME="false")
    else:
        conf["TYPE"] = "ftp"
        if proto == "ftps":
            # 990 = TLS implicite, sinon TLS explicite
            conf["TLS" if conf["PORT"] == "990" else "EXPLICIT_TLS"] = "true"
    if proto == "sftp" and sess.get("auth") == "key" and sess.get("keyFile"):
        conf["KEY_FILE"] = sess["keyFile"]
        if pwd:
            obs, err = rclone_obscure(pwd)
            if err: return None, err
            conf["KEY_FILE_PASS"] = obs
    else:
        obs, err = rclone_obscure(pwd)
        if err: return None, err
        conf["PASS"] = obs
    for k, v in conf.items():
        env[f"RCLONE_CONFIG_{REMOTE.upper()}_{k}"] = v
    return env, None


def _empty_config():
    # Config vide : rclone n'écrit ni ne lit le rclone.conf de l'utilisateur
    cfg = Path(tempfile.gettempdir()) / "sftp_explorer_empty.conf"
    if not cfg.exists(): cfg.write_text("", encoding="utf-8")
    return str(cfg)


def _friendly(line):
    """Traduit une ligne d'erreur rclone en message lisible."""
    line = re.sub(r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d\s+(\w+\s*:\s*)?", "", line.strip())
    low = line.lower()
    if "unable to authenticate" in low or ("530" in low and "login" in low): return "Identifiants refusés par le serveur."
    if "tls" in low and ("handshake" in low or "not supported" in low or "auth" in low):
        return "Le serveur n'accepte pas FTPS (TLS) — essayez FTP ou SFTP."
    if "no such host" in low: return "Nom d'hôte introuvable."
    if "connection refused" in low or "actively refused" in low: return "Connexion refusée par le serveur."
    if "i/o timeout" in low or "timed out" in low: return "Le serveur ne répond pas (délai dépassé)."
    if "cannot find winfsp" in low or ("winfsp" in low and "not" in low): return "WinFsp est introuvable ou inutilisable."
    if "directory not found" in low or "no such file" in low: return "Chemin distant introuvable."
    return line


def _log_tail(log_p):
    try:
        lines = [l for l in log_p.read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
        errs = [l for l in lines if "ERROR" in l or "CRITICAL" in l or "Fatal" in l]
        return _friendly((errs or lines)[-1])[:300] if lines else ""
    except Exception: return ""


def do_mount(sess, pwd, cancel=None):
    """Monte la session (lecteur réseau, lecteur local ou dossier). Renvoie (ok, message, process)."""
    mtype = sess.get("mountType") or "network"
    target = mount_target(sess)
    if is_folder_target(target):
        if mtype != "folder": return False, f"Lettre invalide : '{target}'", None
    elif not target[0].isalpha():
        return False, f"Lettre invalide : '{target}'", None
    if not winfsp_available(): return False, "WinFsp n'est pas installé.", None
    rc = find_rclone()
    if not rc: return False, "rclone introuvable.", None
    if not clean_host(sess.get("host", "")): return False, "Adresse du serveur manquante.", None
    if is_folder_target(target):
        err = _prepare_folder(target)
        if err: return False, err, None
    elif check_drive(target[0]):
        return False, f"Le lecteur {target} est déjà utilisé.", None
    env, err = _rclone_env(sess, pwd)
    if err: return False, err, None
    tag = target[0] if not is_folder_target(target) else re.sub(r"\W+", "_", sess.get("name") or "dir")
    log_p = Path(tempfile.gettempdir()) / f"sftp_rclone_{tag}.log"
    cmd = [rc, "--config", _empty_config(), "mount", f"{REMOTE}:{sess.get('path') or '/'}", target,
           "--vfs-cache-mode", sess.get("cacheMode") or "off", "--no-modtime",
           "--volname", sess.get("name") or "SFTP", "--log-file", str(log_p), "--log-level", "INFO"]
    # Lecteur réseau : visible comme \\server\… ; certains outils (ex. Claude) refusent ces chemins.
    # Lecteur local et dossier : vus comme un disque / dossier local ordinaire.
    if mtype == "network": cmd.append("--network-mode")
    if sess.get("readOnly"): cmd.append("--read-only")
    try:
        if log_p.exists(): log_p.unlink()
    except Exception: pass
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                stdin=subprocess.DEVNULL, env=env, creationflags=NO_WINDOW)
    except Exception as e: return False, str(e), None
    for _ in range(60):
        time.sleep(0.5)
        if cancel is not None and cancel.is_set():
            kill_proc(proc); return False, "Annulé", None
        if proc.poll() is not None:
            return False, _log_tail(log_p) or f"rclone a quitté (code {proc.returncode})", None
        if target_present(target): return True, "", proc
    kill_proc(proc)
    if is_folder_target(target): _cleanup_folder(target)
    return False, _log_tail(log_p) or "Délai dépassé (30 s).", None


def test_auth(sess, pwd):
    """Vérifie les identifiants en listant le dossier distant."""
    rc = find_rclone()
    if not rc: return False, "rclone introuvable."
    env, err = _rclone_env(sess, pwd)
    if err: return False, err
    try:
        r = subprocess.run(
            [rc, "--config", _empty_config(), "lsf", f"{REMOTE}:{sess.get('path') or '/'}",
             "--max-depth", "1", "--contimeout", "8s", "--timeout", "12s",
             "--retries", "1", "--low-level-retries", "1"],
            capture_output=True, text=True, timeout=30, env=env, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired: return False, "Délai dépassé."
    except Exception as e: return False, str(e)
    if r.returncode == 0:
        n = len([l for l in r.stdout.splitlines() if l.strip()])
        return True, f"{n} élément(s) dans le dossier distant"
    lines = [l for l in r.stderr.splitlines() if l.strip()]
    return False, _friendly(lines[-1])[:300] if lines else f"code {r.returncode}"


def kill_proc(proc):
    try:
        proc.terminate()
        try: proc.wait(timeout=5)
        except Exception: proc.kill()
    except Exception: pass


def normalize_target(t):
    """Compatibilité : les anciennes versions stockaient la lettre seule ('P')."""
    t = (t or "").strip()
    return t.upper() + ":" if len(t) == 1 and t.isalpha() else t


def do_unmount(target, proc=None):
    target = normalize_target(target)
    if proc: kill_proc(proc)
    if is_folder_target(target):
        _cleanup_folder(target)
        return
    try:
        subprocess.run(["net", "use", target, "/delete", "/yes"],
                       capture_output=True, creationflags=NO_WINDOW)
    except Exception: pass


class PidProc:
    """Process rclone lancé par une exécution précédente de l'application."""
    def __init__(self, pid): self.pid = pid; self.returncode = None

    def poll(self):
        h = ctypes.windll.kernel32.OpenProcess(0x100000, False, self.pid)  # SYNCHRONIZE
        if not h: self.returncode = 1; return 1
        try:
            if ctypes.windll.kernel32.WaitForSingleObject(h, 0) == 0:
                self.returncode = 1; return 1
            return None
        finally: ctypes.windll.kernel32.CloseHandle(h)

    def terminate(self):
        subprocess.run(["taskkill", "/PID", str(self.pid), "/F"],
                       capture_output=True, creationflags=NO_WINDOW)
    kill = terminate

    def wait(self, timeout=None):
        end = time.time() + (timeout or 5)
        while time.time() < end and self.poll() is None:
            time.sleep(0.2)


def adopt(pid, target):
    """Retrouve un montage encore actif (pid rclone vivant + lecteur / dossier présent)."""
    try:
        r = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"],
                           capture_output=True, text=True, creationflags=NO_WINDOW)
        if "rclone" not in r.stdout.lower(): return None
    except Exception: return None
    return PidProc(int(pid)) if target_present(normalize_target(target)) else None


def purge_all_mounts(procs=()):
    for p in procs: kill_proc(p)
    subprocess.run(["taskkill", "/F", "/IM", "rclone.exe"], capture_output=True, creationflags=NO_WINDOW)
    time.sleep(0.8)
    subprocess.run(["net", "use", "*", "/delete", "/yes"], capture_output=True, creationflags=NO_WINDOW)
    ps = r"""
$mp2='HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\MountPoints2'
Get-ChildItem $mp2 -EA SilentlyContinue|Where-Object{$_.PSChildName -like '##*' -or ($_.PSChildName.Length -eq 1 -and $_.PSChildName -match '[D-Z]')}|ForEach-Object{Remove-Item $_.PSPath -Recurse -Force -EA SilentlyContinue}
Remove-Item 'HKCU:\Network\*' -Recurse -Force -EA SilentlyContinue
"""
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                   capture_output=True, creationflags=NO_WINDOW)
    try:
        ctypes.windll.shell32.SHChangeNotify(0x80, 0, None, None)        # SHCNE_DRIVEREMOVED
        ctypes.windll.shell32.SHChangeNotify(0x8000000, 0, None, None)   # SHCNE_ASSOCCHANGED
    except Exception: pass
    try:
        subprocess.run(["taskkill", "/F", "/IM", "explorer.exe"], capture_output=True, creationflags=NO_WINDOW)
        time.sleep(1.5)
        subprocess.Popen(["explorer.exe"], creationflags=NO_WINDOW)
    except Exception: pass


# --- Démarrage automatique ----------------------------------------------------
def launch_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --startup'
    pyw = Path(sys.executable).with_name("pythonw.exe")
    exe = pyw if pyw.exists() else Path(sys.executable)
    main = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{exe}" "{main}" --startup'


def is_app_autostart():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_VALUE)
        return True
    except Exception: return False


def set_app_autostart(enable):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enable:
                winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, launch_command())
            else:
                try: winreg.DeleteValue(k, RUN_VALUE)
                except FileNotFoundError: pass
        return True, ""
    except Exception as e: return False, str(e)


def legacy_autostart_names():
    """Entrées d'auto-démarrage créées par l'ancienne version (un .bat par session)."""
    import winreg
    out = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            i = 0
            while True:
                try: name = winreg.EnumValue(k, i)[0]
                except OSError: break
                if name.startswith(LEGACY_RUN_PREFIX): out.append(name[len(LEGACY_RUN_PREFIX):])
                i += 1
    except Exception: pass
    return out


def remove_legacy_autostart(name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, LEGACY_RUN_PREFIX + name)
    except Exception: pass
    safe = "".join(c if c.isalnum() else "_" for c in name)
    for ext in (".bat", ".conf"):
        try: (Path(tempfile.gettempdir()) / f"sftp_autostart_{safe}{ext}").unlink()
        except Exception: pass
