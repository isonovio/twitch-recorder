import fcntl
import logging
import re
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Self
from zoneinfo import ZoneInfo

from recorder.config import Channel

_LOG = logging.getLogger(__name__)


@contextmanager
def instance_lock(root: Path) -> Generator[None]:
    """OS releases this lock even after a crash. macOS/Linux only."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".recorder.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f"Another recorder is using {root}") from None
        yield


def _local_day(channel: Channel, now: datetime | None) -> str:
    return (now or datetime.now(UTC)).astimezone(ZoneInfo(channel.timezone)).strftime("%Y-%m-%d")


class _Stage(StrEnum):
    RECORDING = "recording"
    READY = "ready"


class _Kind(StrEnum):
    VIDEO = ".ts"
    CHAT = ".jsonl"


def _next_number(root: Path, name: str, day: str) -> int:
    pattern = re.compile(rf"{day}-(\d+)--{re.escape(name)}--streamlink\.(?:ts|jsonl)")
    numbers = [
        int(match[1])
        for stage in _Stage
        for path in (root / stage).glob("*")
        if (match := pattern.fullmatch(path.name))
    ]
    return max(numbers, default=0) + 1


@dataclass(frozen=True)
class Recording:
    root: Path
    stem: str
    broadcast_id: str
    kinds: tuple[_Kind, ...]

    @classmethod
    def start(cls, root: Path, channel: Channel, broadcast_id: str, now: datetime | None = None) -> Self:
        day = _local_day(channel, now)
        stem = f"{day}-{_next_number(root, channel.label, day)}--{channel.label}--streamlink"
        kinds = (_Kind.VIDEO, _Kind.CHAT) if channel.platform.chat else (_Kind.VIDEO,)
        recording = cls(root, stem, broadcast_id, kinds)
        recording._reserve()
        return recording

    @property
    def video(self) -> Path:
        return self._path(_Stage.RECORDING, _Kind.VIDEO)

    @property
    def chat(self) -> Path | None:
        return self._path(_Stage.RECORDING, _Kind.CHAT) if _Kind.CHAT in self.kinds else None

    def finish(self) -> None:
        targets = self._files(_Stage.READY)
        if existing := [target for target in targets if target.exists()]:
            raise FileExistsError(f"Refusing to overwrite {existing[0]}")
        for source, target in zip(self._files(_Stage.RECORDING), targets, strict=True):
            source.rename(target)
        _LOG.info("Ready: %s", self.stem)

    def _path(self, stage: _Stage, kind: _Kind) -> Path:
        return self.root / stage / f"{self.stem}{kind}"

    def _files(self, stage: _Stage) -> list[Path]:
        return [self._path(stage, kind) for kind in self.kinds]

    def _reserve(self) -> None:
        for stage in _Stage:
            (self.root / stage).mkdir(parents=True, exist_ok=True)
        # Reserve the number before capturing. The instance lock excludes other writers.
        for path in self._files(_Stage.RECORDING):
            path.touch(exist_ok=False)
        _LOG.info("Recording: %s", self.stem)
