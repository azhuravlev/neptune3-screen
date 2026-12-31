# Spec Delta

## ADDED Requirements

### Requirement: Список файлов
Страница `files` SHALL показывать G-код-файлы корня каталога (`server/files/list` Moonraker) без ограничения количества, новые первыми, по 5 строк: миниатюра 52×52, имя, время печати, вес и дата из `server/files/metadata`. ▲▼ SHALL листать страницы с номером `<N>/<всего>`. Миниатюры SHALL передаваться после текста строк и только для показанной страницы. Без файлов SHALL показываться «No files».

#### Scenario: 12 файлов
- **WHEN** в каталоге 12 файлов и открыта `files`
- **THEN** экран показывает 5 самых новых и `1/3`, по ▼ — следующие 5 и `2/3`

#### Scenario: Метаданные
- **WHEN** у файла `estimated_time` 2548 с, `filament_weight_total` 12.3, дата изменения 31.12
- **THEN** строка показывает `42m · 12 g · 31 Dec`

### Requirement: Запуск печати с экрана
Выбор строки SHALL открывать `askprint` с миниатюрой 160, именем, временем и весом. Print SHALL запускать `SDCARD_PRINT_FILE FILENAME="<путь>"`, Cancel — возвращать список. При включённом датчике филамента без филамента печать MUST NOT запускаться, экран SHALL показывать «No filament».

#### Scenario: Запуск
- **WHEN** выбран `cube.gcode` и нажата Print
- **THEN** Klipper получает `SDCARD_PRINT_FILE FILENAME="cube.gcode"`, экран переходит на `printpause`

### Requirement: История печатей
History SHALL показывать последние 10 заданий из `server/history/list` с именем, статусом (completed, cancelled, error, цветом), длительностью и датой. Выбор задания с существующим файлом SHALL открывать `askprint` для этого файла.

#### Scenario: Ночная печать отменилась
- **WHEN** последнее задание в истории `cancelled` через 3 ч
- **THEN** первая строка History показывает имя, красный `cancelled` и `3h 0m`

### Requirement: Print again
Плитка последнего файла на главной SHALL показывать последний напечатанный файл (первое задание истории, а без Moonraker — `print_stats.filename`) с миниатюрой и открывать `askprint` для него. Если файла больше нет, плитка SHALL быть скрыта.

#### Scenario: Повтор
- **WHEN** последним печатался `cube.gcode` и нажата плитка
- **THEN** экран показывает `askprint` для `cube.gcode`

### Requirement: Быстрые действия главной
Кнопки главной SHALL выполнять: Home — `G28`; Motors off — `M84` (во время печати MUST NOT); Light — переключение подсветки (`SET_LED … SYNC=0`) с отображением состояния, в том числе изменённого не с экрана; Files, Prepare, Calibrate, Macros, Settings — открытие разделов.

#### Scenario: Свет
- **WHEN** подсветка выключена и нажата Light
- **THEN** Klipper получает `SET_LED` с яркостью 1, кнопка показывает включённый свет

#### Scenario: Моторы во время печати
- **WHEN** идёт печать и нажата Motors off
- **THEN** Klipper ничего не получает

### Requirement: Избранные макросы
Главная SHALL показывать до 4 макросов из `favorite_macros` конфига сервиса, существующих в Klipper; нажатие SHALL выполнять макрос. Без настройки SHALL показываться первые 4 макроса без `_` в начале.

#### Scenario: Макрос из конфига
- **WHEN** в конфиге `favorite_macros: LOAD_FILAMENT, PRINT_START` и нажата первая кнопка
- **THEN** Klipper получает `LOAD_FILAMENT`

### Requirement: Tune во время печати
Tune SHALL позволять выбрать сопло, стол, обдув, скорость, поток или Z-offset, шаг (температура 1/5/10 °C, проценты 1/5/10, Z 0.01/0.05/0.1 мм) и менять значение ▲▼:
- температура — цель в пределах 0…`max_temp`;
- скорость — `M220` 10–300 %;
- поток — `M221` 50–200 %;
- обдув — `M106` 0–100 % (S = % × 2.55);
- Z — `SET_GCODE_OFFSET Z_ADJUST=±<шаг> MOVE=1`.

Apply to probe SHALL выполнять `Z_OFFSET_APPLY_PROBE` и сообщать, что сохранение — после печати через `SAVE_CONFIG`.

#### Scenario: Стол +5
- **WHEN** выбран стол, шаг 5, цель 60, нажата ▲
- **THEN** цель стола становится 65

#### Scenario: Опустить сопло на первом слое
- **WHEN** выбран Z, шаг 0.01, нажата ▼
- **THEN** Klipper получает `SET_GCODE_OFFSET Z_ADJUST=-0.01 MOVE=1`

