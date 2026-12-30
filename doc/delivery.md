# Как пользоваться патчем serial_bridge до апстрима

Дата: 2026-12-28.

## Вывод

Отдельный репозиторий, подключённый в Moonraker как `type: git_repo`. Ядро Klipper у пользователя остаётся стоковым. Хостовый модуль ставится симлинком, прошивка MCU собирается из отдельного worktree с наложенным патчем.

## Что патч трогает

- Новые файлы, около 830 строк: `klippy/extras/serial_bridge.py`, `src/serial_bridge.c`, `src/generic/serial_bridge_irq.{c,h}`, `src/stm32/serial_bridge.{c,h}`.
- Правки ядра, 8 строк: `src/Kconfig`, `src/Makefile`, `src/stm32/Kconfig`, `src/stm32/Makefile`. После перехода на опции по USART (задача 1.2 в `add-screen-service`) правок в `src/stm32/Kconfig` станет больше, но они останутся в тех же файлах.
- Внешних модулей для C-кода MCU в Klipper нет: `Makefile` подключает только `src/Makefile` и `src/$(CONFIG_BOARD_DIRECTORY)/Makefile`. Прошивку можно собрать только из пропатченного дерева.
- Версии хоста и прошивки не сравниваются. Хост берёт data dictionary из MCU и падает с `MCU Protocol error`, только если нужной команды нет. Прошивка «master + патч» работает со стоковым хостом той же версии.

## Варианты

| Вариант | Суть | Минусы |
|---|---|---|
| A. Форк вместо `~/klipper` | Клон форка, `make` сразу с мостом | `[update_manager klipper]` не меняет `origin`; Moonraker пишет `Unofficial remote url`; после force-push нужен Recover; баги нельзя нести в трекер Klipper; постоянный rebase |
| B. Симлинк модуля + прошивка из отдельного дерева | Стоковый `~/klipper`, патч накладывается в worktree | Обновлять приходится вручную |
| C. Kalico | `klippy/plugins/` есть, но только для Python | Пользователь меняет весь Klipper, MCU не решается |
| **D. B + `git_repo` в Moonraker** | Репозиторий с модулем, патчем MCU и `install.sh`; обновления из Mainsail | Прошивку всё равно пересобирать руками, как и при обычном обновлении Klipper |

Почему не `git apply` прямо в `~/klipper`: правки отслеживаемых файлов делают репозиторий dirty, Moonraker выдаёт `Repo is dirty` и блокирует обновление. Симлинк в `klippy/extras` с записью в `.git/info/exclude` Moonraker не замечает (так делают Beacon и motors-sync). Klipper всё равно допишет `-dirty` к версии в логе, это косметика.

## Схема варианта D

Содержимое репозитория:
- `serial_bridge.py`;
- `mcu.patch`: только `src/` из коммитов моста;
- `install.sh`.

Что делает `install.sh`:
1. Ставит симлинк `~/klipper/klippy/extras/serial_bridge.py` и добавляет его в `.git/info/exclude`.
2. Создаёт `git -C ~/klipper worktree add --detach ~/klipper-sb`, если его ещё нет.
3. Переключает worktree на коммит `~/klipper` и накладывает `git apply mcu.patch`.

Шаги пользователя Neptune 3 Pro:

```bash
git clone https://github.com/<owner>/<repo>.git ~/<repo>
~/<repo>/install.sh
cd ~/klipper-sb
make menuconfig   # STM32F401, 32KiB bootloader, консоль как в текущей прошивке, мост на USART6
make
cp out/klipper.bin /<sd>/ZNP_ROBIN_NANO.bin
```

```ini
# moonraker.conf
[update_manager <repo>]
type: git_repo
path: ~/<repo>
origin: https://github.com/<owner>/<repo>.git
primary_branch: main
managed_services: klipper
```

```ini
# printer.cfg
[serial_bridge screen]
uart: USART6_PA11_PA12
baud: 115200
```

Консоль бывает разной: стоковый конфиг Klipper для ZNP Robin Nano DW V2.2 указывает USART1 PA10/PA9, а у проверенного принтера была USART2 PA3/PA2 (в `make menuconfig` она видна только с `Enable extra low-level configuration options`). Узнать текущую можно по `RESERVE_PINS_serial` в data dictionary старой прошивки: он лежит в `klipper.bin` сжатым zlib.

Moonraker обновит только Python-часть и перезапустит Klipper. Скрипты он не запускает. После обновления патча или Klipper с изменением протокола нужно снова запустить `install.sh`, `make` и прошить SD-картой.

Логичный кандидат на этот репозиторий — сам `neptune3-screen`: хостовый сервис экрана ставится тем же `install.sh`.

## Не проверено

- Как `install.sh` переживает обновление `~/klipper` при worktree на detached HEAD. Скрипт ещё не написан.
- Как быстро Kalico принимает такие патчи.

## Источники

- Moonraker, `update_manager`: https://moonraker.readthedocs.io/en/latest/configuration/
- Moonraker, проверки репозитория: https://github.com/Arksine/moonraker/blob/master/moonraker/components/update_manager/git_deploy.py
- Beacon `install.sh`: https://github.com/beacon3d/beacon_klipper/blob/main/install.sh
- motors-sync `install.sh`: https://github.com/MRX8024/motors-sync/blob/main/install.sh
- Kalico plugins: https://docs.kalico.gg/Kalico_Additions.html
