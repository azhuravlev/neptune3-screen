# Proposal

## Why

Сервис экрана сейчас запускается на принтере вручную (`PYTHONPATH=~/neptune3-screen/src python3 -m neptune3_screen`) и не переживает перезагрузку хоста. `serial_bridge.py` скопирован в `~/klipper` руками, а прошивка MCU собрана на Mac в docker. Чтобы экран работал всегда, а патч и сервис обновлялись без ручного копирования, нужна установка по варианту D из `doc/delivery.md`.

## What Changes

- Репозиторий публикуется на GitHub как `azhuravlev/neptune3-screen`; принтер клонирует его в `~/neptune3-screen`.
- В репозиторий кладутся файлы патча Klipper: хостовый модуль `serial_bridge.py` и `mcu.patch` с изменениями `src/` из ветки `mcu-serial-bridge`, плюс скрипт, который выгружает их из форка.
- `install.sh` на принтере:
  - ставит systemd-службу `neptune3-screen` с автозапуском после Klipper и перезапуском при падении, лог в `~/printer_data/logs/neptune3-screen.log`;
  - разрешает Moonraker управлять службой (`moonraker.asvc`);
  - ставит `serial_bridge.py` симлинком в `~/klipper/klippy/extras` и прячет его в `.git/info/exclude`, чтобы Moonraker не считал Klipper изменённым;
  - готовит дерево для сборки прошивки `~/klipper-sb` (worktree `~/klipper` на текущем коммите с наложенным `mcu.patch`) и подсказывает настройки `make menuconfig`, включая консоль, которую использует текущая прошивка MCU;
  - повторный запуск обновляет установку, `install.sh uninstall` убирает службу и симлинк.
- Пример секции `[update_manager neptune3-screen]` для `moonraker.conf`: обновление из Fluidd, перезапуск службы и Klipper.
- README описывает установку и обновление.

Вне скоупа: автоматическая сборка и прошивка MCU (прошивка остаётся ручной через SD-карту), правка `printer.cfg` и `moonraker.conf` скриптом, Kalico.

## Capabilities

### New Capabilities
- `screen-deployment`: установка, автозапуск, обновление и удаление сервиса экрана и патча Klipper на хосте принтера.

### Modified Capabilities

## Impact

- Новые файлы в репозитории: `install.sh`, `neptune3-screen.service`, `klipper-patch/serial_bridge.py`, `klipper-patch/mcu.patch`, скрипт выгрузки патча из `klipper/`.
- Хост принтера: systemd-юнит, строка в `~/printer_data/moonraker.asvc`, симлинк и строка в `~/klipper/.git/info/exclude`, каталог `~/klipper-sb`.
- Внешнее: публичный или приватный репозиторий на GitHub (создаётся с подтверждением пользователя).
- Требуется `sudo` на хосте для установки юнита.
