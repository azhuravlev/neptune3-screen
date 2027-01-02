# Spec Delta

## ADDED Requirements

### Requirement: Ожидание перезапуска Klipper
Когда действие с экрана выполняет `SAVE_CONFIG`, экран SHALL сразу показать страницу ожидания с анимацией и текстом о сохранении и перезапуске Klipper. Анимация SHALL идти без участия хоста, пока Klipper недоступен. После возврата Klipper экран SHALL загрузиться заново по требованию «Загрузка экрана» (`screen-link`).

#### Scenario: Сохранить Z-offset
- **WHEN** после Accept нажата Save
- **THEN** экран показывает ожидание с анимацией, Klipper получает `SAVE_CONFIG`, после перезапуска экран загружается и открывает главную

#### Scenario: Сохранить карту
- **WHEN** на `mesh` выбрано Save as `default`
- **THEN** экран показывает ожидание до `BED_MESH_PROFILE SAVE=default` и `SAVE_CONFIG`

#### Scenario: Klipper отказал в сохранении
- **WHEN** Klipper ответил на `SAVE_CONFIG` ошибкой о конфликте с подключённым файлом
- **THEN** экран показывает `error` с этим текстом и кнопкой OK

### Requirement: Klipper не вернулся после сохранения
Если через 60 с после показа ожидания перезапуска экран ещё не загружается, экран SHALL без участия хоста остановить анимацию и написать, что Klipper не отвечает и его надо проверить с компьютера. Касание SHALL открывать главную.

#### Scenario: Ошибка в конфиге
- **WHEN** после `SAVE_CONFIG` Klipper не поднялся из-за ошибки конфига
- **THEN** через 60 с экран пишет, что Klipper не отвечает, анимации нет

#### Scenario: Klipper вернулся вовремя
- **WHEN** Klipper стал `ready` через 20 с
- **THEN** экран загружается, сообщения об отсутствии ответа нет

## MODIFIED Requirements

### Requirement: Снятие карты
Calibrate SHALL предложить прогрев по пресету LEVEL или без прогрева. Прогрев SHALL выставлять цели без ожидания в G-коде, а сервис SHALL ждать их достижения сам, показывая страницу ожидания с текущими температурами и кнопкой Cancel. Cancel во время прогрева SHALL выполнять `TURN_OFF_HEATERS` и возвращать `mesh`; снятие карты тогда MUST NOT начинаться. После прогрева сервис SHALL выполнить `G28` и `BED_MESH_CALIBRATE` с параметрами из конфига; пока идёт снятие, Cancel SHALL быть скрыт. Кнопка E-stop SHALL быть видна на странице ожидания всё время: и при прогреве, и при снятии. После завершения карта SHALL отображаться, а Save SHALL предлагать сохранить её под именем текущего профиля или новым (`BED_MESH_PROFILE SAVE=<имя>`) и выполнить `SAVE_CONFIG` после подтверждения. Во время печати или паузы снятие карты и `SAVE_CONFIG` MUST NOT выполняться.

#### Scenario: Снять и сохранить
- **WHEN** печати нет, выбран прогрев LEVEL, температуры достигнуты, затем Save в профиль `default` и подтверждение
- **THEN** Klipper получает цели LEVEL, `G28`, `BED_MESH_CALIBRATE`, `BED_MESH_PROFILE SAVE=default` и `SAVE_CONFIG`

#### Scenario: Передумал во время прогрева
- **WHEN** идёт прогрев перед снятием карты и нажата Cancel
- **THEN** Klipper получает `TURN_OFF_HEATERS`, не получает `BED_MESH_CALIBRATE`, экран открывает `mesh`

#### Scenario: Попытка во время печати
- **WHEN** идёт печать и нажата Calibrate
- **THEN** Klipper ничего не получает, экран показывает «Not available while printing»

#### Scenario: Остановить пробы
- **WHEN** идёт `BED_MESH_CALIBRATE`, на странице ожидания нажата E-stop и подтверждена
- **THEN** Klipper получает `emergency_stop`, после перехода в `shutdown` экран показывает `error`

#### Scenario: Передумал останавливать
- **WHEN** идёт `BED_MESH_CALIBRATE`, нажата E-stop, затем Cancel в подтверждении
- **THEN** экран возвращается на страницу ожидания с тем же текстом и кнопкой E-stop, снятие карты продолжается

### Requirement: Z-offset зонда мастером Klipper
Вне печати Z-offset SHALL подбираться мастером `PROBE_CALIBRATE`, перед которым всегда выполняется `G28`: состояние `homed_axes` не гарантирует верного Z. Кнопки шага 0.001/0.01/0.1/1 мм и ▲▼ SHALL отправлять `TESTZ Z=+<шаг>` / `TESTZ Z=-<шаг>`. Текущая высота SHALL показываться из `manual_probe.z_position`. Accept SHALL выполнять `ACCEPT` и предлагать Save (`SAVE_CONFIG` с подтверждением), Abort — `ABORT`. Уход со страницы при активном `manual_probe` SHALL выполнять `ABORT`.

#### Scenario: Подобрать и сохранить
- **WHEN** запущен мастер, нажаты шаг 0.1 и ▼ дважды, затем Accept и Save с подтверждением
- **THEN** Klipper получает `G28` и `PROBE_CALIBRATE`, два `TESTZ Z=-0.1`, `ACCEPT` и `SAVE_CONFIG`

#### Scenario: Самый мелкий шаг
- **WHEN** мастер активен, выбран шаг 0.001 и нажата ▲
- **THEN** Klipper получает `TESTZ Z=+0.001`, кнопка 0.001 подсвечена

#### Scenario: Оси уже в home
- **WHEN** `homed_axes` = `xyz` и запущен мастер
- **THEN** Klipper всё равно получает `G28` перед `PROBE_CALIBRATE`

#### Scenario: Ушли со страницы
- **WHEN** мастер активен и нажата «назад»
- **THEN** Klipper получает `ABORT`

### Requirement: Винты стола
Measure SHALL выполнять `G28` и `SCREWS_TILT_CALCULATE` и показывать для каждого винта из `screws_tilt_adjust.results` его имя, поворот в формате Klipper (`CW 00:15`) и цвет: зелёный, если поворот не больше `ok_minutes`, янтарный до `warn_minutes`, красный больше, базовый винт — «base». Во время измерения страница ожидания SHALL показывать кнопку E-stop. Пороги SHALL задаваться в конфиге сервиса (по умолчанию 5 и 15 минут). Без секции `[screws_tilt_adjust]` Measure SHALL быть недоступна с подсказкой подключить `neptune3-screen.cfg`.

#### Scenario: Один винт сильно ушёл
- **WHEN** `SCREWS_TILT_CALCULATE` вернул для `far right` `CW 00:20`, для остальных не больше `00:03`
- **THEN** `far right` показан красным с `CW 00:20`, остальные зелёным, `close left` как base

#### Scenario: Секции нет
- **WHEN** в Klipper нет `screws_tilt_adjust` и нажата Measure
- **THEN** экран показывает подсказку про `[include neptune3-screen.cfg]`, Klipper ничего не получает

#### Scenario: E-stop во время измерения
- **WHEN** нажата Measure и идёт измерение
- **THEN** на странице ожидания видна кнопка E-stop
