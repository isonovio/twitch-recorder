import asyncio
import shlex
import signal
from asyncio.subprocess import PIPE, Process
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from typing import IO


async def run(*args: str, stdout: IO[bytes] | None = None) -> int:
    async with _spawned(*args, stdout=stdout) as process:
        return await process.wait()


async def output(*args: str) -> bytes:
    async with _spawned(*args, stdout=PIPE) as process:
        stdout, _ = await process.communicate()
    if process.returncode:
        raise RuntimeError(f"{shlex.join(args)} exited with {process.returncode}")
    return stdout


@asynccontextmanager
async def _spawned(*args: str, stdout: int | IO[bytes] | None = None) -> AsyncGenerator[Process]:
    process = await asyncio.create_subprocess_exec(*args, stdout=stdout, start_new_session=True)
    try:
        yield process
    finally:
        await _stop(process)


async def _stop(process: Process) -> None:
    if process.returncode is not None:
        return
    with suppress(ProcessLookupError):
        process.send_signal(signal.SIGINT)
        try:
            await asyncio.wait_for(process.wait(), 10)
        except TimeoutError:
            process.kill()
    await process.wait()
