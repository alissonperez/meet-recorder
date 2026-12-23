# menubar-app Specification

## Purpose
TBD - created by archiving change add-menubar-icon. Update Purpose after archive.

## Requirements

### Requirement: Menu bar recording control
The system SHALL provide a macOS menu bar icon with a submenu containing "Iniciar", "Pausar" or "Retomar", "Parar", "Parar e não transcrever", "Descartar", and "Sair", that starts, pauses, resumes, stops, and discards recordings using the existing capture module, without requiring a terminal. Starting a new recording SHALL be allowed even while a previous recording's transcription is still in progress. Starting, pausing, and resuming SHALL run the corresponding capture-module call on a background thread rather than the menu bar's main thread, so that a slow or unresponsive underlying audio call cannot block the menu bar's UI or event loop. While a start attempt is in flight, "Iniciar" SHALL be disabled so a second click cannot trigger a concurrent start attempt. The pause action SHALL be enabled only during active capture with no microphone switch underway; the resume action SHALL be enabled only while the recording is paused. A stable paused recording SHALL continue to enable the stop, stop-without-transcription, discard, and quit actions. While pause or resume is in flight, all menu actions that can mutate that capture session SHALL be disabled until the transition completes, and stale asynchronous completions SHALL NOT overwrite a newer UI state.

#### Scenario: Starting a recording from the menu bar
- **WHEN** the user clicks "Iniciar" while no recording is in progress
- **THEN** recording starts using the existing capture module, and the "Iniciar" item becomes disabled while "Pausar", "Parar", "Parar e não transcrever", and "Descartar" become enabled once the recording has successfully started

#### Scenario: Pausing a recording from the menu bar
- **WHEN** the user clicks "Pausar" while a recording is actively capturing
- **THEN** the recording enters the paused state, the item label changes to "Retomar", and "Parar", "Parar e não transcrever", and "Descartar" remain enabled

#### Scenario: Resuming a recording from the menu bar
- **WHEN** the user clicks "Retomar" while a recording is paused
- **THEN** the recording resumes capture and the item label changes back to "Pausar"

#### Scenario: Conflicting controls are disabled during pause or resume
- **WHEN** a pause or resume capture call is in flight
- **THEN** "Pausar" or "Retomar", "Parar", "Parar e não transcrever", "Descartar", microphone switching, and "Sair" remain visible but disabled until that transition succeeds or fails

#### Scenario: Pause or resume failure restores a usable state
- **WHEN** a pause or resume capture call fails
- **THEN** the menu returns to the stable state that remains in the capture module, restores the actions applicable to that state, and shows an alert describing the failure

#### Scenario: Microphone fallback completes resume with a warning
- **WHEN** resume succeeds by replacing a disconnected previous microphone with the current default microphone
- **THEN** the menu publishes the active recording state and shows a non-fatal alert identifying that a microphone fallback occurred

#### Scenario: Stopping a recording and transcribing (default)
- **WHEN** the user clicks "Parar" while a recording is active or paused
- **THEN** the recording is stopped and saved using the existing capture module, a background transcription is started for that recording, and "Pausar", "Parar", "Parar e não transcrever", and "Descartar" become disabled while "Iniciar" becomes enabled

#### Scenario: Stopping a recording without transcribing
- **WHEN** the user clicks "Parar e não transcrever" while a recording is active or paused
- **THEN** the recording is stopped and saved using the existing capture module, no transcription is started for that recording, and "Pausar", "Parar", "Parar e não transcrever", and "Descartar" become disabled while "Iniciar" becomes enabled

#### Scenario: Starting a new recording while a previous one is still being transcribed
- **WHEN** the user clicks "Iniciar" while no recording is in progress but a previous recording's transcription is still running in the background
- **THEN** a new recording starts normally, independent of the in-progress transcription

#### Scenario: Inapplicable menu items are disabled, not hidden
- **WHEN** the menu bar app is idle (not recording)
- **THEN** "Pausar", "Parar", "Parar e não transcrever", and "Descartar" are visible but disabled, and "Iniciar" is enabled

#### Scenario: Menu bar stays responsive while a start attempt is slow
- **WHEN** the user clicks "Iniciar" and the underlying capture module's start call takes a long time (or hangs) to return
- **THEN** the menu bar icon and all other menu items (including "Sair") remain responsive to clicks while the start attempt is still pending

#### Scenario: A second click while starting is a no-op
- **WHEN** the user clicks "Iniciar" again while a previous "Iniciar" click's start attempt is still in flight
- **THEN** no second start attempt is made and menu state is unaffected by the extra click

### Requirement: Discard an in-progress recording
The system SHALL provide a "Descartar" menu item, enabled while a recording is actively capturing or paused, that discards the entire in-progress recording after user confirmation: capture stops immediately, no output file is written to the recordings directory, the temporary audio buffers are deleted, and no transcription is started.

