# Tasks

## 1. Сверка с кодом

- [x] 1.1 Повтор `page boot` без рукопожатия; проверка: тесты `test_boot_after_ready`, `test_klipper_restart_reboots_screen`, `test_own_firmware_no_boot_retry` проходят
- [x] 1.2 `0x2183` = `10` закрывает список; проверка: тест `test_list_back_stops_thumbnails` проходит, на принтере в логе нет `unsupported touch addr=0x2183`
