# screen-calibration Specification

## Purpose
Обслуживание стола и нагревателей со штатного экрана командами Klipper: карта стола и её профили, Z-offset зонда, винты стола и PID, так же, как это делается во Fluidd.

## Requirements

### Requirement: Карта стола из конфига Klipper
Страница `mesh` SHALL показывать активную карту (`bed_mesh.probed_matrix`, а если её нет — `mesh_matrix`) сеткой того размера, что задан в `[bed_mesh]`, с цветом ячеек по шкале от минимума к максимуму. Под сеткой SHALL быть минимум, максимум, размах в мм и имя активного профиля. Сетка SHALL перерисовываться при каждом показе страницы и при изменении карты в Klipper. Без карты страница SHALL показывать «No mesh».

#### Scenario: Карта 6×6
- **WHEN** в Klipper загружен профиль `default` с картой 6×6 от −0.04 до 0.24 мм и открыта `mesh`
- **THEN** экран получает 36 залитых ячеек, `min -0.04`, `max 0.24`, `range 0.28` и `default`

#### Scenario: Другой размер сетки
- **WHEN** в `[bed_mesh]` задано `probe_count: 9,9` и карта снята
- **THEN** экран показывает сетку 9×9 без изменения прошивки

### Requirement: Профили карты
Кнопка Profiles SHALL показывать список `bed_mesh.profiles` с отметкой активного. Выбранный профиль SHALL загружаться через `BED_MESH_PROFILE LOAD=<имя>`, удаляться через `BED_MESH_PROFILE REMOVE=<имя>` после подтверждения. Clear SHALL выполнять `BED_MESH_CLEAR`. После загрузки профиля экран SHALL оставаться на `mesh` и крупно (не меньше 24 px) зелёным показывать в строке профиля `<имя> loaded`, пока страница открыта или не загружен другой профиль.

#### Scenario: Загрузить горячий профиль
- **WHEN** в списке есть `default` и `default-hot`, выбран `default-hot`
- **THEN** Klipper получает `BED_MESH_PROFILE LOAD=default-hot`, экран остаётся на `mesh` с картой `default-hot` и зелёной надписью `default-hot loaded`

### Requirement: Снятие карты
Calibrate SHALL предложить прогрев по пресету LEVEL или без прогрева. Прогрев SHALL выставлять цели без ожидания в G-коде, а сервис SHALL ждать их достижения сам, показывая страницу ожидания с текущими температурами и кнопкой Cancel. Cancel во время прогрева SHALL выполнять `TURN_OFF_HEATERS` и возвращать `mesh`; снятие карты тогда MUST NOT начинаться. После прогрева сервис SHALL выполнить `G28` и `BED_MESH_CALIBRATE` с параметрами из конфига; пока идёт снятие, Cancel SHALL быть скрыт, а страница ожидания — сообщать, что прервать можно только Emergency stop. После завершения карта SHALL отображаться, а Save SHALL предлагать сохранить её под именем текущего профиля или новым (`BED_MESH_PROFILE SAVE=<имя>`) и выполнить `SAVE_CONFIG` после подтверждения. Во время печати или паузы снятие карты и `SAVE_CONFIG` MUST NOT выполняться.

#### Scenario: Снять и сохранить
- **WHEN** печати нет, выбран прогрев LEVEL, температуры достигнуты, затем Save в профиль `default` и подтверждение
- **THEN** Klipper получает цели LEVEL, `G28`, `BED_MESH_CALIBRATE`, `BED_MESH_PROFILE SAVE=default` и `SAVE_CONFIG`

#### Scenario: Передумал во время прогрева
- **WHEN** идёт прогрев перед снятием карты и нажата Cancel
- **THEN** Klipper получает `TURN_OFF_HEATERS`, не получает `BED_MESH_CALIBRATE`, экран открывает `mesh`

