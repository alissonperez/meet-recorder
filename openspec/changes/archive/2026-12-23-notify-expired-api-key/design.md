# Design

## Context

See proposal.md for motivation. Constraints that shape the approach:

- `main.py` calls `load_dotenv()` once at startup, and `transcriber._api_key()` reads `os.environ` on each call. Updating `os.environ` is therefore enough to change the key.
- Transcriptions run in several daemon threads (stop flow, crash recovery, up to 3 per retry scan), alongside the folder and Meet pollers. Several can hit the same account failure at once.
- `Ledger.record_failure` always increments the attempt count, and `_is_due` throttles deferred entries to one attempt per hour.
- `rumps.notification` raises in a bare virtualenv (56 failures in the current log, none known to succeed). On the user's Mac (macOS 26.7), `terminal-notifier` 3.1.0 and `osascript` both accepted test notifications; the `osascript` banner was confirmed on screen.
- AppKit objects, including menu items, must be changed on the main thread.

## Goals / Non-Goals

**Goals:**
- One source of truth for "the account is currently blocked, and why", shared by all background flows.
- Recovery without restarting the app: editing `.env`, adding credits, or raising the limit is enough.
- Notifications that do not depend on how the app was launched.

**Non-Goals:**
- Checking the key or balance proactively, or warning before either runs out.
- Persisting the episode across restarts.
- Deferring or retrying failed CLI runs.

## Decisions

### 1. `AccountError` subclass of `TranscriptionError`, with a reason

One classifier maps an HTTP response to a reason. It is shared by the `httpx` path (transcription) and the OpenAI SDK path (`openai.APIStatusError`, which exposes the same response).

| Response | `error.metadata.limit_source` | Result |
|---|---|---|
| 401, or missing key | any | `invalid_key` |
| 402 | `openrouter_in_flight_budget` | ordinary failure |
| 402 | anything else, or absent | `insufficient_credits` |
| 403 | `openrouter_key_limit`, `openrouter_workspace_budget`, `openrouter_guardrail_budget` | `spending_limit` |
| 403 | anything else, or absent | ordinary failure |

The `limit_source` values come from OpenRouter's [error](https://openrouter.ai/docs/api-reference/errors) and [limits](https://openrouter.ai/docs/api-reference/limits) documentation, which recommends branching on this field.

A 403 cannot be classified by status alone. If moderation blocks one recording and that is treated as an account failure, the recording is retried forever, the user is told to fix an account that works, and a single blocked file stops folder ingestion at the same point on every run. A malformed or unrecognized body is therefore an ordinary failure, which stays bounded by the retry budget. The in-flight budget clears by itself, so the user has nothing to fix.

`retryable` stays false, so immediate retries and the fallback model are skipped as today, and existing `except TranscriptionError` handlers keep working.

*Alternatives:* one class per reason adds types that every caller handles the same way. Parsing messages is fragile.

### 2. Episode state in the menu bar app, in memory, behind a lock

The state is the current reason, or none. An account failure from any flow sets it, and only the thread that changes it notifies, so a different reason during an episode (for example, a new key without credits) notifies again. A completed transcription, or an ingestion run that wrote at least one result, clears it. An ingestion run that found nothing to do proves nothing and leaves the state unchanged.

*Alternative:* persisting the state would suppress a second notification after a restart, but a reminder is useful there if the problem persists.

### 3. Uncounted ledger failures, with a throttle that depends on the reason

A new ledger operation records an account failure: status `deferred`, `last_attempt` updated, `attempts` unchanged. For `invalid_key` it also sets `blocked: true`, which makes the entry always due. Any later failure of another kind, or a success, rewrites the entry without the flag.

| Reason | Counts an attempt | Next attempt |
|---|---|---|
| `invalid_key` | no | next scan (5 min) |
| `insufficient_credits`, `spending_limit` | no | after 1 hour |
| ordinary failure | yes | after 1 hour |

An invalid key is rejected on the first request, so probing often costs nothing. With low credits, the transcription can succeed and be charged before the summary fails, and the next attempt pays for it again. The hourly interval limits that waste.

The flag is persisted, so recovery behaves the same after a restart. Updating `last_attempt` keeps these entries from being pruned by retention.

