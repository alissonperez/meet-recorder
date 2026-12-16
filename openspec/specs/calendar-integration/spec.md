# calendar-integration Specification

## Purpose
TBD - created by syncing change integrate-google-calendar. Update Purpose after archive.

## Requirements

### Requirement: Optional multi-account calendar configuration
The system SHALL read an optional calendar configuration from `~/.config/meet-recorder/config.yaml` consisting of a list of logical accounts, each with a `source` (`google` or `apple`), and calendar-matching/ignore settings. The system SHALL treat the entire calendar feature as disabled when this configuration is absent, without affecting any existing behavior.

#### Scenario: Calendar configured
- **WHEN** `config.yaml` contains a `calendars` list with one or more account names
- **THEN** those accounts are used for event lookup and (when enabled) auto-record, using the configured match window and ignore-slug list

#### Scenario: Calendar not configured
- **WHEN** `config.yaml` contains no `calendars` list
- **THEN** the config still loads and validates, transcription runs with no calendar enrichment, the auto-record scheduler is a no-op, and no calendar credentials are required

#### Scenario: Account without a source defaults to Google
- **WHEN** a `calendars` entry has a `name` and no `source`
- **THEN** that account is treated as a `google` account, exactly as before the `source` field existed

#### Scenario: Google and Apple accounts mixed
- **WHEN** the `calendars` list contains both `google` and `apple` accounts
- **THEN** every lookup that spans configured accounts queries each account through its own source and merges the results as if they came from a single source

#### Scenario: Apple account lists its calendars
- **WHEN** a `calendars` entry has `source: apple` and an `apple_calendars` list of Calendar.app calendar titles
- **THEN** the config loads and that account reads only those calendars

#### Scenario: Apple account without calendar titles
- **WHEN** a `calendars` entry has `source: apple` and no `apple_calendars`, or an empty `apple_calendars` list
- **THEN** the config fails to load with an error naming that account and the missing `apple_calendars` setting

#### Scenario: Unknown source
- **WHEN** a `calendars` entry has a `source` other than `google` or `apple`
- **THEN** the config fails to load with an error naming that account and the unsupported source

### Requirement: Config-dir credential and token storage
The system SHALL load each `google` account's OAuth client credentials from `~/.config/meet-recorder/credentials/{account}.json` and its token from `~/.config/meet-recorder/tokens/{account}.json`, and SHALL never read or write Google calendar secrets in `.env` or in `config.yaml`. `apple` accounts SHALL require no credentials or token files.

#### Scenario: Token stored as a file in the config dir
- **WHEN** a `google` account's token is needed for a calendar request
- **THEN** it is read from that account's token file under the config dir, not from an environment variable or from `config.yaml`

#### Scenario: Credentials or token file missing or malformed
- **WHEN** a `google` account's credentials or token file is missing or fails to parse
- **THEN** calendar operations for that account fail non-fatally, the failure is logged as a warning, and unrelated app behavior (recording, transcription without enrichment) continues

#### Scenario: Apple account needs no credential files
- **WHEN** an `apple` account is queried and no credentials or token file exists for it in the config dir
- **THEN** the query proceeds without looking for those files and logs no missing-credentials warning

### Requirement: One-time OAuth setup command
The system SHALL provide a CLI command that runs the interactive Google OAuth flow for a named account using the `calendar.readonly` and `drive.readonly` scopes and writes the resulting token to that account's token file with owner-only permissions. Tokens authorized before the Drive scope was added SHALL be treated as insufficient for Drive operations and require re-running this command.

#### Scenario: Authorizing an account
- **WHEN** the user runs the calendar auth command for an account whose credentials file exists
- **THEN** a browser-based OAuth flow completes granting calendar and Drive read access, and the token is written to `~/.config/meet-recorder/tokens/{account}.json` with mode 0600

#### Scenario: Pre-Drive token needs re-authorization
- **WHEN** an account's token was authorized only for `calendar.readonly` and a Drive operation is attempted
- **THEN** the Drive operation fails non-fatally with a message instructing the user to re-run the calendar auth command for that account, while calendar-only operations continue to work

### Requirement: Automatic token refresh with persistence
The system SHALL refresh an expired token that has a refresh token before making calendar requests, and SHALL persist the refreshed token back to the account's token file.

#### Scenario: Expired token is refreshed and saved
- **WHEN** an account's token is expired but carries a refresh token
- **THEN** the token is refreshed for the current requests and the refreshed token is written back to the account's token file so subsequent runs do not repeat the refresh

### Requirement: Recording-anchored event lookup
The system SHALL find the calendar event matching a recording by querying all configured accounts over a window anchored on the recording's start time, SHALL only consider candidates whose parsed start time falls within that window, SHALL prefer events the user has accepted ("Yes") over events the user has tentatively responded to ("Maybe") or left unanswered, and SHALL return the single qualifying event whose start time is closest to the recording's start time, or none when no event qualifies.

