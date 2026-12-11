from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import uuid4

from app.core.config import settings


@dataclass(frozen=True, slots=True)
class PrinterSettings:
    printer_name: str = ""
    paper_width_mm: int = 80
    font_family: str = "Segoe UI"
    restaurant_name: str = "THONMARABU"
    restaurant_subtitle: str = "SUVIGAARA UNAVAGAM"
    restaurant_address: str = ""
    restaurant_phone: str = ""

    def __post_init__(self) -> None:
        if self.paper_width_mm not in {58, 80}:
            raise ValueError("Receipt paper width must be 58 mm or 80 mm.")
        for field_name, value, maximum in (
            ("printer name", self.printer_name, 256),
            ("font family", self.font_family, 128),
            ("restaurant name", self.restaurant_name, 120),
            ("restaurant subtitle", self.restaurant_subtitle, 160),
            ("restaurant address", self.restaurant_address, 500),
            ("restaurant phone", self.restaurant_phone, 80),
        ):
            if not isinstance(value, str) or len(value) > maximum:
                raise ValueError(f"Invalid {field_name} setting.")
        if not self.restaurant_name.strip():
            raise ValueError("Restaurant name cannot be blank.")


def printer_settings_path() -> Path:
    return settings.config_dir / "printer_settings.json"


def load_printer_settings(path: Path | None = None) -> PrinterSettings:
    source = path or printer_settings_path()
    if not source.exists():
        return PrinterSettings()
    try:
        contents = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(contents, dict):
            raise TypeError("Printer settings must be a JSON object.")
        return PrinterSettings(**contents)
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise ValueError(
            f"Printer settings could not be read from {source}. Open Settings and save valid printer options."
        ) from error


def save_printer_settings(value: PrinterSettings, path: Path | None = None) -> Path:
    destination = path or printer_settings_path()
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f"{destination.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(asdict(value), stream, ensure_ascii=False, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination
