import asyncio
import logging
import signal
from typing import NoReturn

from recorder.config import Channel, Config
from recorder.recording import Recording
from recorder.streams import capture, wait_for_live

_LOG = logging.getLogger(__name__)


async def monitor(channel: Channel, config: Config) -> NoReturn:
    _LOG.info("Monitoring %s at %s", channel.label, channel.url)
    recording: Recording | None = None
    while True:
        try:
            stream_id = await wait_for_live(channel, config)
            if recording is None or recording.broadcast_id != stream_id:
                # An earlier failed capture remains in recording/ for manual review.
                recording = Recording.start(config.root, channel, stream_id)
            code = await capture(channel, config, recording)
            if code == 0:
                recording.finish()
                recording = None
                await asyncio.sleep(config.poll_seconds)
                continue
            _LOG.warning("%s: video exited (%s); retrying", channel.label, code)
        except (OSError, RuntimeError, ValueError) as error:
            _LOG.error("%s: %s; retrying", channel.label, error)
        await asyncio.sleep(config.retry_seconds)


async def run(config: Config) -> None:
    task = asyncio.current_task()
    assert task
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, task.cancel)
    try:
        async with asyncio.TaskGroup() as group:
            for channel in config.channels:
                group.create_task(monitor(channel, config))
    except asyncio.CancelledError:
        _LOG.info("Stopped; unfinished recordings remain in recording/")
