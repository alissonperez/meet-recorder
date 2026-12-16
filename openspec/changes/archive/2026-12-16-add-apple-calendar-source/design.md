## Context

All calendar reads in `meet_recorder/calendar.py` go through one function,
`_query_events(account, time_min, time_max)`. It returns raw Google Calendar
API event dicts. Everything downstream works on those dicts: `_eligible_events`,
`_is_declined`, `_is_accepted`, `_is_all_day`, `_parse_boundary`,
`_attendee_names`, `_extract_event`, and the three public lookups
(`find_event`, `upcoming_events`, `past_events`). `Config.calendars` is
currently a list of account name strings derived from `calendars: [{name: ...}]`.

A spike run on 2026-12-14 against the user's machine established these facts
(see proposal.md for the motivation):

- EventKit lists one calendar per Google account calendar. Every Google
  account's source is titled `Google`, so the source title cannot tell accounts
  apart. The primary calendar's title is the account email address.
- `EKParticipant.isCurrentUser()` and `participantStatus()` identify the user
  and their RSVP. Recurring occurrences come back as separate events.
  `isAllDay()` is reliable.
- `organizer()` is `None` for some events. This includes events the user
  created with no guests, which the Google API reports with
  `organizer.self = true`.
- Attendee `name()` is often just the email address. The Google API behaves
  the same way, falling back to `email`.
- Event dates are `NSDate` values in UTC.
- TCC attribution: under Terminal, the prompt and the grant belong to
  Terminal.app. Under `launchd -> bash -> python`, the prompt names the
  resolved binary (`~/.pyenv/versions/3.14.7/bin/python3.14`). The user saw it
  and granted it, and access then worked.

## Goals / Non-Goals

**Goals:**
- Add a second event backend with no changes to filtering and matching logic
  and to their existing tests.
- Keep the Apple path non-fatal and bounded in time. A missing permission must
  never hang a transcription or a scheduler poll.

**Non-Goals:**
- Writing to calendars, and reading reminders.
- Bundling the app as a `.app` with its own TCC identity.
- Matching Apple events to Google event ids, or de-duplicating an account that
  is configured through both sources at once.
- Choosing calendars by identifier or by source. Titles are enough for the
  known case and are readable in config.

## Decisions

### 1. Adapter that emits Google-shaped dicts

The EventKit backend converts each `EKEvent` into the same dict shape the
Google API returns. `_query_events` then dispatches on the account's source,
and everything downstream stays unchanged.

| EventKit | Google-shaped dict |
|---|---|
| `title()` | `summary` |
| `notes()` (None if empty) | `description` (key omitted when None) |
| `isAllDay()` + `startDate()`/`endDate()` | `start/end.date` (all-day) or `start/end.dateTime` (ISO, tz-aware) |
| `participantStatus()` 2/3/4/other | attendee `responseStatus` accepted/declined/tentative/needsAction |
| `isCurrentUser()` | attendee `self` |
| `participantType()` room/resource | attendee `resource: true` |
| `name()` / `URL()` (`mailto:` stripped) | `displayName` (only when different from the email) / `email` |
| `organizer().isCurrentUser()`, or no organizer **and** no attendees | `organizer.self: true` |
| `calendarItemExternalIdentifier()` | `id` |
| (no attachments) | `attachments: []` |

*Alternative considered:* a source-neutral internal event model that both
backends produce. It is cleaner in the long run, but it rewrites every filter
and its tests for no behavior gain. The adapter keeps the diff local and keeps
the existing Google tests as the regression net.

The adapter is a pure function, roughly `ek_event_to_dict(...)`. It reads only
attribute accessors, so it can be unit-tested with simple fake objects and does
not need EventKit at test time.

### 2. `id` comes from `calendarItemExternalIdentifier`

`eventIdentifier()` is prefixed with a local calendar UUID that is specific to
the machine. The external identifier is the Google iCalUID plus the recurrence
suffix, which is stable and unique per occurrence. Nothing persists Apple event
ids today, because `past_events` skips Apple accounts and the ledger is used
only for Meet ingest. The id still feeds the autorecord prompted-once
de-duplication, which only needs to be unique per occurrence.

### 3. Config shape

