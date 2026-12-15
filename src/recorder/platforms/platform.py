import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class StreamSource(Protocol):
    async def wait_for_live(self, url: str, poll_seconds: float) -> str: ...

    async def record(self, url: str, quality: str, path: Path, live_restart: bool) -> int: ...


ChatSource = Callable[[str, str, Path], Awaitable[int]]


@dataclass(frozen=True)
class Platform:
    pattern: re.Pattern[str]
    stream_url_template: str
    stream: StreamSource
    chat: ChatSource | None

    def matches(self, url: str) -> bool:
        return self.pattern.fullmatch(url) is not None

    def stream_url(self, url: str) -> str:
        return self.stream_url_template.format_map(self._match(url).groupdict())

    def default_name(self, url: str) -> str:
        name = re.sub(r"[^A-Za-z0-9_]", "_", self._match(url)["name"])
        if not re.search(r"[A-Za-z0-9]", name):
            raise ValueError(f"Cannot derive a file name from {url}; set name explicitly")
        return name

    def _match(self, url: str) -> re.Match[str]:
        if match := self.pattern.fullmatch(url):
            return match
        raise ValueError(f"Not a supported channel URL: {url}")
