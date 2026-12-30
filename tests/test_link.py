import asyncio

from fake_klippy import FakeKlippy
from neptune3_screen.__main__ import run


def run_service(tmp_path, scenario, state="ready"):
    async def main():
        fake = FakeKlippy(str(tmp_path / "k.sock"))
        fake.state = state
        await fake.start()
        service = asyncio.create_task(
            run(fake.path, "screen", retry_delay=0.01, boot_step_delay=0)
        )
        try:
            await scenario(fake)
        finally:
            service.cancel()
            fake.close()

    asyncio.run(main())


def test_boot_after_ready(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        assert fake.commands[:2] == ["page boot", "main.va0.val=1"]
        assert fake.commands[2].startswith('information.sversion.txt="')
        assert fake.commands[3] == "leveldata.z_offset.val=0"
        assert fake.commands[4:105] == [f"boot.j0.val={i}" for i in range(101)]
        assert fake.commands[105] == "page main"

    run_service(tmp_path, scenario)


def test_no_boot_until_ready(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: fake.connections == 1)
        await asyncio.sleep(0.1)
        assert fake.commands == []
        fake.state = "ready"
        await fake.wait_for(lambda: "page main" in fake.commands)

    run_service(tmp_path, scenario, state="startup")


def test_klipper_restart_reboots_screen(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        fake.drop_clients()
        await fake.wait_for(lambda: fake.commands.count("page main") == 2)
        assert fake.connections == 2
        assert fake.commands.count("page boot") == 2

    run_service(tmp_path, scenario)


def test_leaving_ready_reboots_screen(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        fake.notify(
            {
                "method": "status",
                "params": {"status": {"webhooks": {"state": "shutdown"}}},
            }
        )
        await fake.wait_for(lambda: fake.commands.count("page main") == 2)

    run_service(tmp_path, scenario)


def test_shutdown_error_page_reaches_screen(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        fake.state = "shutdown"
        message = "Heater extruder not heating at expected rate"
        state = {"state": "shutdown", "state_message": message}
        fake.notify({"method": "status", "params": {"status": {"webhooks": state}}})
        await fake.wait_for(lambda: "page err_nozzleheat" in fake.commands)

    run_service(tmp_path, scenario)


def test_screen_restart_touch(tmp_path):
    async def scenario(fake):
        await fake.wait_for(lambda: "page main" in fake.commands)
        fake.touch(bytes.fromhex("5aa506831044 01000c"))
        await fake.wait_for(lambda: "main.va0.val=1" in fake.commands[-1:])
        assert fake.commands[-4:] == [
            "tm0.en=0",
            "va0.val=0",
            "tm1.en=1",
            "main.va0.val=1",
        ]

    run_service(tmp_path, scenario)
