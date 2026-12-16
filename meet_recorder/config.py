import os
from collections import namedtuple

import yaml
from slugify import slugify

CONFIG_PATH = '~/.config/meet-recorder/config.yaml'
CONFIG_DIR = '~/.config/meet-recorder'

DEFAULT_BASE_URL = 'https://openrouter.ai/api/v1'
DEFAULT_CHUNK_DURATION_SECONDS = 7 * 60

# Deferred transcription retries fire on a fixed hourly interval, so the attempt count
# is the retry window in hours: 72 attempts is roughly three days.
DEFAULT_TRANSCRIPTION_MAX_RETRIES = 72
MAX_TRANSCRIPTION_MAX_RETRIES = 24 * 14

DEFAULT_MATCH_BEFORE_MINUTES = 60
DEFAULT_MATCH_AFTER_MINUTES = 15
DEFAULT_MAX_ATTENDEES = 20

DEFAULT_AUTORECORD_CALENDAR_POLL_INTERVAL_MINUTES = 5
DEFAULT_AUTORECORD_NOTIFY_BEFORE_MINUTES = 5
DEFAULT_AUTORECORD_CHECK_INTERVAL_SECONDS = 60
DEFAULT_AUTORECORD_MAX_MEETING_AGE_MINUTES = 20
DEFAULT_AUTORECORD_PROMPT_DELAY_SECONDS = 0

DEFAULT_MEET_POLL_INTERVAL_MINUTES = 15
DEFAULT_MEET_LOOKBACK_HOURS = 12
DEFAULT_MEET_MAX_ACCESS_RETRIES = 3
# Bounds keep a processed occurrence inside the Meet ledger's 2-day retention window:
# the look-back cannot exceed it, and the total access-retry span (retries x 1h) stays
# well under it (see ledger.MEET_LEDGER's retention_days / retry_interval_hours).
MAX_MEET_LOOKBACK_HOURS = 48
MAX_MEET_ACCESS_RETRIES = 24

DEFAULT_FOLDER_INGEST_POLL_INTERVAL_MINUTES = 5
# Failed files are retried on a fixed hourly interval, so this is also the retry window in hours.
DEFAULT_FOLDER_INGEST_MAX_ATTEMPTS = 3

DEFAULT_MEET_SUMMARY_PROMPT = (
    'Você é um assistente que resume transcrições de reuniões em português.\n'
    'A transcrição a seguir foi gerada pelo Google Meet e identifica quem fala.\n'
    'Gere um resumo em Markdown com as seções: "Resumo executivo",\n'
    '"Principais tópicos discutidos" e "Decisões tomadas".\n'
    'Você pode atribuir falas e decisões às pessoas quando a transcrição as identificar.'
)

REQUIRED_FIELDS = (
    'transcription_model',
    'summary_model',
    'title_model',
    'transcription_prompt',
    'summary_prompt',
    'title_prompt',
    'transcript_dir',
    'summary_dir',
)


CALENDAR_SOURCE_GOOGLE = 'google'
CALENDAR_SOURCE_APPLE = 'apple'
CALENDAR_SOURCES = (CALENDAR_SOURCE_GOOGLE, CALENDAR_SOURCE_APPLE)

# One `calendars:` entry. `apple_calendars` lists Calendar.app calendar titles and is
# only set for `apple` accounts.
CalendarAccount = namedtuple('CalendarAccount', ['name', 'source', 'apple_calendars'])


class ConfigError(Exception):
    pass


def _parse_calendar_account(entry):
    name = entry['name']
    source = entry.get('source') or CALENDAR_SOURCE_GOOGLE
    if source not in CALENDAR_SOURCES:
        raise ConfigError(
            f'Calendar account "{name}" has unsupported source "{source}" '
            f'(expected one of: {", ".join(CALENDAR_SOURCES)})'
        )

    apple_calendars = []
    if source == CALENDAR_SOURCE_APPLE:
        apple_calendars = [str(t) for t in (entry.get('apple_calendars') or [])]
        if not apple_calendars:
            raise ConfigError(
                f'Calendar account "{name}" has source "apple" but no apple_calendars; '
                'list the Calendar.app calendar titles to read (see calendar_apple_setup)'
            )

    return CalendarAccount(name, source, apple_calendars)


class AutoRecordConfig:
    def __init__(self, data):
        data = data or {}
        self.enabled = bool(data.get('enabled', False))
        self.calendar_poll_interval_minutes = max(1, int(
            data.get('calendar_poll_interval_minutes', DEFAULT_AUTORECORD_CALENDAR_POLL_INTERVAL_MINUTES)
        ))
        self.notify_before_minutes = int(
            data.get('notify_before_minutes', DEFAULT_AUTORECORD_NOTIFY_BEFORE_MINUTES)
        )
        self.check_interval_seconds = max(1, int(
            data.get('check_interval_seconds', DEFAULT_AUTORECORD_CHECK_INTERVAL_SECONDS)
        ))
        self.max_meeting_age_minutes = max(0, int(
            data.get('max_meeting_age_minutes', DEFAULT_AUTORECORD_MAX_MEETING_AGE_MINUTES)
        ))
        self.prompt_delay_seconds = max(0, int(
            data.get('prompt_delay_seconds', DEFAULT_AUTORECORD_PROMPT_DELAY_SECONDS)
        ))


