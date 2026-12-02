# Instagram publishing — planned for V1.1

RepostKit v1 **does not publish to Instagram**. It never needs Meta credentials, and it
never reports a publication that didn't happen. This document records how the planned V1.1
integration would work, based on Meta's official documentation as read on **1 December
2026**. Meta changes these APIs regularly — re-verify before implementing.

Legend: ✅ **Verified** in official docs at the time of writing · ⚠️ **Assumption / to
verify** during implementation.

Sources: [Content publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing/) ·
[IG User Media reference](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/media) ·
[Business Login for Instagram](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/business-login) ·
[Content publishing limit](https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/ig-user/content_publishing_limit)

## 1. Account requirements

- ✅ An Instagram **professional** account is required.
- ⚠️ Whether both Business and Creator sub-types work for every path isn't spelled out on
  the pages consulted; verify for the chosen login path.

## 2. Meta app and login paths

Create an app at [developers.facebook.com](https://developers.facebook.com/) and add the
Instagram product. Two relevant paths:

| | Instagram API with **Instagram Login** | Instagram API with **Facebook Login** |
|---|---|---|
| Login | Business Login for Instagram ✅ | Facebook Login for Business ✅ |
| Token | Instagram User access token ✅ | Facebook Page access token ✅ |
| Host | `graph.instagram.com` ✅ | `graph.facebook.com` + `rupload.facebook.com` ✅ |
| Publishing permissions | `instagram_business_basic`, `instagram_business_content_publish` ✅ | `instagram_basic`, `instagram_content_publish`, `pages_read_engagement` (+ `ads_management`/`ads_read` in some Business Manager setups) ✅ |
| Needs a linked Facebook Page | No ⚠️ (implied by the login type) | Yes ⚠️ |

✅ Old Instagram Login scope names were deprecated on 27 January 2025 in favour of the
`instagram_business_*` scopes.

## 3. Account ID

⚠️ With Instagram Login, the app-scoped user ID is returned by the token exchange / `GET
/me`; with Facebook Login it is the Page's `instagram_business_account` field. Confirm the
exact field names when implementing.

## 4. Tokens

- ✅ Authorization code: valid 1 hour, single use.
- ✅ Long-lived Instagram User token: exchange via
  `GET https://graph.instagram.com/access_token?grant_type=ig_exchange_token&client_secret=…`
  (server-side). Valid **60 days**.
- ✅ Refresh: `GET https://graph.instagram.com/refresh_access_token?grant_type=ig_refresh_token`
  when the token is at least 24 h old and not expired; each refresh grants another 60 days.
  Unrefreshed tokens expire.
- Plan for RepostKit: store the token in deployment config (`.env`), never in chat; refresh
  automatically well before 60 days and alert the owner (Diagnostics) when refresh fails.

## 5. Publishing flow

✅ Two steps plus status polling:

1. `POST /<IG_ID>/media` — create a container (for Reels `media_type=REELS`, plus `caption`;
   standard uploads pass `video_url`, which must be publicly reachable).
2. Poll `GET /<CONTAINER_ID>?fields=status_code` — values `EXPIRED`, `ERROR`,
   `FINISHED`, `IN_PROGRESS`, `PUBLISHED`. Meta recommends polling about once per minute
   for at most 5 minutes. Containers expire after 24 hours.
3. `POST /<IG_ID>/media_publish?creation_id=<CONTAINER_ID>` → returns the media ID.

## 6. Uploading a local file (no public media server)

✅ Meta documents a **resumable upload** that accepts "a file located on your computer":

```
POST https://graph.facebook.com/<version>/<IG_USER_ID>/media
     ?media_type=REELS&upload_type=resumable&caption=…&access_token=…
  → { "id": "<CONTAINER_ID>", "uri": "https://rupload.facebook.com/ig-api-upload/…" }

POST https://rupload.facebook.com/ig-api-upload/<version>/<CONTAINER_ID>
     Authorization: OAuth <ACCESS_TOKEN>
     offset: 0
     file_size: <bytes>
     <binary body: the video file>
  → { "success": true, ... }
```

Then poll `status_code` and call `media_publish` as above.

⚠️ The content-publishing page states resumable upload is *"only for apps that have
implemented Facebook Login for Business"*, and lists only `graph.instagram.com` for the
Instagram Login path. So **local-file publishing without a public URL appears to require the
Facebook Login path**. The Instagram Login path would need a temporary public URL instead —
which RepostKit deliberately avoids. Verify this before choosing the login path; it is the
most important open question for V1.1.

## 7. Media requirements (Reels)

✅ From the IG User Media reference:

- Container MOV or MP4 (no edit lists, `moov` atom at the front — i.e. "faststart").
- Video HEVC or H.264, progressive, closed GOP, 4:2:0; 23–60 fps; max width 1920 px.
- Audio AAC, ≤ 48 kHz, mono/stereo, 128 kbps.
- Aspect ratio 0.01:1 to 10:1 (9:16 recommended); video bitrate ≤ 25 Mbps VBR.
- Duration 3 s – 15 min; file size ≤ 300 MB. Cover image JPEG ≤ 8 MB.

RepostKit already stores codec/size/duration metadata; V1.1 would validate against these
limits and, if needed, create a compliant H.264/AAC faststart rendition (never altering the
original).

## 8. Rate limits

✅ Meta's pages give **conflicting** figures: "100 API-published posts within a 24-hour
moving period" (content-publishing overview), 50 posts per 24 h (carousel section and the
`content_publishing_limit` example), and a 400-containers-per-24 h cap. Use
`GET /<IG_ID>/content_publishing_limit?fields=quota_usage,config` at runtime instead of
hard-coding a number.

## 9. App review

✅ **Standard Access** is sufficient when you only publish to professional accounts you own
or manage and have added to the app in the App Dashboard — the typical self-hosted
RepostKit case. **Advanced Access** (App Review) is needed to serve accounts you don't own
or manage. ⚠️ The App Review process itself wasn't verified for this document.

## 10. Planned RepostKit design

- Implement `Publisher` (`app/publishers/base.py`): `validate_account`, `upload`
  (container + resumable upload), `processing_status`, `publish`, `result`.
- New optional env vars (names provisional): `INSTAGRAM_ACCESS_TOKEN`, `INSTAGRAM_USER_ID`,
  `META_APP_SECRET` (only if token refresh is done in-app).
- Queue cards gain **🚀 Publish now** and an opt-in "publish at scheduled time"; results come
  only from the API's `PUBLISHED`/media ID response, and failures land in Failed Jobs with
  redacted detail.
- Diagnostics: token expiry date, last successful publish, current publishing quota.
- Live publishing will only ever be tested against the owner's own account with explicit
  credentials supplied locally.
