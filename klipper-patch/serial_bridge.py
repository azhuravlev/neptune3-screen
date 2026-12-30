# Support for communicating with external serial devices via MCU UARTs
#
# Copyright (C) 2026  Aleksei Zhuravlev <alexey.g.zhuravlev@gmail.com>
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import base64
import mcu
from . import bus, bulk_sensor

POLL_TIME = 0.100
MAX_RX_BYTES = 2048
# Data bytes per serial_bridge_send (it must fit in one message block)
CHUNK_SIZE = 48
# Transmit buffer bytes kept free to absorb host to mcu latency jitter
TX_MARGIN = 16
BACKGROUND_PRIORITY_CLOCK = 0x7fffffff00000000

PARITY_CHOICES = {'none': 0, 'even': 1, 'odd': 2}
STOP_BIT_CHOICES = {'1': 1, '2': 2}


class MCU_serial_bridge:
    def __init__(self, mcu, config, callback):
        self.mcu = mcu
        self.reactor = mcu.get_printer().get_reactor()
        self.callback = callback
        self.oid = mcu.create_oid()
        self.cmd_queue = mcu.alloc_command_queue()
        self.send_cmd = None
        self.tx_buffer_size = 0
        self.tx_done_time = 0.
        # Parse configuration
        self.uart = bus.resolve_bus_name(mcu, 'serial_bridge_uart',
                                         config.get('uart'))
        # Uart names are "<peripheral>_<pins>" - one bridge per peripheral
        ppins = mcu.get_printer().lookup_object('pins')
        ppins.get_pin_resolver(mcu.get_name()).reserve_pin(
            self.uart.split('_')[0], config.get_name())
        self.baud = config.getint('baud', 115200, minval=2400, maxval=921600)
        self.parity = config.getchoice('parity', PARITY_CHOICES, 'none')
        self.stop_bits = config.getchoice('stop_bits', STOP_BIT_CHOICES, '1')
        # Time to transmit one byte: start, 8 data, parity and stop bits
        self.byte_time = (9. + (self.parity != 0) + self.stop_bits) / self.baud
        mcu.register_config_callback(self._build_config)

    def _build_config(self):
        # Get clock and rest_ticks for polling timer
        clock = self.mcu.get_query_slot(self.oid)
        rest_ticks = self.mcu.seconds_to_clock(POLL_TIME)
        # Register configuration command
        self.mcu.add_config_cmd(
            "config_serial_bridge oid=%d clock=%d rest_ticks=%d"
            " serial_bridge_uart=%s parity=%d stop_bits=%d baud=%d"
            % (self.oid, clock, rest_ticks, self.uart, self.parity,
               self.stop_bits, self.baud))
        # Setup send command
        self.send_cmd = self.mcu.lookup_command(
            "serial_bridge_send oid=%c data=%*s", cq=self.cmd_queue)
        self.tx_buffer_size = int(self.mcu.get_constant_float(
            'SERIAL_BRIDGE_TX_BUFF_SIZE'))
        # Register response handler
        self.mcu.register_serial_response(
            self._handle_response,
            "serial_bridge_response oid=%c data=%*s", self.oid)

    def _handle_response(self, params):
        # Called from the serial thread - hand the data to the reactor
        data, receive_time = params['data'], params['#receive_time']
        self.reactor.register_async_callback(
            (lambda e: self.callback(data, receive_time)))

    def send(self, data):
        if self.send_cmd is None:
            raise self.mcu.get_printer().command_error(
                "serial_bridge not configured")
        # The mcu drops data that does not fit in its transmit buffer, so
        # hold each chunk back until the buffer has drained enough for it
        print_time = self.mcu.estimated_print_time(self.reactor.monotonic())
        room = self.tx_buffer_size - TX_MARGIN
        for pos in range(0, len(data), CHUNK_SIZE):
            chunk = data[pos:pos + CHUNK_SIZE]
            start_time = (self.tx_done_time
                          - (room - len(chunk)) * self.byte_time)
            minclock = 0
            if start_time > print_time:
                minclock = self.mcu.print_time_to_clock(start_time)
            self.send_cmd.send([self.oid, chunk], minclock=minclock,
                               reqclock=BACKGROUND_PRIORITY_CLOCK)
            self.tx_done_time = (max(self.tx_done_time, print_time)
                                 + len(chunk) * self.byte_time)


class PrinterSerialBridge:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.name = config.get_name().split()[-1]
        self.rx_bytes = self.tx_bytes = 0
        # Receive buffer and subscribers
        self.rx_buffer = bytearray()
        self.subscribers = []
        # Get MCU and create bridge
        bridge_mcu = mcu.get_printer_mcu(self.printer,
                                         config.get('mcu', 'mcu'))
        self.serial_bridge = MCU_serial_bridge(bridge_mcu, config,
                                               self._rx_callback)
        # Store config names for status reporting
        self.parity_name = config.get('parity', 'none')
        self.stop_bits_name = config.get('stop_bits', '1')
        # Register API endpoints
        webhooks = self.printer.lookup_object('webhooks')
        # The first bridge loaded registers the shared list endpoint
        if not self.printer.lookup_objects(module='serial_bridge'):
            webhooks.register_endpoint("serial_bridge/list", self._handle_list)
        webhooks.register_mux_endpoint(
            "serial_bridge/send", "name", self.name, self._handle_send)
        webhooks.register_mux_endpoint(
            "serial_bridge/read", "name", self.name, self._handle_read)
        webhooks.register_mux_endpoint(
            "serial_bridge/subscribe", "name", self.name,
            self._handle_subscribe)

    def _rx_callback(self, data, receive_time):
        self.rx_buffer += data
        del self.rx_buffer[:-MAX_RX_BYTES]
        self.rx_bytes += len(data)
        if self.subscribers:
            params = {'name': self.name,
                      'data': base64.b64encode(data).decode('ascii'),
                      'eventtime': receive_time}
            self.subscribers = [c for c in self.subscribers
                                if c.handle_batch(params)]

    def _handle_send(self, web_request):
        try:
            data = base64.b64decode(web_request.get_str('data'))
        except Exception:
            raise web_request.error("Invalid base64 data")
        self.serial_bridge.send(data)
        self.tx_bytes += len(data)
        web_request.send({'bytes_sent': len(data)})

    def _handle_read(self, web_request):
        data, self.rx_buffer = self.rx_buffer, bytearray()
        web_request.send({'data': base64.b64encode(data).decode('ascii'),
                          'length': len(data)})

    def _handle_subscribe(self, web_request):
        self.subscribers.append(bulk_sensor.BatchWebhooksClient(web_request))
        web_request.send({})

    def _handle_list(self, web_request):
        bridges = [name.split()[-1] for name, obj
                   in self.printer.lookup_objects(module='serial_bridge')]
        web_request.send({'bridges': bridges})

    def get_status(self, eventtime):
        return {
            'uart': self.serial_bridge.uart,
            'baud': self.serial_bridge.baud,
            'parity': self.parity_name,
            'stop_bits': self.stop_bits_name,
            'rx_bytes': self.rx_bytes,
            'tx_bytes': self.tx_bytes,
            'rx_buffer_size': len(self.rx_buffer),
        }


def load_config_prefix(config):
    return PrinterSerialBridge(config)
