# Spec Delta

## MODIFIED Requirements

### Requirement: Загрузка экрана
После подключения к Klipper в состоянии `ready` сервис SHALL отправить `page boot`, `information.sversion.txt="<версия сервиса>"`, затем значения `boot.j0.val=0…100` с шагом около 30 мс и в конце `page main`. Если к значению `50` экран не прислал рукопожатие `0x4202`, сервис SHALL перед `boot.j0.val=50` ещё раз отправить `page boot`. Если рукопожатие так и не пришло или пришло со значением меньше `2`, сервис SHALL записать в лог «screen firmware n3s-3 required», показать на `boot` текст `Screen firmware n3s-3 required` и MUST NOT отправлять `page main` и обрабатывать нажатия, пока экран не пришлёт `0x4202` = `2`.

#### Scenario: Klipper готов
- **WHEN** Klipper сообщает состояние `ready` и экран отвечает `0x4202` = `2`
- **THEN** экран получает загрузочную последовательность и заканчивает на `page main`

#### Scenario: Klipper ещё не готов
- **WHEN** Klipper в состоянии `startup` или `error`
- **THEN** сервис не шлёт загрузку и ждёт `ready`

#### Scenario: Экран не ответил на page boot
- **WHEN** во время загрузки рукопожатие `0x4202` не пришло к середине
- **THEN** экран получает второй `page boot` перед `boot.j0.val=50`

#### Scenario: Своя прошивка ответила
- **WHEN** рукопожатие `0x4202` = `2` пришло до середины загрузки
- **THEN** `page boot` отправляется один раз

#### Scenario: Старая прошивка
- **WHEN** экран отвечает `0x4202` = `1` (n3s-1/2) или не отвечает
- **THEN** сервис пишет в лог `screen firmware n3s-3 required`, экран остаётся на `boot` с этим текстом
