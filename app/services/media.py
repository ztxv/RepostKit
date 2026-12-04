"""FFprobe inspection and FFmpeg derivative generation (previews, thumbnails).

Originals are never modified. Previews are separate H.264/AAC MP4 files sized to fit the
Telegram upload limit; thumbnails are small JPEGs used as Telegram video covers.
"""

from __future__ import annotations

import json
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from app.downloaders.base import DownloadError, ErrorCode
from app.utils.proc import ProcTimeout, run_process

log = logging.getLogger(__name__)

PLAYABLE_CONTAINERS = {"mp4", "mov", "m4a", "3gp", "3g2", "mj2"}
PLAYABLE_VIDEO_CODECS = {"h264"}
PLAYABLE_AUDIO_CODECS = {"aac", "mp3", None}
ALLOWED_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
MIN_VIDEO_KBPS = 120
AUDIO_KBPS = 96
PREVIEW_CAPS_KBPS = {"720": 2500, "480": 1200}
# V2.3: a preview made for compatibility (e.g. HEVC/VP9 -> H.264) never needs more than
# about twice the source's bitrate to look the same: H.264 is roughly half as efficient as
# HEVC/VP9/AV1. Spending the full cap on a low-bitrate source only inflates the file (a
# 285 KB HEVC clip became a 1.3 MB preview). The floor keeps very small sources watchable.
SOURCE_BITRATE_FACTOR = 2.0
MIN_COMPAT_VIDEO_KBPS = 600


class MediaError(DownloadError):
    pass


@dataclass
class ProbeInfo:
    duration: float | None
    width: int | None
    height: int | None
    video_codec: str | None
    audio_codec: str | None
    format_name: str | None
    size: int

    @property
    def container(self) -> str | None:
        return self.format_name.split(",")[0] if self.format_name else None


# The repository root (…/RepostKit). Relative FFMPEG_PATH/FFPROBE_PATH values are also
# tried against it, so they work no matter which directory the bot is started from.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
# Project-local portable installs, searched after PATH (git-ignored; never auto-downloaded).
BUNDLED_DIRS: tuple[Path, ...] = (PROJECT_ROOT / ".tools" / "ffmpeg" / "bin",)

# Where a binary was found — shown in Diagnostics and `python -m app check`.
SOURCE_CONFIG = "configured path"
SOURCE_PATH = "system PATH"
SOURCE_BUNDLED = "project .tools folder"


def _binary_in(folder: Path, name: str) -> Path | None:
    for candidate in (folder / name, folder / f"{name}.exe"):
        if candidate.is_file():
            return candidate
    return None


def _configured_candidates(configured: str) -> list[Path]:
    path = Path(configured).expanduser()
    if path.is_absolute():
        return [path]
    # Relative: the current directory first (where .env is read from), then the project root.
    return [Path.cwd() / path, PROJECT_ROOT / path]


def _resolve_binary(
    configured: str | None, name: str, search_dirs: tuple[Path, ...] = BUNDLED_DIRS
) -> tuple[str | None, str | None]:
    """Locate ``name``. Returns (absolute path, source) or (None, None).

    Order: the configured file/folder, then PATH, then project-local portable installs.
    """
    if configured:
        for path in _configured_candidates(configured):
            if path.is_dir():
                found = _binary_in(path, name)
                if found:
                    return str(found.resolve()), SOURCE_CONFIG
            elif path.is_file():
                return str(path.resolve()), SOURCE_CONFIG
        # A bare command name such as "ffmpeg7".
        which = shutil.which(configured)
        if which:
            return which, SOURCE_CONFIG
        log.warning(
            "Configured %s path %r not found; searching PATH and the project .tools folder",
            name,
            configured,
        )
    which = shutil.which(name)
    if which:
        return which, SOURCE_PATH
    for folder in search_dirs:
        found = _binary_in(folder, name)
        if found:
            return str(found.resolve()), SOURCE_BUNDLED
    return None, None


def preview_video_cap(quality_cap_kbps: int, info: ProbeInfo) -> int:
    """Highest useful video bitrate (kbps) for a preview of ``info``'s source."""
    duration = info.duration or 0
    if duration <= 0 or not info.size:
        return quality_cap_kbps
    source_kbps = info.size * 8 / 1000 / duration
    ceiling = max(MIN_COMPAT_VIDEO_KBPS, int(source_kbps * SOURCE_BITRATE_FACTOR))
    return min(quality_cap_kbps, ceiling)