#### Scenario: Discarding a recording after confirmation
- **WHEN** the user clicks "Descartar" while a recording is in progress and confirms the discard in the confirmation modal
- **THEN** the recording stops, its temporary mic and system-audio buffers are deleted without producing a saved `.wav` file, no transcription is started, and "Iniciar" becomes enabled while "Pausar", "Parar", "Parar e não transcrever", and "Descartar" become disabled

#### Scenario: Discarding a paused recording after confirmation
- **WHEN** the user clicks "Descartar" while a recording is paused and confirms the discard in the confirmation modal
- **THEN** the paused recording is discarded with the same result as an actively capturing recording

#### Scenario: Declining the discard confirmation
- **WHEN** the user clicks "Descartar" while a recording is in progress and cancels the confirmation modal
- **THEN** the recording continues uninterrupted and no menu item state changes

#### Scenario: Discard unavailable while idle
- **WHEN** the user clicks "Descartar" while no recording is in progress
- **THEN** nothing happens, since the item is disabled in this state

### Requirement: Visual recording indicator
The system SHALL display a distinct visual indicator on the menu bar icon reflecting one mutually exclusive capture-session state — idle, actively capturing, or paused — combined with whether one or more transcriptions are in progress, without displaying a count of transcriptions. When the microphone requires the user's attention during active recording, the icon SHALL blink by alternating between the current indicator and the neutral (idle) indicator at a fixed interval defined by a named constant, without introducing any additional icon asset.

#### Scenario: Icon reflects recording only
- **WHEN** a recording is actively capturing and no transcription is running
- **THEN** the menu bar icon shows the recording indicator

#### Scenario: Icon reflects paused recording
- **WHEN** a recording is paused and no transcription is running
- **THEN** the menu bar icon shows an indicator distinct from both active recording and idle

#### Scenario: Icon reflects transcribing only
- **WHEN** no recording is in progress and at least one transcription is running
- **THEN** the menu bar icon shows the transcribing indicator

#### Scenario: Icon reflects both recording and transcribing
- **WHEN** a recording is actively capturing and at least one transcription is also running
- **THEN** the menu bar icon shows a combined indicator distinct from either state alone

#### Scenario: Icon reflects paused recording and transcribing
- **WHEN** a recording is paused and at least one transcription is also running
- **THEN** the menu bar icon shows a combined paused-and-transcribing indicator distinct from the active-recording-and-transcribing indicator

#### Scenario: Icon reverts to neutral
- **WHEN** no recording is in progress and no transcription is running
- **THEN** the menu bar icon returns to its neutral (idle) appearance

#### Scenario: Icon blinks while the microphone needs attention
- **WHEN** the microphone channel has been reported silent, or microphone capture is paused for a device switch, during active recording
- **THEN** the menu bar icon alternates between the indicator for the current state and the neutral indicator until the condition clears

#### Scenario: Blink clears when the microphone recovers
- **WHEN** a microphone channel that triggered the blink is reported as recovered, or microphone capture resumes after a device switch
- **THEN** the icon stops blinking and shows the steady indicator for the current recording and transcription state

#### Scenario: Blink uses the same signal for both microphone conditions
- **WHEN** either microphone condition (sustained silence or a paused switch) is active
- **THEN** the same blinking behavior is used for both, and the specific cause is conveyed through the menu and notification text rather than through a distinct icon

### Requirement: Start failure alert
The system SHALL show a modal alert if starting a recording from the menu bar fails, describing the failure, and SHALL leave the menu bar app running afterward. Because the start call runs on a background thread, this alert SHALL be shown by marshaling the call back to the main thread rather than invoking it directly from the background thread.

#### Scenario: Device not found on start
- **WHEN** the user clicks "Iniciar" and the underlying capture module raises an error (e.g. microphone or BlackHole device not found, or output device switch failure)
- **THEN** a modal alert is shown describing the failure, and the menu bar app remains running with "Iniciar" re-enabled

#### Scenario: Start failure re-enables Iniciar
- **WHEN** a background start attempt fails after "Iniciar" was disabled for the attempt
- **THEN** "Iniciar" becomes enabled again once the failure alert is shown, so the user can retry

### Requirement: System-audio silence notification
The system SHALL show a native macOS notification when the system-audio channel is detected as silent for a sustained period during a recording started from the menu bar.

#### Scenario: Sustained silence triggers a notification
- **WHEN** a recording started from the menu bar is in progress and the system-audio channel remains silent for the sustained period defined by the capture module
- **THEN** a native macOS notification is shown alongside the existing log warning, and the recording continues uninterrupted

