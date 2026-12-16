import os

import pytest

from meet_recorder.config import (
    DEFAULT_BASE_URL,
    DEFAULT_CHUNK_DURATION_SECONDS,
    ConfigError,
    load_config,
)

VALID_CONFIG = '''
transcription_model: whisper-1
summary_model: gpt-4
title_model: gpt-4
transcription_prompt: transcribe this
summary_prompt: summarize this
title_prompt: title this
transcript_dir: /tmp/transcripts
summary_dir: /tmp/summaries
'''


def test_load_config_missing_file(tmp_path):
    missing_path = tmp_path / 'does-not-exist.yaml'

    with pytest.raises(ConfigError, match=str(missing_path)):
        load_config(str(missing_path))


def test_load_config_invalid_yaml(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text('transcription_model: [unterminated')

    with pytest.raises(ConfigError):
        load_config(str(config_path))


def test_load_config_missing_required_fields(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text('transcription_model: whisper-1\nsummary_model: gpt-4\n')

    with pytest.raises(ConfigError) as exc_info:
        load_config(str(config_path))

    message = str(exc_info.value)
    assert 'title_model' in message
    assert 'transcript_dir' in message


def test_load_config_applies_defaults(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG)

    config = load_config(str(config_path))

    assert config.chunk_duration == DEFAULT_CHUNK_DURATION_SECONDS
    assert config.base_url == DEFAULT_BASE_URL
    assert config.transcription_fallback_model is None


def test_transcription_fallback_model_configured(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + 'transcription_fallback_model: openai/whisper-large-v3-turbo\n')

    assert load_config(str(config_path)).transcription_fallback_model == 'openai/whisper-large-v3-turbo'


def test_calendar_disabled_when_absent(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG)

    config = load_config(str(config_path))

    assert config.calendars == []
    assert config.calendar_enabled is False
    assert config.autorecord.enabled is False
    assert config.calendar_match_before_minutes == 60
    assert config.calendar_match_after_minutes == 15


def test_calendar_section_parsed(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
calendars:
  - name: personal
  - name: work
ignored_event_slugs:
  - lunch
  - Lunch Afternoon
calendar_match_before_minutes: 45
autorecord:
  enabled: true
  calendar_poll_interval_minutes: 3
  notify_before_minutes: 10
  check_interval_seconds: 15
  max_meeting_age_minutes: 30
''')

    config = load_config(str(config_path))

    assert config.calendars == ['personal', 'work']
    assert config.calendar_enabled is True
    assert config.ignored_event_slugs == ['lunch', 'lunch-afternoon']
    assert config.calendar_match_before_minutes == 45
    assert config.autorecord.enabled is True
    assert config.autorecord.calendar_poll_interval_minutes == 3
    assert config.autorecord.notify_before_minutes == 10
    assert config.autorecord.check_interval_seconds == 15
    assert config.autorecord.max_meeting_age_minutes == 30


def test_calendar_account_source_defaults_to_google(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
calendars:
  - name: personal
''')

    config = load_config(str(config_path))

    account = config.calendar_accounts['personal']
    assert account.source == 'google'
    assert account.apple_calendars == []


def test_calendar_accounts_mixed_sources(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
calendars:
  - name: personal
    source: google
  - name: work
    source: apple
    apple_calendars:
      - me@work.example.com
''')

    config = load_config(str(config_path))

    assert config.calendars == ['personal', 'work']
    assert config.calendar_accounts['personal'].source == 'google'
    assert config.calendar_accounts['work'].source == 'apple'
    assert config.calendar_accounts['work'].apple_calendars == ['me@work.example.com']


@pytest.mark.parametrize('extra', ['', '    apple_calendars: []\n'])
def test_apple_account_requires_apple_calendars(tmp_path, extra):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
calendars:
  - name: work
    source: apple
''' + extra)

    with pytest.raises(ConfigError, match='"work".*apple_calendars'):
        load_config(str(config_path))


def test_calendar_account_unknown_source(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
calendars:
  - name: work
    source: outlook
''')

    with pytest.raises(ConfigError, match='"work".*unsupported source "outlook"'):
        load_config(str(config_path))


def test_autorecord_check_and_max_age_defaults(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
calendars:
  - name: personal
autorecord:
  enabled: true
''')

    config = load_config(str(config_path))

    assert config.autorecord.check_interval_seconds == 60
    assert config.autorecord.max_meeting_age_minutes == 20
    assert config.autorecord.prompt_delay_seconds == 0


def test_autorecord_prompt_delay_seconds_configured(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
calendars:
  - name: personal
autorecord:
  enabled: true
  prompt_delay_seconds: 60
''')

    config = load_config(str(config_path))

    assert config.autorecord.prompt_delay_seconds == 60


def test_autorecord_enforces_minimum_bounds(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
calendars:
  - name: personal
autorecord:
  enabled: true
  calendar_poll_interval_minutes: 0
  check_interval_seconds: -5
  max_meeting_age_minutes: -1
  prompt_delay_seconds: -10
''')

    config = load_config(str(config_path))

    assert config.autorecord.calendar_poll_interval_minutes == 1
    assert config.autorecord.check_interval_seconds == 1
    assert config.autorecord.max_meeting_age_minutes == 0
    assert config.autorecord.prompt_delay_seconds == 0


def test_meet_transcripts_absent_is_disabled(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG)

    config = load_config(str(config_path))

    assert config.meet_transcripts.enabled is False
    assert config.meet_transcripts.poll_interval_minutes == 15
    assert config.meet_transcripts.lookback_hours == 12
    assert config.meet_transcripts.max_access_retries == 3
    # A usable default prompt is always available.
    assert isinstance(config.meet_summary_prompt, str) and config.meet_summary_prompt


def test_meet_transcripts_section_parsed(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
meet_transcripts:
  enabled: true
  poll_interval_minutes: 20
  lookback_hours: 6
  max_access_retries: 5
meet_summary_prompt: custom meet prompt
''')

    config = load_config(str(config_path))

    assert config.meet_transcripts.enabled is True
    assert config.meet_transcripts.poll_interval_minutes == 20
    assert config.meet_transcripts.lookback_hours == 6
    assert config.meet_transcripts.max_access_retries == 5
    assert config.meet_summary_prompt == 'custom meet prompt'


def test_meet_transcripts_clamps_bounds(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
meet_transcripts:
  enabled: true
  poll_interval_minutes: 0
  lookback_hours: 200
  max_access_retries: 1000
''')

    config = load_config(str(config_path))

    assert config.meet_transcripts.poll_interval_minutes == 1
    assert config.meet_transcripts.lookback_hours == 48
    assert config.meet_transcripts.max_access_retries == 24


def test_folder_ingest_absent_is_disabled(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG)

    config = load_config(str(config_path))

    assert config.folder_ingest.enabled is False
    assert config.folder_ingest.directories == []
    assert config.folder_ingest.poll_interval_minutes == 5
    assert config.folder_ingest.max_attempts == 3


def test_folder_ingest_section_parsed_and_paths_expanded(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
folder_ingest:
  enabled: true
  directories:
    - ~/Inbox
    - /abs/notes
  poll_interval_minutes: 10
  max_attempts: 6
''')

    config = load_config(str(config_path))

    assert config.folder_ingest.enabled is True
    assert config.folder_ingest.directories == [os.path.expanduser('~/Inbox'), '/abs/notes']
    assert config.folder_ingest.poll_interval_minutes == 10
    assert config.folder_ingest.max_attempts == 6


def test_folder_ingest_defaults_when_only_directories_given(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
folder_ingest:
  enabled: true
  directories:
    - /abs/notes
''')

    config = load_config(str(config_path))

    assert config.folder_ingest.enabled is True
    assert config.folder_ingest.poll_interval_minutes == 5
    assert config.folder_ingest.max_attempts == 3


@pytest.mark.parametrize('directories', ['[]', 'null'])
def test_folder_ingest_empty_directories_disables(tmp_path, directories):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + f'''
folder_ingest:
  enabled: true
  directories: {directories}
''')

    config = load_config(str(config_path))

    assert config.folder_ingest.enabled is False
    assert config.folder_ingest.directories == []


def test_folder_ingest_clamps_bounds(tmp_path):
    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG + '''
folder_ingest:
  enabled: true
  directories: [/abs/notes]
  poll_interval_minutes: 0
  max_attempts: 0
''')

    config = load_config(str(config_path))

    assert config.folder_ingest.poll_interval_minutes == 1
    assert config.folder_ingest.max_attempts == 1


def test_credential_and_token_paths(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    import importlib

    from meet_recorder import config as config_module
    importlib.reload(config_module)

    assert config_module.credentials_path('personal').endswith(
        '.config/meet-recorder/credentials/personal.json'
    )
    assert config_module.token_path('work').endswith(
        '.config/meet-recorder/tokens/work.json'
    )


def test_load_config_expands_home_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))

    config_path = tmp_path / 'config.yaml'
    config_path.write_text(VALID_CONFIG.replace(
        'transcript_dir: /tmp/transcripts', 'transcript_dir: ~/transcripts',
    ).replace(
        'summary_dir: /tmp/summaries', 'summary_dir: ~/summaries',
    ))

    config = load_config(str(config_path))

    assert config.transcript_dir == os.path.join(str(tmp_path), 'transcripts')
    assert config.summary_dir == os.path.join(str(tmp_path), 'summaries')
