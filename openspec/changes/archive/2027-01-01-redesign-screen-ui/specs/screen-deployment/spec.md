# Spec Delta

## ADDED Requirements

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
