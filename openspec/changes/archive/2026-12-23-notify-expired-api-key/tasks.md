# Tasks

## 1. Notification delivery

- [x] 1.1 Add the notification module (`terminal-notifier`, then `osascript`, then a logged warning) with timeout, closed stdin, first-character escaping, and optional group and click command; verify with unit tests covering each fallback, the arguments passed, and special characters
- [x] 1.2 Add removal of a notification by group, a no-op when `terminal-notifier` is unavailable; verify with unit tests
- [x] 1.3 Route `MenubarApp._notify` through the module on a daemon thread and drop `rumps.notification`; verify the updated menu bar tests pass and that a slow notifier does not block the caller
- [x] 1.4 Send real notifications with text beginning with `[`, `(`, `{`, `"`, `-` and `<`, and confirm the text on screen is unchanged; adjust the escaping if needed
- [x] 1.5 Document `terminal-notifier` in the README as an optional, recommended install, including the notification permission; verify the documented command works

## 2. Account failure detection

- [x] 2.1 Add `AccountError` with a reason and the shared response classifier; verify with a table-driven test covering every row in design decision 1, plus malformed, empty, and non-JSON bodies
- [x] 2.2 Raise it from transcription requests, chat completions, and the missing-key check; verify with tests for each, including that account failures trigger neither immediate retries nor the fallback model

## 3. Retry ledger

- [x] 3.1 Add the uncounted failure to `Ledger`, with the optional always-due `blocked` flag; verify with tests that attempts are unchanged, a blocked entry is due immediately, an unblocked one waits an hour, a later counted failure or success clears the flag, and entries without the field behave as before
- [x] 3.2 Expose it through `transcription_retry`, choosing the throttle by reason; verify with tests for each reason, and that more account failures than `transcription_max_retries` never abandon an entry

## 4. Ingestion runs

- [x] 4.1 Make folder ingestion stop on `AccountError` without touching the ledger or moving the file; verify with tests, including that remaining files are not attempted, and that a moderation 403 is counted for its file while the others proceed
- [x] 4.2 Make Meet ingestion stop on `AccountError` without touching the ledger; verify with tests
- [x] 4.3 Make both CLI commands report the reason and exit non-zero; verify with handler tests

## 5. Account-failure episode in the menu bar

- [x] 5.1 Re-read only `OPENROUTER_API_KEY` from `.env` before every background transcription and ingestion run; verify with tests for a changed key, a missing file, an empty value, and other settings left untouched
- [x] 5.2 Add the lock-protected episode state holding the current reason; verify with tests for one notification across concurrent failures, a changed reason notifying once, a new episode notifying again, and an idle ingestion run leaving it open
- [x] 5.3 Defer account failures without counting them, and keep them out of the ingestion poll-failure counters; verify with tests that only the account-failure notification is shown
- [x] 5.4 Limit the retry scan to one recording while the episode is open; verify with tests for the limit and for the backlog draining at the normal limit after recovery
- [x] 5.5 Write the message for each reason and choose the OpenRouter pages for credits and for limits; verify with tests for each message, and by opening both links
- [x] 5.6 Add the hidden-by-default menu item, with title and action following the reason and updates made on the main thread; verify with tests for visibility, reason change, and each click action
- [x] 5.7 Give the notification its group and click action, and remove it when the episode closes; verify with tests, including a `.env` path containing spaces
- [x] 5.8 Update the README's retry, notification, and `.env` sections, including the retry interval for each reason, `.env` precedence over an exported key, and the Meet look-back limitation; verify the text matches the specs

## 6. Integration checks

- [x] 6.1 Run `poetry run pytest` and `make lint`; verify both pass
- [x] 6.2 With the app running under launchd, set an invalid key and record a short meeting; verify one notification and the menu item appear, and that clicking each opens `.env`
- [x] 6.3 Restore the valid key without restarting; verify the recording is transcribed at the next scan, and the menu item and notification disappear
- [x] 6.4 Point `base_url` at a local stub returning the documented 402 and 403 bodies; verify the matching notification, menu item, and link for each, and that a moderation 403 shows none of them
