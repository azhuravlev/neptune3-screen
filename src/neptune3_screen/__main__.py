import argparse
import asyncio
import base64
import logging
from pathlib import Path

from .config import DEFAULT_CONFIG, load_config
from .klippy import KlippyClient, KlippyError
from .moonraker import Moonraker
from .protocol import Console, FrameParser, encode
from .screen import DEFAULT_PRESETS, GcodeDone, Screen

log = logging.getLogger("neptune3_screen")

PRESET_NAMES = ("PLA", "ABS", "PETG", "TPU", "LEVEL")


def subscribe_objects(screen: Screen) -> dict[str, list[str]]:
    return {
        "webhooks": ["state", "state_message"],
        # info: current_layer/total_layer, если слайсер шлёт SET_PRINT_STATS_INFO
        "print_stats": ["state", "filename", "print_duration", "info"],
        "virtual_sdcard": ["progress", "file_position"],
        "display_status": ["message"],  # M117
        "exclude_object": ["objects", "excluded_objects", "current_object"],
        "bed_mesh": [
            "profile_name",
            "profiles",
            "mesh_min",
            "mesh_max",
            "mesh_matrix",
            "probed_matrix",
        ],
        "screws_tilt_adjust": ["error", "results"],
        "manual_probe": ["is_active", "z_position"],
        "configfile": ["warnings"],
        "extruder": ["temperature", "target"],
        "heater_bed": ["temperature", "target"],
        "fan": ["speed"],
        "gcode_move": [
            "speed_factor",
            "extrude_factor",
            "gcode_position",
            "homing_origin",
        ],
        "toolhead": ["position", "axis_minimum", "axis_maximum", "homed_axes"],
        screen.light: ["color_data"],
        screen.sensor: ["filament_detected", "enabled"],
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="neptune3-screen",
        description="Сервис штатного экрана Neptune 3 Pro поверх Klipper serial_bridge",
    )
    parser.add_argument(
        "--socket",
        default="~/printer_data/comms/klippy.sock",
        help="сокет API Klipper (по умолчанию %(default)s)",
    )
    parser.add_argument(
        "--bridge",
        default="screen",
        help="имя секции [serial_bridge <имя>] (по умолчанию %(default)s)",
    )
    parser.add_argument(
        "--gcodes",
        default="~/printer_data/gcodes",
        help="каталог G-кодов для списка файлов (по умолчанию %(default)s)",
    )
    parser.add_argument(
        "--state",
        default="~/printer_data/config/neptune3-screen.json",
        help="файл с пресетами, изменёнными на экране (по умолчанию %(default)s)",
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG),
        help="конфиг сервиса: избранные макросы, Moonraker, позиции "
        "(по умолчанию %(default)s)",
    )
    parser.add_argument(
        "--light",
        default="LED_Light",
        help="имя секции [led <имя>] подсветки (по умолчанию %(default)s)",
    )
    parser.add_argument(
        "--filament-sensor",
        default="filament_sensor",
        help="имя секции [filament_switch_sensor <имя>] (по умолчанию %(default)s)",
    )
    for name, (nozzle, bed) in zip(PRESET_NAMES, DEFAULT_PRESETS, strict=True):
        parser.add_argument(
            f"--{name.lower()}",
            type=parse_preset,
            default=(nozzle, bed),
            metavar="СОПЛО/СТОЛ",
            help=f"пресет {name} (по умолчанию {nozzle}/{bed})",
        )
    return parser.parse_args(argv)


def parse_preset(text: str) -> tuple[int, int]:
    try:
        nozzle, bed = (int(t) for t in text.split("/"))
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"ожидается СОПЛО/СТОЛ, получено {text!r}"
        ) from None
    return nozzle, bed


async def wait_ready(client: KlippyClient, retry_delay: float) -> dict:
    """info Klipper в ready или shutdown.

    В shutdown экран показывает error с кнопками перезапуска.
    """
    while True:
        info = await client.request("info")
        if info["state"] in ("ready", "shutdown"):
            return info
        await asyncio.sleep(retry_delay)


async def read_settings(client: KlippyClient) -> dict[str, dict]:
    result = await client.request(
        "objects/query", {"objects": {"configfile": ["settings"]}}
    )
    return result["status"]["configfile"]["settings"]