*Alternatives:* resetting timestamps on recovery is lost if the app restarts at that moment. Caching the finished transcript would remove the repeated cost, but changes the pipeline's all-or-nothing output and deserves its own change.

### 4. Probe with a real recording

During an episode the scan starts one retry instead of three. If that recording fails for an unrelated reason, the failure is counted and throttled as usual, so the next scan probes with a different one.

*Alternative:* OpenRouter's `GET /key` would be cheaper, but `base_url` is configurable to any OpenAI-compatible API, the endpoint's response to an expired key is not documented, and it does not report the account balance.

### 5. Re-read the key from `.env` before every background run

Before each menu bar transcription or ingestion run, the app reads only `OPENROUTER_API_KEY` from `.env` and, if non-empty, updates `os.environ`. A missing or unreadable file, or an empty value, leaves the current key in place.

Doing this on every run, rather than only during an episode, costs one small file read and also covers a key replaced before the old one expires, which would otherwise cause a needless notification.

*Alternative:* `load_dotenv(override=True)` would also change unrelated settings, such as the recordings directory, in the middle of a session.

### 6. Ingestion runs stop on `AccountError`

Folder and Meet `ingest_once` re-raise it without touching the ledger, following the `DriveScopeError` precedent: the failure affects every item equally. The menu bar routes it to the episode instead of the poll-failure counter, which avoids a second notification for the same cause.

### 7. Notification module with two channels

A new module tries `terminal-notifier` (located on `PATH`), then `osascript`, then logs a warning. `rumps.notification` is dropped.

- Calls run in a daemon thread with a timeout and closed stdin, so they never block the menu or a recording.
- Text is passed as process arguments, never interpolated into AppleScript or a shell string.
- `terminal-notifier` rejects values that begin with characters such as `[`, so the module escapes the first character. If it still rejects the value, the non-zero exit triggers the fallback.
- The account-failure notification uses one fixed group id for all reasons, so a new reason replaces the old banner and recovery removes it.
- Its click action opens `.env` through a command with the path shell-quoted, or a fixed OpenRouter URL.

*Alternatives:* `osascript` alone needs no installation but offers no click action or removal, and appears as "Script Editor". Adding an `Info.plist` to the virtualenv is lost whenever it is recreated.

### 8. Persistent menu item

A menu item, hidden by default, is shown while the episode is open. Its title and action follow the current reason. Visibility changes are marshalled to the main thread with `AppHelper.callAfter`. The status icon is unchanged.

## Risks / Trade-offs

- [`.env` now takes precedence over a key exported in the shell for menu bar runs] → Documented in the README. An empty or absent `.env` entry preserves the exported key.
- [With an invalid key, a probe repeats audio conversion and one upload every 5 minutes] → Limited to one recording per scan, compared with up to three now.
- [After adding credits or raising a limit, a recording can wait up to about 1 hour] → Accepted to avoid paying repeatedly; attempts are not consumed meanwhile.
- [With no credits, retries can still pay for transcriptions that are then discarded] → One retry per scan and one per hour for each recording. Fully avoiding it needs transcript caching, out of scope.
- [A folder file whose summary succeeds but whose title request fails for lack of credits pays for the summary again on every poll] → Unlikely, since the title request is the cheaper of the two; accepted.
- [OpenRouter's documentation disagrees on whether a key's own limit returns 402 or 403] → Both are handled; at worst the message mentions credits instead of the limit.
- [`limit_source` is specific to OpenRouter] → With another provider a 403 stays an ordinary failure, as today.
- [A run that started with the old key can fail after another has succeeded with the new one, reopening the episode] → At worst one extra notification; the next success closes it.
- [Notification permission or Focus mode can hide a banner even when the command succeeds] → The menu item does not depend on notifications.
- [A Meet occurrence can leave the look-back window if the problem lasts too long] → Documented limitation; the user is now warned immediately.
- [Notifications were tested from a terminal, not under launchd] → Explicit verification task.

## Migration Plan

No data migration: entries without `blocked` behave as before. After a rollback, older code ignores the field and applies the hourly throttle. Entries abandoned before this change stay abandoned and can be reprocessed with the `transcribe` command.
