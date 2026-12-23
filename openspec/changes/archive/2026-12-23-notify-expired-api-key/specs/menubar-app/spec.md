# Spec Delta

## MODIFIED Requirements

### Requirement: Deferred retry for failed menu bar transcriptions
The system SHALL, when a transcription started by the menu bar app fails after its immediate per-request retries are exhausted or bypassed as non-retryable, record that recording's `.wav` path in a persistent deferred-retry ledger rather than treating the failure as terminal, and SHALL later retry the full transcription pipeline (preprocessing through output-file writing) for that file on a fixed one-hour retry interval, except that an entry whose latest failure was an invalid-key account failure SHALL be eligible at every scan. Deferral SHALL apply identically to transcriptions started from the normal stop-recording flow and from the crash-recovery process action. A deferred entry SHALL remain identified by the recording's path as it was when the entry was created; because a successful run may rename the recording as its final step, the system SHALL clear a succeeding retry's entry under that original path, so a rename can never strand an entry that would otherwise be retried until its budget ran out.

#### Scenario: Transcription deferred after a failed attempt
- **WHEN** a menu-bar-initiated transcription run fails after immediate retries are exhausted, or because the failure was non-retryable for a reason other than an account failure
- **THEN** the recording's `.wav` path is recorded in the persistent deferred-retry ledger with its attempt count incremented, and no user-facing failure notification is shown yet

#### Scenario: Deferred retry survives an application restart
- **WHEN** the menu bar application is quit and relaunched (or the machine restarts) while a transcription is still deferred and not yet due for its next retry
- **THEN** the deferred entry is still present after relaunch and is retried once its one-hour interval has elapsed

#### Scenario: Deferred retry succeeds
- **WHEN** a deferred transcription is retried and the full pipeline (preprocessing through output-file writing) completes successfully
- **THEN** the transcript and summary output files are written as usual, and the deferred-retry entry is marked done so it is not retried again

#### Scenario: Deferred retry that renames the recording still clears its entry
- **WHEN** a deferred transcription is retried, succeeds, and its final step renames the recording to carry the run's title
- **THEN** the deferred-retry entry created under the recording's pre-rename path is marked done, so neither the old nor the new path is ever retried again

#### Scenario: Crash-recovered transcriptions use the same deferred-retry flow
- **WHEN** a transcription started from the crash-recovery "Processar" action fails after immediate retries are exhausted or bypassed
- **THEN** it is deferred and later retried the same way as a transcription started from the normal "Parar" flow, rather than immediately notifying the user

#### Scenario: A deleted recording ends its retry loop
- **WHEN** a deferred entry's `.wav` file no longer exists on disk at the time of a scan
- **THEN** the entry is dropped from the ledger without being retried or counted as a further failed attempt

#### Scenario: Account failure deferred without counting an attempt
- **WHEN** a menu-bar-initiated transcription run fails with an account failure
- **THEN** the recording's `.wav` path is recorded in the deferred-retry ledger with its attempt count unchanged

#### Scenario: Invalid-key failure is eligible at the next scan
- **WHEN** a transcription is deferred by an account failure whose reason is invalid key
- **THEN** it is eligible for the next scan without waiting one hour

#### Scenario: Credit or spending-limit failure keeps the hourly interval
- **WHEN** a transcription is deferred by an account failure whose reason is insufficient credits or spending limit reached
- **THEN** it is not retried until one hour has elapsed, so that repeated attempts do not keep paying for work that is then discarded

### Requirement: Periodic deferred-transcription retry scan
The system SHALL run a background timer in the menu bar app that periodically scans the deferred-retry ledger for entries that are eligible for retry (their one-hour retry interval has elapsed, or their latest failure was an invalid-key account failure) and retries each of them in a background thread, reflecting an in-progress retry in the existing transcribing icon state. The system SHALL keep an in-memory record of the recordings currently being transcribed and SHALL skip any due entry already in progress, so the same `.wav` is never transcribed concurrently by two attempts. Because each retry runs a full transcription pipeline, the system SHALL start at most a fixed number of retries per scan, taking the oldest deferrals first and leaving the remaining due entries for a later scan. While an account-failure episode is open, that limit SHALL be one retry per scan.

