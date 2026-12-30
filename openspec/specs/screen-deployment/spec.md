# screen-deployment Specification

## Purpose
Установка, автозапуск, обновление и удаление сервиса штатного экрана и патча Klipper `serial_bridge` на хосте принтера, чтобы экран работал без ручного запуска и обновлялся из Fluidd.

## Requirements

### Requirement: Служба с автозапуском
`install.sh` SHALL установить systemd-службу `neptune3-screen`, которая запускает сервис от пользователя, владеющего `~/klipper`, стартует после `klipper.service` при загрузке хоста и перезапускается при падении. Вывод сервиса SHALL дописываться в `~/printer_data/logs/neptune3-screen.log`.

#### Scenario: Перезагрузка хоста
- **WHEN** служба установлена и хост перезагружается
- **THEN** сервис запускается сам и проводит загрузку экрана, когда Klipper придёт в `ready`

#### Scenario: Сервис упал
- **WHEN** процесс сервиса завершился с ошибкой
- **THEN** systemd запускает его снова, причина видна в логе

### Requirement: Управление службой из Moonraker
`install.sh` SHALL добавить `neptune3-screen` в `~/printer_data/moonraker.asvc`, если строки там нет, чтобы Moonraker мог перезапускать службу.

#### Scenario: Перезапуск из Fluidd
- **WHEN** пользователь перезапускает службу `neptune3-screen` в Fluidd
- **THEN** Moonraker выполняет перезапуск без ошибки доступа

### Requirement: Модуль Klipper без изменения его репозитория
`install.sh` SHALL поставить `~/klipper/klippy/extras/serial_bridge.py` симлинком на файл из репозитория сервиса и добавить путь в `~/klipper/.git/info/exclude`. Отслеживаемые файлы `~/klipper` MUST NOT меняться. Обычный файл на месте симлинка SHALL заменяться симлинком.

#### Scenario: Klipper остаётся чистым
- **WHEN** установка завершена
- **THEN** `git -C ~/klipper status --porcelain` пуст, Moonraker не помечает Klipper как изменённый

#### Scenario: Ранее скопированный модуль
- **WHEN** в `klippy/extras` лежит обычный `serial_bridge.py`
- **THEN** он заменяется симлинком на версию из репозитория

### Requirement: Дерево для сборки прошивки
`install.sh` SHALL подготовить `~/klipper-sb`: рабочее дерево Klipper на том же коммите, что `~/klipper`, с наложенным патчем MCU. Повторный запуск SHALL переводить дерево на текущий коммит `~/klipper` и накладывать патч заново, сохраняя `.config`. Если патч не накладывается, скрипт MUST завершиться с ошибкой и сообщением, не трогая службу.

#### Scenario: Klipper обновился
- **WHEN** `~/klipper` обновлён до нового коммита и `install.sh` запущен снова
- **THEN** `~/klipper-sb` стоит на новом коммите с патчем, прежний `.config` на месте

#### Scenario: Патч устарел
- **WHEN** патч не накладывается на новый коммит Klipper
- **THEN** скрипт печатает ошибку с именами конфликтующих файлов и завершается с ненулевым кодом

### Requirement: Подсказка настроек прошивки
После подготовки дерева `install.sh` SHALL вывести команды сборки и настройки `make menuconfig` для Neptune 3 Pro, включая интерфейс связи с хостом, который использует текущая прошивка MCU (по `RESERVE_PINS_serial` из констант MCU через Moonraker). Если Moonraker недоступен, SHALL вывести, как узнать консоль вручную.

#### Scenario: Консоль на USART2
- **WHEN** текущая прошивка MCU сообщает `RESERVE_PINS_serial` = `PA3,PA2`
- **THEN** подсказка велит выбрать «Serial (on USART2 PA3/PA2)» с включёнными low-level options и мост на USART6

### Requirement: Обновление из Fluidd
README SHALL содержать секцию `[update_manager neptune3-screen]` (`type: git_repo`, `origin` на GitHub, `managed_services: klipper neptune3-screen`). Обновление через Moonraker SHALL подтягивать новый код сервиса и `serial_bridge.py` и перезапускать службу и Klipper без повторного запуска `install.sh`.

#### Scenario: Новая версия сервиса
- **WHEN** в репозитории на GitHub появился новый коммит и пользователь нажимает «Обновить» в Fluidd
- **THEN** Moonraker обновляет `~/neptune3-screen`, перезапускает Klipper и службу, экран работает на новой версии

### Requirement: Повторная установка и удаление
`install.sh` SHALL быть идемпотентным: повторный запуск без изменений не меняет систему, кроме перезапуска службы. `install.sh uninstall` SHALL остановить и удалить службу, симлинк, строку в `.git/info/exclude` и строку в `moonraker.asvc`; `~/klipper-sb` и лог SHALL оставаться.

#### Scenario: Удаление
- **WHEN** пользователь запускает `install.sh uninstall`
- **THEN** службы нет в systemd, `klippy/extras/serial_bridge.py` удалён, `~/klipper` чистый
