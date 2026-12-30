# Исследование: штатный экран Neptune 3 Pro под Klipper

Дата: 2026-12-28.

## Вывод

1. Готовых решений «экран остаётся на плате, MCU пробрасывает UART на хост» два:
   PR Klipper #6444 (закрыт в 2024, Kevin O'Connor предложил внешнюю программу поверх API)
   и `zhangbo010/neptune3pro-klipper-screen-bridge` (11.2026, мост → PTY + форк KlipperLCD).
   Наша ветка `mcu-serial-bridge` в `../klipper` закрывает ту же нишу, но через webhooks API,
   то есть ровно то, что просил Kevin: тонкий мост в MCU и внешняя программа на хосте.
2. Протокол стоковой прошивки экрана N3 задокументирован лучше всего в Marlin
   `Marlin/src/lcd/extui/elegoo_neptune_3/neptune3_tft.cpp` (влито 09.2026).
   Это основа для хостовой части: прошивать экран не нужно.
3. Железо: экран на USART6, TX=PA11, RX=PA12, разъём J33, 115200 8N1.
   **В `src/stm32/serial_bridge.c` для STM32F4 USART6 объявлен только как PC6/PC7.
   Нужна запись `USART6_PA11_PA12` с AF8** (ZNP Robin Nano v2.2, STM32F401RC).

## Протокол стоковой прошивки (TJC4827X243_011, FW 1.4.2)

Гибрид: вниз Nextion-текст, вверх DGUS-подобные кадры.

- Хост → экран: ASCII-команда + `FF FF FF`. Примеры: `page boot`, `page main`,
  `main.va0.val=1` (1=Pro, 2=Plus, 3=Max), `information.sversion.txt="…"`, `com_star`,
  `boot.j0.val=1`, `main.nozzletemp.txt="…"`.
- Экран → хост: `5A A5 <len> <cmd> <addrH> <addrL> <words> <valH> <valL>…`,
  `0x83` READVAR (нажатие), `0x82` WRITEVAR. Адреса: `0x1002` main, `0x1006` speed,
  `0x1026` z-offset, `0x1034` hotend, `0x103A` bed, `0x1044` bed level, `0x1056` load filament.
  Ответ версии: `command_data[0]==0x07`.
- Инициализация: `page boot` → модель → версия → mesh → z-offset. Периодика раз в 2 с
  (`N3_UPDATE_MS 2000`): температуры, вентилятор, датчик филамента.
- Mesh: Pro 6×6 (`N3_MESH_PICC=167`), Plus 7×7 (170), Max 7×9 (191).
- Стандартные Nextion-события (`0x65`, `0x88`) стоковая N3-прошивка не шлёт.
  На Neptune 4 наоборот: та же микросхема, но HMI-проект чистый Nextion.

## Железо ZNP Robin Nano_DW V2.2

- STM32F401RC, HSE 8 МГц, стоковый загрузчик 32 КиБ (0x8008000), прошивка с SD
  как `ZNP_ROBIN_NANO.bin`. Официальный конфиг: `config/printer-elegoo-neptune3-pro-2023.cfg`.
- Экран: USART6, PA11 TX / PA12 RX (AF8), J33 (4P4C). Цвета кабеля со стороны экрана
  (по форку 1nt/KlipperLCD): чёрный 5V, красный GND, зелёный RX, жёлтый TX. Проверить мультиметром.
- Хост: USART1 PA9/PA10 через CH340 (USB) либо USART2 PA2/PA3 на J17.
- При прямом подключении экрана к хосту нужно выпаивать два SMD-резистора у J33
  (стоковый MCU шумит на линии). При мосте через MCU это неактуально.

## Аналоги

