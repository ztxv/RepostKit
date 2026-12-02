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
(workdir / "media.info.json").write_text(json.dumps(info), encoding="utf-8")
for done in (10, 50, 100):
    print(f"RKPROG {done} 100 NA", flush=True)
print(f"RKFILE {target}", flush=True)
