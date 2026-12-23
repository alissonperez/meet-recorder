# Proposal

## Why

When the OpenRouter API key expires, every transcription fails with HTTP 401 and the user is told nothing until each recording is abandoned about three days later ([#42](https://github.com/alissonperez/meet-recorder/issues/42)). In the December 2026 incident, recordings reached 30 of their 72 attempts before the cause was noticed. Running out of credits (HTTP 402) or reaching a spending limit (HTTP 403) fails in the same silent way.

Two further defects would defeat a simple "notify on 401" fix. Desktop notifications currently never appear when the app runs from its Poetry virtualenv, because the notification API it uses needs an app bundle's `Info.plist`. And a corrected key in `.env` is ignored until the app is restarted.

## What Changes

- Identify account failures as a distinct kind of failure for transcription, summary, and title requests, with a reason: invalid key (HTTP 401, or a missing key), insufficient credits (402), or spending limit reached (403). A 403 for moderation or another content block concerns a single recording, so it stays an ordinary failure.
- Notify once per episode and reason, and show a persistent menu item until requests succeed again. Both offer a shortcut to the remedy: `.env` for an invalid key, or the relevant OpenRouter page otherwise.
- Account failures no longer consume a recording's retry budget, and during an episode each scan retries a single recording. After an invalid key, the backlog drains without the hourly wait. Credit and spending-limit failures keep the hourly wait, because a run can pay for a transcription and then fail at the summary.
- Pick up a corrected key from `.env` without restarting the menu bar app.
- Folder ingestion stops its run on an account failure without counting an attempt, so valid files are no longer pushed into `failed/`. Meet ingestion stops its run the same way.
- Deliver every menu bar notification through `terminal-notifier` when installed, falling back to `osascript`. This also restores the meeting, silence, and capture-interruption notifications.

Out of scope: keeping a finished transcription so that only its summary is retried, warning before credits run out, extending the Meet look-back window during an episode, and a recovery notification.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `transcription`: account failures are reported to callers as a distinct kind of failure, with a reason.
- `menubar-app`: account-failure notification and menu item, key reload, retry budget and scan behavior during an episode, and notification delivery.
- `folder-transcript-ingest`: account failures stop the run and do not consume a file's retry budget.
- `meet-transcript-ingest`: account failures stop the run and are reported to the caller.

## Impact

- Code: `transcriber.py`, `ledger.py`, `transcription_retry.py`, `folder_ingest.py`, `meet_ingest.py`, `menubar.py`, `handlers.py`, and a new notification module.
- Data: `pending_transcriptions.json` entries gain an optional field; existing files remain valid.
- Dependencies: `terminal-notifier` (Homebrew) becomes an optional, recommended tool. No new Python dependency.
- Docs: `README.md`. `docs/prompts.md` is unaffected, as no prompt context changes.
