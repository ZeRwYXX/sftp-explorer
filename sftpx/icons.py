from PyQt5.QtCore import Qt, QRectF, QPointF
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen, QIcon, QPixmap, QLinearGradient


def app_pixmap(size=256, status=None):
    """Icône de l'application. status : None | 'on' | 'warn' (pastille d'état)."""
    pm = QPixmap(size, size); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    k = size / 64.0
    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0, QColor("#6d28d9")); grad.setColorAt(1, QColor("#c084fc"))
    body = QPainterPath(); body.addRoundedRect(QRectF(4 * k, 4 * k, 56 * k, 56 * k), 15 * k, 15 * k)
    p.fillPath(body, grad)

    pen = QPen(QColor("#ffffff"), 5 * k, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    for x, up in ((24, True), (40, False)):
        y0, y1 = (44, 20) if up else (20, 44)
        d = 7 if up else -7
        p.drawLine(QPointF(x * k, y0 * k), QPointF(x * k, y1 * k))
        p.drawLine(QPointF(x * k, y1 * k), QPointF((x - 7) * k, (y1 + d) * k))
        p.drawLine(QPointF(x * k, y1 * k), QPointF((x + 7) * k, (y1 + d) * k))
    if status:
        p.setPen(QPen(QColor("#0e0c1a"), 3 * k))
        p.setBrush(QColor("#22c55e" if status == "on" else "#f59e0b"))
        p.drawEllipse(QPointF(51 * k, 51 * k), 10 * k, 10 * k)
    p.end()
    return pm


def app_icon(status=None):
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 256):
        icon.addPixmap(app_pixmap(s, status))
    return icon
