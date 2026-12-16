# meeting-autorecord Specification

## Purpose
TBD - created by syncing change integrate-google-calendar. Update Purpose after archive.

## Requirements

### Requirement: Opt-in meeting-prompt scheduler
The system SHALL run two independent background timers in the menu bar app, active only when the meeting prompt is enabled in config and calendar is configured, and SHALL otherwise remain inactive: a calendar-poll timer that fetches upcoming accepted events from every configured calendar account, whatever its source (`google` or `apple`), on `autorecord.calendar_poll_interval_minutes`, and a meeting-check timer that evaluates the most recently fetched events (without querying any calendar source) on the independent, finer-grained `autorecord.check_interval_seconds`. The scheduler SHALL never start, stop, or otherwise control recording on its own — any recording start SHALL only happen as a direct result of explicit user confirmation in the start-time modal (see below).

#### Scenario: Meeting prompt enabled
- **WHEN** the menu bar app runs with `autorecord.enabled` true and at least one calendar account configured
- **THEN** the calendar-poll timer periodically queries upcoming accepted events and the meeting-check timer periodically evaluates those events to drive the upcoming-meeting notification and the start-time confirmation modal

#### Scenario: Meeting prompt disabled or calendar unconfigured
- **WHEN** the meeting prompt is disabled or no calendar is configured
- **THEN** neither timer runs, no calendar queries happen, and the menu bar app behaves exactly as it did before this change

#### Scenario: Meeting-check runs independently of calendar polling
- **WHEN** `autorecord.check_interval_seconds` is configured to a value shorter than `autorecord.calendar_poll_interval_minutes` converted to seconds
- **THEN** the meeting-check timer fires at its own configured cadence, evaluating the events fetched by the most recent calendar poll, without triggering an additional calendar request

#### Scenario: App starts mid-meeting
- **WHEN** the menu bar app starts while an accepted, non-ignored event's start time has already passed (and it is not older than `autorecord.max_meeting_age_minutes`)
- **THEN** an initial calendar fetch and an initial meeting-check both run immediately on startup, so the start-time modal is not delayed by a full `check_interval_seconds` or `calendar_poll_interval_minutes` wait

#### Scenario: Apple-only configuration drives the scheduler
- **WHEN** the meeting prompt is enabled and every configured calendar account has `source: apple`
- **THEN** the scheduler runs, and upcoming accepted events from those accounts' selected calendars drive the notification and the start-time modal exactly as `google` events do

#### Scenario: Apple account unavailable during a poll
- **WHEN** a calendar poll runs and an `apple` account fails because Calendar access is missing
- **THEN** events from the other configured accounts are still used for that poll, the failure is logged, and the next poll tries that account again

### Requirement: Upcoming-meeting notification
The system SHALL show a notification announcing an upcoming accepted meeting when its start time is within the configured lead time, at most once per event.

#### Scenario: Next meeting is approaching
- **WHEN** an accepted, non-ignored event's start time falls within the configured `notify_before_minutes`
- **THEN** a notification naming the meeting and its start time is shown once for that event

### Requirement: Meeting-start confirmation modal
The system SHALL show a modal dialog (not a passive notification) when an accepted, non-ignored event's start time has arrived at least `autorecord.prompt_delay_seconds` ago and is no older than `autorecord.max_meeting_age_minutes`, stating the meeting's title and start time, and offering the user a choice to start recording or dismiss. The system SHALL start a recording if and only if the user confirms in that dialog.

#### Scenario: User confirms the modal
- **WHEN** an accepted, non-ignored event's start time has arrived and the user confirms the modal (chooses to start recording)
- **THEN** the app starts a recording via the same path as a manual start and updates the menu bar to the recording state

#### Scenario: User dismisses or declines the modal
- **WHEN** the user dismisses the modal or explicitly declines to record
- **THEN** the app does not start a recording and takes no further action for that event

#### Scenario: Meeting starts while already recording
- **WHEN** an event's start time arrives while a recording is already in progress
- **THEN** the app does not show the modal (or shows it with recording-already-in-progress reflected) and never starts a second recording or interrupts the current one

#### Scenario: Event matches an ignore-slug
- **WHEN** an upcoming event's slugified title contains a configured ignore-slug
- **THEN** the app shows neither the upcoming-meeting notification nor the start-time modal for that event

#### Scenario: Modal shown once per event
- **WHEN** an event's start-time modal has already been shown (confirmed or dismissed)
- **THEN** the app does not show the modal again for that same event

#### Scenario: Meeting started too long ago
- **WHEN** an accepted, non-ignored event's start time is more than `autorecord.max_meeting_age_minutes` in the past (e.g. the app was just launched, or woke from sleep, long after the meeting began)
- **THEN** the app does not show the start-time modal for that event, and does not mark the event as having been prompted

#### Scenario: Meeting started but the prompt delay hasn't elapsed yet
- **WHEN** an accepted, non-ignored event's start time has passed but less than `autorecord.prompt_delay_seconds` have elapsed since then
- **THEN** the app does not show the start-time modal for that event, and does not mark the event as having been prompted, so it is re-evaluated on the next meeting-check tick

#### Scenario: Prompt delay defaults to zero
- **WHEN** `autorecord.prompt_delay_seconds` is not set in config
- **THEN** the app shows the start-time modal as soon as the event's start time has arrived, identical to behavior before this setting existed

### Requirement: Scheduler resilience
The system SHALL keep the scheduler running across transient calendar failures, logging and retrying on the next poll rather than terminating the timer.

#### Scenario: A poll fails to reach the calendar
- **WHEN** a scheduler poll encounters a calendar API or authentication error
- **THEN** the error is logged (and surfaced via notification for persistent failures), the timer keeps running, and the next poll retries
