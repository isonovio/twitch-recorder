import re
from pathlib import Path

from recorder.client import chat_downloader, streamlink
from recorder.platforms.platform import Platform


async def _chat(url: str, broadcast_id: str, path: Path) -> int:
    return await chat_downloader.record(f"https://www.youtube.com/watch?v={broadcast_id}", path)


PLATFORM = Platform(
    pattern=re.compile(r"https://www\.youtube\.com/@(?P<name>[\w.-]+)"),
    stream_url_template="https://www.youtube.com/@{name}/live",
    stream=streamlink,
    chat=_chat,
)
