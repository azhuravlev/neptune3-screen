import asyncio
import json

import pytest

from neptune3_screen.klippy import KlippyClient, KlippyError


def run_with_server(tmp_path, handler, client_code):
    """Поднимает фейковый klippy.sock и выполняет client_code(client)."""

    async def main():
        path = str(tmp_path / "k.sock")
        server = await asyncio.start_unix_server(handler, path)
        client = await KlippyClient.connect(path)
        try:
            return await client_code(client)
        finally:
            await client.close()
            server.close()

    return asyncio.run(main())


async def read_msg(reader):
    return json.loads((await reader.readuntil(b"\x03"))[:-1])


def write_msg(writer, msg):
    writer.write(json.dumps(msg).encode() + b"\x03")


def test_request_response_and_notification(tmp_path):
    seen = []

    async def handler(reader, writer):
        req = await read_msg(reader)
        seen.append(req)
        write_msg(writer, {"id": req["id"], "result": {"bytes_sent": 12}})
        write_msg(writer, {"method": "screen", "params": {"data": "WqU="}})
        await writer.drain()

    async def client_code(client):
        result = await client.request("serial_bridge/list")
        note = await client.notifications.get()
        return result, note

    result, note = run_with_server(tmp_path, handler, client_code)
    assert seen[0]["method"] == "serial_bridge/list"
    assert result == {"bytes_sent": 12}
    assert note == {"method": "screen", "params": {"data": "WqU="}}


def test_send_screen_encodes_base64(tmp_path):
    seen = []

    async def handler(reader, writer):
        req = await read_msg(reader)
        seen.append(req)
        write_msg(writer, {"id": req["id"], "result": {"bytes_sent": 12}})
        await writer.drain()

    async def client_code(client):
        await client.send_screen("screen", b"page main\xff\xff\xff")

    run_with_server(tmp_path, handler, client_code)
    assert seen[0]["method"] == "serial_bridge/send"
    assert seen[0]["params"] == {"name": "screen", "data": "cGFnZSBtYWlu////"}


def test_error_response_raises(tmp_path):
    async def handler(reader, writer):
        req = await read_msg(reader)
        error = {"error": "WebRequestError", "message": "Unknown command: PAUSE"}
        write_msg(writer, {"id": req["id"], "error": error})
        await writer.drain()

    async def client_code(client):
        with pytest.raises(KlippyError, match="Unknown command"):
            await client.request("gcode/script", {"script": "PAUSE"})

    run_with_server(tmp_path, handler, client_code)


def test_disconnect_fails_pending_and_ends_notifications(tmp_path):
    async def handler(reader, writer):
        await read_msg(reader)
        writer.close()

    async def client_code(client):
        with pytest.raises(ConnectionError):
            await client.request("info")
        assert await client.notifications.get() is None

    run_with_server(tmp_path, handler, client_code)
