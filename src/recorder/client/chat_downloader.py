import sys
from pathlib import Path

from recorder.client.process import run

_COMMAND = [sys.executable, "-m", "chat_downloader", "--overwrite=false", "--message_groups=all", "--quiet"]


async def record(url: str, path: Path) -> int:
    return await run(*_COMMAND, url, f"--output={path}")