#### Scenario: Scan retries a due deferred transcription
- **WHEN** the periodic scan runs and a deferred transcription's retry interval has elapsed
- **THEN** the full transcription pipeline is retried for that recording in a background thread, with the menu bar icon showing the transcribing state for the duration of the attempt

#### Scenario: Scan skips deferred transcriptions not yet due
- **WHEN** the periodic scan runs and a deferred transcription's retry interval has not yet elapsed, and its latest failure was not an invalid-key account failure
- **THEN** that transcription is left untouched until a later scan

#### Scenario: Scan skips a retry that is still running
- **WHEN** the periodic scan runs and a due entry's recording is already being transcribed (by an earlier scan's retry, or by the original stop-recording or crash-recovery attempt that has not finished unwinding)
- **THEN** no second attempt is started for that recording, and it remains eligible for a later scan once the in-progress attempt finishes

#### Scenario: Scan bounds how many retries it starts at once
- **WHEN** the periodic scan finds more due entries than the per-scan limit
- **THEN** only that many retries are started, oldest deferral first, and the remaining due entries are left for the next scan

#### Scenario: Scan probes with a single recording during an episode
- **WHEN** the periodic scan runs while an account-failure episode is open and several entries are due
- **THEN** only one retry is started

#### Scenario: Backlog drains after the key is corrected
- **WHEN** a retry succeeds and closes an account-failure episode while other entries remain deferred by invalid-key account failures
- **THEN** later scans retry those entries up to the normal per-scan limit, without waiting for their one-hour interval

### Requirement: Bounded transcription retries and failure notification
The system SHALL bound deferred transcription retries by a configurable maximum number of attempts (`transcription_max_retries`, default 72, which at the fixed one-hour interval spans roughly three days), SHALL abandon a deferred transcription once that count is reached, and SHALL show the transcription-failure notification exactly once, at abandonment, without showing it on any earlier failed attempt. Account failures SHALL NOT count toward that maximum, and are surfaced by the account-failure notification instead.

#### Scenario: Deferred retries continue silently within the attempt budget
- **WHEN** a deferred transcription fails again for a reason other than an account failure and its attempt count is still below the configured maximum
- **THEN** the entry remains deferred with an updated attempt count and next-retry time, and no notification is shown

#### Scenario: Deferred retries abandoned once the attempt budget is spent
- **WHEN** a deferred transcription fails, for a reason other than an account failure, on the attempt that reaches the configured maximum
- **THEN** the entry is marked abandoned, no further automatic retries occur for it, and the transcription-failure notification is shown to the user once

#### Scenario: Maximum retry count is configurable
- **WHEN** `config.yaml` sets a value for `transcription_max_retries`
- **THEN** that value is used, within its supported bounds, instead of the default of 72 when determining abandonment for deferred transcriptions

#### Scenario: Source recording survives abandonment
- **WHEN** a deferred transcription is abandoned after exhausting its attempt budget
- **THEN** the source `.wav` file is still present and unmodified at its original path and can be reprocessed manually via the `transcribe` CLI command

#### Scenario: Prolonged account failure does not abandon recordings
- **WHEN** a recording keeps failing with account failures for longer than the configured retry budget would span
- **THEN** it remains deferred with its attempt count unchanged, and is transcribed once the account problem is resolved

## ADDED Requirements

### Requirement: Account failure notification
The system SHALL show one desktop notification when an account failure from any menu bar background flow (transcription, folder ingestion, or Meet ingestion) opens an account-failure episode. An episode SHALL last until a background flow completes successfully using the key. The notification SHALL state the reason and its remedy, and that pending transcriptions will be retried.

#### Scenario: Invalid key notification
- **WHEN** an episode opens with the reason invalid key
- **THEN** the notification says the OpenRouter key is invalid or expired and that `OPENROUTER_API_KEY` in `.env` must be updated

#### Scenario: Insufficient credits notification
- **WHEN** an episode opens with the reason insufficient credits
- **THEN** the notification says the OpenRouter account or key has insufficient credits and that credits must be added

