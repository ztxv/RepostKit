"""Stand-in for the yt-dlp CLI used by tests. Behaviour is chosen by the URL."""

import json
import shutil
import sys
import time
from pathlib import Path

args = sys.argv[1:]
url = args[args.index("--") + 1]
template = args[args.index("-o") + 1]
workdir = Path(template).parent
source = Path(__file__).with_name("_fake_source.bin")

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
(workdir / "media.info.json").write_text(json.dumps(info), encoding="utf-8")
for done in (10, 50, 100):
    print(f"RKPROG {done} 100 NA", flush=True)
print(f"RKFILE {target}", flush=True)