#### Scenario: Notification identifies the affected channel
- **WHEN** a sustained-silence notification is shown for either the microphone channel or the system-audio channel
- **THEN** the notification text identifies which channel is silent and states the corresponding remedy — switching the microphone input device for the microphone channel, or checking the Screen Recording permission for the system-audio channel

### Requirement: Microphone silence notification
The system SHALL show a native macOS notification when the microphone channel is detected as silent for a sustained period during a recording started from the menu bar, and SHALL clear the associated icon alert state when the capture module reports that the microphone channel has recovered.

#### Scenario: Sustained microphone silence triggers a notification
- **WHEN** a recording started from the menu bar is in progress and the microphone channel remains silent for the sustained period defined by the capture module
- **THEN** a native macOS notification is shown indicating that the microphone appears silent and that the input device can be switched, and the recording continues uninterrupted

#### Scenario: Microphone recovery clears the alert
- **WHEN** the capture module reports that the microphone channel has returned to a non-silent level after a silence notification
- **THEN** the menu bar app clears the microphone alert state and the icon stops blinking

### Requirement: Switch microphone from the menu bar
The system SHALL provide a menu bar action to switch the microphone input device, enabled only while a recording is actively capturing and no whole-recording transition is underway. Activating it SHALL pause microphone capture, present the user with a selection of the input devices enumerated after the pause, and resume microphone capture against the chosen device. Because the device list is only valid once microphone capture is paused, the selection SHALL be presented as a dialog built at activation time rather than as a statically populated submenu. While this microphone-only switch is underway, whole-recording pause SHALL be disabled. A delayed completion from the microphone-switch flow SHALL NOT change capture or menu state after the session has been finalized.

#### Scenario: Action availability follows the recording state
- **WHEN** the app is idle, the recording is globally paused, or whole-recording pause or resume is in flight
- **THEN** the microphone switch action is disabled, and it is enabled only while the recording is actively capturing without another transition underway

#### Scenario: Switching the microphone from the menu bar
- **WHEN** the user activates the microphone switch action during active capture and selects a device from the presented list
- **THEN** microphone capture resumes on the selected device and the recording continues as a single recording

#### Scenario: Device list is built after capture is paused
- **WHEN** the user activates the microphone switch action during active capture
- **THEN** microphone capture is paused before the input devices are enumerated, and the presented list reflects the devices available at that moment, including devices connected after the recording started

#### Scenario: Whole-recording pause is unavailable during microphone selection
- **WHEN** microphone capture is paused awaiting the user's device selection
- **THEN** the whole-recording pause action is disabled until microphone capture resumes or the recording is finalized

#### Scenario: Icon blinks while the selection dialog is open
- **WHEN** microphone capture is paused awaiting the user's device selection
- **THEN** the menu bar icon blinks for the duration of the pause and returns to its steady indicator once capture resumes

#### Scenario: Cancelling the dialog resumes capture
- **WHEN** the user dismisses the device selection dialog without choosing a device
- **THEN** microphone capture is resumed by the capture module and the recording is not left without microphone capture

#### Scenario: Switch failure is reported without stopping the recording
- **WHEN** resuming microphone capture against the selected device fails
- **THEN** a modal alert describing the failure is shown by marshaling the call to the main thread, and the recording continues with microphone capture resumed against a usable device

#### Scenario: Late microphone-switch completion cannot replace idle state
- **WHEN** the recording is saved or discarded while a microphone-switch operation still has an asynchronous completion pending
- **THEN** the pending completion does not reopen microphone capture, change the idle menu state, or publish a recording icon

### Requirement: Auto-save on quit
The system SHALL automatically stop and save any actively capturing or paused recording before the menu bar app exits.

#### Scenario: Quitting while recording
- **WHEN** the user clicks "Sair" while a recording is actively capturing
- **THEN** the recording is stopped and saved using the existing capture module before the application quits

#### Scenario: Quitting while paused
- **WHEN** the user clicks "Sair" while a recording is paused
- **THEN** the paused recording is stopped and saved using the existing capture module before the application quits

#### Scenario: Quitting while idle
- **WHEN** the user clicks "Sair" while no recording is in progress
- **THEN** the application quits immediately without attempting to stop or save anything

### Requirement: CLI entrypoint for the menu bar app
The system SHALL expose a CLI command that launches the menu bar application.

#### Scenario: Launching via CLI
- **WHEN** the `menubar` CLI command is invoked
- **THEN** the menu bar icon appears and remains running until the user quits it via the "Sair" menu item

### Requirement: Quit confirmation while transcriptions are in progress
The system SHALL show a confirmation alert before quitting if one or more transcriptions are still in progress, and SHALL only quit if the user confirms.

