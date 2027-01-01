# Spec Delta

## MODIFIED Requirements

### Requirement: Восстановление после ошибки
При состоянии Klipper `shutdown` или `error` сервис SHALL показывать страницу `error` с текстом `webhooks.state_message`, подсказкой для известных ошибок (нагрев, термистор, homing, зонд, аварийная остановка) и кнопками Restart (метод Klipper `gcode/restart`), Firmware restart (`gcode/firmware_restart`) и Reboot host (Moonraker `machine/reboot`, с подтверждением; без Moonraker кнопка скрыта). После аварийной остановки (`Shutdown due to webhooks request`, `Shutdown due to M112 command`) подсказка SHALL называть Firmware restart. После возврата Klipper в `ready` сервис SHALL заново загрузить экран.

#### Scenario: Термистор
- **WHEN** Klipper ушёл в `shutdown` с `ADC out of range` и нажата Firmware restart
- **THEN** экран показывал текст ошибки с подсказкой «check thermistor wiring», Klipper получает `gcode/firmware_restart`

#### Scenario: После E-stop
- **WHEN** Klipper ушёл в `shutdown` с `Shutdown due to webhooks request`
- **THEN** страница `error` показывает подсказку «E-stop: press Firmware restart»

#### Scenario: Перезагрузка хоста
- **WHEN** на `error` нажата Reboot host и подтверждена
- **THEN** Moonraker получает `machine/reboot`

#### Scenario: Без Moonraker
- **WHEN** Moonraker недоступен и открыта `error` после shutdown
- **THEN** кнопки Restart и Firmware restart видны, Reboot host скрыта

### Requirement: Аварийная остановка
Кнопка E-stop на главной и на странице печати SHALL показывать подтверждение, а после него вызывать метод Klipper `emergency_stop`. Без подтверждения команда MUST NOT отправляться. Страницу `error` SHALL открывать только переход Klipper в `shutdown`: если вызов не прошёл, экран MUST NOT показывать `error`.

#### Scenario: Остановка
- **WHEN** нажата E-stop и подтверждена
- **THEN** Klipper получает `emergency_stop`, после перехода Klipper в `shutdown` экран показывает `error`

#### Scenario: Вызов не прошёл
- **WHEN** нажата E-stop, подтверждена, а Klipper ответил ошибкой
- **THEN** экран остаётся на прежней странице, ошибка записана в журнал
