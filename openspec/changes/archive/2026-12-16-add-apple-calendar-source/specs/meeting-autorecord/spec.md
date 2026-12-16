## MODIFIED Requirements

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