def dispatch(screen: Screen, parser: FrameParser, msg: dict) -> None:
    """Уведомление Klipper: статус, кадры экрана или вывод G-кода."""
    params = msg.get("params", {})
    method = msg.get("method")
    if method == "status":
        was_ready = screen.get("webhooks", "state", "ready") == "ready"
        screen.update_status(params["status"])
        webhooks = screen.status["webhooks"]
        if was_ready and webhooks.get("state") != "ready":
            # сеанс продолжается: на error нажимают Restart/Firmware restart,
            # Klipper при перезапуске сам закроет соединение
            screen.show_shutdown(webhooks.get("state_message", ""))
    elif method == "screen":
        for event in parser.feed(base64.b64decode(params["data"])):
            if isinstance(event, Console):
                screen.on_console(event)
            else:
                screen.on_touch(event)
    elif method == "gcode":
        screen.on_gcode_output(params["response"])


async def session(
    client: KlippyClient, bridge: str, retry_delay: float, screen_options: dict
) -> None:
    """Один сеанс от подключения до разрыва или выхода Klipper из ready."""
    info = await wait_ready(client, retry_delay)
    commands: asyncio.Queue[str] = asyncio.Queue()
    tasks: set[asyncio.Task] = set()

    def spawn(coro) -> None:
        task = asyncio.create_task(coro)
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    async def run_gcode(script: str, done: GcodeDone) -> None:
        try:
            await client.request("gcode/script", {"script": script})
        except KlippyError as e:
            log.warning("gcode %r failed: %s", script, e)
            done(str(e))
        else:
            done(None)

    async def run_webhook(method: str) -> None:
        try:
            await client.request(method, {})
        except KlippyError as e:
            log.warning("%s failed: %s", method, e)
            screen.on_webhook_error(method, str(e))

    def take_batch() -> bytes:
        batch = []
        while not commands.empty():
            batch.append(commands.get_nowait())
        return b"".join(map(encode, batch))

    async def sender() -> None:
        while True:
            # Всё накопившееся уходит одним serial_bridge/send, порядок сохраняется
            first = encode(await commands.get())
            await client.send_screen(bridge, first + take_batch())

    screen = Screen(
        commands.put_nowait,
        lambda script, done: spawn(run_gcode(script, done)),
        spawn,
        webhook=lambda method: spawn(run_webhook(method)),
        **screen_options,
    )
    screen.klipper_version = info.get("software_version", "")
    screen.set_settings(await read_settings(client))
    screen.set_macros((await client.request("objects/list"))["objects"])
    result = await client.request(
        "objects/subscribe",
        {
            "objects": subscribe_objects(screen),
            "response_template": {"method": "status"},
        },
    )
    screen.update_status(result["status"])
    await client.request(
        "serial_bridge/subscribe",
        {"name": bridge, "response_template": {"method": "screen"}},
    )
    await client.request(
        "gcode/subscribe_output", {"response_template": {"method": "gcode"}}
    )
    parser = FrameParser()
    spawn(sender())
    spawn(screen.run())
    try:
        while (msg := await client.notifications.get()) is not None:
            dispatch(screen, parser, msg)
    finally:
        for task in list(tasks):
            task.cancel()
    # Страница ошибки должна дойти до экрана до переподключения
    if data := take_batch():
        await client.send_screen(bridge, data)


async def run(
    socket_path: str, bridge: str, retry_delay: float = 2.0, **screen_options
) -> None:
    """Переподключается к Klipper бесконечно; разрывы не завершают сервис."""
    while True:
        try:
            client = await KlippyClient.connect(socket_path)
        except OSError as e:
            log.debug("klippy not available: %s", e)
            await asyncio.sleep(retry_delay)
            continue
        log.info("connected to %s", socket_path)
        try:
            await session(client, bridge, retry_delay, screen_options)
        except (ConnectionError, KlippyError) as e:
            log.warning("klippy session ended: %s", e)
        finally:
            await client.close()
        await asyncio.sleep(retry_delay)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    config = load_config(Path(args.config).expanduser())
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    asyncio.run(
        run(
            str(Path(args.socket).expanduser()),
            args.bridge,
            presets=tuple(getattr(args, name.lower()) for name in PRESET_NAMES),
            gcodes_dir=Path(args.gcodes).expanduser(),
            state_path=Path(args.state).expanduser(),
            light=args.light,
            filament_sensor=args.filament_sensor,
            config=config,
            moonraker=Moonraker(config.moonraker),
        )
    )


if __name__ == "__main__":
    main()
