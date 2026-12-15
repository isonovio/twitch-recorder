import sys
from pathlib import Path

import msgspec

from recorder.client.process import output, run

_COMMAND = [sys.executable, "-m", "streamlink", "--no-config", "--loglevel=info"]


class _Metadata(msgspec.Struct):
    id: str


class _StreamInfo(msgspec.Struct):
    metadata: _Metadata


async def wait_for_live(url: str, poll_seconds: float) -> str:
    """Wait indefinitely until the stream is live, then return its broadcast ID."""
    stdout = await output(*_COMMAND, f"--retry-streams={poll_seconds}", "--retry-max=0", "--json", url)
    return msgspec.json.decode(stdout, type=_StreamInfo).metadata.id


async def record(url: str, quality: str, path: Path, live_restart: bool) -> int:
    restart = ["--hls-live-restart"] if live_restart else []
    with path.open("ab") as file:
        return await run(*_COMMAND, "--retry-open=3", *restart, "--stdout", url, quality, stdout=file)
