## Why

The calendar integration reads events only through the Google Calendar API with a
per-account OAuth token. Some Google Workspace domains block third-party OAuth
apps, so the work account cannot be authorized and recordings made in work
meetings get no event match, no attendees, and no auto-record prompt. The same
account is already synced into macOS Calendar.app, which exposes its events
locally through EventKit. A spike confirmed that EventKit returns titles,
start/end, all-day flags, descriptions, attendees, and the user's RSVP for that
account, and that a `launchd`-started Python process can be granted Calendar
access.

## What Changes

- Each entry in `calendars:` gains an optional `source` field: `google` (the
  default, current behavior) or `apple`. An `apple` entry also requires
  `apple_calendars`, a list of Calendar.app calendar titles to read (for example
  the work account's primary calendar, titled with its email address). Google
  and Apple accounts can be mixed in one config.
- `apple` accounts are read through EventKit (`pyobjc-framework-EventKit`) and
  need no credentials or token files. Their events go through the same
  eligibility filters (declined, ignore-slug, all-day), the same
  accepted-over-tentative preference, and the same attendee extraction as
  Google events.
- An event with no attendees and no organizer, which EventKit returns for
  events the user created alone, counts as accepted. This matches how the
  Google path treats events the user organizes.
- Recording-anchored lookup (`find_event`) and upcoming-event lookup for the
  meeting-prompt scheduler (`upcoming_events`) cover `apple` accounts.
- Past-events lookup for Meet-transcript ingestion (`past_events`) skips
  `apple` accounts explicitly, because EventKit exposes no event attachments.
- A new CLI command requests macOS Calendar access from the current process
  context and lists the calendars EventKit can see, grouped by account, so the
  user can grant the permission once and copy titles into `apple_calendars`.
- A failure to get Calendar access (not granted, denied, or restricted) is
  non-fatal for that account. It is logged with a pointer to the new command
  and the System Settings pane, and other accounts and recording keep working.
- `config.example.yaml` documents the `apple` source and its macOS permission
  notes. The permission is tied to the resolved Python binary path, so a Python
  upgrade requires granting it again, and the first grant needs a user at the
  screen to answer the prompt.

## Capabilities

### New Capabilities

None. The Apple source is another backend for the existing calendar
capability.

### Modified Capabilities

- `calendar-integration`:
  - Calendar configuration accepts a per-account `source` and the
    `apple_calendars` selector.
  - Credential and token storage applies only to `google` accounts.
  - New requirement: reading `apple` accounts through EventKit, with selection
    by calendar title, RSVP and organizer mapping, and non-fatal permission
    failures.
  - New requirement: the Calendar-access and calendar-listing CLI command.
  - Past-events lookup excludes `apple` accounts.
- `meeting-autorecord`:
  - The scheduler polls upcoming events from every configured account,
    whatever its source, instead of only from Google Calendar.

## Impact

- **Code:**
  - `meet_recorder/config.py`: parse `source` and `apple_calendars`, and
    validate them.
  - `meet_recorder/calendar.py`: dispatch per account source, add the EventKit
    adapter, and skip `apple` accounts in `past_events`.
  - `meet_recorder/handlers.py`: the new CLI command.
- **Dependencies:** add `pyobjc-framework-EventKit`, matching the PyObjC major
  version already in use.
- **System:** macOS Calendar privacy permission (TCC) for whichever process
  runs the app: Terminal for CLI use, and the resolved `python3.14` binary
  under `launchd`. A future packaged `.app` would need
  `NSCalendarsFullAccessUsageDescription` in its `Info.plist`. That packaging
  is out of scope.
- **Unchanged:** Google OAuth accounts, Meet-transcript ingestion and Drive
  access, and the event fields sent as prompt context, so `docs/prompts.md`
  needs no update.
