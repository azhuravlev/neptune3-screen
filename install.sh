#!/bin/sh
# Установка сервиса штатного экрана Neptune 3 Pro и патча Klipper serial_bridge.
#   ./install.sh            установить или обновить
#   ./install.sh uninstall  удалить службу и модуль (дерево прошивки и лог остаются)
# Пути переопределяются переменными окружения ниже. sudo нужен только для systemd.
set -eu

REPO_DIR=$(cd "$(dirname "$0")" && pwd)
KLIPPER_DIR=${KLIPPER_DIR:-$HOME/klipper}
PRINTER_DATA=${PRINTER_DATA:-$HOME/printer_data}
SB_DIR=${SB_DIR:-$HOME/klipper-sb}
PYTHON=${PYTHON:-/usr/bin/python3}
MOONRAKER_URL=${MOONRAKER_URL:-http://localhost:7125}
SERVICE_ARGS=${SERVICE_ARGS:-}

SERVICE=neptune3-screen
UNIT=/etc/systemd/system/$SERVICE.service
MODULE=klippy/extras/serial_bridge.py
PATCH=$REPO_DIR/klipper-patch/mcu.patch
ASVC=$PRINTER_DATA/moonraker.asvc
CFG=$SERVICE.cfg
# Конфиг сервиса: Klipper его читать не должен, поэтому имя не похоже на $CFG
CONF=$SERVICE-service.conf

say() { printf '%s\n' "$*"; }
die() { printf 'ОШИБКА: %s\n' "$*" >&2; exit 1; }

exclude_file() {
    # --git-path отдаёт путь относительно репозитория
    path=$(git -C "$KLIPPER_DIR" rev-parse --git-path info/exclude)
    case "$path" in
        /*) ;;
        *) path=$KLIPPER_DIR/$path ;;
    esac
    mkdir -p "$(dirname "$path")"
    printf '%s\n' "$path"
}

# Добавляет строку в файл, если её там нет
add_line() {
    touch "$2"
    grep -qxF "$1" "$2" || printf '%s\n' "$1" >> "$2"
}

# Убирает строку из файла, если файл есть
remove_line() {
    [ -f "$2" ] || return 0
    grep -vxF "$1" "$2" > "$2.tmp" || true
    mv "$2.tmp" "$2"
}

check_python() {
    "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 11))' \
        || die "нужен Python 3.11 или новее: $PYTHON"
}

check_klipper() {
    [ -d "$KLIPPER_DIR/klippy/extras" ] || die "не найден Klipper в $KLIPPER_DIR"
}

link_module() {
    link=$KLIPPER_DIR/$MODULE
    target=$REPO_DIR/klipper-patch/serial_bridge.py
    if [ "$(readlink "$link" 2>/dev/null)" != "$target" ]; then
        rm -f "$link"
        ln -s "$target" "$link"
    fi
    add_line "/$MODULE" "$(exclude_file)"
    say "модуль: $link -> $target"
}

prepare_firmware_tree() {
    head=$(git -C "$KLIPPER_DIR" rev-parse HEAD)
    if [ -d "$SB_DIR" ]; then
        git -C "$SB_DIR" checkout -q --detach --force "$head"
        # Без -x: игнорируемые .config и out/ остаются
        git -C "$SB_DIR" clean -fdq
    else
        git -C "$KLIPPER_DIR" worktree add -q --detach "$SB_DIR" "$head"
    fi
    if ! git -C "$SB_DIR" apply --check "$PATCH" 2> "$SB_DIR/.patch-errors"; then
        cat "$SB_DIR/.patch-errors" >&2
        die "mcu.patch не накладывается на Klipper $(git -C "$KLIPPER_DIR" rev-parse --short HEAD); нужна новая выгрузка патча"
    fi
    rm -f "$SB_DIR/.patch-errors"
    git -C "$SB_DIR" apply "$PATCH"
    say "дерево прошивки: $SB_DIR на $(git -C "$SB_DIR" rev-parse --short HEAD) с mcu.patch"
}

# Интерфейс связи с хостом, который использует текущая прошивка MCU
current_console() {
    "$PYTHON" - "$MOONRAKER_URL" <<'EOF' 2>/dev/null || true
import json, sys, urllib.request
url = sys.argv[1] + "/printer/objects/query?mcu=mcu_constants"
with urllib.request.urlopen(url, timeout=5) as r:
    constants = json.load(r)["result"]["status"]["mcu"]["mcu_constants"]
print(constants.get("RESERVE_PINS_serial", "usb"))
EOF
}

firmware_hint() {
    pins=$(current_console)
    case "$pins" in
        PA3,PA2) console='"Serial (on USART2 PA3/PA2)" (сначала включить "Enable extra low-level configuration options")' ;;
        PA10,PA9) console='"Serial (on USART1 PA10/PA9)"' ;;
        usb) console='"USB (on PA11/PA12)" не подходит: эти пины нужны экрану; проверьте подключение MCU' ;;
        "") console='не удалось узнать у Moonraker; посмотрите RESERVE_PINS_serial в "MCU config" в klippy.log' ;;
        *) console="как в текущей прошивке (RESERVE_PINS_serial=$pins)" ;;
    esac
    cat <<EOF

Прошивка MCU (нужна, только если менялся mcu.patch или Klipper):
  cd $SB_DIR && make menuconfig
    Processor model: STM32F401
    Bootloader offset: "32KiB bootloader"
    Communication interface: $console
    "Serial bridge on USART6": включить
  make
  скопировать out/klipper.bin на SD-карту как ZNP_ROBIN_NANO.bin и включить принтер с картой
EOF
}

# Симлинк на neptune3-screen.cfg и пример конфига сервиса; printer.cfg не трогаем
install_configs() {
    config=$PRINTER_DATA/config
    link=$config/$CFG
    if [ "$(readlink "$link" 2>/dev/null)" != "$REPO_DIR/$CFG" ]; then
        rm -f "$link"
        ln -s "$REPO_DIR/$CFG" "$link"
    fi
    say "конфиг Klipper: $link -> $REPO_DIR/$CFG"
    if ! grep -qxF "[include $CFG]" "$config/printer.cfg" 2>/dev/null; then
        say "добавьте в printer.cfg строку [include $CFG] и перезапустите Klipper"
    fi
    if grep -q "^\[include $SERVICE.*\.conf\]" "$config/printer.cfg" 2>/dev/null; then
        say "ВНИМАНИЕ: уберите из printer.cfg [include ...conf]: это конфиг сервиса, Klipper на нём остановится"
    fi
    # 0.3.0 клал конфиг под именем $SERVICE.conf
    if [ -e "$config/$SERVICE.conf" ] && [ ! -e "$config/$CONF" ]; then
        mv "$config/$SERVICE.conf" "$config/$CONF"
        say "конфиг сервиса: $SERVICE.conf переименован в $CONF"
    fi
    if [ ! -e "$config/$CONF" ]; then
        cp "$REPO_DIR/$CONF.example" "$config/$CONF"
        say "конфиг сервиса: создан $config/$CONF"
    fi
}

write_unit() {
    cat <<EOF
[Unit]
Description=Neptune 3 Pro stock screen service for Klipper
After=klipper.service
Wants=klipper.service

[Service]
Type=simple
User=$(id -un)
Environment=PYTHONPATH=$REPO_DIR/src
ExecStart=$PYTHON -m neptune3_screen --socket $PRINTER_DATA/comms/klippy.sock --gcodes $PRINTER_DATA/gcodes --state $PRINTER_DATA/config/neptune3-screen.json $SERVICE_ARGS
StandardOutput=append:$PRINTER_DATA/logs/$SERVICE.log
StandardError=inherit
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
}

install_service() {
    tmp=$(mktemp)
    write_unit > "$tmp"
    sudo install -m 644 "$tmp" "$UNIT"
    rm -f "$tmp"
    restart_moonraker=no
    grep -qxF "$SERVICE" "$ASVC" 2>/dev/null || restart_moonraker=yes
    add_line "$SERVICE" "$ASVC"
    sudo systemctl daemon-reload
    sudo systemctl enable -q "$SERVICE"
    sudo systemctl restart "$SERVICE"
    # Moonraker читает moonraker.asvc только при старте
    [ "$restart_moonraker" = no ] || sudo systemctl restart moonraker
    say "служба: $SERVICE запущена, лог $PRINTER_DATA/logs/$SERVICE.log"
}

do_install() {
    check_python
    check_klipper
    # Дерево прошивки первым: если патч устарел, служба не трогается
    prepare_firmware_tree
    link_module
    install_configs
    firmware_hint
    install_service
}

do_uninstall() {
    if [ -f "$UNIT" ]; then
        sudo systemctl disable -q --now "$SERVICE" || true
        sudo rm -f "$UNIT"
        sudo systemctl daemon-reload
    fi
    [ -L "$KLIPPER_DIR/$MODULE" ] && rm -f "$KLIPPER_DIR/$MODULE"
    remove_line "/$MODULE" "$(exclude_file)"
    remove_line "$SERVICE" "$ASVC"
    [ -L "$PRINTER_DATA/config/$CFG" ] && rm -f "$PRINTER_DATA/config/$CFG"
    say "удалено: служба $SERVICE, модуль serial_bridge.py и симлинк $CFG; $SB_DIR, $CONF и лог оставлены"
    say "уберите [serial_bridge ...] и [include $CFG] из printer.cfg до перезапуска Klipper: без них секции не примутся"
}

case "${1:-install}" in
    install) do_install ;;
    uninstall) do_uninstall ;;
    *) die "использование: $0 [install|uninstall]" ;;
esac
