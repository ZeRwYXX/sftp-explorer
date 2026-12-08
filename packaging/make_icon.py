"""Génère packaging/app.ico à partir de l'icône dessinée dans sftpx/icons.py."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PyQt5.QtWidgets import QApplication  # noqa: E402
from sftpx.icons import app_pixmap  # noqa: E402

app = QApplication(sys.argv)
out = Path(__file__).resolve().parent / "app.ico"
if not app_pixmap(256).save(str(out), "ICO"):
    raise SystemExit("Échec de l'écriture de l'icône")
print(out)
