import sys, os, json, ctypes
from pathlib import Path
from PyQt5.QtWidgets import QApplication, QMainWindow, QSystemTrayIcon, QMenu, QFileDialog
from PyQt5.QtCore import Qt, QObject, QTimer, QUrl, QFile, QIODevice, QByteArray, pyqtSignal, pyqtSlot
from PyQt5.QtGui import QColor
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWebEngineWidgets import QWebEngineView, QWebEngineScript, QWebEnginePage
from PyQt5.QtWebChannel import QWebChannel
from sftpx import APP_NAME, VERSION, store, core
from sftpx.manager import Manager
from sftpx.icons import app_icon

INSTANCE_KEY = "SFTPExplorer-instance-" + os.environ.get("USERNAME", "user")
EDGES = {"l": Qt.LeftEdge, "r": Qt.RightEdge, "t": Qt.TopEdge, "b": Qt.BottomEdge}


def ui_dir():
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "ui"


class Bridge(QObject):
    message = pyqtSignal(str, str)

    def __init__(self, win, manager):
        super().__init__()
        self._win = win; self._m = manager
        manager.push.connect(self.message)

    @pyqtSlot(str, str, result=str)
    def call(self, method, payload):
        try:
            fn = getattr(self, "api_" + method, None)
            if fn is None:
                raise ValueError(f"Méthode inconnue : {method}")
            return json.dumps({"ok": True, "data": fn(json.loads(payload or "{}"))}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    def api_getState(self, a): return self._m.state()
    def api_getLogs(self, a): return self._m.logs
    def api_clearLogs(self, a): self._m.clear_logs()

    def api_saveSession(self, a): return self._m.save_session(a)
    def api_deleteSession(self, a): self._m.delete_session(a["id"])
    def api_duplicateSession(self, a): return self._m.duplicate_session(a["id"])
    def api_connect(self, a): self._m.connect(a["id"])
    def api_disconnect(self, a): self._m.disconnect(a["id"])
    def api_connectAll(self, a): self._m.connect_all()
    def api_disconnectAll(self, a): self._m.disconnect_all()
    def api_testSession(self, a): self._m.test_session(a)
    def api_openDrive(self, a): self._m.open_drive(a["id"])

    def api_pickKeyFile(self, a):
        start = str(Path.home() / ".ssh") if (Path.home() / ".ssh").exists() else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self._win, "Choisir une clé privée SSH", start, "Tous les fichiers (*)")
        return path

    def api_pickFolder(self, a):
        """Choisit le dossier PARENT ; le point de montage est <parent>\\<nom de session> (WinFsp le crée)."""
        start = str(Path.home() / "SFTP") if (Path.home() / "SFTP").exists() else str(Path.home())
        parent = QFileDialog.getExistingDirectory(self._win, "Dossier dans lequel monter la session", start)
        if not parent:
            return ""
        name = core.default_folder(a.get("name") or "SFTP").split(os.sep)[-1]
        return str(Path(parent) / name)

    def api_setSettings(self, a): self._m.set_settings(a)
    def api_installDeps(self, a): self._m.install_deps()
    def api_recheckDeps(self, a): self._m._bg(self._m._check_deps)
    def api_migrateLegacy(self, a): self._m.migrate_legacy()
    def api_purgeAll(self, a): self._m.purge_all()
    def api_openDataDir(self, a): os.startfile(str(store.data_dir()))

    # Fenêtre sans bordure : contrôles pilotés depuis le HTML
    def api_winMinimize(self, a): self._win.showMinimized()
    def api_winToggleMax(self, a): self._win.toggle_max()
    def api_winClose(self, a): self._win.close()

    def api_winMove(self, a):
        h = self._win.windowHandle()
        if h: h.startSystemMove()

    def api_winResize(self, a):
        h = self._win.windowHandle()
        if not h or self._win.isMaximized():
            return
        edges = Qt.Edges()
        for c in a.get("edge", ""):
            edges |= EDGES[c]
        h.startSystemResize(edges)

    def api_quit(self, a): self._win.quit_app()


class Page(QWebEnginePage):
    def acceptNavigationRequest(self, url, nav_type, is_main):
        return url.isLocalFile()

    def javaScriptConsoleMessage(self, level, msg, line, src):
        if os.environ.get("SFTPX_DEBUG"):
            print(f"[js] {msg} ({line})", file=sys.stderr)


