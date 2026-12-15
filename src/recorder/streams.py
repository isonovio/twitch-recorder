import asyncio
import logging
from pathlib import Path
from typing import NoReturn

from recorder.config import Channel, Config
from recorder.platforms.platform import ChatSource
from recorder.recording import Recording

_LOG = logging.getLogger(__name__)


async def wait_for_live(channel: Channel, config: Config) -> str:
    return await channel.platform.stream.wait_for_live(channel.stream_url, config.poll_seconds)


async def _record_video(channel: Channel, config: Config, path: Path) -> int:
    # Replay available HLS segments only on the first attempt; retries append.
    live_restart = path.stat().st_size == 0
    return await channel.platform.stream.record(channel.stream_url, config.quality, path, live_restart=live_restart)


async def _record_chat(source: ChatSource, channel: Channel, config: Config, broadcast_id: str, path: Path) -> NoReturn:
    while True:
        code = await source(channel.url, broadcast_id, path)
        _LOG.warning("%s: chat exited (%s); restarting", channel.label, code)
        await asyncio.sleep(config.retry_seconds)


async def capture(channel: Channel, config: Config, recording: Recording) -> int:
    platform = channel.platform
    if platform.chat is None or recording.chat is None:
        return await _record_video(channel, config, recording.video)
    else:
        chat = asyncio.create_task(_record_chat(platform.chat, channel, config, recording.broadcast_id, recording.chat))
        video = asyncio.create_task(_record_video(channel, config, recording.video))
        try:
            await asyncio.wait((video, chat), return_when=asyncio.FIRST_COMPLETED)
            if chat.done():  # re-raise the exception of chat crahsed
                await chat
            return await video
        finally:
            chat.cancel()
            video.cancel()
            await asyncio.gather(chat, video, return_exceptions=True)
