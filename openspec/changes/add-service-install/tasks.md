# Tasks

## 1. Файлы патча Klipper в репозитории

- [x] 1.1 Написать `scripts/export-klipper-patch.sh`: `klipper-patch/mcu.patch` как `git diff <merge-base>..mcu-serial-bridge -- src` из `klipper/` и копия `klipper/klippy/extras/serial_bridge.py`; проверка: после запуска `git apply --check klipper-patch/mcu.patch` проходит на чистом worktree `klipper/` на `57330fa0`, `serial_bridge.py` совпадает с веткой
- [x] 1.2 Закоммитить `klipper-patch/` и описать в README, когда перевыгружать патч (после правок ветки `mcu-serial-bridge` или rebase); проверка: README ссылается на скрипт, повторный запуск скрипта не меняет файлы

## 2. install.sh

- [ ] 2.1 Каркас `install.sh` с переменными путей (`KLIPPER_DIR`, `PRINTER_DATA`, `SB_DIR`), проверкой Python ≥ 3.11 и `set -eu`; проверка: `shellcheck install.sh` без замечаний, запуск со старым Python завершается понятной ошибкой
- [x] 2.2 Симлинк `serial_bridge.py` с заменой обычного файла и строкой в `.git/info/exclude`; проверка: на принтере `git -C ~/klipper status --porcelain` пуст, Moonraker показывает Klipper `is_dirty: false`, `pristine: true`. Пометку `-dirty` в версии Klipper ставит сам за любой `.py` или симлинк в `klippy/extras` (смотрит `git status --ignored`), её не убрать
- [x] 2.3 Worktree `~/klipper-sb`: создание, перевод на коммит `~/klipper` с сохранением `.config`, `git apply` патча, ошибка с конфликтующими файлами; проверка: на принтере повторный запуск идемпотентен, `make olddefconfig && make` в `~/klipper-sb` с конфигом из `tmp/configs/neptune3pro.config` собирает прошивку с `USART6_PA11_PA12` в `out/klipper.dict`
- [x] 2.4 Подсказка `make menuconfig` по `RESERVE_PINS_serial` из `mcu_constants` через Moonraker и запасной текст без Moonraker; проверка: на принтере подсказка называет USART2 PA3/PA2
- [x] 2.5 Юнит `neptune3-screen.service` (heredoc, `User`, `After=klipper.service`, `Restart=always`, лог в `printer_data/logs`), строка в `moonraker.asvc`, `enable --now`; проверка: после `sudo reboot` хоста служба активна, экран загружен, лог пишется
- [ ] 2.6 `install.sh uninstall`; проверка: на принтере после удаления службы нет, симлинк и строки в `exclude`/`moonraker.asvc` убраны, `~/klipper` чистый; повторный `install.sh` восстанавливает установку

## 3. Публикация и обновление

- [x] 3.1 С подтверждением пользователя создать репозиторий `azhuravlev/neptune3-screen` на GitHub (видимость — по выбору пользователя) и запушить `master`; проверка: `git ls-remote` показывает `master`. Сделано 2026-12-30: публичный, GPL-3.0-or-later, автор в истории `alexey.g.zhuravlev@gmail.com`
- [ ] 3.2 Описать в README установку (clone, `install.sh`, секции `printer.cfg` и `[update_manager neptune3-screen]`, прошивка с SD) и предупреждение про пересборку MCU при изменении `mcu.patch`; проверка: установка на принтере по README с нуля проходит
- [ ] 3.3 Мигрировать принтер с ручного запуска по Migration Plan из design.md; проверка: Fluidd показывает `neptune3-screen` в обновлениях, обновление на тестовый коммит перезапускает службу и Klipper, экран работает

## Workflow follow-up

- Архивировать change после проверки на принтере.