class MainWindow(QMainWindow):
    def __init__(self, manager):
        super().__init__()
        self._m = manager; self._quitting = False
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowSystemMenuHint |
                            Qt.WindowMinMaxButtonsHint)
        self.setMinimumSize(960, 620)
        self.resize(1200, 760)
        geo = manager.settings.get("geometry")
        if geo:
            self.restoreGeometry(QByteArray.fromHex(geo.encode()))
        else:
            scr = QApplication.primaryScreen().availableGeometry()
            self.move(scr.center() - self.rect().center())

        self._view = QWebEngineView()
        self._view.setContextMenuPolicy(Qt.NoContextMenu)
        page = Page(self._view); page.setBackgroundColor(QColor("#0b0a14"))
        self._view.setPage(page)
        self._inject_webchannel(page)
        self._channel = QWebChannel()
        self._bridge = Bridge(self, manager)
        self._channel.registerObject("bridge", self._bridge)
        page.setWebChannel(self._channel)
        self._view.load(QUrl.fromLocalFile(str(ui_dir() / "index.html")))
        self.setCentralWidget(self._view)

    def _inject_webchannel(self, page):
        f = QFile(":/qtwebchannel/qwebchannel.js"); f.open(QIODevice.ReadOnly)
        script = QWebEngineScript()
        script.setName("qwebchannel"); script.setSourceCode(bytes(f.readAll()).decode("utf-8"))
        script.setWorldId(QWebEngineScript.MainWorld)
        script.setInjectionPoint(QWebEngineScript.DocumentCreation)
        page.scripts().insert(script)

    def toggle_max(self):
        if self.isMaximized(): self.showNormal()
        else: self.showMaximized()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == e.WindowStateChange and hasattr(self, "_bridge"):
            self._bridge.message.emit("window", json.dumps({"maximized": self.isMaximized()}))

    def show_front(self):
        if self.isMinimized(): self.showNormal()
        self.show(); self.raise_(); self.activateWindow()

    def _save_geometry(self):
        self._m.settings["geometry"] = bytes(self.saveGeometry().toHex()).decode()
        store.save_settings(self._m.settings)

    def closeEvent(self, e):
        if self._quitting or not self._m.settings.get("closeToTray"):
            self._save_geometry(); e.accept()
            if not self._quitting: self.quit_app()
            return
        e.ignore(); self.hide()
        if not self._m.settings.get("trayHintShown"):
            self._m.settings["trayHintShown"] = True; store.save_settings(self._m.settings)
            self._m.notify.emit(APP_NAME, "L'application reste active dans la zone de notification.")

    def quit_app(self):
        self._quitting = True
        self._save_geometry()
        self._m.shutdown()
        QApplication.instance().quit()


class Tray(QSystemTrayIcon):
    def __init__(self, win, manager):
        super().__init__(app_icon())
        self._win = win; self._m = manager
        self._menu = QMenu(); self.setContextMenu(self._menu)
        self.activated.connect(lambda r: win.show_front() if r in (self.Trigger, self.DoubleClick) else None)
        manager.changed.connect(self.refresh)
        manager.notify.connect(self._notify)
        self.refresh()

    def _notify(self, title, msg):
        if self._m.settings.get("notifications"):
            self.showMessage(title, msg, app_icon(), 4000)

    def refresh(self):
        c = self._m.counts()
        self.setIcon(app_icon("warn" if c["trouble"] else "on" if c["mounted"] else None))
        self.setToolTip(f"{APP_NAME} — {c['mounted']} lecteur(s) connecté(s)")
        m = self._menu; m.clear()
        m.addAction(f"Ouvrir {APP_NAME}", self._win.show_front)
        m.addSeparator()
        for s in self._m.sessions:
            st = self._m._rt(s["id"])["status"]
            if st == "mounted":
                m.addAction(f"●  {s['name']}  ({self._m._rt(s['id'])['drive']}) — Déconnecter",
                            lambda sid=s["id"]: self._m.disconnect(sid))
            elif st in ("connecting", "retry"):
                m.addAction(f"◌  {s['name']} — Annuler", lambda sid=s["id"]: self._m.disconnect(sid))
            else:
                m.addAction(f"○  {s['name']} — Connecter", lambda sid=s["id"]: self._m.connect(sid))
        if self._m.sessions:
            m.addSeparator()
            m.addAction("Tout connecter", self._m.connect_all)
            m.addAction("Tout déconnecter", self._m.disconnect_all)
            m.addSeparator()
        m.addAction("Quitter", self._win.quit_app)


def already_running():
    sock = QLocalSocket(); sock.connectToServer(INSTANCE_KEY)
    if sock.waitForConnected(400):
        sock.write(b"show"); sock.waitForBytesWritten(400); sock.disconnectFromServer()
        return True
    return False


def main():
    startup = "--startup" in sys.argv
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SFTPExplorer.App")
    except Exception:
        pass
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME); app.setApplicationVersion(VERSION)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())

    if already_running(): return 0
    server = QLocalServer(); QLocalServer.removeServer(INSTANCE_KEY); server.listen(INSTANCE_KEY)

    manager = Manager(startup=startup)
    win = MainWindow(manager)
    tray = Tray(win, manager); tray.show()

    def on_second_instance():
        conn = server.nextPendingConnection()
        if conn: conn.close()
        win.show_front()
    server.newConnection.connect(on_second_instance)

    if not startup or not manager.settings.get("startMinimized"): win.show()
    manager.log(f"{APP_NAME} {VERSION} démarré" + (" avec Windows" if startup else ""), "info")
    delay = int(manager.settings.get("startupDelay") or 0) if startup else 1
    QTimer.singleShot(max(delay, 1) * 1000, manager.autoconnect)
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
