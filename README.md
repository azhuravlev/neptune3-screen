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

Нужны Klipper в раскладке KIAUH (`~/klipper`, `~/printer_data`),
Python 3.11+, макросы `PAUSE`, `RESUME`, `CANCEL_PRINT` (есть в конфигах
Mainsail и Fluidd). Рантайм-зависимостей нет.

Moonraker не обязателен. Файлы, метаданные и миниатюры сервис читает из
`~/printer_data/gcodes`, историю печатей ведёт сам, IP берёт у системы. Без
Moonraker нет только кнопки Reboot host на странице ошибки, предупреждений
самого Moonraker в журнале и обновлений через `update_manager` (шаг 5).

1. Склонировать и запустить установку (спросит пароль `sudo` для systemd):

   ```bash
   git clone https://github.com/azhuravlev/neptune3-screen.git ~/neptune3-screen
   ~/neptune3-screen/install.sh
   ```

   Скрипт ставит `serial_bridge.py` симлинком в `~/klipper/klippy/extras`
   (Klipper остаётся чистым для Moonraker), готовит `~/klipper-sb` для сборки
   прошивки, ставит службу `neptune3-screen` (лог в
   `~/printer_data/logs/neptune3-screen.log`) и печатает настройки
   `make menuconfig` под вашу текущую прошивку MCU. В `~/printer_data/config/`
   он кладёт симлинк `neptune3-screen.cfg` (для Klipper) и пример конфига
   сервиса `neptune3-screen-service.conf` (существующий файл не трогает).
   `printer.cfg` скрипт не меняет.

2. Собрать и прошить MCU по подсказке скрипта: `cd ~/klipper-sb && make menuconfig && make`,
   `out/klipper.bin` записать на SD-карту как `ZNP_ROBIN_NANO.bin` и включить
   принтер с картой. Интерфейс связи берите из подсказки: у разных принтеров
   это USART1 или USART2.

3. Добавить в `printer.cfg`:

   ```ini
   [serial_bridge screen]
   uart: USART6_PA11_PA12
   baud: 115200

   [include neptune3-screen.cfg]  # винты стола для Screws → Measure
   [exclude_object]               # Exclude object во время печати
   ```

   `neptune3-screen-service.conf` сюда не подключать: это конфиг сервиса, и
   Klipper остановится на его секциях (`Section 'screen' is not a valid config section`).

4. Прошить экран прошивкой `n3s-5` с microSD (см. «Совместимость»).

5. Добавить в `moonraker.conf` и перезапустить Moonraker — обновления появятся во Fluidd:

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

Удаление: `~/neptune3-screen/install.sh uninstall` (службу, модуль и симлинк
`neptune3-screen.cfg` убирает; `~/klipper-sb`, `neptune3-screen-service.conf` и лог
оставляет). Перед перезапуском Klipper уберите `[serial_bridge screen]` и
`[include neptune3-screen.cfg]` из `printer.cfg`: без модуля и файла Klipper не
запустится. Пути и аргументы сервиса переопределяются
переменными `KLIPPER_DIR`, `PRINTER_DATA`, `SB_DIR`, `SERVICE_ARGS`, например
`SERVICE_ARGS="--light Chamber_Light" ./install.sh`.

## Аргументы сервиса

Без установки: `uv run neptune3-screen …` или `PYTHONPATH=src python3 -m neptune3_screen …`.

| Аргумент                            | По умолчанию                                 | Что задаёт                                                |
|-------------------------------------|----------------------------------------------|-----------------------------------------------------------|
| `--socket`                          | `~/printer_data/comms/klippy.sock`           | сокет API Klipper                                         |
| `--bridge`                          | `screen`                                     | имя секции `[serial_bridge <имя>]`                        |
| `--gcodes`                          | `~/printer_data/gcodes`                      | каталог G-кодов для списка файлов на экране               |
| `--state`                           | `~/printer_data/config/neptune3-screen.json` | пресеты, изменённые на экране; перекрывают аргументы ниже |
| `--light`                           | `LED_Light`                                  | секция `[led <имя>]` подсветки                            |
| `--filament-sensor`                 | `filament_sensor`                            | секция `[filament_switch_sensor <имя>]`                   |
| `--pla`, `--abs`, `--petg`, `--tpu` | `200/60`, `240/80`, `220/60`, `200/50`       | пресеты преднагрева, `СОПЛО/СТОЛ`                         |
| `--level`                           | `140/60`                                     | прогрев перед автокалибровкой стола                       |

