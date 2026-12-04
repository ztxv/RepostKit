# Publishing automation (V2.4)

RepostKit can publish Reels to Instagram on its own, but only when you turn that on. **Manual
Review stays the default.** After installing, updating or restarting, nothing publishes until
you enable it yourself.

Automatic publishing reuses the existing Instagram publisher from
[INSTAGRAM_PUBLISHING.md](INSTAGRAM_PUBLISHING.md), so a video published automatically
goes through the same upload, processing, duplicate checks, reconciliation and Reel link as
one you publish by tapping **Publish**. Instagram publishing has to be configured first.

## Publishing modes

| Mode | What happens to new links |
|---|---|
| **Manual Review** (default) | Nothing is published automatically. Every video waits for you. |
| **Instant Auto-Publish** | Published as soon as downloading and processing finish. |
| **Delayed Auto-Publish** | Published a set time after processing finishes: 5, 15 or 30 min, 1, 2, 6 or 12 h, 1, 2 or 7 days, or a custom value from 1 minute to 30 days. |

Where to change it:
- **Mini App:** *Settings → Publishing automation*.
- **Classic dashboard:** */automation*, or the 🤖 **Automation** button.

Choosing an automatic mode opens a confirmation. It shows the Instagram account, the delay,
the spacing, the caption behaviour and the missed-publication rule, followed by an
authorization statement. You must tick it before the mode switches on. The server also
refuses to switch on an automatic mode without that confirmation, and refuses when
Instagram isn't configured or its token was rejected.

### Who gets enrolled

The decision is made **once, when RepostKit accepts a link**, and it is stored with that
download.

- Only links you send *after* enabling a mode are published automatically.
- Videos already in the library, queued videos, published videos and links accepted
  earlier are **never** enrolled after the fact.
- Changing the delay later affects only links you send afterwards. Already-scheduled
  videos keep their time.
- When an enrolled video finishes processing, its caption is rendered and it moves to the
  queue with an **Auto-Publish scheduled** status. The delay counts from that moment.

### Going back to Manual Review

If automatic publications are still pending when you switch back, RepostKit asks what to do
with them:
- **Cancel them.** This is the default and the recommended choice.
- **Keep them**, so they still publish at their times.

Canceling never deletes anything: the videos stay in the queue with their captions.

## Scheduling a single video (any mode)

Any approved or queued video can be authorized individually, even in Manual Review:
- **Mini App:** **Schedule… → Automatically publish** in the queue menu, or **Publish
  automatically later…** on the video page.
- **Classic:** the **🤖 Auto-Publish…** button on the card.

You pick a time in one of three ways:
- quick presets: in 15 minutes, in 1 or 3 hours, this evening, tomorrow 9:00 or 18:00,
  in 2 days, in 1 week;
- an exact date and time;
- in the classic bot, typed text such as `18:00`, `tomorrow 9am`, `2026-12-24 18:00`,
  `+2h` or `in 30m`.

A confirmation then shows the account, the exact local time and the caption.

**Reminders are a different feature.** A reminder (**Remind me**) only sends you a Telegram
message. It never publishes, and it never turns into permission to publish. The two are
separate choices in every menu and have separate statuses.

## The queue

Each item in the queue shows:
- its thumbnail, platform and caption;
- its local time and a countdown;
- its status: **Manual review**, **Reminder scheduled**, **Auto-Publish scheduled**,
  **Paused**, **Publishing**, **Published**, **Failed** or **Needs attention**.

Its menu offers:
- **Edit caption.** Until publishing starts, the edited caption is what gets published.
- **Reschedule.** The old time is invalidated atomically and can't fire afterwards.
- **Publish now.** The normal manual publish, with its own confirmation.
- **Pause publication** / **Resume publication.**
- **Cancel automatic publication.** The video, caption and favourite are kept.
- **Return to manual review.** Cancels the schedule and moves the video back to Review.
- **View video.**

Once publishing has started, the item shows **Publishing — can no longer be canceled** and
the cancel and reschedule actions disappear. The server refuses them too. Instagram offers
no way to undo a publication, and RepostKit never claims otherwise.

A schedule only exists while its video is in the queue. Moving the video out of the queue
cancels the schedule, and so do these:
- unqueue, approve or reject it;
- mark it published;
- send it to the end of the queue with **Move to end**;
- publish it manually.

## Global pause

**Pause automation** stops every automatic publication. Scheduled items keep their times.
It is stored in the database, so it survives restarts.

| Where | How |
|---|---|
| Mini App | *Settings → Publishing automation* (also a banner with **Resume** on Home and the Queue) |
| Classic dashboard | */automation* → **Pause** / **Resume** |
| Commands | `/pause` and `/resume` (work even when the Mini App or its tunnel is down) |

Pausing never interrupts downloads, previews, manual publishing or anything else. A
publication that Instagram has already started can't be stopped; the pause applies to
everything that hasn't started. When you resume, RepostKit tells you how many publications
became overdue and what the missed-publication rule will do with them.

## Spacing out automatic posts

**Space out automatic posts** sets a minimum gap between publications. Choose:
- Off;
- 5, 15 or 30 min;
- 1, 2, 6, 12 or 24 h;
- a custom value of up to 7 days.

How the gap is applied:
- **It counts every publication on the account, manual ones included.** An automatic post
  never goes out right after one you published yourself. (A manual publication isn't held
  back by the spacing setting; spacing only delays automatic ones.)