#### Scenario: Попытка во время печати
- **WHEN** идёт печать и нажата Calibrate
- **THEN** Klipper ничего не получает, экран показывает «Not available while printing»

### Requirement: Z-offset зонда мастером Klipper
Вне печати Z-offset SHALL подбираться мастером `PROBE_CALIBRATE`, перед которым всегда выполняется `G28`: состояние `homed_axes` не гарантирует верного Z. Кнопки шага 0.01/0.1/1 мм и ▲▼ SHALL отправлять `TESTZ Z=+<шаг>` / `TESTZ Z=-<шаг>`. Текущая высота SHALL показываться из `manual_probe.z_position`. Accept SHALL выполнять `ACCEPT` и предлагать Save (`SAVE_CONFIG` с подтверждением), Abort — `ABORT`. Уход со страницы при активном `manual_probe` SHALL выполнять `ABORT`.

#### Scenario: Подобрать и сохранить
- **WHEN** запущен мастер, нажаты шаг 0.1 и ▼ дважды, затем Accept и Save с подтверждением
- **THEN** Klipper получает `G28` и `PROBE_CALIBRATE`, два `TESTZ Z=-0.1`, `ACCEPT` и `SAVE_CONFIG`

#### Scenario: Оси уже в home
- **WHEN** `homed_axes` = `xyz` и запущен мастер
- **THEN** Klipper всё равно получает `G28` перед `PROBE_CALIBRATE`

#### Scenario: Ушли со страницы
- **WHEN** мастер активен и нажата «назад»
- **THEN** Klipper получает `ABORT`

### Requirement: Винты стола
Measure SHALL выполнять `G28` и `SCREWS_TILT_CALCULATE` и показывать для каждого винта из `screws_tilt_adjust.results` его имя, поворот в формате Klipper (`CW 00:15`) и цвет: зелёный, если поворот не больше `ok_minutes`, янтарный до `warn_minutes`, красный больше, базовый винт — «base». Пороги SHALL задаваться в конфиге сервиса (по умолчанию 5 и 15 минут). Без секции `[screws_tilt_adjust]` Measure SHALL быть недоступна с подсказкой подключить `neptune3-screen.cfg`.

#### Scenario: Один винт сильно ушёл
- **WHEN** `SCREWS_TILT_CALCULATE` вернул для `far right` `CW 00:20`, для остальных не больше `00:03`
- **THEN** `far right` показан красным с `CW 00:20`, остальные зелёным, `close left` как base

#### Scenario: Секции нет
- **WHEN** в Klipper нет `screws_tilt_adjust` и нажата Measure
- **THEN** экран показывает подсказку про `[include neptune3-screen.cfg]`, Klipper ничего не получает

### Requirement: Ручная регулировка винтов
Manual на странице `screws` SHALL запускать `G28` и `BED_SCREWS_ADJUST` и показывать имя текущего винта из `[bed_screws]` с кнопками Adjusted, Accept и Abort (`ADJUSTED`, `ACCEPT`, `ABORT`).

#### Scenario: Проход по бумажке
- **WHEN** нажата Manual, затем Accept на каждом винте
- **THEN** Klipper получает `G28` и `BED_SCREWS_ADJUST` и по `ACCEPT` на каждый винт, экран показывает имя следующего винта

### Requirement: PID нагревателей
Страница `pid` SHALL запускать `PID_CALIBRATE HEATER=extruder TARGET=<T>` или `HEATER=heater_bed TARGET=<T>` с температурой, введённой на экране (по умолчанию 210 и 60), показывать текущую температуру во время калибровки и после завершения предлагать Save (`SAVE_CONFIG` с подтверждением). Во время печати калибровка MUST NOT запускаться.

#### Scenario: PID сопла
- **WHEN** печати нет, выбрано сопло, T = 220, нажата Start, после завершения Save с подтверждением
- **THEN** Klipper получает `PID_CALIBRATE HEATER=extruder TARGET=220`, затем `SAVE_CONFIG`
