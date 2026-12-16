import subprocess
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from meet_recorder import calendar, calendar_apple
from meet_recorder.calendar_apple import AppleCalendarError, ek_event_to_dict
from meet_recorder.config import CalendarAccount

UTC = timezone.utc

ACCEPTED, DECLINED, TENTATIVE, PENDING = 2, 3, 4, 1
PERSON, ROOM, RESOURCE = 1, 2, 3


# --- fakes -------------------------------------------------------------------

class FakeDate:
    def __init__(self, dt):
        self.dt = dt

    def timeIntervalSince1970(self):
        return self.dt.timestamp()


class FakeURL:
    def __init__(self, text):
        self.text = text

    def absoluteString(self):
        return self.text


class FakeParticipant:
    def __init__(self, email, name=None, status=ACCEPTED, current=False, kind=PERSON):
        self._email = email
        self._name = name if name is not None else email
        self._status = status
        self._current = current
        self._kind = kind

    def URL(self):
        return FakeURL(f'mailto:{self._email}') if self._email else None

    def name(self):
        return self._name

    def participantStatus(self):
        return self._status

    def isCurrentUser(self):
        return self._current

    def participantType(self):
        return self._kind


class FakeEvent:
    def __init__(self, title, start, end=None, all_day=False, attendees=None, organizer=None,
                 notes=None, external_id='ext-1'):
        self._title = title
        self._start = start
        self._end = end or (start + timedelta(minutes=30))
        self._all_day = all_day
        self._attendees = attendees
        self._organizer = organizer
        self._notes = notes
        self._external_id = external_id

    def title(self):
        return self._title

    def startDate(self):
        return FakeDate(self._start)

    def endDate(self):
        return FakeDate(self._end)

    def isAllDay(self):
        return self._all_day

    def attendees(self):
        return self._attendees

    def organizer(self):
        return self._organizer

    def notes(self):
        return self._notes

    def calendarItemExternalIdentifier(self):
        return self._external_id


class FakeSource:
    def __init__(self, title, identifier):
        self._title = title
        self._identifier = identifier

    def title(self):
        return self._title

    def sourceIdentifier(self):
        return self._identifier


class FakeCalendar:
    def __init__(self, title, source=None):
        self._title = title
        self._source = source

    def title(self):
        return self._title

    def source(self):
        return self._source


class FakeStore:
    '''Holds events per calendar title; returns those overlapping the predicate window.'''

    def __init__(self, calendars, events_by_title=None):
        self.calendars = calendars
        self.events_by_title = events_by_title or {}
        self.predicates = []

    def calendarsForEntityType_(self, entity_type):
        assert entity_type == calendar_apple.EK_ENTITY_TYPE_EVENT
        return self.calendars

    def predicateForEventsWithStartDate_endDate_calendars_(self, start, end, calendars):
        predicate = (start, end, [c.title() for c in calendars])
        self.predicates.append(predicate)
        return predicate

    def eventsMatchingPredicate_(self, predicate):
        start, end, titles = predicate
        result = []
        for title in titles:
            for event in self.events_by_title.get(title, []):
                if event._start < end and event._end > start:
                    result.append(event)
        return result


START = datetime(2024, 3, 15, 14, 0, tzinfo=UTC)
ME = 'me@work.example.com'
APPLE_ACCOUNT = CalendarAccount('work', 'apple', [ME])


def _me(status=ACCEPTED):
    return FakeParticipant(ME, status=status, current=True)


@pytest.fixture
def no_eventkit(monkeypatch):
    '''Make the backend work against fakes: plain datetimes stand in for NSDate.'''
    monkeypatch.setattr(calendar_apple, '_to_nsdate', lambda dt: dt)
    monkeypatch.setattr(calendar_apple, '_store', None)