Что экран умеет и чего нет — `doc/capabilities.md`.

## Конфиг сервиса

`~/printer_data/config/neptune3-screen-service.conf` (INI) читается при старте службы;
пример с описанием — `neptune3-screen-service.conf.example`. Без файла действуют значения
по умолчанию. Ошибка в значении пишется в лог с номером строки, остальное работает.

| Секция             | Параметр                     | По умолчанию             | Что задаёт                                    |
|--------------------|------------------------------|--------------------------|-----------------------------------------------|
| `[screen]`         | `favorite_macros`            | первые 4 макроса без `_` | макросы на плитках главной, через запятую     |
| `[screen]`         | `moonraker`                  | `http://127.0.0.1:7125`  | Moonraker: Reboot host и его предупреждения   |
| `[position <имя>]` | `x`, `y`, `z`                | нет                      | кнопка в Prepare → Positions; перед ней `G28` |
| `[screws]`         | `ok_minutes`, `warn_minutes` | `5`, `15`                | пороги цвета винта на Screws, в минутах       |

Кнопка избранного макроса показывает иконку, если она задана через двоеточие
после имени, иначе имя в одну строку (длинное обрезается):

```ini
[screen]
favorite_macros: LOAD_FILAMENT:load, UNLOAD_FILAMENT:unload, CLEAN_NOZZLE:clean, PARK
```

Иконки прошивки: `load`, `unload`, `park`, `clean`, `purge`, `home`, `level`,
`light`, `fan`, `heat`, `cool`, `filament`, `nozzle`, `play`, `stop`, `star`.
Другое имя пишется в лог, а кнопка показывает текст. Новая иконка требует
пересборки прошивки.

`neptune3-screen.cfg` из репозитория — `[screws_tilt_adjust]` для винтов
Neptune 3 Pro с поправкой на смещение зонда. Без `[include]` кнопка Measure
на странице Screws подсказывает, что добавить.

## Слайсер

- Exclude object: в Orca включить «Label objects», в Klipper — `[exclude_object]`.
- Номер слоя без настроек считается по высоте Z, как во Fluidd. Для точного слоя
  при переменной высоте слоя и в режиме вазы добавьте в Orca:
  - Machine start G-code: `SET_PRINT_STATS_INFO TOTAL_LAYER=[total_layer_count]`
  - Layer change G-code: `SET_PRINT_STATS_INFO CURRENT_LAYER={layer_num + 1}`
- Время печати, вес и число слоёв — из комментариев PrusaSlicer, Orca и Cura
  в самом файле (настраивать ничего не нужно).
- Миниатюры: PNG в заголовке G-кода (Orca, Prusa: включить G-code thumbnails)
  или `;simage:` Elegoo.

## Совместимость

| Сервис | Прошивка экрана              |
|--------|------------------------------|
| 0.5.x  | `n3s-5`                      |
| 0.4.x  | `n3s-4`                      |
| 0.3.x  | `n3s-3`                      |
| 0.2.x  | сток 1.4.2, `n3s-1`, `n3s-2` |

Сервис 0.5 рисует свой интерфейс и работает только с прошивкой `n3s-5` из
репозитория [neptune3-screen-firmware](https://github.com/azhuravlev/neptune3-screen-firmware)
(`.tft` и SHA256 — в выпуске `n3s-5`). На другой прошивке, в том числе `n3s-4`,
экран показывает «Screen firmware n3s-5 required», в логе — предупреждение.
Поэтому сначала прошивают экран, потом обновляют сервис. Прошивка с microSD и
откат на сток описаны в README того репозитория, исследование сборки —
`doc/screen-firmware.md`. Для разработки репозиторий прошивки клонируется в
`firmware/` (каталог в `.gitignore`, как и `klipper/`).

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