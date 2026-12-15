import re
from pathlib import Path

from recorder.client import chat_downloader, streamlink
from recorder.platforms.platform import Platform


async def _chat(url: str, broadcast_id: str, path: Path) -> int:
    return await chat_downloader.record(url, path)


PLATFORM = Platform(
    pattern=re.compile(r"https://www\.twitch\.tv/(?P<name>\w+)"),
    stream_url_template="https://www.twitch.tv/{name}",
    stream=streamlink,
    chat=_chat,
)
