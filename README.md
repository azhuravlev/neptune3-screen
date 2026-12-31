# neptune3-screen

Управление штатным сенсорным экраном Elegoo Neptune 3 Pro из Klipper без пайки.

## Идея

Экран Neptune 3 Pro подключён к USART6 (PA11/PA12) платы ZNP Robin Nano DW v2.2 (STM32F401).
Klipper из ветки `mcu-serial-bridge` (форк в `klipper/`, отдельный репозиторий) умеет пробрасывать
свободный UART MCU на хост: секция `[serial_bridge]` плюс webhooks API
`serial_bridge/send|read|subscribe|list`. Этот проект — хостовый
сервис, который через этот API разговаривает с экраном по его родному
протоколу и отдаёт/принимает состояние принтера.

## Установка на принтер

Нужны Klipper и Moonraker в раскладке KIAUH (`~/klipper`, `~/printer_data`),
Python 3.11+, макросы `PAUSE`, `RESUME`, `CANCEL_PRINT` (есть в конфигах
Mainsail и Fluidd). Рантайм-зависимостей нет.

1. Склонировать и запустить установку (спросит пароль `sudo` для systemd):

   ```bash
   git clone https://github.com/azhuravlev/neptune3-screen.git ~/neptune3-screen
   ~/neptune3-screen/install.sh
   ```

   Скрипт ставит `serial_bridge.py` симлинком в `~/klipper/klippy/extras`
   (Klipper остаётся чистым для Moonraker), готовит `~/klipper-sb` для сборки
   прошивки, ставит службу `neptune3-screen` (лог в
   `~/printer_data/logs/neptune3-screen.log`) и печатает настройки
   `make menuconfig` под вашу текущую прошивку MCU.

2. Собрать и прошить MCU по подсказке скрипта: `cd ~/klipper-sb && make menuconfig && make`,
   `out/klipper.bin` записать на SD-карту как `ZNP_ROBIN_NANO.bin` и включить
   принтер с картой. Интерфейс связи берите из подсказки: у разных принтеров
   это USART1 или USART2.

3. Добавить в `printer.cfg`:

   ```ini
   [serial_bridge screen]
   uart: USART6_PA11_PA12
   baud: 115200
   ```

4. Добавить в `moonraker.conf` и перезапустить Moonraker — обновления появятся во Fluidd:

   ```ini
   [update_manager neptune3-screen]
   type: git_repo
   path: ~/neptune3-screen
   origin: https://github.com/azhuravlev/neptune3-screen.git
   primary_branch: master
   managed_services: klipper neptune3-screen
   ```

Обновление из Fluidd перезапускает Klipper и службу. Если в обновлении изменился
`klipper-patch/mcu.patch`, после него запустите `~/neptune3-screen/install.sh`,
пересоберите и прошейте MCU: иначе Klipper остановится с `MCU Protocol error`.

Удаление: `~/neptune3-screen/install.sh uninstall` (службу и модуль убирает,
`~/klipper-sb` и лог оставляет). Перед перезапуском Klipper уберите
`[serial_bridge screen]` из `printer.cfg`: без модуля Klipper не примет секцию. Пути и аргументы сервиса переопределяются
переменными `KLIPPER_DIR`, `PRINTER_DATA`, `SB_DIR`, `SERVICE_ARGS`, например
`SERVICE_ARGS="--light Chamber_Light" ./install.sh`.

## Аргументы сервиса

Без установки: `uv run neptune3-screen …` или `PYTHONPATH=src python3 -m neptune3_screen …`.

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

## Прошивка экрана

Сервис работает и со стоковой прошивкой экрана 1.4.2, и с прошивкой
KlipperLCD-Fixed из отдельного репозитория
[neptune3-screen-firmware](https://github.com/azhuravlev/neptune3-screen-firmware).
Вторая добавляет консоль G-кода (команды и ответы Klipper) и список макросов.
Прошивка с microSD и откат на сток описаны в README того репозитория,
исследование сборки — `doc/screen-firmware.md`. Для разработки репозиторий
прошивки клонируется в `firmware/` (каталог в `.gitignore`, как и `klipper/`).

Сервис переподключается к Klipper сам и после каждого перехода Klipper в `ready`
заново проводит загрузку экрана. Лог пишется в stderr (служба перенаправляет его в файл).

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