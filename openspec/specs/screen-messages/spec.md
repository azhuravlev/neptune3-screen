# screen-messages Specification

## Purpose
Сообщения Klipper и макросов на штатном экране: строка состояния M117, диалоги `RESPOND`/`action:prompt`, журнал и предупреждения, а также восстановление после ошибки без компьютера.

## Requirements

### Requirement: M117 в строке состояния
Непустой `display_status.message` SHALL показываться в строке состояния главной и страницы печати вместо текста состояния, пока он не сброшен (`M117` без текста). Каждое новое сообщение SHALL попадать в журнал.

#### Scenario: Макрос пишет статус
- **WHEN** макрос выполняет `M117 Heating bed`
- **THEN** строка состояния показывает `Heating bed`, журнал получает запись с временем

### Requirement: Диалоги макросов
Сервис SHALL разбирать вывод G-кода `// action:prompt_begin <заголовок>`, `prompt_text`, `prompt_button <текст>|<G-код>|<стиль>`, `prompt_footer_button`, `prompt_show`, `prompt_end` и показывать страницу `dialog` с заголовком, текстом и до трёх кнопок. Нажатие кнопки SHALL выполнять её G-код, `prompt_end` или закрытие SHALL возвращать предыдущую страницу. Сообщение `RESPOND TYPE=echo|command` SHALL попадать в журнал, `RESPOND TYPE=error` — в журнал и строку состояния красным.

#### Scenario: Макрос спрашивает
- **WHEN** приходят `action:prompt_begin Filament`, `prompt_text Is filament loaded?`, `prompt_button Yes|RESUME|primary`, `prompt_button No|CANCEL_PRINT|error`, `prompt_show`
- **THEN** экран показывает диалог «Filament» с кнопками Yes и No, по Yes Klipper получает `RESUME`

#### Scenario: Больше трёх кнопок
- **WHEN** макрос объявил пять кнопок
- **THEN** показываются первые три, в журнал пишется предупреждение

### Requirement: Журнал сообщений
Сервис SHALL хранить в памяти последние 30 записей (M117, `RESPOND`, ошибки G-кода, смены состояния Klipper на `shutdown`/`error`) с временем и показывать их на странице `journal`, новые сверху. Новые непрочитанные записи и предупреждения SHALL отмечаться значком в строке состояния, открытие журнала SHALL снимать отметку.

#### Scenario: Ошибка ночью
- **WHEN** G-код вернул ошибку, пока экран никто не смотрел
- **THEN** в строке состояния значок, в журнале запись с временем и текстом ошибки

### Requirement: Предупреждения Klipper и Moonraker
Предупреждения `configfile.warnings` и `server/info` Moonraker SHALL показываться в журнале отдельными записями и отмечаться значком, пока они есть.

#### Scenario: Устаревший параметр конфига
- **WHEN** `configfile.warnings` содержит предупреждение о параметре
- **THEN** журнал показывает его текст, в строке состояния значок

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
