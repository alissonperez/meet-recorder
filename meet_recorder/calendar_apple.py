'''Apple Calendar (EventKit) backend for `source: apple` calendar accounts.

Events are read from the macOS Calendar store and converted into the same dict shape
the Google Calendar API returns, so the filtering and matching logic in `calendar.py`
applies unchanged. EventKit (PyObjC) is imported lazily: Google-only configs and the
test suite never load it.'''
import logging
import threading
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# EventKit enum values, mirrored here so the pure adapter needs no EventKit import.
EK_ENTITY_TYPE_EVENT = 0

AUTH_NOT_DETERMINED = 0
AUTH_RESTRICTED = 1
AUTH_DENIED = 2
AUTH_FULL_ACCESS = 3
AUTH_WRITE_ONLY = 4

AUTH_STATUS_NAMES = {
    AUTH_NOT_DETERMINED: 'not determined',
    AUTH_RESTRICTED: 'restricted',
    AUTH_DENIED: 'denied',
    AUTH_FULL_ACCESS: 'full access',
    AUTH_WRITE_ONLY: 'write-only',
}

PARTICIPANT_STATUS_TO_RESPONSE = {
    2: 'accepted',   # EKParticipantStatusAccepted
    3: 'declined',   # EKParticipantStatusDeclined
    4: 'tentative',  # EKParticipantStatusTentative
}

PARTICIPANT_TYPE_ROOM = 2
PARTICIPANT_TYPE_RESOURCE = 3

# Lookups must never hang on a permission prompt nobody answers; the setup command,
# run with someone at the screen, waits longer.
DEFAULT_ACCESS_TIMEOUT_SECONDS = 60
SETUP_ACCESS_TIMEOUT_SECONDS = 300

REMEDIATION = (
    'run `poetry run python main.py calendar_apple_setup` in the same context as the app, '
    'or enable it in System Settings > Privacy & Security > Calendars'
)

# One EKEventStore per process, created lazily. The lock also serializes the one-time
# access request: the menubar poll and transcription threads can query concurrently.
_store = None
_store_lock = threading.Lock()


class AppleCalendarError(Exception):
    pass


# --- EKEvent -> Google-shaped dict -------------------------------------------

def _to_datetime(nsdate):
    '''NSDate (UTC instant) -> tz-aware datetime in the local timezone.'''
    return datetime.fromtimestamp(float(nsdate.timeIntervalSince1970()), tz=timezone.utc).astimezone()


def _participant_email(participant):
    url = participant.URL()
    if url is None:
        return None
    text = str(url.absoluteString()) if hasattr(url, 'absoluteString') else str(url)
    if text.lower().startswith('mailto:'):
        text = text[len('mailto:'):]
    return text or None


def _participant_dict(participant):
    email = _participant_email(participant)
    node = {}
    if email:
        node['email'] = email
    name = participant.name()
    if name and str(name) != email:
        node['displayName'] = str(name)
    return node


def _attendee_dict(participant):
    node = _participant_dict(participant)
    node['responseStatus'] = PARTICIPANT_STATUS_TO_RESPONSE.get(
        int(participant.participantStatus()), 'needsAction'
    )
    if participant.isCurrentUser():
        node['self'] = True
    if int(participant.participantType()) in (PARTICIPANT_TYPE_ROOM, PARTICIPANT_TYPE_RESOURCE):
        node['resource'] = True
    return node


def _boundary(nsdate, all_day):
    dt = _to_datetime(nsdate)
    if all_day:
        return {'date': dt.date().isoformat()}
    return {'dateTime': dt.isoformat()}


def ek_event_to_dict(event):
    '''Convert an EKEvent into the Google Calendar API event dict shape (pure function).'''
    all_day = bool(event.isAllDay())
    attendees = [_attendee_dict(p) for p in (event.attendees() or [])]

    node = {
        'id': str(event.calendarItemExternalIdentifier()),
        'summary': str(event.title() or ''),
        'start': _boundary(event.startDate(), all_day),
        'end': _boundary(event.endDate(), all_day),
        'attachments': [],
    }

    notes = event.notes()
    if notes:
        node['description'] = str(notes)

    if attendees:
        node['attendees'] = attendees

    organizer = event.organizer()
    if organizer is not None:
        node['organizer'] = _participant_dict(organizer)
        if organizer.isCurrentUser():
            node['organizer']['self'] = True
    elif not attendees:
        # An event the user created alone: EventKit reports neither an organizer nor
        # attendees, while the Google API marks the user as organizer.
        node['organizer'] = {'self': True}

    return node


# --- Store and permission ----------------------------------------------------

def _eventkit():
    try:
        import EventKit
    except ImportError as e:
        raise AppleCalendarError(f'EventKit is not available ({e}); install pyobjc-framework-EventKit')
    return EventKit


def authorization_status():
    EventKit = _eventkit()
    return int(EventKit.EKEventStore.authorizationStatusForEntityType_(EK_ENTITY_TYPE_EVENT))


def _new_store():
    return _eventkit().EKEventStore.alloc().init()


