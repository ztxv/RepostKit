"""yt-dlp based acquisition, run as an isolated, killable subprocess.

Running yt-dlp out-of-process gives us hard timeouts, bounded memory usage inside the bot
process, and a clean upgrade path (``pip install -U yt-dlp``) without code changes.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import sys
from importlib import metadata
from pathlib import Path
from typing import Any

from app.downloaders.base import (
    DownloadError,
    DownloadRequest,
    DownloadResult,
    ErrorCode,
    PlatformAdapter,
    ProgressCallback,
)
from app.utils.proc import ProcTimeout, run_process
from app.utils.text import clean_text

log = logging.getLogger(__name__)

PROGRESS_PREFIX = "RKPROG "
FILE_PREFIX = "RKFILE "
OUTPUT_STEM = "media"


def ytdlp_version() -> str | None:
    try:
        return metadata.version("yt-dlp")
    except metadata.PackageNotFoundError:
        return None


def build_format_args(quality: str, can_merge: bool) -> list[str]:
    """Format selection. ``res`` in yt-dlp sorting is the *smaller* dimension, so
    "Up to 1080p" works for vertical 1080×1920 videos too."""
    if can_merge:
        args = ["-f", "bv*+ba/b", "--merge-output-format", "mp4"]
    else:
        args = ["-f", "b[ext=mp4]/b"]
    if quality in ("1080", "720"):
        args += ["-S", f"res:{quality}"]
    return args


def classify_error(stderr: str, returncode: int) -> DownloadError:
    """Map yt-dlp error output to a stable error code."""
    text = stderr or ""
    low = text.lower()
    tail = "\n".join(text.strip().splitlines()[-15:])
    if "unsupported url" in low:
        code = ErrorCode.UNSUPPORTED
    elif "max-filesize" in low or "larger than max" in low:
        code = ErrorCode.TOO_LARGE
    elif re.search(r"video #\d+ is unavailable|media #\d+ is not a video", low):
        code = ErrorCode.NO_VIDEO  # X: the requested media number is missing or a photo
    elif "protected tweet" in low or (
        "private" in low and ("video" in low or "account" in low or "content" in low)
    ):
        code = ErrorCode.PRIVATE
    elif any(
        k in low
        for k in (
            "login required",
            "log in",
            "login_required",
            "cookies",
            "sign in",
            "requires authentication",
        )
    ):
        code = ErrorCode.LOGIN_REQUIRED
    elif re.search(r"http error 429|too many requests|rate[- ]limit", low):
        code = ErrorCode.RATE_LIMITED
    elif re.search(
        r"http error 404|not found|video unavailable|has been removed|no longer available"
        r"|does not exist|tweet is unavailable|post is unavailable",
        low,
    ):
        code = ErrorCode.NOT_FOUND
    elif any(
        k in low
        for k in (
            "no video formats found",
            "there is no video in this post",
            "no video could be found",
        )
    ):
        code = ErrorCode.NO_VIDEO
    elif re.search(
        r"timed out|timeout|connection reset|temporary failure|name resolution|getaddrinfo"
        r"|connection refused|network is unreachable|remote end closed|ssl|http error 5\d\d",
        low,
    ):
        code = ErrorCode.NETWORK
    elif "no space left" in low or "permission denied" in low:
        code = ErrorCode.STORAGE
    else:
        code = ErrorCode.EXTRACTION_FAILED
    return DownloadError(code, f"yt-dlp exited with code {returncode}\n{tail}")


def _first(info: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = info.get(key)
        if value not in (None, "", []):
            return value
    return None


class YtDlpAdapter(PlatformAdapter):
    """Base for adapters whose extraction is handled by yt-dlp."""

    creator_fields: tuple[str, ...] = ("uploader", "channel", "uploader_id")
    # When set, yt-dlp may only use these extractors (``--use-extractors``). This stops a
    # post that merely *links* elsewhere from being fetched by the generic extractor.
    extractors: tuple[str, ...] = ()

    def __init__(self, command: list[str] | None = None) -> None:
        # The command prefix is injectable so tests can substitute a fake yt-dlp.
        self.command = command or [sys.executable, "-m", "yt_dlp"]

    @staticmethod
    def can_merge(request: DownloadRequest) -> bool:
        return bool(request.ffmpeg_path) or shutil.which("ffmpeg") is not None

    def build_args(self, request: DownloadRequest) -> list[str]:
        can_merge = self.can_merge(request)
        outtmpl = str(request.workdir / f"{OUTPUT_STEM}.%(ext)s")
        args = [
            *self.command,
            "--ignore-config",
            "--no-cache-dir",
            "--no-playlist",
            "--playlist-items",
            "1",
            "--no-mtime",
            "--no-part",
            "--newline",
            "--progress",
            "--progress-delta",
            "1",
            "--progress-template",
            f"download:{PROGRESS_PREFIX}%(progress.downloaded_bytes)s "
            "%(progress.total_bytes)s %(progress.total_bytes_estimate)s",
            "--print",
            f"after_move:{FILE_PREFIX}%(filepath)s",
            "--write-info-json",
            "--socket-timeout",
            "30",
            "--retries",
            "3",
            "--fragment-retries",
            "3",
            "--max-filesize",
            str(request.max_bytes),
            *build_format_args(request.quality, can_merge),
            "-o",
            outtmpl,
        ]
        if request.ffmpeg_path:
            args += ["--ffmpeg-location", request.ffmpeg_path]
        if request.cookies_file:
            args += ["--cookies", str(request.cookies_file)]
        if self.extractors:
            args += ["--use-extractors", ",".join(self.extractors)]
        args += ["--", request.url]
        return args

    def parse_info(self, info: dict[str, Any]) -> dict[str, Any]:
        creator = _first(info, self.creator_fields)
        creator = clean_text(str(creator), 100).lstrip("@") if creator else None
        caption = _first(info, ("description", "title"))
        return {
            "source_id": str(info["id"]) if info.get("id") else None,
            "creator": creator or None,
            "caption": clean_text(caption, 4000) if caption else None,
            "duration": float(info["duration"]) if info.get("duration") else None,
            "width": int(info["width"]) if info.get("width") else None,
            "height": int(info["height"]) if info.get("height") else None,
            "webpage_url": info.get("webpage_url"),
        }

    async def download(
        self, request: DownloadRequest, progress: ProgressCallback | None = None
    ) -> DownloadResult:
        request.workdir.mkdir(parents=True, exist_ok=True)
        printed: list[str] = []

        async def on_line(line: str) -> None:
            if line.startswith(PROGRESS_PREFIX):
                if progress is None:
                    return
                parts = line[len(PROGRESS_PREFIX) :].split()
                nums = [int(float(p)) if re.fullmatch(r"[\d.]+", p) else None for p in parts]
                done = nums[0] if nums else None
                total = (nums[1] if len(nums) > 1 else None) or (nums[2] if len(nums) > 2 else None)
                if done is not None:
                    await progress(done, total)
            elif line.startswith(FILE_PREFIX):
                printed.append(line[len(FILE_PREFIX) :].strip())

        args = self.build_args(request)
        try:
            result = await run_process(args, timeout=request.timeout, on_stdout_line=on_line)
        except ProcTimeout as exc:
            raise DownloadError(
                ErrorCode.TIMEOUT,
                f"yt-dlp timed out after {exc.seconds:.0f}s\n{exc.stderr[-2000:]}",
            ) from None
        except FileNotFoundError as exc:
            raise DownloadError(ErrorCode.INTERNAL, f"could not start yt-dlp: {exc}") from None

        if result.returncode != 0:
            raise classify_error(result.stderr, result.returncode)

        file_path = self._find_output(request.workdir, printed)
        if file_path is None:
            low = (result.stderr + result.stdout).lower()
            if "max-filesize" in low or "larger than max" in low:
                raise DownloadError(ErrorCode.TOO_LARGE, result.stderr[-2000:])
            raise DownloadError(
                ErrorCode.EXTRACTION_FAILED,
                "yt-dlp finished without producing a file\n" + result.stderr[-2000:],
            )

        info: dict[str, Any] = {}
        info_path = request.workdir / f"{OUTPUT_STEM}.info.json"
        if info_path.exists():
            try:
                info = json.loads(info_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                log.warning("Could not read yt-dlp info JSON for %s", request.url)
        meta = self.parse_info(info)
        return DownloadResult(file_path=file_path, **meta)

    @staticmethod
    def _find_output(workdir: Path, printed: list[str]) -> Path | None:
        root = workdir.resolve()
        for raw in reversed(printed):
            path = Path(raw).resolve()
            if path.is_file() and path.is_relative_to(root):
                return path
        # Fallback: the single media file in the work directory.
        candidates = [
            p
            for p in workdir.iterdir()
            if p.is_file()
            and p.name.startswith(OUTPUT_STEM + ".")
            and not p.name.endswith((".json", ".part", ".ytdl", ".jpg", ".webp", ".png"))
        ]
        return candidates[0] if len(candidates) == 1 else None
