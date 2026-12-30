import asyncio
import sys

from fake_klippy import FakeKlippy


def test_readme_command_boots_screen(tmp_path):
    """Команда запуска из README против фейкового сокета доводит экран до page main."""

    async def main():
        fake = FakeKlippy(str(tmp_path / "k.sock"))
        await fake.start()
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "neptune3_screen", "--socket", fake.path
        )
        try:
            await fake.wait_for(lambda: "page main" in fake.commands, timeout=10)
        finally:
            proc.terminate()
            await proc.wait()
            fake.close()

    asyncio.run(main())