class MediaTools:
    def __init__(
        self,
        ffmpeg: str | None,
        ffprobe: str | None,
        timeout: float = 600,
        *,
        sources: dict[str, str] | None = None,
    ) -> None:
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe
        self.timeout = timeout
        # "ffmpeg"/"ffprobe" → where it was found (only set by discover()).
        self.sources = sources or {}

    @classmethod
    def discover(
        cls,
        ffmpeg_path: str | None,
        ffprobe_path: str | None,
        timeout: float = 600,
        *,
        search_dirs: tuple[Path, ...] = BUNDLED_DIRS,
    ) -> MediaTools:
        ffmpeg, ffmpeg_src = _resolve_binary(ffmpeg_path, "ffmpeg", search_dirs)
        ffprobe = ffprobe_src = None
        if not ffprobe_path and ffmpeg:
            # Portable installs ship ffprobe next to ffmpeg — prefer the matching build.
            sibling = Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix)
            if sibling.is_file():
                ffprobe, ffprobe_src = str(sibling), ffmpeg_src
        if ffprobe is None:
            ffprobe, ffprobe_src = _resolve_binary(ffprobe_path, "ffprobe", search_dirs)
        sources = {k: v for k, v in (("ffmpeg", ffmpeg_src), ("ffprobe", ffprobe_src)) if v}
        return cls(ffmpeg, ffprobe, timeout, sources=sources)

    def source(self, which: str) -> str | None:
        return self.sources.get(which)

    @property
    def can_probe(self) -> bool:
        return self.ffprobe is not None

    @property
    def can_transcode(self) -> bool:
        return self.ffmpeg is not None

    async def version(self, which: str) -> str | None:
        """First line of ``-version`` output, or None if the binary is missing/broken."""
        binary = self.ffmpeg if which == "ffmpeg" else self.ffprobe
        if not binary:
            return None
        try:
            result = await run_process([binary, "-hide_banner", "-version"], timeout=20)
        except (OSError, ProcTimeout):
            return None
        if result.returncode != 0 or not result.stdout:
            return None
        first = result.stdout.splitlines()[0]
        parts = first.split()
        return parts[2] if len(parts) > 2 and parts[1] == "version" else first

    async def probe(self, path: Path) -> ProbeInfo:
        if not self.ffprobe:
            raise MediaError(ErrorCode.INTERNAL, "ffprobe is not available")
        args = [
            self.ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
        try:
            result = await run_process(args, timeout=60)
        except ProcTimeout:
            raise MediaError(ErrorCode.INVALID_MEDIA, "ffprobe timed out") from None
        if result.returncode != 0:
            raise MediaError(ErrorCode.INVALID_MEDIA, f"ffprobe failed: {result.stderr[-1000:]}")
        try:
            data = json.loads(result.stdout or "{}")
        except ValueError:
            raise MediaError(ErrorCode.INVALID_MEDIA, "ffprobe returned invalid JSON") from None
        return parse_probe(data, path.stat().st_size)

    async def validate(self, path: Path) -> ProbeInfo:
        """Ensure the file is a real, non-empty video. Returns its properties."""
        if not path.is_file() or path.stat().st_size == 0:
            raise MediaError(ErrorCode.INVALID_MEDIA, "file is missing or empty")
        if not self.ffprobe:
            return basic_probe(path)
        info = await self.probe(path)
        if not info.video_codec:
            raise MediaError(ErrorCode.NO_VIDEO, "no video stream found")
        if not info.width or not info.height:
            raise MediaError(ErrorCode.INVALID_MEDIA, "video stream has no dimensions")
        if info.duration is not None and info.duration <= 0:
            raise MediaError(ErrorCode.INVALID_MEDIA, "video has zero duration")
        return info

    @staticmethod
    def is_telegram_playable(info: ProbeInfo, path: Path) -> bool:
        return (
            path.suffix.lower() in (".mp4", ".m4v", ".mov")
            and info.container in PLAYABLE_CONTAINERS
            and info.video_codec in PLAYABLE_VIDEO_CODECS
            and info.audio_codec in PLAYABLE_AUDIO_CODECS
        )

    async def make_preview(
        self, src: Path, dst: Path, info: ProbeInfo, max_bytes: int, quality: str = "720"
    ) -> int:
        """Encode a Telegram-friendly H.264/AAC preview no larger than ``max_bytes``.

        Returns the preview size. Raises MediaError if a usable preview can't be produced.
        """
        if not self.ffmpeg:
            raise MediaError(
                ErrorCode.INTERNAL, "FFmpeg is not installed — cannot create a preview"
            )
        target = int(quality) if quality in PREVIEW_CAPS_KBPS else 720
        cap = preview_video_cap(PREVIEW_CAPS_KBPS.get(quality, 2500), info)
        duration = info.duration or 0
        attempts = [(target, 1.0), (min(target, 480), 0.7)]
        last_size = 0
        for height_target, factor in attempts:
            if duration > 0:
                budget_kbps = (max_bytes * 0.92 * 8 / 1000) / duration
                video_kbps = int(min(cap, budget_kbps - AUDIO_KBPS) * factor)
            else:
                video_kbps = int(cap * factor)
            if video_kbps < MIN_VIDEO_KBPS:
                raise MediaError(
                    ErrorCode.TOO_LARGE,
                    f"video is too long ({duration:.0f}s) to fit a watchable preview in "
                    f"{max_bytes // (1024 * 1024)} MB",
                    message="The video is too long to fit a watchable preview in Telegram's limit.",
                )
            scale = preview_scale(info.width, info.height, height_target)
            args = [
                self.ffmpeg,
                "-hide_banner",
                "-nostdin",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(src),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-vf",
                f"{scale},format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-profile:v",
                "high",
                "-b:v",
                f"{video_kbps}k",
                "-maxrate",
                f"{video_kbps}k",
                "-bufsize",
                f"{video_kbps * 2}k",
                "-c:a",
                "aac",
                "-b:a",
                f"{AUDIO_KBPS}k",
                "-ac",
                "2",
                "-movflags",
                "+faststart",
                "-threads",
                "2",
                str(dst),
            ]
            try:
                result = await run_process(args, timeout=self.timeout)
            except ProcTimeout:
                dst.unlink(missing_ok=True)
                raise MediaError(ErrorCode.TIMEOUT, "preview encoding timed out") from None
            if result.returncode != 0 or not dst.is_file():
                dst.unlink(missing_ok=True)
                raise MediaError(
                    ErrorCode.INVALID_MEDIA, f"ffmpeg preview failed: {result.stderr[-1500:]}"
                )
            last_size = dst.stat().st_size
            if last_size <= max_bytes:
                return last_size
            log.info("Preview %s too large (%d bytes); retrying smaller", dst.name, last_size)
        dst.unlink(missing_ok=True)
        raise MediaError(
            ErrorCode.TOO_LARGE,
            f"preview still {last_size} bytes after compression",
            message="Couldn't compress a preview under Telegram's upload limit.",
        )

    async def make_thumbnail(self, src: Path, dst: Path, info: ProbeInfo) -> bool:
        if not self.ffmpeg:
            return False
        at = 1.0 if (info.duration or 0) > 2 else 0.0
        args = [
            self.ffmpeg,
            "-hide_banner",
            "-nostdin",
            "-y",
            "-loglevel",
            "error",
            "-ss",
            f"{at}",
            "-i",
            str(src),
            "-frames:v",
            "1",
            "-vf",
            "scale=320:320:force_original_aspect_ratio=decrease",
            "-q:v",
            "5",
            str(dst),
        ]
        try:
            result = await run_process(args, timeout=60)
        except ProcTimeout:
            return False
        ok = result.returncode == 0 and dst.is_file() and 0 < dst.stat().st_size <= 200 * 1024
        if not ok:
            dst.unlink(missing_ok=True)
        return ok

    async def remux_faststart(self, src: Path, dst: Path) -> bool:
        """Lossless copy into MP4 with the moov atom first (Instagram requires it).

        Streams are copied, never re-encoded, so quality is identical to the original.
        Returns False (and leaves no file) if FFmpeg is unavailable or the copy fails.
        """
        if not self.ffmpeg:
            return False
        args = [
            self.ffmpeg,
            "-hide_banner",
            "-nostdin",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(src),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(dst),
        ]
        try:
            result = await run_process(args, timeout=self.timeout)
        except ProcTimeout:
            dst.unlink(missing_ok=True)
            return False
        ok = result.returncode == 0 and dst.is_file() and dst.stat().st_size > 0
        if not ok:
            log.warning("Faststart remux failed: %s", result.stderr[-500:])
            dst.unlink(missing_ok=True)
        return ok


def preview_scale(width: int | None, height: int | None, target: int) -> str:
    """Scale so the *smaller* side is at most ``target`` px, keeping aspect and even sizes."""
    if not width or not height:
        return f"scale=-2:{target}"
    if width >= height:
        new_h = min(target, height)
        return f"scale=-2:{new_h - new_h % 2}"
    new_w = min(target, width)
    return f"scale={new_w - new_w % 2}:-2"


def parse_probe(data: dict, size: int) -> ProbeInfo:
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")
        ),
        None,
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    width = height = None
    if video:
        width, height = video.get("width"), video.get("height")
        rotation = _rotation(video)
        if width and height and rotation in (90, 270):
            width, height = height, width
    duration = None
    for raw in (fmt.get("duration"), video.get("duration") if video else None):
        try:
            if raw is not None:
                duration = float(raw)
                break
        except (TypeError, ValueError):
            continue
    return ProbeInfo(
        duration=duration,
        width=int(width) if width else None,
        height=int(height) if height else None,
        video_codec=video.get("codec_name") if video else None,
        audio_codec=audio.get("codec_name") if audio else None,
        format_name=fmt.get("format_name"),
        size=size,
    )


def _rotation(stream: dict) -> int:
    raw = (stream.get("tags") or {}).get("rotate")
    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            raw = side["rotation"]
    try:
        return abs(int(float(raw))) % 360 if raw is not None else 0
    except (TypeError, ValueError):
        return 0


def basic_probe(path: Path) -> ProbeInfo:
    """Minimal validation when FFprobe is unavailable: check the container signature."""
    with path.open("rb") as fh:
        head = fh.read(16)
    if len(head) >= 8 and head[4:8] == b"ftyp":
        fmt = "mov,mp4,m4a,3gp,3g2,mj2"
    elif head.startswith(b"\x1a\x45\xdf\xa3"):
        fmt = "matroska,webm"
    else:
        raise MediaError(ErrorCode.INVALID_MEDIA, "unrecognised file signature")
    return ProbeInfo(None, None, None, None, None, fmt, path.stat().st_size)
