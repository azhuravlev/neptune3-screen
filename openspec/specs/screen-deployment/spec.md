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

### Requirement: Конфиг сервиса
Сервис SHALL читать `~/printer_data/config/neptune3-screen-service.conf` (INI) при старте. Файл задаёт:
- `[screen]` `favorite_macros` (список через запятую);
- `[screen]` `moonraker` (URL, по умолчанию `http://127.0.0.1:7125`);
- секции `[position <имя>]` с `x`, `y`, `z`;
- `[screws]` `ok_minutes` и `warn_minutes`.

Имя файла MUST NOT быть похожим на `neptune3-screen.cfg` для `[include]`: подключённый по ошибке в `printer.cfg` конфиг сервиса останавливает Klipper. Без файла SHALL действовать значения по умолчанию. `install.sh` SHALL создавать файл-пример, если его нет, и MUST NOT перезаписывать существующий.

#### Scenario: Нет файла
- **WHEN** `neptune3-screen-service.conf` отсутствует
- **THEN** сервис стартует, избранные макросы — первые 4 без `_`, позиций нет, пороги 5 и 15

### Requirement: Ошибки в конфиге сервиса
Ошибка в `neptune3-screen-service.conf` SHALL записываться в лог с секцией и параметром; ошибочное значение SHALL заменяться значением по умолчанию или секция пропускаться, сервис MUST продолжать работу.

#### Scenario: Ошибка в файле
- **WHEN** в `[position park]` написано `x: abc`
- **THEN** в логе ошибка с номером строки, позиция `park` не показывается, остальное работает

### Requirement: Включаемый конфиг Klipper
Репозиторий сервиса SHALL содержать `neptune3-screen.cfg` с `[screws_tilt_adjust]` для винтов Neptune 3 Pro (`CW-M4`, координаты винтов с поправкой на смещение зонда). `install.sh` SHALL ставить на него симлинк в `~/printer_data/config/` и печатать подсказку добавить `[include neptune3-screen.cfg]` в `printer.cfg`, если строки там нет; `printer.cfg` MUST NOT меняться скриптом. `install.sh uninstall` SHALL удалять симлинк.

#### Scenario: Первая установка
- **WHEN** `install.sh` запущен, в `printer.cfg` нет `[include neptune3-screen.cfg]`
- **THEN** в `~/printer_data/config/` есть симлинк `neptune3-screen.cfg`, скрипт печатает подсказку про `[include]`, `printer.cfg` не изменён
