from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import msgspec

from recorder.platforms import Platform, detect

_Name = Annotated[str, msgspec.Meta(pattern=r"^[A-Za-z0-9_]+$")]
_Seconds = Annotated[float, msgspec.Meta(gt=0)]


@dataclass(frozen=True)
class Channel:
    url: str
    name: _Name | None = None
    timezone: str = "UTC"

    def __post_init__(self) -> None:
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError:
            raise ValueError(f"Unknown timezone: {self.timezone}") from None
        _ = self.platform, self.label

    @cached_property
    def platform(self) -> Platform:
        return detect(self.url)

    @cached_property
    def label(self) -> str:
        return self.name or self.platform.default_name(self.url)

    @cached_property
    def stream_url(self) -> str:
        return self.platform.stream_url(self.url)


@dataclass(frozen=True)
class Config:
    channels: Annotated[list[Channel], msgspec.Meta(min_length=1)]
    data_dir: str = "."
    poll_seconds: _Seconds = 30
    retry_seconds: _Seconds = 15
    quality: Annotated[str, msgspec.Meta(min_length=1)] = "best"

    def __post_init__(self) -> None:
        labels = [channel.label.casefold() for channel in self.channels]
        if len(set(labels)) != len(labels):
            raise ValueError("Channel names must be unique")
        urls = [channel.url.lower() for channel in self.channels]
        if len(set(urls)) != len(urls):
            raise ValueError("Channel URLs must be unique")

    @property
    def root(self) -> Path:
        return Path(self.data_dir)


def load_config(path: Path) -> Config:
    config = msgspec.toml.decode(path.read_bytes(), type=Config)
    return replace(config, data_dir=str((path.resolve().parent / config.data_dir).resolve()))
