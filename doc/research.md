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
| [joakimtoe/KlipperLCD](https://github.com/joakimtoe/KlipperLCD), форки [1nt](https://github.com/1nt/KlipperLCD), [LapisZuli-prog](https://github.com/LapisZuli-prog/KlipperLCD-Fixed) | Хостовый сервис через `klippy.sock`, экран перепаивается на хост | Apache-2.0 | кастом `.tft`, не шьётся на ревизии `_011_z05` | Взять `lcd.py`: парсер `5A A5` и отправку с `FF FF FF` |
| [OpenNeptune3D/display_connector](https://github.com/OpenNeptune3D/display_connector) | N4: asyncio + Moonraker, библиотека `nextion` | GPL-3 | сток N4 | Ожидает Nextion-события `0x65`, для N3 напрямую не подходит |
| [t1ngyu/neptune-screen](https://github.com/t1ngyu/neptune-screen) | Своя HMI-прошивка + сервис, 512000 baud | нет | кастом | Нет |
| [Desuuuu/klipper dgus-display](https://github.com/Desuuuu/klipper/tree/dgus-display) | `[t5uid1]` для DWIN | GPL-3 | DWIN | Нет: экран TJC, DGUS-reloaded окирпичивает чип |
| [jpcurti/ender3-v3-se-klipper-with-display](https://github.com/jpcurti/ender3-v3-se-klipper-with-display) | Самое живое семейство на serial_bridge из PR #6444 | GPL-3 | сток Creality | Пример структуры klippy-extra поверх моста |

Официальные прошивки экрана для сверки: [NARUTOfzr/Neptune_3_Pro_Plus_Max](https://github.com/NARUTOfzr/Neptune_3_Pro_Plus_Max),
[Elegoo support files](https://us.elegoo.com/blogs/3d-printing/elegoo-neptune-3-pro-plus-max-fdm-3d-printer-support-files).

## Что делать дальше

1. В `../klipper` добавить `USART6_PA11_PA12` (AF8) в таблицу STM32F4 в `src/stm32/serial_bridge.c`.
2. Хостовый сервис на Python: подписка `serial_bridge/subscribe`, парсер `5A A5`,
   init-последовательность и 2-секундная периодика из Marlin, состояние принтера через
   Moonraker или `klippy.sock`.
3. Проверить на железе порядок пинов J33 и ответ версии экрана.

## Неопределённости

- Порядок контактов J33 нигде не описан текстом.
- Ветка `_version >= 142` в `neptune_screen.py` из PR #6444 проверена по выдержкам.