### Requirement: Exclude object
Objects SHALL показывать список объектов из `exclude_object.objects` с отметкой исключённых и текущего. Выбор объекта и подтверждение SHALL выполнять `EXCLUDE_OBJECT NAME=<имя>`. Если объектов нет, SHALL показываться подсказка включить «Label objects» в слайсере.

#### Scenario: Деталь оторвалась
- **WHEN** в печати объекты `part_1` и `part_2`, выбран `part_2` и подтверждён
- **THEN** Klipper получает `EXCLUDE_OBJECT NAME=part_2`, в списке `part_2` отмечен исключённым

### Requirement: Пауза на слое
Pause at layer SHALL принимать номер слоя N (больше текущего) и при первом достижении слоя N сервис SHALL выполнить `PAUSE`. Заданная пауза SHALL показываться на странице печати и сниматься кнопкой или окончанием печати.

#### Scenario: Смена цвета
- **WHEN** задан слой 120, текущий слой становится 120
- **THEN** Klipper получает `PAUSE` один раз, отметка паузы на слое снимается

### Requirement: Именованные позиции
Страница `positions` SHALL показывать позиции из секций `[position <имя>]` конфига сервиса и по нажатию выполнять `G28` (если оси не в home) и `G1 X Y Z F`. Во время печати позиции MUST NOT выполняться.

#### Scenario: Парковка для чистки сопла
- **WHEN** в конфиге `[position park]` x 117, y 220, z 60, оси в home, нажата `park`
- **THEN** Klipper получает перемещение в X117 Y220 Z60

### Requirement: Филамент через макросы
Load и Unload на странице `filament` SHALL выполнять `LOAD_FILAMENT TEMP=<T>` и `UNLOAD_FILAMENT TEMP=<T>`, где T — сопло выбранного пресета. Если макроса нет в Klipper, кнопка SHALL быть недоступна. Во время печати кнопки SHALL быть доступны только на паузе.

#### Scenario: Загрузить PETG
- **WHEN** выбран пресет PETG (220) и нажата Load
- **THEN** Klipper получает `LOAD_FILAMENT TEMP=220`

### Requirement: Ручная экструзия
Страница `filament` SHALL выдавливать и втягивать выбранную длину 10/50/100 мм со скоростью 5 мм/с (`M83`, `G1 E±<мм> F300`), Purge SHALL выдавливать 50 мм. Если сопло холоднее `min_extrude_temp`, сервис SHALL предложить нагреть до пресета и MUST NOT отправлять экструзию.

#### Scenario: Холодное сопло
- **WHEN** сопло 30 °C и нажата Extrude 10
- **THEN** экран предлагает нагрев, Klipper ничего не получает

### Requirement: Настройки
Страница `set` SHALL содержать: Console & Macros, Temperature presets, Filament sensor (вкл/выкл `SET_FILAMENT_SENSOR`), Reset presets (с подтверждением), Key sound, Brightness и время гашения, About. Яркость и время гашения SHALL сохраняться в EEPROM экрана.

#### Scenario: Сброс пресетов
- **WHEN** нажата Reset presets и подтверждена
- **THEN** пресеты возвращаются к значениям по умолчанию и сохраняются в файл состояния

### Requirement: About
About SHALL показывать версии сервиса, прошивки экрана и Klipper, IP хоста и QR-код со ссылкой `http://<IP>/` на Fluidd.

#### Scenario: QR
- **WHEN** IP хоста 192.168.8.191 и открыт About
- **THEN** экран показывает `192.168.8.191` и QR со ссылкой `http://192.168.8.191/`

## MODIFIED Requirements

### Requirement: Пауза
Кнопка Pause на странице печати во время печати SHALL выполнять `PAUSE` без подтверждения, подпись кнопки SHALL меняться на Resume, строка состояния — на `Paused`.

#### Scenario: Пользователь ставит печать на паузу
- **WHEN** во время печати нажата Pause
- **THEN** Klipper получает `PAUSE`, кнопка показывает Resume

#### Scenario: Пауза без печати
- **WHEN** печати нет и пришло нажатие Pause
- **THEN** Klipper ничего не получает

### Requirement: Продолжение
Кнопка Resume на паузе SHALL выполнять `RESUME`, подпись SHALL возвращаться к Pause.

#### Scenario: Продолжить печать
- **WHEN** печать на паузе и нажата Resume
- **THEN** Klipper получает `RESUME`

### Requirement: Отмена печати
Кнопка Stop SHALL показывать подтверждение «Stop print?»; подтверждение SHALL выполнять `CANCEL_PRINT`, отказ — возвращать страницу печати без действий.

#### Scenario: Пользователь отменяет печать
- **WHEN** во время печати нажата Stop и подтверждена
- **THEN** Klipper получает `CANCEL_PRINT`, после отмены экран открывает главную

#### Scenario: Пользователь передумал
- **WHEN** нажата Stop, затем отказ
- **THEN** экран возвращается на страницу печати, G-код не выполняется