- New enrollments are slotted after the previous scheduled slot, so a burst of links
  becomes an evenly spaced series.
- An individually scheduled video can move later than the time you picked if publishing
  it then would break the gap. The queue shows the new time.
- **Only one publication runs per Instagram account at a time,** manual or automatic. A
  manual **Publish** while another publication is running is refused with *"Another
  video is being published to this Instagram account right now"*.

## Captions for automatic posts

Choose one of:
- **Video's default caption:** the caption RepostKit already rendered from your caption
  defaults.
- **Specific preset.**
- **Random preset.**
- **Attribution only:** `Credit: @creator`.
- **No caption.**

The caption is rendered **once**, when the video is enrolled, and saved on the video. You
can edit it any time until publishing starts. If the chosen preset has been deleted, the
video's default caption is used instead (*"Default caption (selected preset
unavailable)"*), never random text. No AI is involved.

## Missed publications

Something is **missed** when it was due more than **15 minutes** earlier at the moment
RepostKit first notices it: the computer was off, RepostKit wasn't running, or automation
was paused. Choose what happens:

| Policy | Effect |
|---|---|
| **Hold for review** (default) | Marked *Needs attention*; you decide (reschedule, publish now or cancel). |
| **Publish when available** | Published once RepostKit is running again: one at a time, at least 5 minutes apart, never in a burst. |
| **Cancel schedule** | Canceled; the video stays in the queue. |

## Notifications

There are five notifications. Configure their sound in *Settings → Notifications*.

| Event | Default |
|---|---|
| Automatic publication scheduled | Silent (can be off) |
| Upcoming automatic publication, sent off/5/15/30/60 min before (*Settings → Publishing automation → Heads-up*) | Silent |
| Publication successful, with the Reel link | With sound |
| Publication failed | With sound |
| Missed or held publication | With sound |

Each event is sent once. The upcoming notice is claimed atomically in the database, so it
isn't repeated after a restart.

## Failures and duplicate safety

- **Ambiguous outcomes are never retried.** If Instagram didn't confirm whether a publish
  request worked, the publication becomes *uncertain* and is reconciled against your
  recent Reels, exactly as for manual publishing. It is never sent again automatically.
- **Safe failures retry, with a limit.** These are failures where nothing was posted:
  network errors before publishing, temporary Meta errors, and processing timeouts. They
  retry after 5 and then 10 minutes. Rate limits retry after 60 and then 120 minutes.
  After 3 attempts the item is marked **Failed**.
- **A rejected token** (expired or revoked) holds every due item as *Needs attention*. Due
  items are also held, not retried, when Instagram isn't configured.
- **After a restart,** a claimed but unstarted item goes back to waiting. A publication
  interrupted before its publish request is treated like a missed time, so the
  missed-publication rule decides what happens.
- If the configured Instagram account changes, pending items are held rather than posted
  to the other account.

Scheduled media is **protected from retention cleanup** while its schedule is open.

## Time zones

Times are stored in UTC and shown in the time zone you set in *Settings → Content &
schedule*. Calendar times such as "tomorrow 9:00" keep their wall-clock meaning across
daylight saving changes. On transition days:
- a time that doesn't exist (for example 02:30 when clocks spring forward) moves forward
  to 03:30;
- a time that happens twice (for example 01:30 when clocks fall back) uses the first
  occurrence.

Relative delays ("in 3 hours") count real elapsed time.

## How it runs

RepostKit runs a single scheduler loop backed by the database. There's no Redis, no
Celery and no extra service.
- It checks every 30 seconds, and immediately after you change something, and starts at
  most one publication at a time.
- Each item is claimed with an atomic compare-and-set. The publication record is created
  in the same transaction that marks the schedule as publishing.
- A publication normally starts within about 30 seconds of its time. It starts later if
  the account is busy, spacing applies, or RepostKit wasn't running.
- **RepostKit must be running and online on your computer** for anything to publish. Your
  phone doesn't need to be on.

Diagnostics (`/health` and the Mini App) show:
- the mode, the account and whether automation is paused;
- the scheduler's health and its last run;
- the next publication;
- the number of items needing attention;
- the last automatic publication.

The exported report adds the open schedules, redacted like the rest of the report.

## API (Mini App)

Every route requires the Mini App session, which is created from Telegram `initData`.
Instagram credentials never leave the server.

| Method | Route | |
|---|---|---|
| GET | `/api/automation` | Status, preferences, options and activation summaries |
| PUT | `/api/automation/mode` | `{mode, confirm, cancel_existing}`. Automatic modes require `confirm: true`. |
| POST | `/api/automation/pause`, `/api/automation/resume` | Global pause; resume reports how many items are overdue |
| POST | `/api/media/{id}/auto-schedule` | `{at \| text \| delay_minutes, preview}` |
| PUT / DELETE | `/api/schedules/{id}` | Reschedule / cancel |
| POST | `/api/schedules/{id}/pause`, `/resume` | Per-item pause |

Preferences (delay, spacing, caption, preset, missed rule, heads-up) are changed through
`PATCH /api/settings`. That endpoint can't change the mode or the pause.

## Trying it without posting

`python -m app devserver --seed --simulate-instagram` runs the Mini App on demo data with an
**offline simulated Instagram account**. Nothing is sent to Meta, and the "published" Reels
get `example.invalid` links. The Playwright suite uses this mode. The automated tests use
scripted fakes, so nothing is ever published for real.
