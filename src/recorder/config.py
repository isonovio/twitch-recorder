from dataclasses import dataclass, replace
from pathlib import Path
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import msgspec

_Name = Annotated[str, msgspec.Meta(pattern=r"^[A-Za-z0-9_]+$")]
_TwitchLogin = Annotated[str, msgspec.Meta(pattern=r"^[A-Za-z0-9_]{1,25}$")]
_Seconds = Annotated[float, msgspec.Meta(gt=0)]


@dataclass(frozen=True)
class Channel:
    name: _Name
    twitch_channel: _TwitchLogin
    timezone: str

    def __post_init__(self) -> None:
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError:
            raise ValueError(f"Unknown timezone: {self.timezone}") from None

    @property
    def url(self) -> str:
        return f"https://www.twitch.tv/{self.twitch_channel.lower()}"


@dataclass(frozen=True)
class Config:
    channels: Annotated[list[Channel], msgspec.Meta(min_length=1)]
    data_dir: str = "."
    poll_seconds: _Seconds = 30
    retry_seconds: _Seconds = 15
    quality: Annotated[str, msgspec.Meta(min_length=1)] = "best"

    def __post_init__(self) -> None:
        names = [channel.name.casefold() for channel in self.channels]
        if len(set(names)) != len(names):
            raise ValueError("Twitch Channel names must be unique")
        handles = [channel.twitch_channel.lower() for channel in self.channels]
        if len(set(handles)) != len(handles):
            raise ValueError("Twitch Channel handles must be unique")

    @property
    def root(self) -> Path:
        return Path(self.data_dir)


def load_config(path: Path) -> Config:
    config = msgspec.toml.decode(path.read_bytes(), type=Config)
    return replace(config, data_dir=str((path.resolve().parent / config.data_dir).resolve()))
