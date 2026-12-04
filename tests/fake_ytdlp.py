"""Stand-in for the yt-dlp CLI used by tests. Behaviour is chosen by the URL."""

import json
import os
import shutil
import sys
import time
from pathlib import Path

args = sys.argv[1:]
url = args[args.index("--") + 1]
template = args[args.index("-o") + 1]
workdir = Path(template).parent
# Tests may point the stand-in at a real video (kept out of the source tree).
source = Path(
    os.environ.get("REPOSTKIT_FAKE_SOURCE") or Path(__file__).with_name("_fake_source.bin")
)

if "private" in url:
    sys.stderr.write("ERROR: [TikTok] 7301234567890123456: This video is private\n")
    sys.exit(1)
if "flaky" in url:
    sys.stderr.write("ERROR: Unable to download webpage: <urlopen error timed out>\n")
    sys.exit(1)
if "slow" in url:
    time.sleep(60)
    sys.exit(0)
if "toolarge" in url:
    print("[download] File is larger than max-filesize (999 bytes > 10 bytes). Aborting.")
    sys.exit(0)

# ---- Reddit scenarios (post IDs pick the behaviour) ----
REDDIT_ERRORS = {
    "txtonly": "ERROR: [Reddit] txtonly: No media found",
    "extlink": "ERROR: No suitable extractor found for URL https://example.com/video",
    "imgpost": "ERROR: [generic] Unsupported URL: https://i.redd.it/abc.jpg",
    "loginreq": (
        "ERROR: [Reddit] loginreq: Account authentication is required. Use "
        "--cookies-from-browser or --cookies for the authentication."
    ),
    "privsub": (
        "ERROR: [Reddit] privsub: Private subreddit; an account that has been approved is "
        "required. Use --cookies-from-browser or --cookies for the authentication."
    ),
    "procvid": "ERROR: [Reddit] procvid: This video is processing",
    "goneaa": "ERROR: [Reddit] goneaa: HTTP Error 404: Not Found",
    "noffmp": "ERROR: [Reddit] noffmp: Requested format is not available.",
}
for key, message in REDDIT_ERRORS.items():
    if "reddit.com/comments/" + key in url:
        sys.stderr.write(message + "\n")
        sys.exit(1)

if "1856000000000000666" in url:
    sys.stderr.write("ERROR: [twitter] 1856000000000000666: NSFW tweet requires authentication\n")
    sys.exit(1)

target = workdir / "media.mp4"
if source.exists():
    shutil.copyfile(source, target)
else:
    target.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
info = {
    "id": "7301234567890123456",
    "uploader": "fake.creator",
    "channel": "Fake Creator",
    "description": "fake caption ‮ with control chars",
    "duration": 2,
    "width": 320,
    "height": 568,
    "webpage_url": url,
}
if "x.com/" in url:
    post_id = url.split("/status/")[1].split("/")[0]
    info.update(
        id="1856000000000099999",
        display_id=post_id,
        uploader="Fake X User",
        uploader_id="fake_x_user",
        playlist_count=2,
    )
if "reddit.com/comments/" in url:
    post_id = url.split("/comments/")[1].split("/")[0]
    silent = post_id == "silent1"
    info.update(
        id="zv89llsvexdz",
        display_id=post_id,
        title="That small heart attack.",
        alt_title="That small heart attack. (full title)",
        description="Body text of the post",
        uploader="Antw87",
        channel_id="videos",
        acodec="none" if silent else "mp4a.40.2",
        requested_formats=[{"acodec": "none"}] + ([] if silent else [{"acodec": "mp4a.40.2"}]),
    )
    info.pop("channel")
(workdir / "media.info.json").write_text(json.dumps(info), encoding="utf-8")
for done in (10, 50, 100):
    print(f"RKPROG {done} 100 NA", flush=True)
print(f"RKFILE {target}", flush=True)
