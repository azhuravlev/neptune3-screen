# CLAUDE.md

## Что это

Хостовый сервис для штатного экрана Elegoo Neptune 3 Pro поверх Klipper.
Транспорт: `[serial_bridge]` из ветки `mcu-serial-bridge` в `../klipper`
(webhooks `serial_bridge/*`, данные в base64). Код Klipper из этой
директории читать через `git -C ../klipper show mcu-serial-bridge:<path>`.

## Правила

- Документация и спеки на русском, идентификаторы и протокольные термины в оригинале.
- Временные файлы только в `tmp/`.
- OpenSpec в `openspec/`: любая функциональность сначала через change-proposal.
- Минимум кода: сначала stdlib, потом уже установленные зависимости, потом новые.
