import json, os, time, threading, datetime
from PyQt5.QtCore import QObject, QTimer, pyqtSignal
from . import core, store, VERSION

RETRY_DELAYS = [5, 10, 20, 30, 60]
MAX_ATTEMPTS = 10
MAX_LOGS = 600


class Manager(QObject):
    """État de l'application : sessions, montages, reconnexion, journal."""
    push = pyqtSignal(str, str)
    notify = pyqtSignal(str, str)
    changed = pyqtSignal()
    _invoke = pyqtSignal(object)

    def __init__(self, startup=False):
        super().__init__()
        self.startup = startup
        self.sessions = store.load_sessions()
        self.settings = store.load_settings()
        self.rt = {}
        self.logs = []
        self.deps = {"rclone": core.find_rclone() or "", "rcloneVersion": "",
                     "winfsp": core.winfsp_available(), "installing": False, "message": ""}
        self._invoke.connect(lambda fn: fn())
        self._adopt_previous()
        self._timer = QTimer(self); self._timer.timeout.connect(self._health)
        self._timer.start(4000)
        self._bg(self._check_deps)

    # --- threads ---------------------------------------------------------
    def _bg(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def _main(self, fn):
        self._invoke.emit(fn)

    def _find(self, sid):
        return next((s for s in self.sessions if s["id"] == sid), None)

    def _rt(self, sid):
        return self.rt.setdefault(sid, {"status": "idle", "drive": "", "since": 0, "error": "",
                                        "attempt": 0, "proc": None, "token": 0, "cancel": None,
                                        "latency": 0, "retryAt": 0})

    # --- journal ---------------------------------------------------------
    def log(self, msg, level="info", session=""):
        entry = {"ts": time.time(), "level": level, "msg": msg, "session": session}
        self.logs.append(entry)
        del self.logs[:-MAX_LOGS]
        self.push.emit("log", json.dumps(entry, ensure_ascii=False))
        try:
            f = store.data_dir() / "activity.log"
            if f.exists() and f.stat().st_size > 1_000_000:
                os.replace(f, f.with_suffix(".old.log"))
            stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            with f.open("a", encoding="utf-8") as fh:
                fh.write(f"{stamp} [{level.upper():4}] {('«' + session + '» ') if session else ''}{msg}\n")
        except Exception:
            pass

    # --- montages persistants -------------------------------------------
    def _persist_mounts(self):
        store.save_mounts({sid: {"drive": r["drive"], "pid": r["proc"].pid}
                           for sid, r in self.rt.items()
                           if r["status"] == "mounted" and r["proc"] is not None})

    def _adopt_previous(self):
        for sid, m in store.load_mounts().items():
            s = self._find(sid)
            if not s or not isinstance(m, dict):
                continue
            target = core.normalize_target(m.get("drive", ""))
            proc = core.adopt(m.get("pid", 0), target)
            if not proc:
                continue
            r = self._rt(sid)
            r.update(status="mounted", drive=target, since=time.time(), proc=proc)
            self.log(f"{core.target_label(target)} toujours monté — repris", "ok", s["name"])
        self._persist_mounts()

    # --- état pour l'UI ----------------------------------------------------
    def state(self):
        sessions = []
        for s in self.sessions:
            r = self._rt(s["id"])
            pub = {k: v for k, v in s.items() if k != "pwd"}
            pub.update(target=core.mount_target(s), hasPwd=bool(s.get("pwd")), status=r["status"], mountedDrive=r["drive"],
                       since=r["since"], error=r["error"], attempt=r["attempt"],
                       latency=r["latency"], retryAt=r["retryAt"])
            sessions.append(pub)
        settings = {k: v for k, v in self.settings.items() if k != "geometry"}
        settings["launchAtStartup"] = core.is_app_autostart()
        return {"app": {"version": VERSION, "dataDir": str(store.data_dir())},
                "deps": self.deps, "settings": settings, "sessions": sessions,
                "usedDrives": core.used_drives(), "legacyAutostart": core.legacy_autostart_names(),
                "now": time.time()}

    def emit_state(self):
        self.push.emit("state", json.dumps(self.state(), ensure_ascii=False))
        self.changed.emit()

    def counts(self):
        st = [self._rt(s["id"])["status"] for s in self.sessions]
        return {"mounted": st.count("mounted"),
                "trouble": sum(st.count(x) for x in ("dead", "retry", "error")),
                "busy": st.count("connecting")}

    # --- dépendances -------------------------------------------------------
    def _check_deps(self):
        rc = core.find_rclone() or ""
        ver = core.rclone_version() if rc else ""
        wf = core.winfsp_available()

        def done():
            self.deps.update(rclone=rc, rcloneVersion=ver, winfsp=wf)
            self.emit_state()
            if self.startup and (not rc or not wf):
                self.install_deps()
        self._main(done)

    def install_deps(self):
        if self.deps["installing"]:
            return
        self.deps.update(installing=True, message="Vérification…")
        self.emit_state()

        def work():
            def progress(m):
                self._main(lambda: (self.deps.update(message=m), self.log(m, "info"), self.emit_state()))
            ok = core.ensure_deps(progress)

            def done():
                self.deps.update(installing=False, message="")
                self.log("Dépendances prêtes" if ok else
                         "Installation incomplète — installez WinFsp et rclone manuellement",
                         "ok" if ok else "err")
                self._bg(self._check_deps)
            self._main(done)
        self._bg(work)

    # --- sessions ----------------------------------------------------------
    def save_session(self, data):
        name = (data.get("name") or "").strip()
        if not name:
            raise ValueError("Le nom de la session est obligatoire.")
        sid = data.get("id")
        if any(s["name"].lower() == name.lower() and s["id"] != sid for s in self.sessions):
            raise ValueError(f"Une session «{name}» existe déjà.")
        port = str(data.get("port") or "").strip()
        if not (port.isdigit() and 0 < int(port) < 65536):
            raise ValueError("Le port doit être un nombre entre 1 et 65535.")
        cur = self._find(sid) if sid else None
        merged = dict(cur or {})
        for k in store.SESSION_DEFAULTS:
            if k != "pwd" and k in data:
                merged[k] = data[k]
        merged["name"] = name
        merged["host"] = core.clean_host(merged.get("host", ""))
        merged["user"] = (merged.get("user") or "").strip()
        if data.get("pwd"):
            merged["pwd"] = store.protect(data["pwd"])
        elif data.get("clearPwd"):
            merged["pwd"] = ""
        merged = store.normalize_session(merged)
        target = core.mount_target(merged)
        if core.is_folder_target(target):
            if any(core.mount_target(x).lower() == target.lower() and x["id"] != merged["id"] for x in self.sessions):
                raise ValueError(f"Une autre session est déjà montée dans {target}.")
        if cur:
            self.sessions[self.sessions.index(cur)] = merged
        else:
            self.sessions.append(merged)
        store.save_sessions(self.sessions)
        mounted = self._rt(merged["id"])["status"] == "mounted"
        self.log("Session enregistrée" + (" — reconnectez pour appliquer" if mounted else ""),
                 "ok", name)
        self.emit_state()
        return merged["id"]

    def delete_session(self, sid):
        s = self._find(sid)
        if not s:
            return
        self.disconnect(sid, quiet=True)
        self.sessions.remove(s); self.rt.pop(sid, None)
        store.save_sessions(self.sessions)
        self.log("Session supprimée", "warn", s["name"])
        self.emit_state()

    def duplicate_session(self, sid):
        s = self._find(sid)
        if not s:
            return
        copy = dict(s); copy["id"] = store.new_id(); copy["autoConnect"] = False
        copy["folder"] = ""  # dossier par défaut basé sur le nouveau nom (pas deux montages au même endroit)
        names = {x["name"].lower() for x in self.sessions}
        base = s["name"] + " (copie)"; name = base; i = 2
        while name.lower() in names:
            name = f"{base} {i}"; i += 1
        copy["name"] = name
        free = [d for d in "PQRSTUVWXYZ"
                if d not in core.used_drives() and d not in {x["drive"] for x in self.sessions}]
        if free:
            copy["drive"] = free[0]
        self.sessions.append(copy); store.save_sessions(self.sessions)
        self.log(f"Session dupliquée depuis «{s['name']}»", "info", name)
        self.emit_state()
        return copy["id"]

    # --- connexion ---------------------------------------------------------
    def connect(self, sid, auto=False):
        s = self._find(sid)
        if not s:
            return
        r = self._rt(sid)
        if r["status"] in ("connecting", "mounted"):
            return
        if not auto:
            r["attempt"] = 0
        r["token"] += 1; token = r["token"]
        cancel = threading.Event()
        r.update(status="connecting", error="", cancel=cancel, retryAt=0)
        host = core.clean_host(s["host"])
        self.log(f"Connexion {s['user']}@{host}:{s['port']} → {core.mount_target(s)} …", "info", s["name"])
        self.emit_state()
        sess = dict(s); pwd = store.unprotect(s.get("pwd", ""))

        def work():
            ok, ms, info = core.probe(host, s["port"])
            if not ok:
                res = (False, f"Serveur injoignable : {info}", None)
            else:
                res = core.do_mount(sess, pwd, cancel)
            self._main(lambda: self._mount_done(sid, token, auto, ms if ok else 0, *res))
        self._bg(work)

    def _mount_done(self, sid, token, auto, latency, ok, msg, proc):
        s = self._find(sid); r = self.rt.get(sid)
        if not s or not r or r["token"] != token:
            # Résultat périmé (annulé / supprimé entre-temps)
            if proc: self._bg(lambda: core.kill_proc(proc))
            return
        if ok:
            target = core.mount_target(s)
            r.update(status="mounted", drive=target, since=time.time(), proc=proc,
                     attempt=0, error="", latency=latency)
            self._persist_mounts()
            self.log(f"{core.target_label(target)} monté ({latency} ms)", "ok", s["name"])
            self.notify.emit(s["name"], f"Connecté — {core.target_label(target).lower()}")
            if self.settings.get("openOnMount") and not auto:
                self.open_drive(sid)
        else:
            first = (msg or "Erreur inconnue").strip().splitlines()[-1][:240]
            r.update(status="error", error=first, proc=None, drive="")
            self.log(f"Échec : {first}", "err", s["name"])
            if auto and r["attempt"] < MAX_ATTEMPTS:
                self._schedule_retry(sid)
            elif auto:
                self.notify.emit(s["name"], "Reconnexion abandonnée après plusieurs échecs")
        self.emit_state()

    def _schedule_retry(self, sid):
        s = self._find(sid); r = self._rt(sid)
        delay = RETRY_DELAYS[min(r["attempt"], len(RETRY_DELAYS) - 1)]
        r["attempt"] += 1
        r["token"] += 1; token = r["token"]
        r.update(status="retry", retryAt=time.time() + delay)
        self.log(f"Nouvelle tentative dans {delay} s ({r['attempt']}/{MAX_ATTEMPTS})", "warn", s["name"])

        def fire():
            if sid in self.rt and self.rt[sid]["token"] == token and self.rt[sid]["status"] == "retry":
                self.rt[sid]["status"] = "idle"
                self.connect(sid, auto=True)
        QTimer.singleShot(delay * 1000, fire)

    def disconnect(self, sid, quiet=False):
        s = self._find(sid); r = self.rt.get(sid)
        if not s or not r or r["status"] == "idle":
            return
        r["token"] += 1
        if r["cancel"]:
            r["cancel"].set()
        was, drive, proc = r["status"], r["drive"] or core.mount_target(s), r["proc"]
        r.update(status="idle", drive="", since=0, proc=None, error="", attempt=0, retryAt=0)
        if was in ("mounted", "dead"):
            self._bg(lambda: core.do_unmount(drive, proc))
            self._persist_mounts()
            if not quiet:
                self.log(f"{core.target_label(drive)} démonté", "warn", s["name"])
        elif not quiet:
            self.log("Connexion annulée", "warn", s["name"])
        self.emit_state()

    def connect_all(self):
        for s in self.sessions:
            if self._rt(s["id"])["status"] in ("idle", "error", "dead"):
                self.connect(s["id"])

    def disconnect_all(self):
        for s in list(self.sessions): self.disconnect(s["id"])

    def autoconnect(self):
        todo = [s for s in self.sessions
                if s.get("autoConnect") and self._rt(s["id"])["status"] == "idle"]
        if not todo:
            return
        if not self.deps["winfsp"] or not core.find_rclone():
            self.log("Connexion automatique impossible : dépendances manquantes", "err")
            return
        self.log(f"Connexion automatique de {len(todo)} session(s)", "info")
        for s in todo: self.connect(s["id"], auto=True)

    def _health(self):
        # Détecte les processus rclone morts
        dirty = False
        for s in self.sessions:
            r = self._rt(s["id"])
            if r["status"] != "mounted" or r["proc"] is None or r["proc"].poll() is None:
                continue
            drive = r["drive"]
            r.update(status="dead", proc=None, error="Connexion perdue", since=0)
            self.log(f"{core.target_label(drive)} : connexion perdue", "err", s["name"])
            self.notify.emit(s["name"], f"Connexion perdue — {core.target_label(drive).lower()}")
            self._bg(lambda d=drive: core.do_unmount(d))
            if s.get("autoReconnect"):
                self._schedule_retry(s["id"])
            dirty = True
        if dirty:
            self._persist_mounts(); self.emit_state()

    def test_session(self, data):
        """Test asynchrone : joignabilité + identifiants. Résultat via l'événement « test »."""
        cur = self._find(data.get("id")) or {}
        sess = store.normalize_session({**cur, **{k: v for k, v in data.items() if k != "pwd"}})
        pwd = data.get("pwd") or store.unprotect(cur.get("pwd", ""))

        def work():
            ok, ms, info = core.probe(sess["host"], sess["port"])
            if not ok:
                out = {"ok": False, "step": "network", "message": f"Serveur injoignable : {info}"}
            elif sess["protocol"] == "sftp" and not info.startswith("SSH-"):
                out = {"ok": False, "step": "network", "latency": ms,
                       "message": "Le port répond mais ce n'est pas un serveur SSH/SFTP." +
                       (" Ce port semble être du FTP : choisissez le protocole FTP."
                        if info.startswith("220") else "")}
            elif sess["protocol"] != "sftp" and info.startswith("SSH-"):
                out = {"ok": False, "step": "network", "latency": ms,
                       "message": "Ce port est un serveur SSH : choisissez le protocole SFTP."}
            else:
                good, detail = core.test_auth(sess, pwd)
                out = {"ok": good, "step": "auth", "latency": ms, "banner": info,
                       "message": detail}
            self._main(lambda: self.push.emit("test", json.dumps(out, ensure_ascii=False)))
        self._bg(work)

    def open_drive(self, sid):
        r = self.rt.get(sid)
        try:
            if r and r["status"] == "mounted":
                t = r["drive"]
                os.startfile(t if core.is_folder_target(t) else t + "\\")
        except Exception as e:
            self.log(f"Ouverture impossible : {e}", "err")

    # --- réglages ----------------------------------------------------------
    def set_settings(self, patch):
        if "launchAtStartup" in patch:
            on = bool(patch["launchAtStartup"])
            ok, err = core.set_app_autostart(on)
            if ok:
                self.log("Lancement au démarrage de Windows " + ("activé" if on else "désactivé"),
                         "ok" if on else "warn")
            else:
                self.log(f"Erreur démarrage Windows : {err}", "err")
        for k, v in patch.items():
            if k in store.SETTINGS_DEFAULTS:
                self.settings[k] = v
        store.save_settings(self.settings)
        self.emit_state()

    def migrate_legacy(self):
        names = core.legacy_autostart_names()
        for n in names:
            core.remove_legacy_autostart(n)
            s = next((x for x in self.sessions if x["name"] == n), None)
            if s:
                s["autoConnect"] = True
        store.save_sessions(self.sessions)
        core.set_app_autostart(True)
        self.log(f"{len(names)} ancien(s) auto-démarrage(s) migré(s)", "ok")
        self.emit_state()

    def purge_all(self):
        procs = [r["proc"] for r in self.rt.values() if r["proc"] is not None]
        folders = [r["drive"] for r in self.rt.values() if r["drive"] and core.is_folder_target(r["drive"])]
        for r in self.rt.values():
            r["token"] += 1
            if r["cancel"]:
                r["cancel"].set()
            r.update(status="idle", drive="", since=0, proc=None, error="", attempt=0, retryAt=0)
        store.save_mounts({})
        self.log("Purge des lecteurs réseau en cours…", "warn")
        self.emit_state()

        def work():
            core.purge_all_mounts(procs)
            for f in folders: core.do_unmount(f)
            self._main(lambda: (self.log("Tous les lecteurs réseau ont été supprimés", "warn"),
                                self.emit_state()))
        self._bg(work)

    def clear_logs(self):
        self.logs.clear()

    def shutdown(self):
        self._timer.stop()
        if not self.settings.get("disconnectOnQuit"):
            # Laisse les lecteurs montés : ils seront repris au prochain lancement
            self._persist_mounts()
            return
        for s in self.sessions:
            r = self._rt(s["id"])
            r["token"] += 1
            if r["cancel"]:
                r["cancel"].set()
            if r["status"] == "mounted":
                core.do_unmount(r["drive"], r["proc"])
        store.save_mounts({})
