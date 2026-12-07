from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
SVG = ROOT / "assets" / "thonmarabu_pos.svg"
ICO = ROOT / "assets" / "thonmarabu_pos.ico"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def main() -> None:
    renderer = QSvgRenderer(str(SVG))
    if not renderer.isValid():
        raise RuntimeError(f"Icon source is not valid SVG: {SVG}")
    images: list[tuple[int, bytes]] = []
    for size in SIZES:
        image = QImage(size, size, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
        if not image.save(str(ROOT / "assets" / f"thonmarabu-{size}.png"), "PNG"):
            raise RuntimeError(f"Could not render icon at {size}px")
        png_path = ROOT / "assets" / f"thonmarabu-{size}.png"
        png_data = png_path.read_bytes()
        png_path.unlink()
        images.append((size, png_data))

    directory_size = 6 + 16 * len(images)
    entries = bytearray()
    image_data = bytearray()
    offset = directory_size
    for size, png_data in images:
        dimension = 0 if size == 256 else size
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                dimension,
                dimension,
                0,
                0,
                1,
                32,
                len(png_data),
                offset,
            )
        )
        image_data.extend(png_data)
        offset += len(png_data)
    ICO.parent.mkdir(parents=True, exist_ok=True)
    ICO.write_bytes(struct.pack("<HHH", 0, 1, len(images)) + entries + image_data)
    print(f"Created {ICO}")


if __name__ == "__main__":
    main()