def _request_access(store, timeout):
    '''Ask for Calendar full access; return True/False, or None if no answer in `timeout`.

    The completion handler arrives on a background dispatch queue, so a plain
    threading.Event wait receives it without pumping the run loop.'''
    done = threading.Event()
    result = {}

    def completion(granted, error):
        result['granted'] = bool(granted)
        result['error'] = error
        done.set()

    store.requestFullAccessToEventsWithCompletion_(completion)
    if not done.wait(timeout):
        return None
    if result.get('error') is not None:
        logger.debug(f'Calendar access request returned an error: {result["error"]}')
    return result['granted']


def _status_error(status):
    name = AUTH_STATUS_NAMES.get(status, f'unknown ({status})')
    return AppleCalendarError(f'macOS Calendar access is {name}; {REMEDIATION}')


def ensure_access(timeout=DEFAULT_ACCESS_TIMEOUT_SECONDS):
    '''Return a usable EKEventStore, requesting access when it was never decided.

    Raises AppleCalendarError when access is denied, restricted, write-only, refused,
    or not answered within `timeout` seconds.'''
    global _store

    with _store_lock:
        status = authorization_status()
        if status == AUTH_FULL_ACCESS:
            if _store is None:
                _store = _new_store()
                logger.info('macOS Calendar access: full access; EventKit store ready')
            return _store

        if status != AUTH_NOT_DETERMINED:
            raise _status_error(status)

        logger.info(f'Requesting macOS Calendar access (waiting up to {timeout}s for an answer)')
        granted = _request_access(_new_store(), timeout)
        if granted is None:
            raise AppleCalendarError(
                f'No answer to the macOS Calendar access prompt within {timeout}s; {REMEDIATION}'
            )
        if not granted:
            raise _status_error(authorization_status())

        # A store created before the grant does not see calendars; start fresh.
        _store = _new_store()
        logger.info('macOS Calendar access granted; EventKit store ready')
        return _store


def reset_store():
    global _store
    with _store_lock:
        _store = None


# --- Queries -----------------------------------------------------------------

def _to_nsdate(dt):
    from Foundation import NSDate
    return NSDate.dateWithTimeIntervalSince1970_(dt.timestamp())


def _calendars(store):
    return list(store.calendarsForEntityType_(EK_ENTITY_TYPE_EVENT) or [])


def _select_calendars(account, store):
    wanted = list(account.apple_calendars)
    selected = [c for c in _calendars(store) if str(c.title()) in wanted]
    found = {str(c.title()) for c in selected}
    unmatched = [t for t in wanted if t not in found]
    if unmatched:
        logger.warning(
            f'Apple calendar account "{account.name}": no Calendar.app calendar titled '
            f'{", ".join(repr(t) for t in unmatched)}; run calendar_apple_setup to list titles'
        )
    return selected


def query_events(account, time_min, time_max, timeout=DEFAULT_ACCESS_TIMEOUT_SECONDS):
    '''Return Google-shaped event dicts overlapping [time_min, time_max] for an `apple`
    account's selected calendars, sorted by start. Raises AppleCalendarError.'''
    store = ensure_access(timeout)
    calendars = _select_calendars(account, store)
    if not calendars:
        return []

    predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
        _to_nsdate(time_min), _to_nsdate(time_max), calendars
    )
    events = [ek_event_to_dict(e) for e in (store.eventsMatchingPredicate_(predicate) or [])]
    events.sort(key=lambda e: e['start'].get('dateTime') or e['start'].get('date') or '')

    logger.info(
        f'Apple calendar account "{account.name}": {len(events)} event(s) from '
        f'{", ".join(repr(str(c.title())) for c in calendars)} '
        f'between {time_min.isoformat(timespec="minutes")} and {time_max.isoformat(timespec="minutes")}'
    )
    for event in events:
        logger.debug(f'Apple calendar account "{account.name}": {_describe(event)}')

    return events


def _describe(event):
    '''One-line summary of an adapted event, to check what EventKit returned.'''
    start = event['start'].get('dateTime') or f'{event["start"].get("date")} (all-day)'
    attendees = event.get('attendees') or []
    me = next((a for a in attendees if a.get('self')), None)
    if (event.get('organizer') or {}).get('self'):
        rsvp = 'organizer'
    else:
        rsvp = me['responseStatus'] if me else 'not an attendee'
    rooms = sum(1 for a in attendees if a.get('resource'))
    return (
        f'"{event["summary"]}" start={start} rsvp={rsvp} '
        f'attendees={len(attendees) - rooms} rooms={rooms} id={event["id"]}'
    )


def query_events_safe(account, time_min, time_max):
    '''Like `query_events`, but a permission or availability failure logs a warning and
    returns [] so other accounts and the caller keep working.'''
    try:
        return query_events(account, time_min, time_max)
    except AppleCalendarError as e:
        logger.warning(f'Apple calendar account "{account.name}" skipped: {e}')
        return []


def list_calendars(timeout=SETUP_ACCESS_TIMEOUT_SECONDS):
    '''Return [(source_title, [calendar_title, ...]), ...] grouped by account (EKSource).

    Raises AppleCalendarError when access is not granted.'''
    store = ensure_access(timeout)

    groups = {}
    for cal in _calendars(store):
        source = cal.source()
        key = str(source.sourceIdentifier()) if source is not None else ''
        title = str(source.title()) if source is not None else '(no source)'
        groups.setdefault(key, (title, []))[1].append(str(cal.title()))

    return [(title, sorted(titles)) for title, titles in groups.values()]