#### Scenario: Event found within the window
- **WHEN** a recording's start time falls within the configured match window of an accepted event on any configured account
- **THEN** that event (title, description, source account, start/end, and attendee display names) is returned as the match

#### Scenario: Recording started after the meeting began
- **WHEN** a recording is started up to the configured "before" window (e.g. ~30 minutes) after an event's start time
- **THEN** that event still falls within the window and is returned as the match

#### Scenario: Closest accepted event wins across accounts
- **WHEN** multiple accepted events across one or more accounts fall within the window
- **THEN** the accepted event whose start time has the smallest absolute distance to the recording's start time is returned, regardless of which account it came from

#### Scenario: Accepted event preferred over a closer tentative event
- **WHEN** both an accepted ("Yes") event and a tentative ("Maybe") event fall within the window, and the tentative event's start time is closer to the recording's start time than the accepted event's
- **THEN** the accepted event is returned as the match, not the closer tentative event

#### Scenario: Tentative event used when no accepted event qualifies
- **WHEN** no accepted event falls within the window but one or more tentative events do
- **THEN** the tentative event whose start time is closest to the recording's start time is returned as the match

#### Scenario: No qualifying event
- **WHEN** no event survives filtering within the window, or calendar is unconfigured, or the lookup errors
- **THEN** no match is returned and the caller proceeds without calendar data

#### Scenario: Event without a description
- **WHEN** a matched event's API payload has no `description` field
- **THEN** the returned event has no description (absent, not an empty string), and callers that build prompt context from it treat it the same as an event with no attendees

#### Scenario: Candidate outside the configured match window is excluded
- **WHEN** the calendar API returns an event that overlaps the queried time range but whose parsed start time falls outside `[anchor - calendar_match_before_minutes, anchor + calendar_match_after_minutes]`
- **THEN** that event is not considered a candidate for matching, even if it is the only event the API returned

#### Scenario: No match when only all-day events are returned
- **WHEN** the only event(s) the calendar API returns for the anchor window are all-day events
- **THEN** `find_event` returns no match rather than matching one of the all-day events

### Requirement: RSVP and ignore-slug filtering
The system SHALL exclude from candidacy any event whose slugified title contains a configured ignore-slug, and SHALL exclude from candidacy any all-day event (an event whose `start` payload has a `date` field and no `dateTime` field), in every lookup that applies this filtering: `find_event`, `upcoming_events`, and `past_events`. For recording-anchored lookup (`find_event`) and upcoming-event lookup (`upcoming_events`), the system SHALL additionally exclude any event the user has declined. For past-event lookup used by Meet-transcript ingestion (`past_events`), declined events SHALL remain candidates — RSVP status is not used to exclude them.

#### Scenario: Declined event excluded from recording-anchored and upcoming-event lookup
- **WHEN** a candidate event lists the user as an attendee with response status "declined", and the lookup is `find_event` or `upcoming_events`
- **THEN** that event is excluded from matching

#### Scenario: Declined event retained for past-event/Meet-transcript lookup
- **WHEN** a candidate event lists the user as an attendee with response status "declined", and the lookup is `past_events`
- **THEN** that event remains a candidate and is evaluated for transcript/Gemini-notes attachments like any other occurrence

#### Scenario: Ignored title excluded everywhere
- **WHEN** a candidate event's slugified title contains any entry from the configured ignore-slug list
- **THEN** that event is excluded from matching regardless of which lookup (`find_event`, `upcoming_events`, or `past_events`) is being performed

#### Scenario: Event without attendee response accepted
- **WHEN** a candidate event has no attendee list or no explicit response for the user
- **THEN** it is not excluded on RSVP grounds and remains a candidate

#### Scenario: All-day event excluded from every lookup
- **WHEN** a candidate event's `start` payload contains a `date` field with no `dateTime` field (an all-day event)
- **THEN** that event is excluded from candidacy for `find_event`, `upcoming_events`, and `past_events`, regardless of RSVP status or ignore-slug match

### Requirement: Past-events lookup with attachments
The system SHALL provide a lookup that returns, across all configured `google` accounts, the event occurrences whose end time falls within a look-back window ending at the current time, applying ignore-slug filtering (but not decline-based exclusion) as described in the RSVP and ignore-slug filtering requirement, and SHALL expose each returned occurrence's Google Doc attachments (title and the Drive file id recoverable from the attachment `fileUrl`).

#### Scenario: Occurrences ended within the window are returned
- **WHEN** the lookup is invoked with a look-back window
- **THEN** occurrences whose end time is within `[now - window, now]` on any configured `google` account are returned, sorted by start time, including declined events and excluding ignore-slug-matched events

