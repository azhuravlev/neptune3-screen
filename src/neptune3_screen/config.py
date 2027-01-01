"""Конфиг сервиса `neptune3-screen-service.conf` (INI): избранные макросы, Moonraker, позиции, винты.

Ошибка в значении пишется в лог с номером строки и заменяется значением по
умолчанию; позиция с ошибкой пропускается. Сервис работает и без файла.
"""

import configparser
import logging
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_CONFIG = Path("~/printer_data/config/neptune3-screen-service.conf").expanduser()
POSITION_PREFIX = "position "
# Иконки макросов в прошивке: имя в favorite_macros -> номер картинки (плитка #282E38)
# (порядок — как в firmware/tools/macro-icons.sh)
ICON_NAMES = ("load", "unload", "park", "clean", "purge", "home", "level", "light")
ICON_NAMES += ("fan", "heat", "cool", "filament", "nozzle", "play", "stop", "star")
MACRO_ICONS: dict[str, int] = {name: 268 + i for i, name in enumerate(ICON_NAMES)}


@dataclass
class Config:
    favorite_macros: list[str] | None = None  # None — первые макросы без `_`
    macro_icons: dict[str, int] = field(default_factory=dict)  # макрос -> картинка
    moonraker: str = "http://127.0.0.1:7125"
    positions: dict[str, dict[str, float]] = field(default_factory=dict)
    screws_ok_minutes: float = 5.0
    screws_warn_minutes: float = 15.0


def line_of(text: str, section: str, option: str | None = None) -> int:
    """Номер строки секции или параметра в ней; 0, если не нашли."""
    in_section = False
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line.startswith("["):
            in_section = line.strip("[]").strip() == section
            if in_section and option is None:
                return number
        elif (
            in_section
            and option
            and line.split(":", 1)[0].split("=", 1)[0].strip() == option
        ):
            return number
    return 0


def load_config(path: Path = DEFAULT_CONFIG) -> Config:
    config = Config()
    try:
        text = path.read_text()
    except FileNotFoundError:
        return config
    except OSError as e:
        log.error("cannot read %s: %s", path, e)
        return config
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(text, source=str(path))
    except configparser.Error as e:
        log.error("%s: %s; using defaults", path, e)
        return config

    def number(section: str, option: str, default: float) -> float:
        try:
            return parser.getfloat(section, option, fallback=default)
        except ValueError:
            value = parser.get(section, option)
            log.error(
                "%s:%d [%s] %s: not a number %r",
                path,
                line_of(text, section, option),
                section,
                option,
                value,
            )
            raise

    if parser.has_section("screen"):
        macros = parser.get("screen", "favorite_macros", fallback=None)
        if macros is not None:
            config.favorite_macros = []
            for item in filter(None, (m.strip() for m in macros.split(","))):
                name, _, icon = (part.strip() for part in item.partition(":"))
                config.favorite_macros.append(name)
                if icon in MACRO_ICONS:
                    config.macro_icons[name] = MACRO_ICONS[icon]
                elif icon:
                    log.warning(
                        "%s:%d [screen] favorite_macros: unknown icon %r for %s",
                        path,
                        line_of(text, "screen", "favorite_macros"),
                        icon,
                        name,
                    )
        config.moonraker = parser.get("screen", "moonraker", fallback=config.moonraker)
    for section in parser.sections():
        if not section.startswith(POSITION_PREFIX):
            continue
        name = section[len(POSITION_PREFIX) :].strip()
        axes = {}
        try:
            for axis in "xyz":
                if parser.has_option(section, axis):
                    axes[axis] = number(section, axis, 0.0)
        except ValueError:
            continue  # позиция с ошибкой не показывается
        if axes:
            config.positions[name] = axes
        else:
            log.error("%s:%d [%s]: no x, y or z", path, line_of(text, section), section)
    if parser.has_section("screws"):
        for option, attr in (
            ("ok_minutes", "screws_ok_minutes"),
            ("warn_minutes", "screws_warn_minutes"),
        ):
            try:
                setattr(config, attr, number("screws", option, getattr(config, attr)))
            except ValueError:
                pass  # остаётся значение по умолчанию
    return config
