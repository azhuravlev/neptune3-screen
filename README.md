# neptune3-screen

Управление штатным сенсорным экраном Elegoo Neptune 3 Pro из Klipper без пайки.

## Идея

Экран Neptune 3 Pro подключён к UART платы ZNP Robin Nano v2.2 (STM32F401).
Klipper из ветки `mcu-serial-bridge` (форк в `klipper/`, отдельный репозиторий) умеет пробрасывать
свободный UART MCU на хост: секция `[serial_bridge]` плюс webhooks API
`serial_bridge/send|read|write_read|subscribe`. Этот проект — хостовый
сервис, который через этот API разговаривает с экраном по его родному
протоколу и отдаёт/принимает состояние принтера.

## Статус

Исследование и спека. См. `doc/research.md` (аналоги и протокол экрана),
`doc/delivery.md` (как ставить патч до апстрима) и change
`openspec/changes/add-screen-service`.