`Config.calendars` stays a list of account names, because tests and
`calendar.py` iterate it by name. A new `Config.calendar_accounts` maps each
name to a small `CalendarAccount(name, source, apple_calendars)`.
`_query_events(account, ...)` looks up the source there. `past_events` filters
to `google` accounts through it. Validation raises the existing `ConfigError`
for a missing or empty `apple_calendars` and for an unknown `source`.

*Alternative considered:* turning `calendars` into a list of objects. That
touches every test fixture that passes `calendars=['personal', 'work']` and
gains nothing.

### 4. Calendar selection by exact title

`apple_calendars` lists exact calendar titles. The setup command prints
titles together with their source title and type, so copying them is trivial.
An unmatched title produces a warning, not an error, because calendars can
briefly vanish while Calendar.app resyncs an account.

### 5. Permission flow: request, then a bounded wait

There is one lazily created `EKEventStore` per process. Before a query,
`authorizationStatusForEntityType_` is checked:

- **fullAccess:** query.
- **denied / restricted / writeOnly:** fail the account with a remediation
  warning.
- **notDetermined:** call `requestFullAccessToEventsWithCompletion_` and wait
  on a `threading.Event` with a timeout of about 60 s.

After a grant, the store is created again, because the spike needed a fresh
store to see calendars. The completion handler arrives on a background queue.
The implementation must confirm that a plain `threading.Event.wait` receives it
without pumping the main run loop, both from the rumps main thread and from a
transcription worker thread. If it does not, the wait pumps `NSRunLoop` in
short slices, as the spike did.

Concurrency: the menubar autorecord poll and transcription threads can query at
the same time. `EKEventStore` is thread-safe for reads, but the lazy creation
and the one-time access request are guarded by a lock, like `_token_lock`.

### 6. Failure isolation in `upcoming_events`

Today `upcoming_events` lets a query error escape, so the scheduler surfaces it.
Apple permission and title-match failures are handled inside the Apple backend:
it logs and returns `[]`. A Google account failure still behaves as before, and
the Apple path cannot break the poll.

### 7. Setup command

The command is `handler_calendar_apple_setup`, run as
`main.py calendar_apple_setup`. It runs the request flow from decision 5 with a
longer timeout and prints the calendars as `[source] "title"`. It exits
non-zero when access is not granted. It lives next to `calendar_auth` and uses
the same `@handler` decorator.

### 8. Import EventKit lazily

EventKit is imported only when an `apple` account is queried or the setup
command runs. The Google-only path, Linux CI if any, and the tests never load
PyObjC EventKit. This matches how `calendar.py` already imports
`googleapiclient` lazily inside `_build_service`.

## Risks / Trade-offs

- **[A Python upgrade invalidates the TCC grant, because the grant is tied to
  the resolved binary path]** → Document this in `config.example.yaml`. The
  warning text tells the user to rerun `calendar_apple_setup` in the menubar's
  context, or to wait for the prompt on the next launch.
- **[The grant is broad: any script run by that Python binary outside a
  terminal gets Calendar access]** → Accepted for a single-user personal tool.
  Document it next to the setup notes.
- **[The first prompt can appear while nobody is at the screen, such as during
  a launchd start at login]** → The bounded wait keeps the app working. The
  account fails for that cycle and the next poll retries. Running the setup
  command once avoids the situation entirely.
- **[Calendar.app sync lag: last-minute event changes can show up minutes
  late]** → This is within the scheduler's existing poll granularity, and it
  does not matter for recording-anchored matching.
- **[EventKit's organizer is `None` for some events where the user is a guest
  (seen on a recurring event in the spike)]** → Only the case with no
  attendees and no organizer is promoted to accepted. Otherwise the
  `isCurrentUser` attendee status decides, as on the Google path.

## Migration Plan

This change is purely additive. Existing configs have no `source`, so they
default to `google` and keep their current behavior. To roll back, remove the
`apple` entries from `config.yaml`. The new dependency is inert when it is
not used.

## Open Questions

- Do PyObjC versions after 12.x keep `requestFullAccessToEventsWithCompletion_`
  under that selector name? This was verified on the installed version only.
  Check it when bumping PyObjC.