def _config(accounts, **overrides):
    base = dict(
        calendars=[a.name for a in accounts],
        calendar_accounts={a.name: a for a in accounts},
        calendar_match_before_minutes=60,
        calendar_match_after_minutes=15,
        ignored_event_slugs=[],
        max_attendees=20,
        calendar_enabled=True,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


# --- adapter: mapping table --------------------------------------------------

def test_title_maps_to_summary_and_id_to_external_identifier():
    node = ek_event_to_dict(FakeEvent('Planning', START, external_id='abc123_R20240315'))

    assert node['summary'] == 'Planning'
    assert node['id'] == 'abc123_R20240315'
    assert node['attachments'] == []


def test_notes_map_to_description_and_empty_notes_are_omitted():
    assert ek_event_to_dict(FakeEvent('A', START, notes='Agenda'))['description'] == 'Agenda'
    assert 'description' not in ek_event_to_dict(FakeEvent('A', START, notes=None))
    assert 'description' not in ek_event_to_dict(FakeEvent('A', START, notes=''))


def test_timed_event_has_tz_aware_iso_datetimes():
    end = START + timedelta(hours=1)
    node = ek_event_to_dict(FakeEvent('A', START, end=end))

    start_dt = datetime.fromisoformat(node['start']['dateTime'])
    end_dt = datetime.fromisoformat(node['end']['dateTime'])
    assert start_dt.tzinfo is not None and end_dt.tzinfo is not None
    assert start_dt == START
    assert end_dt == end
    assert calendar._parse_boundary(node['start']) == START


def test_all_day_event_uses_date_boundaries():
    local_midnight = datetime(2024, 3, 15).astimezone()
    node = ek_event_to_dict(FakeEvent('Holiday', local_midnight, all_day=True))

    assert node['start'] == {'date': '2024-03-15'}
    assert 'dateTime' not in node['start']
    assert calendar._is_all_day(node) is True


@pytest.mark.parametrize('status, expected', [
    (ACCEPTED, 'accepted'),
    (DECLINED, 'declined'),
    (TENTATIVE, 'tentative'),
    (PENDING, 'needsAction'),
    (0, 'needsAction'),
])
def test_participant_status_maps_to_response_status(status, expected):
    node = ek_event_to_dict(FakeEvent('A', START, attendees=[_me(status)]))

    assert node['attendees'][0]['responseStatus'] == expected
    assert node['attendees'][0]['self'] is True


def test_current_user_flag_only_on_current_user():
    other = FakeParticipant('bob@example.com')
    node = ek_event_to_dict(FakeEvent('A', START, attendees=[_me(), other]))

    assert node['attendees'][0].get('self') is True
    assert 'self' not in node['attendees'][1]


@pytest.mark.parametrize('kind, is_resource', [(PERSON, False), (ROOM, True), (RESOURCE, True)])
def test_rooms_and_resources_marked_as_resource(kind, is_resource):
    participant = FakeParticipant('room@resource.example.com', name='Room 1', kind=kind)
    node = ek_event_to_dict(FakeEvent('A', START, attendees=[participant]))

    assert node['attendees'][0].get('resource', False) is is_resource


def test_mailto_stripped_and_display_name_only_when_distinct():
    named = FakeParticipant('alice@example.com', name='Alice')
    email_only = FakeParticipant('bob@example.com')
    node = ek_event_to_dict(FakeEvent('A', START, attendees=[named, email_only]))

    alice, bob = node['attendees']
    assert alice == {'email': 'alice@example.com', 'displayName': 'Alice', 'responseStatus': 'accepted'}
    assert bob == {'email': 'bob@example.com', 'responseStatus': 'accepted'}


def test_organizer_current_user_is_self():
    organizer = FakeParticipant(ME, current=True)
    node = ek_event_to_dict(FakeEvent('A', START, attendees=[_me(PENDING)], organizer=organizer))

    assert node['organizer']['self'] is True
    assert calendar._is_accepted(node) is True


def test_organizer_other_person_is_not_self():
    organizer = FakeParticipant('boss@example.com', name='Boss')
    node = ek_event_to_dict(FakeEvent('A', START, attendees=[_me(TENTATIVE)], organizer=organizer))

    assert node['organizer'] == {'email': 'boss@example.com', 'displayName': 'Boss'}
    assert calendar._is_accepted(node) is False


def test_no_organizer_and_no_attendees_counts_as_accepted():
    node = ek_event_to_dict(FakeEvent('Focus time', START, attendees=None, organizer=None))

    assert node['organizer'] == {'self': True}
    assert 'attendees' not in node
    assert calendar._is_accepted(node) is True


def test_no_organizer_with_attendees_uses_current_user_status():
    node = ek_event_to_dict(FakeEvent('Recurring', START, attendees=[_me(TENTATIVE)], organizer=None))

    assert 'organizer' not in node
    assert calendar._is_accepted(node) is False


# --- adapter output through the existing filters ------------------------------

def test_matching_apple_event_extracted_with_account_name():
    alice = FakeParticipant('alice@example.com', name='Alice')
    event = FakeEvent('Sync', START, attendees=[_me(), alice], notes='Agenda')

    extracted = calendar._extract_event(ek_event_to_dict(event), 'work', max_attendees=20)

    assert extracted.title == 'Sync'
    assert extracted.calendar == 'work'
    assert extracted.description == 'Agenda'
    assert extracted.start_dt == START
    assert extracted.attendees == [ME, 'Alice']


def test_attendee_names_exclude_rooms():
    room = FakeParticipant('room@resource.example.com', name='Room 1', kind=ROOM)
    alice = FakeParticipant('alice@example.com', name='Alice')
    node = ek_event_to_dict(FakeEvent('A', START, attendees=[_me(), room, alice]))

    assert calendar._attendee_names(node, 20) == [ME, 'Alice']


def test_declined_and_all_day_apple_events_are_dropped():
    config = _config([APPLE_ACCOUNT])
    declined = ek_event_to_dict(FakeEvent('Declined', START, attendees=[_me(DECLINED)]))
    all_day = ek_event_to_dict(FakeEvent('Holiday', datetime(2024, 3, 15).astimezone(), all_day=True))
    kept = ek_event_to_dict(FakeEvent('Kept', START, attendees=[_me()]))

    eligible = list(calendar._eligible_events([declined, all_day, kept], config))

    assert [e['summary'] for e in eligible] == ['Kept']


def test_accepted_apple_event_beats_closer_tentative(monkeypatch, no_eventkit):
    anchor = START
    tentative = FakeEvent('Tentative', anchor + timedelta(minutes=1), attendees=[_me(TENTATIVE)], external_id='t')
    accepted = FakeEvent('Accepted', anchor - timedelta(minutes=20), attendees=[_me()], external_id='a')
    store = FakeStore([FakeCalendar(ME)], {ME: [tentative, accepted]})
    monkeypatch.setattr(calendar_apple, 'ensure_access', lambda timeout=None: store)

    result = calendar.find_event(anchor, _config([APPLE_ACCOUNT]))

    assert result.title == 'Accepted'
    assert result.calendar == 'work'


# --- store and permission flow -----------------------------------------------

@pytest.fixture
def fake_eventkit(monkeypatch):
    stores = []

    def new_store():
        store = object()
        stores.append(store)
        return store

    monkeypatch.setattr(calendar_apple, '_store', None)
    monkeypatch.setattr(calendar_apple, '_new_store', new_store)
    return stores


def test_full_access_creates_store_once(monkeypatch, fake_eventkit):
    monkeypatch.setattr(calendar_apple, 'authorization_status', lambda: calendar_apple.AUTH_FULL_ACCESS)
    request = Mock()
    monkeypatch.setattr(calendar_apple, '_request_access', request)

    first = calendar_apple.ensure_access()
    second = calendar_apple.ensure_access()

    assert first is second
    assert len(fake_eventkit) == 1
    request.assert_not_called()


@pytest.mark.parametrize('status, name', [
    (calendar_apple.AUTH_DENIED, 'denied'),
    (calendar_apple.AUTH_RESTRICTED, 'restricted'),
    (calendar_apple.AUTH_WRITE_ONLY, 'write-only'),
])
def test_denied_restricted_write_only_fail_with_remediation(monkeypatch, fake_eventkit, status, name):
    monkeypatch.setattr(calendar_apple, 'authorization_status', lambda: status)
    request = Mock()
    monkeypatch.setattr(calendar_apple, '_request_access', request)

    with pytest.raises(AppleCalendarError) as exc_info:
        calendar_apple.ensure_access()

    message = str(exc_info.value)
    assert name in message
    assert 'calendar_apple_setup' in message
    assert 'System Settings' in message
    request.assert_not_called()


def test_not_determined_requests_access_and_recreates_store(monkeypatch, fake_eventkit):
    statuses = iter([calendar_apple.AUTH_NOT_DETERMINED])
    monkeypatch.setattr(calendar_apple, 'authorization_status', lambda: next(statuses))
    request = Mock(return_value=True)
    monkeypatch.setattr(calendar_apple, '_request_access', request)

    store = calendar_apple.ensure_access(timeout=5)

    request.assert_called_once_with(fake_eventkit[0], 5)
    assert len(fake_eventkit) == 2
    assert store is fake_eventkit[1]


def test_not_determined_refused(monkeypatch, fake_eventkit):
    statuses = iter([calendar_apple.AUTH_NOT_DETERMINED, calendar_apple.AUTH_DENIED])
    monkeypatch.setattr(calendar_apple, 'authorization_status', lambda: next(statuses))
    monkeypatch.setattr(calendar_apple, '_request_access', Mock(return_value=False))

    with pytest.raises(AppleCalendarError, match='denied'):
        calendar_apple.ensure_access()

    assert calendar_apple._store is None


def test_not_determined_timeout(monkeypatch, fake_eventkit):
    monkeypatch.setattr(calendar_apple, 'authorization_status', lambda: calendar_apple.AUTH_NOT_DETERMINED)
    monkeypatch.setattr(calendar_apple, '_request_access', Mock(return_value=None))

    with pytest.raises(AppleCalendarError, match='within 7s'):
        calendar_apple.ensure_access(timeout=7)

    assert calendar_apple._store is None


def test_request_access_waits_for_completion_and_times_out():
    class AnsweringStore:
        def requestFullAccessToEventsWithCompletion_(self, completion):
            import threading
            threading.Timer(0.01, completion, args=(True, None)).start()

    class SilentStore:
        def requestFullAccessToEventsWithCompletion_(self, completion):
            pass

    assert calendar_apple._request_access(AnsweringStore(), timeout=2) is True
    assert calendar_apple._request_access(SilentStore(), timeout=0.05) is None


def test_google_only_path_never_imports_eventkit():
    code = '''
import sys
from datetime import datetime
from types import SimpleNamespace
from meet_recorder import calendar
calendar._query_events = lambda a, mn, mx: []
config = SimpleNamespace(calendars=['personal'], calendar_match_before_minutes=60,
    calendar_match_after_minutes=15, ignored_event_slugs=[], max_attendees=20, calendar_enabled=True)
calendar.find_event(datetime.now(), config)
calendar.upcoming_events(config, 30)
calendar.past_events(config, 12)
assert 'EventKit' not in sys.modules, 'EventKit was imported'
'''
    result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


# --- Apple query -------------------------------------------------------------

def test_query_reads_only_selected_calendars(monkeypatch, no_eventkit):
    work_event = FakeEvent('Work sync', START, attendees=[_me()], external_id='w')
    holiday = FakeEvent('Holiday', START, external_id='h')
    birthday = FakeEvent('Birthday', START, external_id='b')
    store = FakeStore(
        [FakeCalendar(ME), FakeCalendar('Holidays'), FakeCalendar('Birthdays')],
        {ME: [work_event], 'Holidays': [holiday], 'Birthdays': [birthday]},
    )
    monkeypatch.setattr(calendar_apple, 'ensure_access', lambda timeout=None: store)

    events = calendar_apple.query_events(APPLE_ACCOUNT, START - timedelta(hours=1), START + timedelta(hours=1))

    assert [e['summary'] for e in events] == ['Work sync']
    assert store.predicates[0][2] == [ME]


def test_query_respects_time_window(monkeypatch, no_eventkit):
    inside = FakeEvent('Inside', START, external_id='in')
    before = FakeEvent('Before', START - timedelta(hours=3), external_id='before')
    after = FakeEvent('After', START + timedelta(hours=3), external_id='after')
    store = FakeStore([FakeCalendar(ME)], {ME: [after, inside, before]})
    monkeypatch.setattr(calendar_apple, 'ensure_access', lambda timeout=None: store)

    time_min, time_max = START - timedelta(hours=1), START + timedelta(hours=1)
    events = calendar_apple.query_events(APPLE_ACCOUNT, time_min, time_max)

    assert [e['summary'] for e in events] == ['Inside']
    assert store.predicates[0][:2] == (time_min, time_max)


def test_query_logs_summary_and_per_event_details(monkeypatch, no_eventkit, caplog):
    room = FakeParticipant('room@resource.example.com', name='Room 1', kind=ROOM)
    sync = FakeEvent('Sync', START, attendees=[_me(TENTATIVE), room], external_id='s1')
    solo = FakeEvent('Focus', START + timedelta(minutes=30), external_id='f1')
    store = FakeStore([FakeCalendar(ME)], {ME: [sync, solo]})
    monkeypatch.setattr(calendar_apple, 'ensure_access', lambda timeout=None: store)

    with caplog.at_level('DEBUG', logger='meet_recorder.calendar_apple'):
        calendar_apple.query_events(APPLE_ACCOUNT, START - timedelta(hours=1), START + timedelta(hours=1))

    info = [r.getMessage() for r in caplog.records if r.levelname == 'INFO']
    debug = [r.getMessage() for r in caplog.records if r.levelname == 'DEBUG']
    assert len(info) == 1
    assert f'"work": 2 event(s) from \'{ME}\'' in info[0]
    assert any('"Sync"' in m and 'rsvp=tentative' in m and 'attendees=1 rooms=1' in m for m in debug)
    assert any('"Focus"' in m and 'rsvp=organizer' in m for m in debug)


def test_unmatched_titles_warn_and_yield_nothing(monkeypatch, no_eventkit, caplog):
    store = FakeStore([FakeCalendar('Holidays')], {'Holidays': [FakeEvent('Holiday', START)]})
    monkeypatch.setattr(calendar_apple, 'ensure_access', lambda timeout=None: store)

    with caplog.at_level('WARNING'):
        events = calendar_apple.query_events(APPLE_ACCOUNT, START, START + timedelta(hours=1))

    assert events == []
    assert store.predicates == []
    assert '"work"' in caplog.text
    assert ME in caplog.text


def test_partially_unmatched_titles_warn_but_query_the_rest(monkeypatch, no_eventkit, caplog):
    account = CalendarAccount('work', 'apple', [ME, 'Gone'])
    store = FakeStore([FakeCalendar(ME)], {ME: [FakeEvent('Sync', START)]})
    monkeypatch.setattr(calendar_apple, 'ensure_access', lambda timeout=None: store)

    with caplog.at_level('WARNING'):
        events = calendar_apple.query_events(account, START - timedelta(hours=1), START + timedelta(hours=1))

    assert [e['summary'] for e in events] == ['Sync']
    assert "'Gone'" in caplog.text


def test_list_calendars_groups_by_source(monkeypatch):
    personal = FakeSource('Google', 'src-personal')
    work = FakeSource('Google', 'src-work')
    store = FakeStore([
        FakeCalendar('me@personal.example.com', personal),
        FakeCalendar('Holidays', personal),
        FakeCalendar(ME, work),
    ])
    monkeypatch.setattr(calendar_apple, 'ensure_access', lambda timeout=None: store)

    assert calendar_apple.list_calendars() == [
        ('Google', ['Holidays', 'me@personal.example.com']),
        ('Google', [ME]),
    ]


# --- dispatch across sources -------------------------------------------------

GOOGLE_ACCOUNT = CalendarAccount('personal', 'google', [])


def _google_event(summary, start, status='accepted', event_id='g1'):
    return {
        'id': event_id,
        'summary': summary,
        'start': {'dateTime': start.isoformat()},
        'end': {'dateTime': (start + timedelta(minutes=30)).isoformat()},
        'attendees': [{'self': True, 'responseStatus': status}],
    }


def test_mixed_find_event_picks_closest_accepted_across_sources(monkeypatch, no_eventkit):
    anchor = START
    google_far = _google_event('Google far', anchor - timedelta(minutes=30))
    google_tentative = _google_event('Google tentative', anchor, status='tentative', event_id='g2')
    apple_close = FakeEvent('Apple close', anchor + timedelta(minutes=5), attendees=[_me()])
    store = FakeStore([FakeCalendar(ME)], {ME: [apple_close]})
    monkeypatch.setattr(calendar_apple, 'ensure_access', lambda timeout=None: store)
    google_query = Mock(return_value=[google_far, google_tentative])
    monkeypatch.setattr(calendar, '_query_events', google_query)

    result = calendar.find_event(anchor, _config([GOOGLE_ACCOUNT, APPLE_ACCOUNT]))

    assert result.title == 'Apple close'
    assert result.calendar == 'work'
    assert google_query.call_args[0][0] == 'personal'


def test_upcoming_events_keeps_google_when_apple_lacks_access(monkeypatch, caplog):
    soon = datetime.now().astimezone() + timedelta(minutes=10)
    monkeypatch.setattr(calendar, '_query_events', lambda a, mn, mx: [_google_event('Google sync', soon)])
    monkeypatch.setattr(calendar_apple, 'authorization_status', lambda: calendar_apple.AUTH_DENIED)

    with caplog.at_level('WARNING'):
        events = calendar.upcoming_events(_config([GOOGLE_ACCOUNT, APPLE_ACCOUNT]), within_minutes=30)

    assert [(e.title, e.calendar) for e in events] == [('Google sync', 'personal')]
    assert '"work"' in caplog.text
    assert 'denied' in caplog.text


def test_apple_account_needs_no_credential_files(monkeypatch, no_eventkit, tmp_path, caplog):
    monkeypatch.setattr(calendar.config_module, 'config_dir', lambda: str(tmp_path))
    store = FakeStore([FakeCalendar(ME)], {ME: [FakeEvent('Sync', START, attendees=[_me()])]})
    monkeypatch.setattr(calendar_apple, 'ensure_access', lambda timeout=None: store)
    build_credentials = Mock(side_effect=AssertionError('must not look for Google credentials'))
    monkeypatch.setattr(calendar, 'build_credentials', build_credentials)

    with caplog.at_level('WARNING'):
        result = calendar.find_event(START, _config([APPLE_ACCOUNT]))

    assert result.title == 'Sync'
    build_credentials.assert_not_called()
    assert caplog.text == ''


def test_past_events_skips_apple_accounts(monkeypatch, caplog):
    ended = datetime.now().astimezone() - timedelta(hours=1)
    google_query = Mock(return_value=[_google_event('Google done', ended)])
    monkeypatch.setattr(calendar, '_query_events', google_query)
    apple_query = Mock(side_effect=AssertionError('apple backend must not be called'))
    monkeypatch.setattr(calendar_apple, 'query_events', apple_query)
    monkeypatch.setattr(calendar_apple, 'ensure_access', apple_query)

    with caplog.at_level('DEBUG', logger='meet_recorder.calendar'):
        events = calendar.past_events(_config([GOOGLE_ACCOUNT, APPLE_ACCOUNT]), lookback_hours=12)

    assert [e.title for e in events] == ['Google done']
    assert [c[0][0] for c in google_query.call_args_list] == ['personal']
    apple_query.assert_not_called()
    assert 'skips apple account "work"' in caplog.text
