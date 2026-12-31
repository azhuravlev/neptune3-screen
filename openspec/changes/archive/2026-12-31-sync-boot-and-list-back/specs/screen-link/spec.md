# Spec Delta

## MODIFIED Requirements

### Requirement: Загрузка экрана
После подключения к Klipper в состоянии `ready` сервис SHALL отправить `page boot`, `main.va0.val=1`, `information.sversion.txt="<версия сервиса>"`, `leveldata.z_offset.val=<Z-offset×100>`, затем значения `boot.j0.val=0…100` с шагом около 30 мс и в конце `page main`. Если к значению `50` экран не прислал рукопожатие `0x4202` = `1`, сервис SHALL перед `boot.j0.val=50` ещё раз отправить `page boot`.

#### Scenario: Klipper готов
- **WHEN** Klipper сообщает состояние `ready`
- **THEN** экран получает загрузочную последовательность и заканчивает на `page main`

#### Scenario: Klipper ещё не готов
- **WHEN** Klipper в состоянии `startup` или `error`
- **THEN** сервис не шлёт загрузку и ждёт `ready`

#### Scenario: Экран не ответил на page boot
- **WHEN** во время загрузки рукопожатие `0x4202` не пришло (стоковая прошивка или ответ потерян после сброса MCU)
- **THEN** экран получает второй `page boot` перед `boot.j0.val=50`

#### Scenario: Своя прошивка ответила
- **WHEN** рукопожатие `0x4202` = `1` пришло до середины загрузки
- **THEN** `page boot` отправляется один раз
