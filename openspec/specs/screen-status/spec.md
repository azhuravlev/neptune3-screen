# screen-status Specification

## Purpose
Определяет, какое состояние принтера и когда сервис показывает на штатном экране Neptune 3 Pro, чтобы экран отражал то, что происходит в Klipper.

## Requirements

### Requirement: Температуры на главном экране
После загрузки экрана сервис SHALL раз в 2 с отправлять `main.nozzletemp.txt="<текущая> / <целевая>"` и `main.bedtemp.txt="<текущая> / <целевая>"` в целых градусах, а также `set.va0.val=<1 если вентилятор крутится, иначе 0>`.

#### Scenario: Плановое обновление
- **WHEN** сопло 25.6 °C при цели 0, стол 60.2 °C при цели 60
- **THEN** экран получает `main.nozzletemp.txt="25 / 0"` и `main.bedtemp.txt="60 / 60"`

### Requirement: Страница печати
Пока Klipper печатает или стоит на паузе, сервис SHALL раз в 2 с отправлять `printpause.printspeed.txt`, `printpause.fanspeed.txt` (0–255), `printpause.zvalue.val` (Z×10), `printpause.printtime.txt="<ч> h <мин> min"`, `printpause.printprocess.val` и `printpause.printvalue.txt` (прогресс в процентах).

#### Scenario: Идёт печать
- **WHEN** печать идёт 1 ч 5 мин, прогресс 42 %, скорость 100 %, Z = 3.2 мм
- **THEN** экран получает `printpause.printtime.txt="1 h 5 min"`, `printpause.printprocess.val=42`, `printpause.printspeed.txt="100"`, `printpause.zvalue.val=32`

#### Scenario: Экран запросил данные печати
- **WHEN** приходит нажатие `0x1044` = `10`
- **THEN** сервис сразу отправляет данные страницы печати, не дожидаясь планового обновления

### Requirement: Начало печати
Когда состояние печати Klipper переходит в `printing` не из `paused`, сервис SHALL отправить `printpause.t0.txt="<имя файла без расширения>"`, `restFlag1=0`, `restFlag2=1`, `page printpause`. Кавычки в имени MUST заменяться на апострофы, имя длиннее 39 символов MUST обрезаться до 37 с добавлением `..`.

#### Scenario: Печать запущена из Mainsail
- **WHEN** состояние печати меняется с `standby` на `printing` для файла `cube "v2".gcode`
- **THEN** экран получает `printpause.t0.txt="cube 'v2'"` и переходит на `page printpause`

### Requirement: Окончание печати
Когда состояние печати становится `complete`, сервис SHALL отправить `printpause.printprocess.val=100`, `printpause.printvalue.txt="100"`, `page printfinish`. Когда состояние становится `cancelled` или `error`, сервис SHALL отправить `page main`.

#### Scenario: Печать завершилась
- **WHEN** состояние печати меняется на `complete`
- **THEN** экран показывает `page printfinish` со 100 %

#### Scenario: Печать отменена из Mainsail
- **WHEN** состояние печати меняется на `cancelled`
- **THEN** экран переходит на `page main`

### Requirement: Повторное открытие страницы печати
Когда приходит нажатие `0x1044` = `22`, сервис SHALL отправить `main.va0.val=1`, имя текущего файла в `printpause.t0.txt` и текущий прогресс в `printpause.printprocess.val` и `printpause.printvalue.txt`.

#### Scenario: Пользователь вернулся на страницу печати
- **WHEN** во время печати приходит нажатие `0x1044` = `22`
- **THEN** экран получает имя файла и прогресс

### Requirement: Ответы на опросы экрана
Нажатие `0x1044` = `11` (экран опрашивает температуры, пока открыт преднагрев) SHALL отправлять `main.nozzletemp.txt` и `main.bedtemp.txt`. Нажатие `0x110E` (смена страницы) SHALL отправлять `leveldata.z_offset.val`. Нажатие `0x2202` = `0x0F` (предложение аппаратного теста после `page main`) SHALL игнорироваться без записи в лог.

#### Scenario: Открыта страница преднагрева
- **WHEN** приходит `0x1044` = `11`
- **THEN** экран получает текущие температуры сопла и стола

### Requirement: Страницы ошибок
Когда Klipper уходит в `shutdown` или `error`, сервис SHALL до переподключения показать страницу ошибки по `webhooks.state_message`: нагрев сопла или стола не идёт (`not heating at expected rate`) — `page err_nozzleheat` или `page err_bedheat`; температура вне диапазона (`ADC out of range`) — `page err_heatfail`; при других сообщениях страница не меняется. Ошибка G-кода homing (`No trigger on`) SHALL показывать `page err_homefail`, ошибка зонда (`Probe triggered prior to movement`, `No trigger on probe`) — `page err_probefail`.

#### Scenario: Сопло не греется
- **WHEN** Klipper уходит в `shutdown` с сообщением `Heater extruder not heating at expected rate`
- **THEN** экран получает `page err_nozzleheat`

#### Scenario: Концевик не сработал
- **WHEN** Klipper отвечает на `G28` ошибкой `No trigger on x after full movement`
- **THEN** экран получает `page err_homefail`