#### Scenario: Spending limit notification
- **WHEN** an episode opens with the reason spending limit reached
- **THEN** the notification says an OpenRouter spending limit was reached and that it must be raised or allowed to reset

#### Scenario: Further failures with the same reason stay silent
- **WHEN** other runs fail with account failures for the same reason while the episode is open, including concurrently with the first
- **THEN** no further account-failure notification is shown

#### Scenario: Reason changes during an episode
- **WHEN** a run fails with an account failure for a different reason while the episode is open
- **THEN** the episode takes the new reason and one notification is shown for it, replacing the previous one where supported

#### Scenario: A new episode notifies again
- **WHEN** an episode has closed after a successful run and a later run fails with an account failure
- **THEN** a new episode opens and a notification is shown

#### Scenario: Restart while the problem persists
- **WHEN** the app is restarted during an episode and a run fails with an account failure
- **THEN** the notification is shown once more

#### Scenario: Idle ingestion run does not close the episode
- **WHEN** an ingestion run finds nothing to process while an episode is open
- **THEN** the episode remains open

### Requirement: Persistent account-failure menu item
The system SHALL show a menu item stating the current reason for as long as an account-failure episode is open, and SHALL hide it otherwise. Selecting it SHALL open the remedy for that reason: `.env` in a text editor for an invalid key, or the relevant OpenRouter web page for insufficient credits or a spending limit.

#### Scenario: Menu item follows the episode
- **WHEN** an episode opens, changes reason, and later closes
- **THEN** the menu item appears, changes its text to match, and disappears, without restarting the app

#### Scenario: Menu item for an invalid key
- **WHEN** the reason is invalid key, `.env` exists, and the user selects the menu item
- **THEN** `.env` opens in a text editor

#### Scenario: Menu item for credits or a spending limit
- **WHEN** the reason is insufficient credits or spending limit reached and the user selects the menu item
- **THEN** the corresponding OpenRouter page opens in the browser

### Requirement: API key reload without restart
The system SHALL read `OPENROUTER_API_KEY` from `.env` before each menu bar background transcription or ingestion run, and use that value when it is non-empty. It SHALL NOT change any other setting while doing so.

#### Scenario: Corrected key is picked up
- **WHEN** the user saves a valid key in `.env` while the app is running with an invalid one
- **THEN** the next background run uses the new key, and pending recordings are transcribed without restarting the app

#### Scenario: Environment file has no usable key
- **WHEN** `.env` is missing, unreadable, or has an empty `OPENROUTER_API_KEY`
- **THEN** the key already in use is kept and the run proceeds

### Requirement: Desktop notification delivery
The system SHALL deliver menu bar notifications through `terminal-notifier` when it is available, and through macOS's built-in scripting facility when it is unavailable or fails. Delivery SHALL NOT depend on the app being packaged as a bundle, SHALL NOT block the menu bar or a recording, and SHALL only log a warning when every channel fails.

#### Scenario: Preferred notifier is available
- **WHEN** a notification is triggered and `terminal-notifier` is installed
- **THEN** the notification is delivered through it, exactly once

#### Scenario: Preferred notifier is missing or fails
- **WHEN** `terminal-notifier` is not installed, returns an error, or does not finish in time
- **THEN** the notification is delivered through the built-in facility

#### Scenario: Every channel fails
- **WHEN** no channel can deliver the notification
- **THEN** a warning containing its text is logged and the triggering operation continues

#### Scenario: Text with special characters
- **WHEN** the notification text contains quotes, backslashes, or accented characters, or begins with a character such as `[`
- **THEN** the text is shown unchanged and is never interpreted as a command

### Requirement: Account-failure notification actions
When delivered through `terminal-notifier`, the account-failure notification SHALL open the same remedy as the menu item when clicked, and SHALL be removed from Notification Center when the episode closes.

#### Scenario: Clicking the notification
- **WHEN** the user clicks the account-failure notification
- **THEN** the remedy for its reason opens: `.env`, if it exists, for an invalid key, or the OpenRouter page otherwise

#### Scenario: Notification removed on recovery
- **WHEN** the account-failure episode closes
- **THEN** the notification no longer appears in Notification Center
