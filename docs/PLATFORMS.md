# Supported platforms

RepostKit collects videos through [yt-dlp](https://github.com/yt-dlp/yt-dlp), run as a
subprocess and limited to the one extractor that matches each link. This page lists what
each platform supports, how far that support has been verified, and what it can't do.

## Status

| Platform | Status | What that means |
|---|---|---|
| TikTok | **Implemented** | Adapter, link parsing and the download pipeline are covered by offline tests. No live download was recorded during V2.2 development. |
| Instagram | **Implemented** | As above. Instagram increasingly asks for a login; see [cookies](#cookies). |
| X (Twitter) | **Implemented** | As above, including `t.co` short links and posts with several videos. |
| Reddit | **Unsupported (links recognised)** | Downloading was added in V2.2 and intentionally disabled in V2.3: extraction was unreliable (Reddit refuses logged-out access from many networks) and demand was limited. Links are still detected and named. See [Reddit](#reddit). |
| Threads | **Unsupported (links recognised)** | Threads links are detected and named, but no video can be collected yet. See [Threads](#threads). |

Status words:

- **Implemented**: built and tested offline (mocked yt-dlp output, real FFmpeg).
- **Live-tested**: a real download from the platform succeeded during development. No
  platform carries this label for V2.2. Run the [live tests](#checking-a-platform-yourself)
  to check your own setup.
- **Configured but unverified**: everything is wired up, but a live download could not be
  confirmed.
- **Experimental**: works in some cases; expect breakage. (None at the moment.)
- **Unsupported**: RepostKit won't collect it, and says why.

Platforms change without notice, and so does yt-dlp. A working platform can break
overnight and come back with the next `pip install -U yt-dlp`.

## TikTok

Videos: `tiktok.com/@user/video/…`, `vm.tiktok.com/…`, `vt.tiktok.com/…`,
`tiktok.com/t/…`, `m.tiktok.com/v/….html` and embed links.

Not supported: photo and slideshow posts, lives, profiles.

## Instagram

Reels and video posts: `/reel/…`, `/reels/…`, `/p/…`, `/tv/…`, `/<user>/reel/…` and
`/share/…` links.

Not supported: stories, highlights, profiles, and private accounts you can't see.
Instagram often refuses logged-out downloads; a cookies file from your own account usually
helps.

## X (Twitter)

Posts with video or GIF-style video: `x.com/<user>/status/<id>`, `twitter.com/…`,
`mobile.` / `m.` variants, `/i/web/status/…`, `/status/<id>/video/<n>`, and `t.co/…`
short links (resolved hop by hop).

For posts with several videos, the first is collected and the card offers
**➕ Video 2/3…** to collect the others as separate items.

Not supported: image-only posts, Spaces, and protected or age-restricted posts unless your
own cookies allow them.

## Reddit

**Status: links recognised, downloading disabled (V2.3).**

When you send or paste a Reddit link, RepostKit recognises it and answers:

> Video downloading from Reddit is not currently supported by RepostKit.

Nothing else happens: no yt-dlp or FFmpeg process runs, no download job is created, nothing
is retried, and nothing counts as a failure in Activity, the unread badge or diagnostics.
Reddit videos already in your library stay there and work as before.

This is a deliberate decision, not a regression: Reddit often refused logged-out access
from home networks, VPNs and servers, so downloads failed too often to be worth
maintaining. The adapter (`app/downloaders/reddit.py`) is kept intact and still tested
offline; setting `DOWNLOADS_ENABLED = True` there restores everything described below.

The rest of this section documents the dormant extractor.

**Links:**

| Form | Example |
|---|---|
| Post | `reddit.com/r/<sub>/comments/<id>/<slug>/` (also `www.`, `old.`, `new.`, `np.`, `m.`, `sh.`) |
| Post without subreddit | `reddit.com/comments/<id>/` |
| User post | `reddit.com/user/<name>/comments/<id>/…`, `/u/<name>/…` |
| Comment link | `…/comments/<id>/<slug>/<comment>/` (the post is collected) |
| Gallery | `reddit.com/gallery/<id>` |
| Short link | `redd.it/<id>` |
| App share link | `reddit.com/r/<sub>/s/<code>` (resolved safely) |
| Video link | `v.redd.it/<id>`, `reddit.com/video/<id>` (resolved to its post) |

Every form becomes the same canonical post URL (`https://www.reddit.com/comments/<id>/`),
so duplicate detection recognises a post however it was shared. Tracking parameters are
dropped. Share links are resolved one redirect at a time, and every hop must stay on
Reddit, over HTTPS, at a public address.

**Video and audio:** Reddit stores the picture and the sound of its videos separately.
RepostKit asks yt-dlp for the best of each and lets FFmpeg combine them without
re-encoding. Without FFmpeg, it falls back to the best single file, which may be silent,
and says so when it matters. Videos that never had sound are marked **no audio** in the
Mini App's details.

**Metadata:** the poster is shown as `u/<name>` and the subreddit as `r/<name>`. The
subreddit is searchable in the library and available in captions as `{community}`.

**What you'll be told instead of a video:**

| Situation | Message |
|---|---|
| Text, image or link post (no Reddit-hosted video) | "This Reddit post doesn't contain a Reddit-hosted video…". For links to TikTok, Instagram or X, share that link instead. |
| Private, quarantined or banned community, or Reddit refusing your network | "Reddit asked for a login…" (see [Troubleshooting → Reddit](TROUBLESHOOTING.md#reddit)) |
| Removed or deleted post | "The video was not found — it may have been deleted." |
| Video still processing | "Reddit is still processing this video. Try again in a few minutes." |
| Audio stored separately and no FFmpeg | "…FFmpeg is needed to combine them." |

Link posts that point to YouTube or another site are never followed: the download is
restricted to yt-dlp's Reddit extractor.

## Threads

**Status: links recognised, videos can't be collected yet.**

RepostKit recognises `threads.com` and `threads.net` post links (`/@user/post/<code>`,
with `/media` or `/embed`, and `/t/<code>` share links). It names them as Threads rather
than treating them as Instagram or "unknown", and tells you why it can't collect them. No
job is created, and in a message with several links, the others are still collected.

Why not, as checked in December 2026:

1. **yt-dlp has no Threads extractor** (version 2026.11.23, the one RepostKit pins).
2. **Threads doesn't show posts to logged-out visitors.** A plain request for a post page
   gets a login and consent page with no post data or video address. Reading it would
   mean signing in with an account's cookies or pretending to be another kind of client.
   Neither fits RepostKit's rules: no authentication bypass and no impersonation.
3. **Meta's official Threads API** only returns media from the signed-in account's *own*
   posts, so it can't collect videos other people shared.
4. Third-party "Threads downloader" packages and websites work by scraping or proxying.
   None was adopted; reviewing and trusting one is out of scope for this release.

**What happens later:** RepostKit asks the installed yt-dlp whether it has a Threads
extractor. If a future release adds one, `pip install -U yt-dlp` turns collection on with
no code change. Downloads then go through that extractor alone, with the same limits,
validation and previews as every other platform. Diagnostics shows the current state
under **Platforms → Threads**.

## Cookies

Some content needs a login you're entitled to, such as Instagram posts from your own
account. Export a Netscape-format `cookies.txt`
from a browser where you're signed in and set `YTDLP_COOKIES_FILE` in `.env`. One file
can hold cookies for several sites.

Treat that file like a password: it is your logged-in session. RepostKit never logs it,
never sends it to Telegram, and redacts cookie values from diagnostic reports. It does not
help with Threads (see above).

## Checking a platform yourself

The live tests are skipped unless you opt in. Use links to content you own or have
permission to download:

```bash
REPOSTKIT_LIVE_REDDIT_URL=https://www.reddit.com/r/…/comments/… \
REPOSTKIT_LIVE_TIKTOK_URL=https://www.tiktok.com/@…/video/… \
pytest -m live -v
```

Available variables: `REPOSTKIT_LIVE_TIKTOK_URL`, `REPOSTKIT_LIVE_INSTAGRAM_URL`,
`REPOSTKIT_LIVE_X_URL`, `REPOSTKIT_LIVE_REDDIT_URL` and `REPOSTKIT_LIVE_THREADS_URL`. The
Reddit test also checks that the sound was merged in when the post has any. A pass only
proves extraction works today.

In the running bot, **/health → Platforms** shows the last real attempt per platform:
*not yet verified*, *verified* (with time) or *last attempt failed*.

## Adding a platform

See [ARCHITECTURE.md → Adding a platform](ARCHITECTURE.md#adding-a-platform).
