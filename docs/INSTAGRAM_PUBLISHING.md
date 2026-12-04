# Instagram publishing (V1.1)

RepostKit can publish an approved or queued video to **your own** Instagram professional
account as a **Reel**, using only **Meta's official Instagram Platform API**. It is
optional: without the settings below RepostKit works exactly as before.

- Publishing happens **only** when you tap **📲 Publish to Instagram** and then
  **✅ Publish now**. Scheduled times send reminders; they never publish.
- No password login, browser automation or unofficial APIs. Your token stays in `.env`.

Facts below come from Meta's documentation as read on **2 December 2026**. Meta changes
these products often; if something in the Meta dashboard looks different, the official
pages linked at the end are authoritative.

---

## 1. Which setup to use

Meta offers two ways for an app to publish to Instagram:

| | **Facebook Login** (recommended) | **Instagram Login** |
|---|---|---|
| API host | `graph.facebook.com` (+ `rupload.facebook.com`) | `graph.instagram.com` |
| Accounts | Business **or Creator** account **linked to a Facebook Page** | Business or Creator account, no Page needed |
| Permissions | `instagram_basic`, `instagram_content_publish`, `pages_read_engagement` (+ `pages_show_list` to find the Page; `business_management` / `ads_*` only in some Business Manager setups) | `instagram_business_basic`, `instagram_business_content_publish` |
| Upload a video **from your computer** | **Documented** ("resumable upload") | **Not documented** — Meta documents only `video_url`, a file on a *public* web server |
| RepostKit setting | `INSTAGRAM_LOGIN_TYPE=facebook` (default) | `INSTAGRAM_LOGIN_TYPE=instagram` (unverified) |

**Why Facebook Login:** Meta's resumable-upload page says it is *"available only for apps
that have implemented Facebook Login for Business"*. That upload is what lets RepostKit
send the original file straight from your disk. Without it, publishing would need a
public media server, which RepostKit deliberately doesn't run.

If you choose `instagram` anyway, RepostKit attempts the same resumable upload, and
Diagnostics marks the setup as unverified. If Meta rejects it, the alternatives are:

- link your Creator account to a Facebook Page and use Facebook Login (recommended), or
- host each video at a temporary public HTTPS URL and use `video_url`. That means running
  extra internet-facing infrastructure, so V1.1 does not do it.

## 2. Requirements

- An Instagram **professional** account (Creator or Business). Meta's `account_type` field
  is "Business or Media_Creator"; both can publish.
- For Facebook Login: a **Facebook Page** connected to that Instagram account. To connect it
  in the Instagram app: Settings → Accounts Center → or Edit profile → *Page* → connect or
  create a Page.
- A Facebook account that manages that Page.
- **App Review is not needed** for your own account. Meta: *"If your app only serves your
  Instagram professional account or an account you manage, Standard Access is all your app
  needs."* Advanced Access (App Review + Business Verification) is only for serving other
  people's accounts.

## 3. Step by step (Facebook Login — recommended)

> Never paste tokens into Telegram, screenshots, issues or chats. They go into `.env` only.

**A. Create the app**

