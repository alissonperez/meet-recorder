## 1. Dependency

- [x] 1.1 Add `pyobjc-framework-EventKit` to `pyproject.toml`, pinned to the same major version as the other `pyobjc-framework-*` deps, and run `poetry lock`. Verify with `poetry install` followed by `poetry run python -c "import EventKit"`.

## 2. Config: per-account source

- [x] 2.1 In `meet_recorder/config.py`, parse `source` (default `google`) and `apple_calendars` per `calendars` entry into `Config.calendar_accounts`, keep `Config.calendars` as the list of names, and raise `ConfigError` for an unknown source or a missing or empty `apple_calendars` on an `apple` account. Verify with new `tests/test_config.py` cases: default source, mixed accounts, missing `apple_calendars`, unknown source. Existing config tests must stay green.
- [x] 2.2 Document the `source: apple` / `apple_calendars` options in `config.example.yaml`, including the macOS permission notes (the grant is tied to the Python binary path, the first prompt needs someone at the screen, the grant is broad, and where to revoke it) and the setup command. Verify that the example parses: uncomment the sample into a temp config and run `load_config` on it.

## 3. EventKit adapter

- [x] 3.1 Add a pure function that converts an EventKit event object into a Google-shaped dict, following the mapping table in design.md (all-day vs. dateTime with tz-aware ISO strings, RSVP and `self`, rooms and resources as `resource: true`, `mailto:` stripped, `displayName` only when it differs from the email, `organizer.self` when the organizer is the current user or when there is neither an organizer nor attendees, `id` from the external identifier, empty attachments). Verify with `tests/test_calendar_apple.py` unit tests using fake objects, one per row of the mapping table and per spec scenario under "Apple Calendar event source".
- [x] 3.2 Feed adapter output through the existing `_eligible_events`, `_is_accepted`, and `_extract_event`. Verify with tests that an accepted Apple event beats a closer tentative one, a declined Apple event is dropped, an all-day Apple event is dropped, and the attendee names exclude rooms.

## 4. Apple backend: store, permission, query

- [x] 4.1 Implement a lazily created, lock-guarded `EKEventStore` with the permission flow from design decision 5: proceed on full access, fail with a remediation warning on denied, restricted, or write-only, and on not-determined request access with a bounded wait, then recreate the store. Import EventKit lazily. Verify with unit tests that monkeypatch the status and request functions (granted, denied, timeout), and confirm the Google-only test run never imports `EventKit`.
- [x] 4.2 Spike check inside the implementation: confirm the access-request completion fires with a plain `threading.Event.wait`, without pumping the run loop, both when called from the main thread and from a worker thread. If it does not, switch the wait to run-loop slices. Verify by running the setup command from Terminal after revoking access (`tccutil reset Calendar com.apple.Terminal`) and recording the outcome in the task's commit message.
- [x] 4.3 Implement the Apple query: select calendars whose title exactly matches `apple_calendars`, warn on titles that match nothing, fetch events in `[time_min, time_max]`, and convert them through the adapter. Verify with unit tests over a fake store covering title filtering, unmatched titles, and the time window.
- [x] 4.4 Dispatch `_query_events` by account source, and make the Apple backend return `[]` (after logging) on permission or selection failure so `find_event` and `upcoming_events` keep the other accounts. Verify with tests: a mixed Google+Apple `find_event` picks the closest accepted event across sources, and `upcoming_events` still returns Google events when the Apple account lacks access.

## 5. Past events and autorecord

- [x] 5.1 Make `past_events` skip `apple` accounts with a debug log and make no EventKit calls for them. Verify with a test where `past_events` over a mixed config queries only the Google account and the Apple backend is never invoked.
- [x] 5.2 Confirm that the menubar scheduler needs no code change for Apple-only and mixed configs. Verify with a `tests/test_menubar.py` case where `upcoming_events` returns Apple-sourced events and the notification and modal flow triggers. Update `meeting-autorecord` comments or docstrings that say "Google Calendar" where they now mean any source.

## 6. Setup command

- [x] 6.1 Add `handler_calendar_apple_setup` in `meet_recorder/handlers.py`. It requests access with a long timeout, prints calendars as `[source] "title"` grouped by account, and exits non-zero with System Settings guidance when access is not granted. Verify with `tests/test_handlers.py` cases for granted and denied (backend mocked), and by running `poetry run python main.py calendar_apple_setup` manually.
- [x] 6.2 Document the command and the Apple source in `README.md`, next to the `calendar_auth` instructions. Verify that the commands in the README run as written.

## 7. Integration

- [x] 7.1 Run `make lint` and `poetry run pytest`. Both must pass.
- [ ] 7.2 End-to-end check on the real machine: configure the work account as `source: apple`, make a short recording during a real work meeting (or transcribe an existing recording whose start time falls inside a work event), and confirm the transcript frontmatter carries the event title and attendees. Then start the menubar through launchd and confirm the autorecord prompt fires for an upcoming work meeting.

## Workflow follow-up

- Sync the delta specs and archive the change after review.
- Optionally revoke the Calendar grants created during the spike (Terminal and python3.14) once the real setup command has been used.