| Репо | Что | Лицензия | Прошивка экрана | Для нас |
|---|---|---|---|---|
| [MarlinFirmware/Marlin: extui/elegoo_neptune_3](https://github.com/MarlinFirmware/Marlin/tree/bugfix-2.1.x/Marlin/src/lcd/extui/elegoo_neptune_3) | Спецификация и реализация под сток | GPL-3 | сток 1.4.2 | **Портировать логику в хостовый сервис** |
| [Klipper PR #6444](https://github.com/Klipper3d/klipper/pull/6444), ветка [E4ST2W3ST feature/serial-bridge](https://github.com/E4ST2W3ST/klipper/tree/feature/serial-bridge) | `serial_bridge.py` + `neptune_screen.py` как klippy extras | GPL-3 | сток | Сверить адреса и init-последовательность; код устарел, баг с нечанкованной записью ≥57 байт |
| [zhangbo010/neptune3pro-klipper-screen-bridge](https://github.com/zhangbo010/neptune3pro-klipper-screen-bridge) | Мост USART6 → PTY, 2 файла, `bridge_*` команды | GPL-3 | кастом (KlipperLCD) | Ближайший аналог нашего моста, сверить размеры буферов и поведение при переполнении |
| [joakimtoe/KlipperLCD](https://github.com/joakimtoe/KlipperLCD), форки [1nt](https://github.com/1nt/KlipperLCD), [LapisZuli-prog](https://github.com/LapisZuli-prog/KlipperLCD-Fixed) | Хостовый сервис через `klippy.sock`, экран перепаивается на хост | Apache-2.0 | кастом `.tft` (тот же протокол `5A A5`), шьётся с microSD, ревизия `_011_z05` не помеха (см. ниже) | Взять `lcd.py`: парсер `5A A5` и отправку с `FF FF FF` |
| [OpenNeptune3D/display_connector](https://github.com/OpenNeptune3D/display_connector) | N4: asyncio + Moonraker, библиотека `nextion` | GPL-3 | сток N4 | Ожидает Nextion-события `0x65`, для N3 напрямую не подходит |
| [t1ngyu/neptune-screen](https://github.com/t1ngyu/neptune-screen) | Своя HMI-прошивка + сервис, 512000 baud | нет | кастом | Нет |
| [Desuuuu/klipper dgus-display](https://github.com/Desuuuu/klipper/tree/dgus-display) | `[t5uid1]` для DWIN | GPL-3 | DWIN | Нет: экран TJC, DGUS-reloaded окирпичивает чип |
| [jpcurti/ender3-v3-se-klipper-with-display](https://github.com/jpcurti/ender3-v3-se-klipper-with-display) | Самое живое семейство на serial_bridge из PR #6444 | GPL-3 | сток Creality | Пример структуры klippy-extra поверх моста |

Официальные прошивки экрана для сверки: [NARUTOfzr/Neptune_3_Pro_Plus_Max](https://github.com/NARUTOfzr/Neptune_3_Pro_Plus_Max),
[Elegoo support files](https://us.elegoo.com/blogs/3d-printing/elegoo-neptune-3-pro-plus-max-fdm-3d-printer-support-files).

## Проверка сервиса на принтере (2026-12-30)

Neptune 3 Pro, ZNP Robin Nano DW v2.2, хост Orange Pi One (Python 3.12), Klipper `v0.14.0-20-g57330fa0` + `mcu-serial-bridge`, экран со стоковой прошивкой 1.4.2. Сервис запускался вручную: `PYTHONPATH=~/neptune3-screen/src python3 -m neptune3_screen`.

- Работает: загрузка экрана и переподключение после перезапуска Klipper, температуры, преднагрев и охлаждение, пресеты включая LEVEL, список файлов и запуск печати, пауза, продолжение, отмена, страница печати, калибровка, Z-offset, оси, подсветка, advanced settings.
- `com_star` при загрузке не нужен: экран принимает загрузку и нажатия без него. Marlin шлёт его только для восстановления после сбоя питания.
- Найдено на железе и исправлено: подсветка с `initial_white: 1.0` показывалась инвертированной (состояние теперь отправляется при загрузке и при изменении); `SET_LED` ждал очереди движений (теперь `SYNC=0`); кнопки LEVEL (`0x1032` = `17`) и advanced settings (`0x103E` = `13`) не обрабатывались.
- Экран сам опрашивает температуры (`0x1044` = `11` раз в 0,5 с на странице преднагрева), предлагает аппаратный тест после `page main` (`0x2202` = `0x0F`) и листает список файлов сам (`0x2198` = `2…9`).
- Не выяснено: загрузочная анимация (`page boot`, `boot.j0.val`) на экране не видна, хотя команды уходят.
- Пока свет и другие G-коды ждут окончания `M109`/`M190`: Klipper выполняет G-коды последовательно.

## Перепрошивка экрана (проверено 2026-12-30)

- Миф «кастомные `.tft` не шьются на `_011_z05`» растёт из [KlipperLCD#7](https://github.com/joakimtoe/KlipperLCD/issues/7). Автор сам закрыл его: файл был скачан битым, из zip всё прошилось. Та же ошибка «Model does not match TJC4827X243_011C» бывает и со стоковой прошивкой при битом скачивании ([NARUTOfzr#24](https://github.com/NARUTOfzr/Neptune_3_Pro_Plus_Max/issues/24), [#42](https://github.com/NARUTOfzr/Neptune_3_Pro_Plus_Max/issues/42)).
- Плата `_011_z05` представляется загрузчику как `TJC4827X243_011C`. Экран Neptune 4 — тоже `TJC4827X243_011-Z05` ([r6e.dev](https://r6e.dev/neptune_4/hardware.html)).
- Связка «мост USART6 через MCU + `.tft` KlipperLCD 20240129» работает у [zhangbo010](https://github.com/zhangbo010/neptune3pro-klipper-screen-bridge) на той же плате ZNP Robin Nano DW v2.2.
- Риски: нужна разборка экрана (4 винта) для microSD; неудачная загрузка не кирпичит, стоковую 1.4.2 можно вернуть. Править UI можно только в китайском USART HMI. Прошивка по serial через мост на 115200 займёт 20+ минут (оценка), SD надёжнее.
- Плата экрана проверенного принтера (вскрыт 2026-12-30): контроллер **AiHMI T7** (`2421`, `N8V12110`), flash **FM25Q128AI3** (16 МБ), **ёмкостный** тач на I2C (шлейф `GND SDA SCL RST INT VDD`) — отсюда суффикс `C` в модели `TJC4827X243_011C`; матрица `0430A029V1` 4,3" 480×272; разъём `VCC TX RX GND`, 5 В; слот microSD доступен без снятия платы; строки модели на плате нет. Чип и flash те же, что у экрана Neptune 4. Проект HMI собирать под `TJC4827X243_011C`.
- Решение на 2026-12-30: сначала всё, что умеет стоковая прошивка (`doc/capabilities.md`), перепрошивка — следующим шагом, если стокового интерфейса не хватит.

## Что делать дальше

1. В `../klipper` добавить `USART6_PA11_PA12` (AF8) в таблицу STM32F4 в `src/stm32/serial_bridge.c`.
2. Хостовый сервис на Python: подписка `serial_bridge/subscribe`, парсер `5A A5`,
   init-последовательность и 2-секундная периодика из Marlin, состояние принтера через
   Moonraker или `klippy.sock`.
3. Проверить на железе порядок пинов J33 и ответ версии экрана.

## Неопределённости

- Порядок контактов J33 нигде не описан текстом.
- Ветка `_version >= 142` в `neptune_screen.py` из PR #6444 проверена по выдержкам.