1. Go to [developers.facebook.com/apps](https://developers.facebook.com/apps) → **Create app**.
2. Choose the use case that manages messaging/content on Instagram ("Manage messaging &
   content on Instagram"), or *Other* → app type **Business**.
3. Add the **Instagram** product. Choose the **API setup with Facebook login**.
4. Leave the app in its default access level (Standard Access). Your Facebook account is
   automatically an app admin.

**B. Get a token**

5. Open the [Graph API Explorer](https://developers.facebook.com/tools/explorer/). Select
   your app. Under *User or Page*, choose **Get User Access Token**.
6. Add these permissions: `instagram_basic`, `instagram_content_publish`,
   `pages_show_list`, `pages_read_engagement` (+ `business_management` if your Page is
   owned by a Business portfolio). Click **Generate Access Token** and approve, selecting
   your Page and Instagram account.
7. This short-lived token lasts about an hour. Open the
   [Access Token Debugger](https://developers.facebook.com/tools/debug/accesstoken/), paste
   it and click **Extend Access Token** to get a **long-lived user token** (about 60 days).
8. Back in the Graph API Explorer, using the long-lived user token, request
   `me/accounts`. Each Page in the result has its own `access_token`. That **Page access
   token** generated from a long-lived user token normally **does not expire**. Paste it
   into the Access Token Debugger to confirm: it should show *Expires: Never*.

**C. Find your Instagram account ID**

9. In the Explorer, request `<PAGE_ID>?fields=instagram_business_account`. The `id` inside
   `instagram_business_account` (a long number such as `17841400000000000`) is your
   **`INSTAGRAM_USER_ID`**. It is *not* your @username.

**D. Configure RepostKit**

10. Add to `.env`:

    ```dotenv
    INSTAGRAM_ACCESS_TOKEN=<the Page access token>
    INSTAGRAM_USER_ID=17841400000000000
    INSTAGRAM_LOGIN_TYPE=facebook
    # Only if you used an expiring (60-day) token instead of a Page token:
    # INSTAGRAM_TOKEN_EXPIRES_AT=2027-01-31
    ```

11. Restart RepostKit (see [README](../README.md) or the final section of
    [SETUP](SETUP.md)). `python -m app check` should show *Instagram publishing: configured*.
12. In Telegram send `/instagram` → **🔄 Check Connection**. You should see
    **🟢 Connected** with your @username and your current API publishing count.

**E. Verify with one real post**

13. Pick a video you're happy to post, approve it, tap **📲 Publish to Instagram**, check
    the account, file and caption, and tap **✅ Publish now**. When the result arrives, the
    status becomes **✅ Operationally verified**.

### Instagram Login alternative (unverified)

In the app's Instagram product, choose **API setup with Instagram login**. Add your
Instagram account under *Generate access tokens* and click **Generate token**. Meta says a
dashboard-generated token is long-lived (60 days). Use `GET
https://graph.instagram.com/v27.0/me?fields=user_id,username` to find `user_id`. Set
`INSTAGRAM_LOGIN_TYPE=instagram` and `INSTAGRAM_TOKEN_EXPIRES_AT`. To renew before expiry
(the token must be at least 24 h old and still valid): `GET
https://graph.instagram.com/refresh_access_token?grant_type=ig_refresh_token&access_token=<token>`,
then put the new token in `.env` and restart. As explained above, Meta doesn't document
local-file uploads for this login type.

## 4. Tokens: expiry and renewal

| Token | Lifetime (Meta) | What to do |
|---|---|---|
| Short-lived user token | ~1 hour | Only an intermediate step. |
| Long-lived user token (Facebook) | ~60 days | Use it to obtain a Page token. |
| Page token from a long-lived user token | No expiry (normally) | **Recommended.** Invalidated if you change your password, remove the app, or lose Page access. |
| Instagram Login token | 60 days, refreshable after 24 h | Renew yourself; set `INSTAGRAM_TOKEN_EXPIRES_AT`. |

RepostKit does not refresh tokens automatically (that would require storing the app secret
and rewriting credentials). Instead:

- `INSTAGRAM_TOKEN_EXPIRES_AT` produces warnings 7 days ahead in `/instagram` and
  Diagnostics, and **Authentication expired** afterwards.
- Any API answer that the token is invalid (Graph error 190 and similar) switches the status
  to **🔴 Authentication expired** and blocks new publications until you fix it.

## 5. What happens when you publish

| Step | RepostKit status | Meta API |
|---|---|---|
| Choose file, check Reels rules, losslessly move the MP4 index to the front (FFmpeg `-c copy -movflags +faststart`) | Preparing | `GET /{ig-user}/content_publishing_limit` |
| Create the Reel container | Uploading | `POST /{ig-user}/media` (`media_type=REELS`, `upload_type=resumable`, `caption`, `share_to_feed`) |
| Send the file | Uploading | `POST rupload.facebook.com/ig-api-upload/{version}/{container}` with `Authorization: OAuth …`, `offset: 0`, `file_size` |
| Wait for Instagram's processing | Processing | `GET /{container}?fields=status_code,status` (every 30 s, up to 10 min) |
| Publish | Publishing | `POST /{ig-user}/media_publish` (`creation_id`) |
| Done | **Published** | `GET /{media}?fields=permalink,timestamp` |

The **original** downloaded file is uploaded. The compressed Telegram preview is used only
when the original breaks a Reels rule (for example VP9/WebM) and the preview meets them; the
confirmation screen says so.

**Reels rules checked before upload** (Meta's IG User Media reference): MP4/MOV;
H.264 or HEVC; AAC audio (or none); 3 s – 15 min; ≤ 300 MB; ≤ 1920 px wide. Meta also
requires 23–60 fps and ≤ 25 Mbps, which RepostKit doesn't pre-check; Meta reports a
violation as a failed publication with its error code. Captions: ≤ 2,200 characters,
≤ 30 hashtags, ≤ 20 @mentions.

**Rate limits:** Meta's pages state both "100 API-published posts" and "50 posts" per
rolling 24 hours (and 400 containers). RepostKit reads the live
`content_publishing_limit` before each publication and refuses when the quota is used up.

## 6. Duplicate protection and uncertain outcomes

- The database allows **one open publication per video**. Double taps, a second tap after
  a timeout, or a restart can't start another one.
- A video RepostKit has already published is never published again by RepostKit.
- Every step is saved, including the Instagram container ID, **before** the next request.
- Failures **before** `media_publish` can't have created a post. The status is **Failed**,
  with "Nothing was published", and **🔁 Retry** asks for confirmation again.
- If `media_publish` times out or Meta returns a server error, the post may or may not
  exist. RepostKit **never re-sends it automatically**. It immediately asks Meta for the
  container's status:
  - `PUBLISHED` → recorded as **Published**, and the post's link is looked up;
  - `FINISHED` (not published) or no answer → **Publication status uncertain**.
    **🔎 Check Status** asks again. If Meta confirms the upload is ready but unpublished,
    **Finish publishing** publishes *that same container*. Meta accepts each container once,
    so this can't create a second post.
  - `EXPIRED`/`ERROR` → **Failed**: nothing was published, and you may publish again.
- After a restart, unfinished pre-publish attempts become **Failed (interrupted)**. A
  publish that was in flight is reconciled using read-only status checks. Recovery never
  publishes anything by itself.
- While a publication is open or uncertain, Discard, Reject and manual "Mark as published"
  are blocked for that video.

## 7. Errors you may see

| Message / code | Meaning | What to do |
|---|---|---|
| 190 (auth) | Token expired, revoked or for another account | Create a new token, update `.env`, restart |
| 10 / 200–299 (permission) | Missing `instagram_content_publish` (or Page access) | Regenerate the token with the permissions above |
| 4 / 17 / 32 / 613, 9 + 2207042 (rate) | API or daily publishing limit | Try again later / tomorrow |
| 9007 + 2207027 | Media not ready | RepostKit waits for `FINISHED`; retry if it persists |
| 352 + 2207026 | Unsupported video format | Use a compatible original (H.264/AAC MP4) |
| Container `ERROR` / `EXPIRED` | Instagram couldn't process the video, or 24 h passed | Nothing was published; publish again |

Codes are shown in the failure message, **🔍 Error Details** and the diagnostic export.
Tokens never are.

## 7a. Automatic publishing (V2.4)

Publishing can also start on its own, but only if you enable it (Instant or Delayed
Auto-Publish) or schedule a single video for automatic publication. It uses exactly the
state machine and duplicate protection described above. See
[PUBLISHING_AUTOMATION.md](PUBLISHING_AUTOMATION.md).

## 8. Testing without posting

- The automated test suite (`pytest`) uses a scripted fake of Meta's API and **never
  publishes**.
- Read-only live check of your token, with no container and no post:
  `REPOSTKIT_LIVE_INSTAGRAM_CHECK=1 pytest -m live -k instagram_connection -v`.
- The only way to verify real publishing is to publish one video yourself (step 13).

## Sources

[Content publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing/) ·
[Resumable uploads](https://developers.facebook.com/docs/instagram-platform/content-publishing/resumable-uploads) ·
[IG User Media](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media) ·
[Media publish](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media_publish) ·
[IG Container](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-container) ·
[Publishing limit](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/content_publishing_limit) ·
[Instagram Login](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login) ·
[Refresh token](https://developers.facebook.com/docs/instagram-platform/reference/refresh_access_token) ·
[Error codes](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/error-codes)
