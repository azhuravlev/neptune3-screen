# Design

## Context

- Хост: Orange Pi One, пользователь `az`, Python 3.12, KIAUH-раскладка: `~/klipper` (стоковый апстрим на `57330fa0`), `~/moonraker`, `~/printer_data`, службы `klipper.service` и `moonraker.service`. Moonraker разрешает управлять только службами из `~/printer_data/moonraker.asvc`.
- Сервис — пакет на stdlib, рантайм-зависимостей нет (см. `pyproject.toml`). Сейчас запущен вручную, `serial_bridge.py` скопирован в `~/klipper/klippy/extras` обычным файлом, из-за чего Klipper пишет версию с `-dirty`.
- Патч живёт в форке `klipper/` (ветка `mcu-serial-bridge`, два коммита на `57330fa0`). Внешний репозиторий `klipper/` не включает (`.gitignore`), поэтому файлы патча для принтера нужно выгружать в репозиторий сервиса.
- Варианты поставки разобраны в `doc/delivery.md`; выбран вариант D.

## Goals / Non-Goals

**Goals:**
- Одна команда на хосте ставит и обновляет всё, кроме прошивки MCU.
- Обновление кода сервиса и `serial_bridge.py` идёт из Fluidd без SSH.

**Non-Goals:**
- Автоматическая сборка и прошивка MCU: прошивка ZNP Robin Nano идёт только с SD-карты и требует перезагрузки по питанию.
- Правка `printer.cfg` и `moonraker.conf`: скрипт печатает готовые секции, вставляет их пользователь.
- Поддержка не-KIAUH раскладок: пути задаются переменными в начале скрипта.

## Decisions

### Системный Python и `PYTHONPATH`, без venv
Юнит запускает `/usr/bin/python3 -m neptune3_screen` с `PYTHONPATH=<repo>/src`. Зависимостей нет, поэтому venv и `pip install` дали бы только лишний шаг и рассинхрон при обновлении через Moonraker: `git pull` сразу меняет запускаемый код. `install.sh` проверяет, что Python не старше 3.11.

### Юнит генерируется скриптом
`install.sh` пишет `/etc/systemd/system/neptune3-screen.service` с подставленными пользователем и путями: `User=`, `After=klipper.service`, `Wants=klipper.service`, `Restart=always`, `RestartSec=5`, `StandardOutput=append:~/printer_data/logs/neptune3-screen.log`. Шаблон в репозитории с плейсхолдерами потребовал бы `envsubst` или `sed`, которых может не быть; heredoc в скрипте проще. Лог в `printer_data/logs` виден во Fluidd рядом с `klippy.log`.

### Симлинк модуля и `.git/info/exclude`
Как у Beacon и motors-sync: симлинк `~/klipper/klippy/extras/serial_bridge.py` → `<repo>/klipper-patch/serial_bridge.py`, путь дописывается в `~/klipper/.git/info/exclude`. Moonraker видит `~/klipper` чистым и обновляет его штатно, а обновление нашего репозитория сразу меняет модуль. Альтернатива `git apply` в `~/klipper` делает репозиторий dirty и блокирует обновление Klipper.

### Патч MCU выгружается из форка
`scripts/export-klipper-patch.sh` (запускается на машине разработчика) пишет `klipper-patch/mcu.patch` как `git diff <база>..mcu-serial-bridge -- src` и копирует `klippy/extras/serial_bridge.py`. База — `git merge-base` ветки с апстримом. В патч входит только `src/`: документация и тесты принтеру не нужны. Каталог называется `klipper-patch/`, потому что `klipper/` занят форком и игнорируется.

### Worktree `~/klipper-sb`
`git -C ~/klipper worktree add --detach ~/klipper-sb <HEAD ~/klipper>`. Повторный запуск: `git -C ~/klipper-sb clean -fdq` (без `-x`: игнорируемые `.config` и `out/` остаются), `checkout --detach --force <HEAD ~/klipper>`, `git apply klipper-patch/mcu.patch`. Worktree делит объекты с `~/klipper`, поэтому место почти не тратится, а коммит всегда совпадает с хостом. Отдельный клон пришлось бы синхронизировать отдельно. При ошибке `git apply` скрипт печатает конфликтующие файлы и выходит до изменения службы; без `--3way`, чтобы в дереве не оставались маркеры конфликтов.

### Подсказка консоли из констант MCU
Скрипт запрашивает у Moonraker `printer/objects/query?mcu=mcu_constants` и по `RESERVE_PINS_serial` называет пункт `make menuconfig` (`PA3,PA2` — USART2 с low-level options, `PA10,PA9` — USART1, нет ключа — USB). Это защищает от ошибки, найденной при первой прошивке: стоковый конфиг Klipper указывает USART1, а у проверенного принтера USART2. Разбор JSON — через `python3`, он есть на хосте по требованиям сервиса.

### `update_manager` с двумя управляемыми службами
`managed_services: klipper neptune3-screen`: после обновления Moonraker перезапускает Klipper (подхватить новый `serial_bridge.py`) и службу сервиса. `primary_branch: master` — ветка репозитория. `install.sh` Moonraker не запускает, поэтому всё, что должно меняться при обновлении, обязано работать через симлинк и `PYTHONPATH`, без копирования.

## Risks / Trade-offs

- [Новый `serial_bridge.py` из обновления требует новой прошивки MCU] → Klipper упадёт с `MCU Protocol error`; README предупреждает: при изменении `mcu.patch` пересобрать и прошить, это видно по коммиту.
- [Обновление Klipper сдвигает код, патч не накладывается] → `install.sh` падает с понятной ошибкой; лечится повторной выгрузкой патча из форка после rebase.
- [Скрипт требует `sudo`] → используется только для юнита и `systemctl`; остальное от пользователя.
- [Публичный репозиторий раскрывает код] → видимость выбирается при создании репозитория на GitHub.

## Migration Plan

1. Остановить ручной процесс (`pkill -f neptune3_screen`).
2. Клонировать репозиторий с GitHub в `~/neptune3-screen` (ручная копия `src/` заменяется клоном).
3. Запустить `install.sh`: обычный `serial_bridge.py` заменится симлинком, служба запустится.
4. Добавить `[update_manager neptune3-screen]` в `moonraker.conf`, перезапустить Moonraker.

Откат: `install.sh uninstall`, затем при желании ручной запуск как раньше.