### Requirement: Превью модели
Миниатюра файла SHALL передаваться в глобальную строку `printpause.va1` кусками по 512 символов с паузой, если там нет миниатюры этого файла. Источник по порядку:
- наибольшая миниатюра из метаданных Moonraker (PNG в `.thumbs`);
- строки `;simage:` в начале файла;
- PNG-миниатюра в заголовке G-кода.

Перекодируется в ColPic 160×160. На `askprint` и `printpause` SHALL рисоваться из `va1` (`close()`, `aph=127`, `write`). Без миниатюры буфер SHALL скрываться (`close()`, `aph=0`).

#### Scenario: Файл без миниатюры
- **WHEN** у файла нет миниатюр ни в метаданных, ни в G-коде
- **THEN** экран получает `printpause.cp0.close()` и `printpause.cp0.aph=0`

#### Scenario: Миниатюра уже передана
- **WHEN** файл выбран на экране (миниатюра показана на `askprint`), затем запущен
- **THEN** данные повторно не передаются, `printpause` рисует миниатюру из `va1`

#### Scenario: Файл Orca с PNG
- **WHEN** печать запускается для файла Orca, у которого Moonraker нашёл миниатюры 48×48 и 300×300
- **THEN** экран получает ColPic из миниатюры 300×300 и `printpause.cp0.write(printpause.va1.txt)`

### Requirement: Оси и homing
Страница `premove` (открывается из Prepare → Move) SHALL работать как прежде: `0x1046` = `1`, `2`, `3` задают шаг 0,1, 1, 10 мм; `4` выполняет `G28`, показывает ожидание и возвращает `premove`; `5`, `6`, `7` выполняют `G28 X`, `G28 Y`, `G28 Z`. Нажатия `0x1048`, `0x104A`, `0x104C` со значением `1` SHALL сдвигать X, Y, Z на шаг в плюс, с другим значением — в минус, не выходя за `axis_minimum`/`axis_maximum`.

#### Scenario: Сдвинуть X на 10 мм
- **WHEN** X в позиции 100 из 0…235, приходят `0x1046` = `3`, `0x1048` = `1`
- **THEN** Klipper получает перемещение X на +10 мм

#### Scenario: Упор в границу
- **WHEN** X в позиции 230 из 0…235, шаг 10, приходит `0x1048` = `1`
- **THEN** Klipper получает перемещение X на +5 мм

## REMOVED Requirements

### Requirement: Подстройка температуры во время печати
**Reason**: Страница `adjusttemp` заменена на Tune.
**Migration**: Требование «Tune во время печати».

### Requirement: Z-offset
**Reason**: Страница `adjustzoffset` со сдвигом G-кода заменена на Z в Tune и мастер `PROBE_CALIBRATE`.
**Migration**: «Tune во время печати» и «Z-offset зонда мастером Klipper» (`screen-calibration`).

### Requirement: Список файлов и запуск печати
**Reason**: Пять страниц `file1…file5` по 5 файлов заменены одной страницей `files` с данными Moonraker.
**Migration**: «Список файлов», «Запуск печати с экрана».

### Requirement: Повторная печать
**Reason**: Кнопка `0x100C` = `3` была на странице окончания Elegoo.
**Migration**: «Print again» и кнопка Print again на `printfinish`.

### Requirement: Скорость, поток и вентилятор во время печати
**Reason**: Страница `adjustspeed` заменена на Tune, обдув в процентах.
**Migration**: «Tune во время печати».

### Requirement: Калибровка стола
**Reason**: Логика Marlin (сетка 6×6, точки ручного выравнивания, сохранение в `default`) заменена командами Klipper.
**Migration**: `screen-calibration`.

### Requirement: Сохранение Z-offset
**Reason**: Кнопка Save на `leveldata_36` уходит вместе со страницей.
**Migration**: «Z-offset зонда мастером Klipper» и Apply to probe в Tune.

### Requirement: Филамент
**Reason**: Подача и втягивание на `prefilament` заменены макросами хозяина и ручной экструзией.
**Migration**: «Филамент через макросы», «Ручная экструзия».

### Requirement: Вентилятор, подсветка и настройки
**Reason**: Меню настроек Elegoo заменено новой страницей `set`, свет — на главной и странице печати.
**Migration**: «Настройки», «Быстрые действия главной».

### Requirement: Advanced settings
**Reason**: Лимиты скоростей, шаги экструдера и восстановление после сбоя питания с экрана не нужны: они живут до перезапуска или отсутствуют в Klipper.
**Migration**: `SET_VELOCITY_LIMIT` и `rotation_distance` — во Fluidd и `printer.cfg`.

### Requirement: Миниатюры в списке файлов
**Reason**: Страницы `file1…file5` и рукопожатие интерфейса 1 уходят.
**Migration**: «Список файлов».

### Requirement: Выход из списка файлов
**Reason**: Кнопка `0x2183` была на `file1…file5`.
**Migration**: «Список файлов» (назад — кнопка страницы `files`).
