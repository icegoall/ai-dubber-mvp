"""Create the AI Dubber Studio PNG and multi-resolution Windows icon."""
from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen


ICON_SIZES = (16, 32, 48, 64, 128, 256)
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _draw_master_icon() -> QImage:
    image = QImage(256, 256, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

    badge = QPainterPath()
    badge.addRoundedRect(QRectF(7, 7, 242, 242), 58, 58)
    background = QLinearGradient(23, 20, 235, 240)
    background.setColorAt(0.0, QColor("#303B50"))
    background.setColorAt(1.0, QColor("#111827"))
    painter.fillPath(badge, background)
    painter.setPen(QPen(QColor("#53627D"), 3))
    painter.drawPath(badge)

    # A soft diagonal ribbon puts the indigo-to-cyan studio accent behind the waveform.
    ribbon = QPainterPath()
    ribbon.moveTo(28, 185)
    ribbon.cubicTo(83, 209, 153, 206, 226, 160)
    accent = QLinearGradient(30, 205, 221, 151)
    accent.setColorAt(0.0, QColor("#6258E8"))
    accent.setColorAt(1.0, QColor("#32D5E8"))
    painter.setPen(QPen(accent, 13, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.drawPath(ribbon)

    # Seven varied bars read as both a waveform and a voice track.
    bar_gradient = QLinearGradient(46, 0, 168, 0)
    bar_gradient.setColorAt(0.0, QColor("#8580FF"))
    bar_gradient.setColorAt(1.0, QColor("#47E2EA"))
    painter.setPen(QPen(bar_gradient, 11, Qt.SolidLine, Qt.RoundCap))
    heights = (34, 57, 82, 52, 99, 67, 41)
    for x, height in zip((51, 68, 85, 102, 119, 136, 153), heights):
        painter.drawLine(x, 128 - height // 2, x, 128 + height // 2)

    # The play badge marks the result as a dubbing/video studio.
    circle = QPainterPath()
    circle.addEllipse(QRectF(157, 86, 82, 82))
    play_gradient = QLinearGradient(164, 91, 232, 165)
    play_gradient.setColorAt(0.0, QColor("#655DEB"))
    play_gradient.setColorAt(1.0, QColor("#23BFD9"))
    painter.fillPath(circle, play_gradient)
    painter.setPen(QPen(QColor("#C4F8FF"), 2))
    painter.drawPath(circle)
    triangle = QPainterPath()
    triangle.moveTo(190, 108)
    triangle.lineTo(190, 146)
    triangle.lineTo(221, 127)
    triangle.closeSubpath()
    painter.fillPath(triangle, QColor("#FFFFFF"))

    painter.end()
    return image


def _png_bytes(image: QImage) -> bytes:
    buffer_data = QByteArray()
    buffer = QBuffer(buffer_data)
    if not buffer.open(QIODevice.WriteOnly):
        raise OSError("Could not open in-memory PNG buffer")
    if not image.save(buffer, "PNG"):
        buffer.close()
        raise OSError("Qt could not encode the icon image as PNG")
    buffer.close()
    return bytes(buffer_data)


def generate_app_icons(assets_dir: Path | None = None) -> tuple[Path, Path]:
    """Write a 256px PNG and a six-image PNG-compressed Windows ICO."""
    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication([])

    output_dir = Path(assets_dir) if assets_dir is not None else PROJECT_ROOT / "assets"
    output_dir.mkdir(parents=True, exist_ok=True)
    png_path = output_dir / "icon.png"
    ico_path = output_dir / "icon.ico"

    master = _draw_master_icon()
    images: list[tuple[int, bytes]] = []
    for size in ICON_SIZES:
        if size == 256:
            image = master
        else:
            image = master.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        images.append((size, _png_bytes(image)))
    if not master.save(str(png_path), "PNG"):
        raise OSError(f"Could not save PNG icon to {png_path}")

    header = struct.pack("<HHH", 0, 1, len(images))
    directory_size = 6 + 16 * len(images)
    entries = bytearray()
    payloads = bytearray()
    offset = directory_size
    for size, payload in images:
        dimension = 0 if size == 256 else size
        entries.extend(struct.pack(
            "<BBBBHHII",
            dimension, dimension, 0, 0, 1, 32, len(payload), offset,
        ))
        payloads.extend(payload)
        offset += len(payload)
    ico_path.write_bytes(header + entries + payloads)
    return ico_path, png_path


if __name__ == "__main__":
    ico, png = generate_app_icons()
    print(f"Generated {ico}")
    print(f"Generated {png}")
