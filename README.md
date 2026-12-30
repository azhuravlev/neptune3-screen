# neptune3-screen

Управление штатным сенсорным экраном Elegoo Neptune 3 Pro из Klipper без пайки.

## Идея

Экран Neptune 3 Pro подключён к USART6 (PA11/PA12) платы ZNP Robin Nano DW v2.2 (STM32F401).
Klipper из ветки `mcu-serial-bridge` (форк в `klipper/`, отдельный репозиторий) умеет пробрасывать
свободный UART MCU на хост: секция `[serial_bridge]` плюс webhooks API
`serial_bridge/send|read|subscribe|list`. Этот проект — хостовый
сервис, который через этот API разговаривает с экраном по его родному
протоколу и отдаёт/принимает состояние принтера.

## Что нужно на принтере

- Прошивка MCU и `klippy/extras/serial_bridge.py` из ветки `mcu-serial-bridge`, см. `doc/delivery.md`.
- В `printer.cfg`:

  ```ini
  [serial_bridge screen]
  uart: USART6_PA11_PA12
  baud: 115200
  ```

- Макросы `PAUSE`, `RESUME`, `CANCEL_PRINT` (есть в конфигах Mainsail и Fluidd).
- Python 3.11+. Рантайм-зависимостей нет.

## Запуск

```bash
neptune3-screen --socket ~/printer_data/comms/klippy.sock
```

Из checkout без установки: `uv run neptune3-screen …` или `python3 -m neptune3_screen …`
с `PYTHONPATH=src`.

| Аргумент | По умолчанию | Что задаёт |
|---|---|---|
| `--socket` | `~/printer_data/comms/klippy.sock` | сокет API Klipper |
| `--bridge` | `screen` | имя секции `[serial_bridge <имя>]` |
| `--gcodes` | `~/printer_data/gcodes` | каталог G-кодов для списка файлов на экране |
| `--state` | `~/printer_data/config/neptune3-screen.json` | пресеты, изменённые на экране; перекрывают аргументы ниже |
| `--light` | `LED_Light` | секция `[led <имя>]` подсветки |
| `--filament-sensor` | `filament_sensor` | секция `[filament_switch_sensor <имя>]` |
| `--pla`, `--abs`, `--petg`, `--tpu` | `200/60`, `240/80`, `220/60`, `200/50` | пресеты преднагрева, `СОПЛО/СТОЛ` |
| `--level` | `140/60` | прогрев перед автокалибровкой стола |

Что экран умеет и чего нет — `doc/capabilities.md`.

Сервис переподключается к Klipper сам и после каждого перехода Klipper в `ready`
заново проводит загрузку экрана. Лог пишется в stderr.

## Разработка

```bash
uv run pytest
uv run ruff check
uv run ruff format --check src tests
uv run ty check
```

### Патч Klipper

`klipper-patch/` — то, что ставится на принтер: `mcu.patch` (изменения
`src/` для прошивки MCU), `serial_bridge.py` (модуль Klippy) и `BASE`
(коммит апстрима, на который сделан патч). Источник — ветка
`mcu-serial-bridge` форка в `klipper/`. После правок ветки или rebase
выгрузить заново и закоммитить вместе:

```bash
scripts/export-klipper-patch.sh
```

Документы: `doc/research.md` (аналоги и протокол экрана), `doc/delivery.md`
(как ставить патч до апстрима), спеки поведения в `openspec/specs/`.

## Лицензия

GPL-3.0-or-later, текст в `LICENSE`. Патч Klipper `serial_bridge` —
производная работа от [Klipper](https://github.com/Klipper3d/klipper) (GPLv3).