class MeetTranscriptsConfig:
    def __init__(self, data):
        data = data or {}
        self.enabled = bool(data.get('enabled', False))
        self.poll_interval_minutes = max(1, int(
            data.get('poll_interval_minutes', DEFAULT_MEET_POLL_INTERVAL_MINUTES)
        ))
        self.lookback_hours = min(MAX_MEET_LOOKBACK_HOURS, max(1, int(
            data.get('lookback_hours', DEFAULT_MEET_LOOKBACK_HOURS)
        )))
        self.max_access_retries = min(MAX_MEET_ACCESS_RETRIES, max(1, int(
            data.get('max_access_retries', DEFAULT_MEET_MAX_ACCESS_RETRIES)
        )))


class FolderIngestConfig:
    def __init__(self, data):
        data = data or {}
        self.directories = [os.path.expanduser(str(d)) for d in (data.get('directories') or [])]
        # No directories to scan means there is nothing to enable.
        self.enabled = bool(data.get('enabled', False)) and bool(self.directories)
        self.poll_interval_minutes = max(1, int(
            data.get('poll_interval_minutes', DEFAULT_FOLDER_INGEST_POLL_INTERVAL_MINUTES)
        ))
        self.max_attempts = max(1, int(
            data.get('max_attempts', DEFAULT_FOLDER_INGEST_MAX_ATTEMPTS)
        ))


class Config:
    def __init__(self, data):
        self.transcription_model = data['transcription_model']
        self.summary_model = data['summary_model']
        self.title_model = data['title_model']
        self.transcription_prompt = data['transcription_prompt']
        self.summary_prompt = data['summary_prompt']
        self.title_prompt = data['title_prompt']
        self.transcript_dir = os.path.expanduser(data['transcript_dir'])
        self.summary_dir = os.path.expanduser(data['summary_dir'])
        self.chunk_duration = int(data.get('chunk_duration', DEFAULT_CHUNK_DURATION_SECONDS))
        self.base_url = data.get('base_url', DEFAULT_BASE_URL)
        self.transcription_max_retries = min(MAX_TRANSCRIPTION_MAX_RETRIES, max(1, int(
            data.get('transcription_max_retries', DEFAULT_TRANSCRIPTION_MAX_RETRIES)
        )))
        self.transcription_diarization = bool(data.get('transcription_diarization', False))
        # Optional model used for a chunk when the primary one keeps failing with a
        # retryable error (e.g. its upstream provider rate-limiting). Absent -> no fallback.
        self.transcription_fallback_model = data.get('transcription_fallback_model') or None

        # Optional, additive calendar section. Absent -> feature disabled. Each account
        # reads through its own source (Google API or macOS Calendar via EventKit).
        accounts = [_parse_calendar_account(c) for c in (data.get('calendars') or [])]
        self.calendars = [a.name for a in accounts]
        self.calendar_accounts = {a.name: a for a in accounts}
        self.calendar_match_before_minutes = int(
            data.get('calendar_match_before_minutes', DEFAULT_MATCH_BEFORE_MINUTES)
        )
        self.calendar_match_after_minutes = int(
            data.get('calendar_match_after_minutes', DEFAULT_MATCH_AFTER_MINUTES)
        )
        self.ignored_event_slugs = [slugify(i) for i in list(data.get('ignored_event_slugs') or [])]
        self.max_attendees = int(data.get('calendar_max_attendees', DEFAULT_MAX_ATTENDEES))
        self.autorecord = AutoRecordConfig(data.get('autorecord'))
        self.meet_transcripts = MeetTranscriptsConfig(data.get('meet_transcripts'))
        self.meet_summary_prompt = data.get('meet_summary_prompt', DEFAULT_MEET_SUMMARY_PROMPT)
        self.folder_ingest = FolderIngestConfig(data.get('folder_ingest'))

    @property
    def calendar_enabled(self):
        return bool(self.calendars)


def config_dir():
    return os.path.expanduser(CONFIG_DIR)


def credentials_path(account):
    return os.path.join(config_dir(), 'credentials', f'{account}.json')


def token_path(account):
    return os.path.join(config_dir(), 'tokens', f'{account}.json')


def load_config(path=None):
    config_path = os.path.expanduser(path or CONFIG_PATH)

    if not os.path.isfile(config_path):
        raise ConfigError(f'Config file not found at {config_path}')

    with open(config_path, 'r') as f:
        try:
            data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ConfigError(f'Failed to parse config file at {config_path}: {e}')

    if not isinstance(data, dict):
        raise ConfigError(f'Config file at {config_path} must contain a YAML mapping')

    missing = [field for field in REQUIRED_FIELDS if field not in data]
    if missing:
        raise ConfigError(f'Config file at {config_path} is missing required fields: {", ".join(missing)}')

    return Config(data)