#### Scenario: Attachments exposed per occurrence
- **WHEN** a returned occurrence has Google Doc attachments
- **THEN** each attachment's title and Drive file id (parsed from its `fileUrl`) are available on the returned event for downstream classification

#### Scenario: Look-back lookup failure is non-fatal per account
- **WHEN** the calendar query fails for one account
- **THEN** that account is skipped with a logged warning and occurrences from other accounts are still returned

#### Scenario: Apple accounts skipped
- **WHEN** the lookup runs and the configuration includes one or more `apple` accounts
- **THEN** no query is made for those accounts, no Calendar permission is requested for them, the skip is logged at debug level, and occurrences from `google` accounts are returned as usual

### Requirement: Apple Calendar event source
For an `apple` account, the system SHALL read events from the macOS Calendar store, limited to calendars whose title exactly matches an entry in that account's `apple_calendars`. These events SHALL go through the same eligibility filtering, match-window checks, accepted-over-tentative preference, and attendee extraction as `google` accounts, and SHALL be attributed to the configured account name.

#### Scenario: Only selected calendars are read
- **WHEN** an `apple` account lists `apple_calendars: ["work@example.com"]` and Calendar.app also has holiday, birthday, and personal calendars
- **THEN** only events from the calendar titled `work@example.com` are candidates for that account

#### Scenario: Matching event found on an Apple account
- **WHEN** a recording's start time falls within the match window of an accepted event on an `apple` account's selected calendar
- **THEN** that event is returned with its title, description, start/end, attendee display names, and the configured account name as its calendar

#### Scenario: User's RSVP read from the attendee marked as current user
- **WHEN** an Apple event lists the current user as an attendee with status accepted, tentative, declined, or pending
- **THEN** the event is treated as accepted, tentative, declined, or unanswered respectively, for both decline filtering and the accepted-over-tentative preference

#### Scenario: Event the user created alone counts as accepted
- **WHEN** an Apple event has no attendees and no organizer
- **THEN** the event is treated as accepted, the same as an event the user organizes on a `google` account

#### Scenario: Event organized by the user counts as accepted
- **WHEN** an Apple event's organizer is the current user
- **THEN** the event is treated as accepted

#### Scenario: Rooms and resources excluded from attendees
- **WHEN** an Apple event's attendees include a room or resource participant
- **THEN** that participant is not included in the event's attendee names

#### Scenario: Attendee without a display name
- **WHEN** an Apple event attendee has no display name distinct from their email address
- **THEN** the email address is used as that attendee's name, as for `google` accounts

#### Scenario: All-day Apple event excluded
- **WHEN** an Apple event is an all-day event
- **THEN** it is excluded from candidacy in every lookup, as for `google` accounts

#### Scenario: Event times are timezone-aware
- **WHEN** an Apple event is returned
- **THEN** its start and end are timezone-aware datetimes for the same instants shown in Calendar.app

#### Scenario: Configured calendar title not found
- **WHEN** none of an `apple` account's `apple_calendars` titles matches a calendar visible to the Calendar store
- **THEN** that account contributes no events, a warning naming the account and the unmatched titles is logged, and other accounts are still queried

### Requirement: Non-fatal Calendar permission handling
When the process lacks macOS Calendar full access, the system SHALL treat every `apple` account as failed for that lookup and log a warning that names the access status and points to the Calendar access command and the Calendar privacy pane in System Settings. Lookups SHALL never wait indefinitely for a permission prompt.

#### Scenario: Access denied
- **WHEN** an `apple` account is queried and the process's Calendar access is denied or restricted
- **THEN** that account returns no events, a warning with remediation guidance is logged, and `google` accounts, recording, and transcription without enrichment continue

#### Scenario: Access not yet determined during a lookup
- **WHEN** an `apple` account is queried and Calendar access has never been requested for this process
- **THEN** the system requests access, waits no longer than a bounded timeout for the answer, and if access is not granted in time treats the account as failed with a logged warning

#### Scenario: Access granted
- **WHEN** an `apple` account is queried and the process has Calendar full access
- **THEN** events are read without any prompt

### Requirement: Apple Calendar access setup command
The system SHALL provide a CLI command that requests macOS Calendar full access for the current process context, reports whether access was granted, and on success lists every calendar visible to the Calendar store with its title and account, so the user can copy titles into `apple_calendars`.

#### Scenario: First run grants access
- **WHEN** the user runs the command and Calendar access has never been decided for this process context
- **THEN** the macOS permission prompt is shown, and after the user grants it the command lists the visible calendars grouped by account

#### Scenario: Access already granted
- **WHEN** the user runs the command and Calendar access is already granted
- **THEN** the command lists the visible calendars without prompting

#### Scenario: Access denied
- **WHEN** the user runs the command and Calendar access is denied or restricted
- **THEN** the command lists no calendars, exits with a non-zero status, and prints how to re-enable access in System Settings
