"""Safe subprocess execution: argument lists only (never a shell), timeouts, tree kill."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import subprocess
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

LineCallback = Callable[[str], Awaitable[None] | None]
_MAX_CAPTURE = 64 * 1024


@dataclass
class ProcResult:
    returncode: int
    stdout: str
    stderr: str


class ProcTimeout(Exception):
    def __init__(self, seconds: float, stderr: str = "") -> None:
        super().__init__(f"process timed out after {seconds:.0f}s")
        self.seconds = seconds
        self.stderr = stderr


def _kill_tree(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],  # noqa: S607 - Windows system tool
                capture_output=True,
                check=False,
                timeout=15,
            )
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, OSError, subprocess.SubprocessError):
        pass
    with contextlib.suppress(ProcessLookupError, OSError):
        proc.kill()


async def _pump(
    stream: asyncio.StreamReader | None, sink: list[str], on_line: LineCallback | None
) -> None:
    if stream is None:
        return
    size = 0
    while True:
        raw = await stream.readline()
        if not raw:
            break
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        size += len(line) + 1
        sink.append(line)
        while size > _MAX_CAPTURE and len(sink) > 1:
            size -= len(sink.pop(0)) + 1
        if on_line is not None:
            result = on_line(line)
            if asyncio.iscoroutine(result):
                await result


async def run_process(
    args: Sequence[str],
    timeout: float,
    on_stdout_line: LineCallback | None = None,
    env: dict[str, str] | None = None,
) -> ProcResult:
    """Run ``args`` (a fixed argv list), returning exit code and the captured output tails."""
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        **kwargs,
    )
    out: list[str] = []
    err: list[str] = []
    pumps = asyncio.gather(_pump(proc.stdout, out, on_stdout_line), _pump(proc.stderr, err, None))
    try:
        await asyncio.wait_for(asyncio.shield(pumps), timeout=timeout)
        await asyncio.wait_for(proc.wait(), timeout=10)
    except TimeoutError:
        _kill_tree(proc)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(proc.wait(), timeout=10)
        pumps.cancel()
        with contextlib.suppress(BaseException):
            await pumps
        raise ProcTimeout(timeout, "\n".join(err)) from None
    except asyncio.CancelledError:
        _kill_tree(proc)
        pumps.cancel()
        raise
    return ProcResult(proc.returncode or 0, "\n".join(out), "\n".join(err))