#### Scenario: Quitting with transcriptions in progress
- **WHEN** the user clicks "Sair" while one or more transcriptions are still running
- **THEN** a confirmation alert is shown describing that transcription is in progress, and the application only quits if the user confirms; declining leaves the application running with the transcription(s) still in progress

#### Scenario: Quitting with no transcriptions in progress
- **WHEN** the user clicks "Sair" while no transcription is running
- **THEN** the application quits without showing a transcription-related confirmation (the existing auto-save-on-quit behavior for an in-progress recording still applies)

### Requirement: Periodic Meet-transcript ingestion poller
The system SHALL, when the `meet_transcripts` feature is enabled and at least one calendar account is configured, run a background poller in the menu bar app that periodically ingests Meet transcripts from past calendar events, at the configured poll interval, reflecting in-progress ingestion in the existing transcribing icon state. When the feature is disabled or no calendar is configured, the poller SHALL NOT run.

#### Scenario: Poller runs when enabled
- **WHEN** the menu bar app starts with `meet_transcripts.enabled` true and calendars configured
- **THEN** an ingestion run executes shortly after startup and then repeats at the configured poll interval, each run performing ingestion in a background daemon thread

#### Scenario: Ingestion reflected in the icon
- **WHEN** a background ingestion run is in progress
- **THEN** the menu bar icon shows the transcribing state (combinable with the recording state), and returns to its prior state when the run completes, whether it succeeded or failed

#### Scenario: Poller inactive when disabled or unconfigured
- **WHEN** the menu bar app starts with the `meet_transcripts` feature disabled or with no calendars configured
- **THEN** no ingestion poller is started and menu bar behavior is otherwise unchanged

#### Scenario: Repeated poll failures surfaced
- **WHEN** ingestion polls fail repeatedly and reach the failure-notification threshold
- **THEN** a notification informs the user, mirroring the auto-record poll-failure behavior, without aborting the app

### Requirement: Periodic folder-ingest poller
The system SHALL, when the `folder_ingest` feature is enabled with at
least one configured directory, run a background poller in the menu bar
app that periodically scans and processes folder-sourced transcripts at
the configured poll interval, reflecting in-progress ingestion in the
existing transcribing icon state. When the feature is disabled or no
directory is configured, the poller SHALL NOT run.

#### Scenario: Poller runs when enabled
- **WHEN** the menu bar app starts with `folder_ingest.enabled` true and at
  least one directory configured
- **THEN** a scan executes shortly after startup and then repeats at the
  configured poll interval, each run scanning and processing files in a
  background daemon thread

#### Scenario: Ingestion reflected in the icon
- **WHEN** a background folder-ingest scan is in progress
- **THEN** the menu bar icon shows the transcribing state (combinable with
  the recording state), and returns to its prior state when the run
  completes, whether it succeeded or failed

#### Scenario: Poller inactive when disabled or unconfigured
- **WHEN** the menu bar app starts with the `folder_ingest` feature
  disabled or with no directories configured
- **THEN** no folder-ingest poller is started and menu bar behavior is
  otherwise unchanged

#### Scenario: Repeated poll failures surfaced
- **WHEN** folder-ingest scans fail repeatedly and reach the
  failure-notification threshold
- **THEN** a notification informs the user, mirroring the Meet-ingestion
  poll-failure behavior, without aborting the app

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

### Requirement: System-audio capture interruption notification
The system SHALL show a native macOS notification when system-audio capture is interrupted during a recording started from the menu bar, indicating that system audio has stopped and that recovery is being attempted, and SHALL show a further notification when system-audio capture is restored, so the user learns mid-meeting both that the problem occurred and that it cleared. The recording SHALL continue uninterrupted in both cases, and neither notification SHALL replace or suppress the sustained-silence notification that applies when capture is not restored.

#### Scenario: Interruption triggers a notification
- **WHEN** a recording started from the menu bar is in progress and its system-audio capture stops unexpectedly
- **THEN** a native macOS notification is shown stating that system audio was interrupted and that reconnection is being attempted, and the recording continues

#### Scenario: Restoration triggers a notification
- **WHEN** system-audio capture is successfully restarted after an interruption during a recording started from the menu bar
- **THEN** a native macOS notification is shown stating that system audio was restored

#### Scenario: An unrecovered interruption still reaches the sustained-silence notification
- **WHEN** system-audio capture is interrupted and every restart attempt fails, leaving the system-audio channel silent for the sustained period defined by the capture module
- **THEN** the existing system-audio sustained-silence notification is shown in addition to the interruption notification

#### Scenario: Notifications are shown without blocking capture
- **WHEN** the capture module reports an interruption or a restoration from its own background thread
- **THEN** the notification is delivered on the main thread and the reporting thread is not blocked waiting for it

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
