# Spec Delta

## MODIFIED Requirements

### Requirement: Список файлов и запуск печати
Нажатия `0x1002` = `1` и `6` SHALL заполнять `file<страница>.t<i>.txt` (страница `i / 5 + 1`, `i` от 0 до 24) именами до 25 файлов `.gcode`/`.gco` из корня каталога G-кодов, новые первыми, имена как в `printpause.t0.txt`; лишние поля MUST очищаться. На `1` сервис SHALL отправить `page file1`, если файлы есть, иначе `page nosdcard`. Во время печати или паузы `0x1002` = `1` SHALL вместо этого отправить имя файла, данные страницы печати и `page printpause`. Нажатие `0x2199` = `n` SHALL выбрать файл `n-1` и отправить `askprint.t0.txt`, `printpause.t0.txt` и `page askprint`. Нажатие `0x2198` = `1` SHALL запустить выбранный файл через `SDCARD_PRINT_FILE` и отправить `printpause.t0.txt`, нулевой прогресс, `leveldata.z_offset.val`, `page printpause`, `restFlag2=0`; при отсутствии филамента вместо запуска SHALL отправить `page nofilament`. Нажатие `0x2198` = `10` SHALL отправить `page main`.

#### Scenario: Пользователь печатает файл с экрана
- **WHEN** в каталоге G-кодов есть `cube.gcode` и приходят `0x1002` = `1`, `0x2199` = `1`, `0x2198` = `1`
- **THEN** экран показывает `cube` в `file1.t0.txt`, затем `page askprint`, затем Klipper получает `SDCARD_PRINT_FILE FILENAME="cube.gcode"`, экран переходит на `page printpause`

#### Scenario: Филамент закончился
- **WHEN** датчик филамента включён и не видит филамент, приходит `0x2198` = `1`
- **THEN** экран получает `page nofilament`, печать не запускается

#### Scenario: Вернуться к печати с главной
- **WHEN** идёт печать `cube.gcode`, запущенная из Fluidd, и на главной нажата «Печать» (`0x1002` = `1`)
- **THEN** экран получает `printpause.t0.txt="cube"`, прогресс и время печати и `page printpause`, список файлов не открывается
