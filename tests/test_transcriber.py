import asyncio
import os
import subprocess
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml

from meet_recorder import transcriber


def _event(**overrides):
    base = dict(
        title='Weekly Sync',
        calendar='personal',
        start_dt=None,
        end_dt=None,
        start_raw='2024-03-15T10:00:00+00:00',
        end_raw='2024-03-15T11:00:00+00:00',
        attendees=['Alice', 'Bob'],
        description=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)

FILENAME_TIMESTAMP_FORMAT = transcriber.FILENAME_TIMESTAMP_FORMAT
TITLE_MAX_LENGTH = transcriber.TITLE_MAX_LENGTH
TITLE_MAX_ATTEMPTS = transcriber.TITLE_MAX_ATTEMPTS


def test_resolve_timestamp_parses_matching_filename(tmp_path):
    stem = '2024-03-15_10-30-00'
    wav_path = tmp_path / f'{stem}.wav'
    wav_path.write_bytes(b'')

    timestamp = transcriber._resolve_timestamp(str(wav_path))

    assert timestamp == datetime.strptime(stem, FILENAME_TIMESTAMP_FORMAT)


def test_resolve_timestamp_parses_titled_filename_prefix(tmp_path):
    stem = '2024-03-15_10-30-00'
    wav_path = tmp_path / f'{stem} - Weekly-Planning.wav'
    wav_path.write_bytes(b'')

    timestamp = transcriber._resolve_timestamp(str(wav_path))

    assert timestamp == datetime.strptime(stem, FILENAME_TIMESTAMP_FORMAT)
    # Explicitly not the mtime fallback, which is what the whole-stem parse used to give here.
    assert timestamp != datetime.fromtimestamp(os.path.getmtime(str(wav_path)))


def test_resolve_timestamp_falls_back_to_mtime(tmp_path):
    wav_path = tmp_path / 'not-a-timestamp.wav'
    wav_path.write_bytes(b'')

    timestamp = transcriber._resolve_timestamp(str(wav_path))

    expected = datetime.fromtimestamp(os.path.getmtime(str(wav_path)))
    assert timestamp == expected


def test_build_base_filename_includes_timestamp_title_and_suffix():
    timestamp = datetime(2024, 3, 15, 10, 30, 0).astimezone()

    filename = transcriber._build_base_filename(timestamp, 'My Meeting Title', suffix='RESUMO')

    expected_ts = transcriber._format_display_timestamp(timestamp)
    assert filename == f'{expected_ts} RESUMO - My-Meeting-Title'


def test_build_base_filename_without_suffix():
    timestamp = datetime(2024, 3, 15, 10, 30, 0).astimezone()

    filename = transcriber._build_base_filename(timestamp, 'Title')

    assert 'RESUMO' not in filename


def test_transcript_markdown_has_frontmatter_and_content():
    markdown = transcriber._transcript_markdown('My Title', 'the transcript text')

    assert markdown.startswith('---\ntitle: "My Title"\n---\n\n')
    assert 'the transcript text' in markdown


def test_summary_markdown_has_frontmatter_and_content():
    markdown = transcriber._summary_markdown('My Title', 'the summary text')

    assert markdown.startswith('---\ntitle: "My Title"\n---\n\n')
    assert 'the summary text' in markdown


def test_frontmatter_without_event_is_title_only():
    assert transcriber._frontmatter('My Title', None) == '---\ntitle: "My Title"\n---'


def test_frontmatter_with_event_includes_calendar_fields():
    frontmatter = transcriber._frontmatter('My Title', _event())

    assert 'calendar: "personal"' in frontmatter
    assert 'event_start: "2024-03-15T10:00:00+00:00"' in frontmatter
    assert 'event_end: "2024-03-15T11:00:00+00:00"' in frontmatter
    assert 'attendees:' in frontmatter
    assert '  - "Alice"' in frontmatter
    assert '  - "Bob"' in frontmatter


def test_frontmatter_is_valid_yaml_with_special_characters():
    event = _event(title='1:1: Sync "urgente" \\ #tag', attendees=['José: QA'])
    frontmatter = transcriber._frontmatter('1:1: Sync "urgente" \\ #tag', event)

    body = frontmatter.removeprefix('---\n').removesuffix('\n---')
    parsed = yaml.safe_load(body)

    assert parsed['title'] == '1:1: Sync "urgente" \\ #tag'
    assert parsed['attendees'] == ['José: QA']


def test_event_context_includes_title_and_attendees():
    context = transcriber._event_context(_event())

    assert 'Weekly Sync' in context
    assert 'Alice, Bob' in context


def test_event_context_includes_description_when_present():
    context = transcriber._event_context(_event(description='Agenda: revisar roadmap'))

    assert 'Descrição: Agenda: revisar roadmap' in context


def test_event_context_omits_description_when_absent():
    context = transcriber._event_context(_event(description=None))

    assert 'Descrição' not in context


def test_event_context_strips_html_from_description():
    description = '<b>Agenda:</b> revisar roadmap<br>Link: <a href="https://x.test">aqui</a>'
    context = transcriber._event_context(_event(description=description))

    assert '<' not in context
    assert '>' not in context
    assert 'Agenda: revisar roadmap' in context
    assert 'Link: aqui' in context


def test_event_context_truncates_long_description():
    description = 'x' * 1000
    context = transcriber._event_context(_event(description=description))

    line = next(line for line in context.splitlines() if line.startswith('Descrição:'))
    body = line.removeprefix('Descrição: ')

    assert body == ('x' * transcriber.EVENT_DESCRIPTION_MAX_LENGTH) + '…'


def test_event_context_omits_description_when_only_html():
    context = transcriber._event_context(_event(description='<br><br>  '))

    assert 'Descrição' not in context


def test_generate_summary_prepends_event_context(monkeypatch):
    captured = {}

    def fake_chat(model, system_prompt, user_content, config):
        captured['user_content'] = user_content
        return 'summary'

    monkeypatch.setattr(transcriber, '_chat_completion', fake_chat)
    config = Mock(summary_model='m', summary_prompt='p')

    transcriber._generate_summary('the transcript', config, _event())

    assert captured['user_content'].startswith('Título da reunião: Weekly Sync')
    assert 'the transcript' in captured['user_content']


def test_generate_summary_without_event_passes_transcript_only(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        transcriber, '_chat_completion',
        lambda model, sp, uc, cfg: captured.update(user_content=uc) or 'summary',
    )
    config = Mock(summary_model='m', summary_prompt='p')

    transcriber._generate_summary('the transcript', config)

    assert captured['user_content'] == 'the transcript'


def test_generate_summary_uses_override_prompt_and_gemini_context(monkeypatch):
    captured = {}

    def fake_chat(model, system_prompt, user_content, config):
        captured['system_prompt'] = system_prompt
        captured['user_content'] = user_content
        return 'summary'

    monkeypatch.setattr(transcriber, '_chat_completion', fake_chat)
    config = Mock(summary_model='m', summary_prompt='default prompt')

    transcriber._generate_summary(
        'the transcript', config, _event(),
        summary_prompt='meet prompt', gemini_context='gemini notes body',
    )

    assert captured['system_prompt'] == 'meet prompt'
    assert 'gemini notes body' in captured['user_content']
    assert captured['user_content'].startswith('Título da reunião: Weekly Sync')
    assert 'the transcript' in captured['user_content']


def _meet_config(tmp_path):
    return Mock(
        transcript_dir=str(tmp_path / 'transcripts'),
        summary_dir=str(tmp_path / 'summaries'),
        summary_model='m',
        summary_prompt='default prompt',
        meet_summary_prompt='meet prompt',
    )


def test_write_meet_output_writes_files_with_event_title_and_start_time(monkeypatch, tmp_path):
    captured = {}
    monkeypatch.setattr(
        transcriber, '_chat_completion',
        lambda model, sp, uc, cfg: captured.update(system_prompt=sp, user_content=uc) or 'summary text',
    )
    start = datetime(2026, 7, 15, 10, 0, 0).astimezone()
    event = _event(title='Real Meeting', start_dt=start)

    result = transcriber.write_meet_output(
        event, 'transcript body', _meet_config(tmp_path), gemini_context='notes',
    )

    # Meet summary prompt + Gemini context flow into the summary call.
    assert captured['system_prompt'] == 'meet prompt'
    assert 'notes' in captured['user_content']

    transcript = open(result['transcript_path']).read()
    assert 'title: "Real Meeting"' in transcript
    assert 'transcript body' in transcript
    assert '2026-07' in result['transcript_path']
    assert 'Real-Meeting' in os.path.basename(result['summary_path'])


def test_write_meet_output_overwrites_existing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(transcriber, '_chat_completion', lambda model, sp, uc, cfg: 'summary')
    start = datetime(2026, 7, 15, 10, 0, 0).astimezone()
    event = _event(title='Real Meeting', start_dt=start)
    config = _meet_config(tmp_path)

    first = transcriber.write_meet_output(event, 'first body', config)
    second = transcriber.write_meet_output(event, 'second body', config)

    assert first['transcript_path'] == second['transcript_path']
    assert 'second body' in open(second['transcript_path']).read()


def _ingest_config(tmp_path):
    return Mock(
        transcript_dir=str(tmp_path / 'transcripts'),
        summary_dir=str(tmp_path / 'summaries'),
        summary_model='m',
        summary_prompt='default prompt',
    )


def test_ingest_doc_raises_when_url_is_not_a_doc_link(tmp_path):
    try:
        transcriber.ingest_doc('https://drive.google.com/file/d/abc123/view', _ingest_config(tmp_path), 'acc')
        assert False, 'expected TranscriptionError'
    except transcriber.TranscriptionError as e:
        assert 'Could not extract' in str(e)


def test_ingest_doc_exports_and_writes_files_with_explicit_title(monkeypatch, tmp_path):
    captured = {}
    monkeypatch.setattr(
        transcriber.drive, 'export_doc_markdown',
        lambda account, doc_id: captured.update(account=account, doc_id=doc_id) or 'transcript body',
    )
    monkeypatch.setattr(transcriber, '_generate_summary', lambda t, c: 'summary body')
    gen_title = Mock()
    monkeypatch.setattr(transcriber, '_generate_title', gen_title)

    url = 'https://docs.google.com/document/d/doc123/edit'
    result = transcriber.ingest_doc(url, _ingest_config(tmp_path), 'work-account', title='Interview With X')

    assert captured == {'account': 'work-account', 'doc_id': 'doc123'}
    gen_title.assert_not_called()

    transcript = open(result['transcript_path']).read()
    assert 'title: "Interview With X"' in transcript
    assert 'transcript body' in transcript
    assert 'calendar:' not in transcript

    summary = open(result['summary_path']).read()
    assert 'title: "Interview With X"' in summary
    assert 'summary body' in summary


def test_ingest_doc_falls_back_to_llm_title_when_not_given(monkeypatch, tmp_path):
    monkeypatch.setattr(transcriber.drive, 'export_doc_markdown', lambda account, doc_id: 'transcript body')
    monkeypatch.setattr(transcriber, '_generate_summary', lambda t, c: 'summary body')
    monkeypatch.setattr(transcriber, '_generate_title', Mock(return_value='LLM Title'))

    url = 'https://docs.google.com/document/d/doc123/edit'
    result = transcriber.ingest_doc(url, _ingest_config(tmp_path), 'work-account')

    transcript = open(result['transcript_path']).read()
    assert 'title: "LLM Title"' in transcript


def test_ingest_doc_timestamps_output_with_now(monkeypatch, tmp_path):
    monkeypatch.setattr(transcriber.drive, 'export_doc_markdown', lambda account, doc_id: 'transcript body')
    monkeypatch.setattr(transcriber, '_generate_summary', lambda t, c: 'summary body')

    before = datetime.now()
    url = 'https://docs.google.com/document/d/doc123/edit'
    result = transcriber.ingest_doc(url, _ingest_config(tmp_path), 'work-account', title='T')

    assert os.path.basename(os.path.dirname(result['transcript_path'])) == before.strftime('%Y-%m')


def test_ingest_text_generates_title_when_not_given(monkeypatch, tmp_path):
    monkeypatch.setattr(transcriber, '_generate_summary', lambda t, c: 'summary body')
    gen_title = Mock(return_value='LLM Title')
    monkeypatch.setattr(transcriber, '_generate_title', gen_title)

    result = transcriber.ingest_text('notes body', _ingest_config(tmp_path))

    gen_title.assert_called_once()
    assert gen_title.call_args.args[0] == 'summary body'
    transcript = open(result['transcript_path']).read()
    assert 'title: "LLM Title"' in transcript
    assert 'notes body' in transcript
    assert 'summary body' in open(result['summary_path']).read()


def test_ingest_text_uses_given_title_without_llm(monkeypatch, tmp_path):
    monkeypatch.setattr(transcriber, '_generate_summary', lambda t, c: 'summary body')
    gen_title = Mock()
    monkeypatch.setattr(transcriber, '_generate_title', gen_title)

    result = transcriber.ingest_text('notes body', _ingest_config(tmp_path), title='Given Title')

    gen_title.assert_not_called()
    assert 'title: "Given Title"' in open(result['transcript_path']).read()


def test_ingest_text_uses_given_timestamp_for_folder_and_filename(monkeypatch, tmp_path):
    monkeypatch.setattr(transcriber, '_generate_summary', lambda t, c: 'summary body')
    timestamp = datetime(2025, 3, 4, 9, 30)

    result = transcriber.ingest_text('notes body', _ingest_config(tmp_path), title='T', timestamp=timestamp)

    expected_prefix = transcriber._build_base_filename(timestamp, 'T')
    assert os.path.basename(os.path.dirname(result['transcript_path'])) == '2025-03'
    assert os.path.basename(result['transcript_path']) == f'{expected_prefix}.md'
    assert os.path.basename(os.path.dirname(result['summary_path'])) == '2025-03'
    assert 'RESUMO' in os.path.basename(result['summary_path'])


def test_ingest_text_defaults_timestamp_to_now(monkeypatch, tmp_path):
    monkeypatch.setattr(transcriber, '_generate_summary', lambda t, c: 'summary body')

    before = datetime.now()
    result = transcriber.ingest_text('notes body', _ingest_config(tmp_path), title='T')

    assert os.path.basename(os.path.dirname(result['transcript_path'])) == before.strftime('%Y-%m')


def _chunk_config(**overrides):
    kwargs = dict(
        transcription_model='stt',
        transcription_prompt='Transcreva o áudio.',
        base_url='https://example.test/v1',
        transcription_diarization=False,
        transcription_fallback_model=None,
    )
    kwargs.update(overrides)
    return Mock(**kwargs)


def _stub_transcription_post(monkeypatch, captured):
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test-key')

    def fake_post(url, json, headers, timeout):
        captured['payload'] = json
        return Mock(raise_for_status=lambda: None, json=lambda: {'text': 'chunk text'})

    monkeypatch.setattr(transcriber.httpx, 'post', fake_post)


def test_transcribe_chunk_prepends_event_context_to_prompt(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    captured = {}
    _stub_transcription_post(monkeypatch, captured)

    text = transcriber._transcribe_chunk(str(chunk), _chunk_config(), _event(description='Agenda X'))

    assert text == 'chunk text'
    prompt = captured['payload']['prompt']
    assert prompt.startswith('Título da reunião: Weekly Sync')
    assert 'Descrição: Agenda X' in prompt
    assert 'Alice, Bob' in prompt
    assert prompt.endswith('Transcreva o áudio.')


def test_transcribe_chunk_sends_prompt_as_is_without_event(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    captured = {}
    _stub_transcription_post(monkeypatch, captured)

    transcriber._transcribe_chunk(str(chunk), _chunk_config())

    assert captured['payload']['prompt'] == 'Transcreva o áudio.'


def test_transcribe_chunk_omits_diarization_options_by_default(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    captured = {}
    _stub_transcription_post(monkeypatch, captured)

    transcriber._transcribe_chunk(str(chunk), _chunk_config())

    assert 'provider' not in captured['payload']
    assert 'response_format' not in captured['payload']


def test_transcribe_chunk_requests_azure_diarization_for_supported_model(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    captured = {}
    _stub_transcription_post(monkeypatch, captured)

    transcriber._transcribe_chunk(str(chunk), _chunk_config(
        transcription_model='microsoft/mai-transcribe-2', transcription_diarization=True,
    ))

    assert captured['payload']['response_format'] == 'verbose_json'
    assert captured['payload']['provider'] == {'options': {'azure': {'diarization': {'enabled': True}}}}


def test_transcribe_chunk_warns_and_skips_diarization_for_unsupported_model(monkeypatch, tmp_path, caplog):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    captured = {}
    _stub_transcription_post(monkeypatch, captured)

    with caplog.at_level('WARNING'):
        text = transcriber._transcribe_chunk(str(chunk), _chunk_config(
            transcription_model='some/other-model', transcription_diarization=True,
        ))

    assert 'provider' not in captured['payload']
    assert 'response_format' not in captured['payload']
    assert text == 'chunk text'
    assert 'some/other-model' in caplog.text
    assert 'no known diarization support' in caplog.text


def test_transcribe_chunk_returns_speaker_labeled_text_when_diarized(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test-key')

    diarized_response = {
        'text': 'Oi tudo bem sim e você',
        'segments': [
            {'speaker': 0, 'text': 'Oi tudo bem'},
            {'speaker': 0, 'text': ' mesmo'},
            {'speaker': 1, 'text': 'sim e você'},
        ],
    }
    monkeypatch.setattr(
        transcriber.httpx, 'post',
        lambda url, json, headers, timeout: Mock(raise_for_status=lambda: None, json=lambda: diarized_response),
    )

    text = transcriber._transcribe_chunk(str(chunk), _chunk_config(
        transcription_model='microsoft/mai-transcribe-2', transcription_diarization=True,
    ))

    assert text == 'Speaker 0: Oi tudo bem mesmo\nSpeaker 1: sim e você'


def test_diarized_text_falls_back_to_plain_text_without_segments():
    assert transcriber._diarized_text({'text': 'plain text', 'segments': []}) == 'plain text'


def test_transcribe_audio_threads_event_to_each_chunk(monkeypatch):
    received = []
    monkeypatch.setattr(transcriber, '_split_into_chunks', lambda path, dur: ['c0', 'c1'])
    monkeypatch.setattr(
        transcriber, '_transcribe_chunk',
        lambda chunk, config, event=None: received.append(event) or 'x',
    )
    config = Mock(chunk_duration=420)
    event = _event()

    transcriber._transcribe_audio('audio.mp3', config, event)

    assert received == [event, event]


def _transcribe_config(tmp_path):
    return Mock(
        transcript_dir=str(tmp_path / 'transcripts'),
        summary_dir=str(tmp_path / 'summaries'),
    )


def test_transcribe_uses_event_title_and_skips_llm(monkeypatch, tmp_path):
    work_dir = tmp_path / 'work'
    work_dir.mkdir()
    monkeypatch.setattr(transcriber, '_preprocess_audio', lambda p: str(work_dir / 'a.mp3'))
    monkeypatch.setattr(transcriber, '_transcribe_audio', lambda m, c, e=None: 'transcript text')
    monkeypatch.setattr(transcriber, '_generate_summary', lambda t, c, e=None: 'summary text')

    gen_title = Mock(return_value='LLM Title')
    monkeypatch.setattr(transcriber, '_generate_title', gen_title)
    monkeypatch.setattr(transcriber.calendar, 'find_event', lambda ts, c: _event(title='Real Meeting'))

    wav = tmp_path / '2024-03-15_10-00-00.wav'
    wav.write_bytes(b'')

    result = asyncio.run(transcriber.transcribe(str(wav), config=_transcribe_config(tmp_path)))

    gen_title.assert_not_called()
    transcript = open(result['transcript_path']).read()
    assert 'title: "Real Meeting"' in transcript
    assert 'calendar: "personal"' in transcript
    assert 'Real-Meeting' in os.path.basename(result['transcript_path'])


def test_transcribe_derives_filenames_and_month_folder_from_start_time_filename(monkeypatch, tmp_path):
    work_dir = tmp_path / 'work'
    work_dir.mkdir()
    monkeypatch.setattr(transcriber, '_preprocess_audio', lambda p: str(work_dir / 'a.mp3'))
    monkeypatch.setattr(transcriber, '_transcribe_audio', lambda m, c, e=None: 'transcript text')
    monkeypatch.setattr(transcriber, '_generate_summary', lambda t, c, e=None: 'summary text')
    monkeypatch.setattr(transcriber, '_generate_title', Mock(return_value='LLM Title'))
    monkeypatch.setattr(transcriber.calendar, 'find_event', lambda ts, c: None)

    # Filename reflects the recording's start time; wav mtime (stop/save time) differs, e.g.
    # for a long recording that crossed into the next month.
    wav = tmp_path / '2024-03-15_10-00-00.wav'
    wav.write_bytes(b'')
    later_mtime = datetime(2024, 4, 1, 2, 0, 0).timestamp()
    os.utime(str(wav), (later_mtime, later_mtime))

    result = asyncio.run(transcriber.transcribe(str(wav), config=_transcribe_config(tmp_path)))

    expected_timestamp = transcriber._resolve_timestamp(str(wav))
    expected_display_ts = transcriber._format_display_timestamp(expected_timestamp)

    assert '2024-03' in result['transcript_path']
    assert '2024-04' not in result['transcript_path']
    assert expected_display_ts in os.path.basename(result['transcript_path'])
    assert '2024-03' in result['summary_path']
    assert expected_display_ts in os.path.basename(result['summary_path'])


def test_transcribe_falls_back_to_llm_title_without_event(monkeypatch, tmp_path):
    work_dir = tmp_path / 'work'
    work_dir.mkdir()
    monkeypatch.setattr(transcriber, '_preprocess_audio', lambda p: str(work_dir / 'a.mp3'))
    monkeypatch.setattr(transcriber, '_transcribe_audio', lambda m, c, e=None: 'transcript text')
    monkeypatch.setattr(transcriber, '_generate_summary', lambda t, c, e=None: 'summary text')

    gen_title = Mock(return_value='LLM Title')
    monkeypatch.setattr(transcriber, '_generate_title', gen_title)
    monkeypatch.setattr(transcriber.calendar, 'find_event', lambda ts, c: None)

    wav = tmp_path / '2024-03-15_10-00-00.wav'
    wav.write_bytes(b'')

    result = asyncio.run(transcriber.transcribe(str(wav), config=_transcribe_config(tmp_path)))

    gen_title.assert_called_once()
    transcript = open(result['transcript_path']).read()
    assert 'title: "LLM Title"' in transcript
    assert 'calendar:' not in transcript


def test_generate_title_returns_immediately_when_within_limit(monkeypatch):
    mock_chat_completion = Mock(return_value='A short title')
    monkeypatch.setattr(transcriber, '_chat_completion', mock_chat_completion)

    config = Mock(title_prompt='prompt', title_model='model')
    title = transcriber._generate_title('summary text', config)

    assert title == 'A short title'
    assert mock_chat_completion.call_count == 1


def test_generate_title_retries_then_truncates(monkeypatch):
    long_title = 'x' * (TITLE_MAX_LENGTH + 10)
    mock_chat_completion = Mock(return_value=long_title)
    monkeypatch.setattr(transcriber, '_chat_completion', mock_chat_completion)

    config = Mock(title_prompt='prompt', title_model='model')
    title = transcriber._generate_title('summary text', config)

    assert mock_chat_completion.call_count == TITLE_MAX_ATTEMPTS
    assert title == long_title[:TITLE_MAX_LENGTH]
    assert len(title) == TITLE_MAX_LENGTH


def test_split_into_chunks_returns_original_when_under_limit(monkeypatch):
    monkeypatch.setattr(transcriber, '_get_audio_duration', Mock(return_value=100.0))
    run_mock = Mock()
    monkeypatch.setattr(subprocess, 'run', run_mock)

    chunks = transcriber._split_into_chunks('/tmp/audio.mp3', chunk_duration=420)

    assert chunks == ['/tmp/audio.mp3']
    run_mock.assert_not_called()


def test_split_into_chunks_invokes_ffmpeg_per_chunk(monkeypatch):
    monkeypatch.setattr(transcriber, '_get_audio_duration', Mock(return_value=1000.0))
    run_mock = Mock(return_value=Mock(returncode=0))
    monkeypatch.setattr(subprocess, 'run', run_mock)

    chunks = transcriber._split_into_chunks('/tmp/audio.mp3', chunk_duration=420)

    assert len(chunks) == 3
    assert run_mock.call_count == 3
    for call in run_mock.call_args_list:
        args = call.args[0]
        assert args[0] == 'ffmpeg'


# --- Immediate retry (layer 1) ----------------------------------------------

def _status_error(status, headers=None, text=''):
    return transcriber.httpx.HTTPStatusError(
        f'{status}', request=Mock(), response=Mock(status_code=status, headers=headers or {}, text=text),
    )


def _flaky_post(monkeypatch, errors):
    '''Stub httpx.post to raise each error in turn, then succeed; records the attempts.'''
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test-key')
    monkeypatch.setattr(transcriber.time, 'sleep', lambda _: None)
    attempts = []

    def fake_post(url, json, headers, timeout):
        attempts.append(json)
        if len(attempts) <= len(errors):
            raise errors[len(attempts) - 1]
        return Mock(raise_for_status=lambda: None, json=lambda: {'text': 'chunk text'})

    monkeypatch.setattr(transcriber.httpx, 'post', fake_post)
    return attempts


@pytest.mark.parametrize('error', [
    transcriber.httpx.ReadTimeout('read operation timed out'),
    transcriber.httpx.ConnectError('connection refused'),
    _status_error(429),
    _status_error(503),
])
def test_transcribe_chunk_retries_retryable_errors_then_succeeds(monkeypatch, tmp_path, error):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    attempts = _flaky_post(monkeypatch, [error])

    assert transcriber._transcribe_chunk(str(chunk), _chunk_config()) == 'chunk text'
    assert len(attempts) == 2


def test_transcribe_chunk_fails_once_retries_are_exhausted(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    errors = [transcriber.httpx.ReadTimeout('timed out')] * transcriber.TRANSCRIPTION_MAX_ATTEMPTS
    attempts = _flaky_post(monkeypatch, errors)

    with pytest.raises(transcriber.TranscriptionError):
        transcriber._transcribe_chunk(str(chunk), _chunk_config())

    assert len(attempts) == transcriber.TRANSCRIPTION_MAX_ATTEMPTS


@pytest.mark.parametrize('status', [400, 401, 403, 404])
def test_transcribe_chunk_does_not_retry_non_retryable_errors(monkeypatch, tmp_path, status):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    attempts = _flaky_post(monkeypatch, [_status_error(status)] * 3)

    with pytest.raises(transcriber.TranscriptionError):
        transcriber._transcribe_chunk(str(chunk), _chunk_config())

    assert len(attempts) == 1


def test_retry_waits_at_least_the_servers_retry_after(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    _flaky_post(monkeypatch, [_status_error(429, headers={'Retry-After': '9'})])
    sleeps = []
    monkeypatch.setattr(transcriber.time, 'sleep', sleeps.append)

    transcriber._transcribe_chunk(str(chunk), _chunk_config())

    assert sleeps == [9]


def test_retry_after_is_capped(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    _flaky_post(monkeypatch, [_status_error(429, headers={'Retry-After': '3600'})])
    sleeps = []
    monkeypatch.setattr(transcriber.time, 'sleep', sleeps.append)

    transcriber._transcribe_chunk(str(chunk), _chunk_config())

    assert sleeps == [transcriber.TRANSCRIPTION_MAX_RETRY_AFTER_SECONDS]


def test_failure_message_includes_the_response_body(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    body = '{"error":{"message":"Provider returned 429"}}'
    _flaky_post(monkeypatch, [_status_error(429, text=body)] * transcriber.TRANSCRIPTION_MAX_ATTEMPTS)

    with pytest.raises(transcriber.TranscriptionError, match='Provider returned 429') as exc:
        transcriber._transcribe_chunk(str(chunk), _chunk_config())

    assert exc.value.retryable is True


def test_falls_back_to_the_fallback_model_after_retryable_exhaustion(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    attempts = _flaky_post(monkeypatch, [_status_error(429)] * transcriber.TRANSCRIPTION_MAX_ATTEMPTS)

    text = transcriber._transcribe_chunk(str(chunk), _chunk_config(
        transcription_model='microsoft/mai-transcribe-2', transcription_fallback_model='openai/whisper-large-v3-turbo',
    ))

    assert text == 'chunk text'
    models = [a['model'] for a in attempts]
    assert models == ['microsoft/mai-transcribe-2'] * transcriber.TRANSCRIPTION_MAX_ATTEMPTS + [
        'openai/whisper-large-v3-turbo'
    ]


def test_fallback_request_omits_primary_only_diarization_fields(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    attempts = _flaky_post(monkeypatch, [_status_error(429)] * transcriber.TRANSCRIPTION_MAX_ATTEMPTS)

    transcriber._transcribe_chunk(str(chunk), _chunk_config(
        transcription_model='microsoft/mai-transcribe-2', transcription_diarization=True,
        transcription_fallback_model='openai/whisper-large-v3-turbo',
    ))

    assert 'provider' in attempts[0]
    assert 'provider' not in attempts[-1]


def test_no_fallback_on_non_retryable_errors(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    attempts = _flaky_post(monkeypatch, [_status_error(401)])

    with pytest.raises(transcriber.TranscriptionError):
        transcriber._transcribe_chunk(str(chunk), _chunk_config(transcription_fallback_model='fallback'))

    assert len(attempts) == 1


def test_fallback_failure_is_raised(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    attempts = _flaky_post(monkeypatch, [_status_error(429)] * (2 * transcriber.TRANSCRIPTION_MAX_ATTEMPTS))

    with pytest.raises(transcriber.TranscriptionError):
        transcriber._transcribe_chunk(str(chunk), _chunk_config(transcription_fallback_model='fallback'))

    assert len(attempts) == 2 * transcriber.TRANSCRIPTION_MAX_ATTEMPTS


def test_transcribe_chunk_missing_api_key_never_reaches_the_request(monkeypatch, tmp_path):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    monkeypatch.delenv('OPENROUTER_API_KEY', raising=False)
    posted = Mock()
    monkeypatch.setattr(transcriber.httpx, 'post', posted)

    with pytest.raises(transcriber.TranscriptionError, match='OPENROUTER_API_KEY'):
        transcriber._transcribe_chunk(str(chunk), _chunk_config())

    posted.assert_not_called()


# --- Account failures ----------------------------------------------------------

def _limit_body(source):
    return {'error': {'code': 0, 'message': 'x', 'metadata': {'limit_source': source}}}


ACCOUNT_FAILURE_CASES = [
    (401, {}, transcriber.INVALID_KEY),
    (401, _limit_body('openrouter_key_limit'), transcriber.INVALID_KEY),
    (402, _limit_body('openrouter_in_flight_budget'), None),
    (402, _limit_body('openrouter_credits'), transcriber.INSUFFICIENT_CREDITS),
    (402, {'error': {'code': 402, 'message': 'x'}}, transcriber.INSUFFICIENT_CREDITS),
    (402, b'', transcriber.INSUFFICIENT_CREDITS),
    (402, b'<html>', transcriber.INSUFFICIENT_CREDITS),
    (403, _limit_body('openrouter_key_limit'), transcriber.SPENDING_LIMIT),
    (403, _limit_body('openrouter_workspace_budget'), transcriber.SPENDING_LIMIT),
    (403, _limit_body('openrouter_guardrail_budget'), transcriber.SPENDING_LIMIT),
    (403, _limit_body('something_else'), None),
    (403, {'error': {'code': 403, 'metadata': {'reasons': ['violence']}}}, None),
    (403, b'', None),
    (403, b'<html>', None),
    (403, b'\xff\xfe\x00', None),
    (403, [], None),
    (403, {'error': 'text'}, None),
    (403, {'error': {'metadata': None}}, None),
    (403, _limit_body(['openrouter_key_limit']), None),
    (400, _limit_body('openrouter_key_limit'), None),
    (429, _limit_body('openrouter_guardrail_rate_limit'), None),
    (500, b'', None),
]


def _response(status, body):
    content = {'content': body} if isinstance(body, bytes) else {'json': body}
    return transcriber.httpx.Response(
        status, request=transcriber.httpx.Request('POST', 'https://api.test/v1'), **content,
    )


@pytest.mark.parametrize('status, body, reason', ACCOUNT_FAILURE_CASES)
def test_account_failure_reason(status, body, reason):
    assert transcriber._account_failure_reason(_response(status, body)) == reason


@pytest.mark.parametrize('status, body, reason', [
    (401, {}, transcriber.INVALID_KEY),
    (402, {}, transcriber.INSUFFICIENT_CREDITS),
    (403, _limit_body('openrouter_key_limit'), transcriber.SPENDING_LIMIT),
    (403, {}, None),
    (402, _limit_body('openrouter_in_flight_budget'), None),
])
def test_transcription_reports_account_failures_without_retry_or_fallback(monkeypatch, tmp_path, status, body, reason):
    chunk = tmp_path / 'chunk.mp3'
    chunk.write_bytes(b'audio')
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test-key')
    post = Mock(return_value=_response(status, body))
    monkeypatch.setattr(transcriber.httpx, 'post', post)

    with pytest.raises(transcriber.TranscriptionError) as exc_info:
        transcriber._transcribe_chunk(str(chunk), _chunk_config(transcription_fallback_model='fallback'))

    post.assert_called_once()
    assert exc_info.value.retryable is False
    assert isinstance(exc_info.value, transcriber.AccountError) is (reason is not None)
    assert getattr(exc_info.value, 'reason', None) == reason


@pytest.mark.parametrize('status, body, reason', [
    (401, {}, transcriber.INVALID_KEY),
    (402, {}, transcriber.INSUFFICIENT_CREDITS),
    (403, _limit_body('openrouter_workspace_budget'), transcriber.SPENDING_LIMIT),
    (403, {}, None),
    (402, _limit_body('openrouter_in_flight_budget'), None),
])
def test_chat_completion_reports_account_failures(monkeypatch, status, body, reason):
    # Through the real SDK, so the error it builds from the response is the one classified.
    monkeypatch.setenv('OPENROUTER_API_KEY', 'test-key')
    requests = []

    def respond(request):
        requests.append(request)
        return _response(status, body)

    http_client = transcriber.httpx.Client(transport=transcriber.httpx.MockTransport(respond))
    real_openai = transcriber.OpenAI
    monkeypatch.setattr(transcriber, 'OpenAI', lambda **kwargs: real_openai(http_client=http_client, **kwargs))

    with pytest.raises(transcriber.TranscriptionError) as exc_info:
        transcriber._chat_completion('m', 'sys', 'user', SimpleNamespace(base_url='https://api.test/v1'))

    assert len(requests) == 1
    assert isinstance(exc_info.value, transcriber.AccountError) is (reason is not None)
    assert getattr(exc_info.value, 'reason', None) == reason


@pytest.mark.parametrize('value', [None, ''])
def test_missing_api_key_is_an_account_failure(monkeypatch, value):
    if value is None:
        monkeypatch.delenv('OPENROUTER_API_KEY', raising=False)
    else:
        monkeypatch.setenv('OPENROUTER_API_KEY', value)
    client = Mock()
    monkeypatch.setattr(transcriber, 'OpenAI', client)

    with pytest.raises(transcriber.AccountError) as exc_info:
        transcriber._chat_completion('m', 'sys', 'user', SimpleNamespace(base_url='https://api.test/v1'))

    assert exc_info.value.reason == transcriber.INVALID_KEY
    client.assert_not_called()


def test_account_failure_at_the_summary_writes_no_output(monkeypatch, tmp_path):
    _mock_pipeline(monkeypatch, tmp_path)
    error = transcriber.AccountError('no credits', transcriber.INSUFFICIENT_CREDITS)
    monkeypatch.setattr(transcriber, '_generate_summary', Mock(side_effect=error))
    config = _transcribe_config(tmp_path)

    with pytest.raises(transcriber.AccountError):
        asyncio.run(transcriber.transcribe(_recording(tmp_path), config))

    assert list(tmp_path.rglob('*.md')) == []


# --- Post-success recording rename -------------------------------------------

RENAME_TIMESTAMP = '2024-03-15_10-00-00'


def _mock_pipeline(monkeypatch, tmp_path, title='Weekly Planning', event=None):
    '''Stub every network/ffmpeg step of transcribe() so only its file-level behavior runs.'''
    work_dir = tmp_path / 'work'
    work_dir.mkdir(exist_ok=True)
    monkeypatch.setattr(transcriber, '_preprocess_audio', lambda p: str(work_dir / 'a.mp3'))
    monkeypatch.setattr(transcriber, '_transcribe_audio', lambda m, c, e=None: 'transcript text')
    monkeypatch.setattr(transcriber, '_generate_summary', lambda t, c, e=None: 'summary text')
    monkeypatch.setattr(transcriber, '_generate_title', Mock(return_value=title))
    monkeypatch.setattr(transcriber.calendar, 'find_event', lambda ts, c: event)


def _recording(tmp_path, name=f'{RENAME_TIMESTAMP}.wav'):
    wav = tmp_path / name
    wav.write_bytes(b'recorded-audio')
    return wav


def _assert_outputs_intact(result):
    for key in ('transcript_path', 'summary_path'):
        assert os.path.isfile(result[key])
        assert open(result[key]).read()


def test_transcribe_renames_the_recording_to_the_run_title(monkeypatch, tmp_path):
    _mock_pipeline(monkeypatch, tmp_path)
    wav = _recording(tmp_path)

    result = asyncio.run(transcriber.transcribe(str(wav), config=_transcribe_config(tmp_path)))

    renamed = tmp_path / f'{RENAME_TIMESTAMP} - Weekly-Planning.wav'
    assert result['recording_path'] == str(renamed)
    assert renamed.read_bytes() == b'recorded-audio'
    assert not wav.exists()
    _assert_outputs_intact(result)
    # The title slug the recording took is the one the outputs were named with.
    assert 'Weekly-Planning' in os.path.basename(result['transcript_path'])


def test_transcribe_uses_the_event_title_for_the_rename(monkeypatch, tmp_path):
    _mock_pipeline(monkeypatch, tmp_path, event=_event(title='Real Meeting'))
    wav = _recording(tmp_path)

    result = asyncio.run(transcriber.transcribe(str(wav), config=_transcribe_config(tmp_path)))

    assert os.path.basename(result['recording_path']) == f'{RENAME_TIMESTAMP} - Real-Meeting.wav'
    _assert_outputs_intact(result)


def test_transcribe_leaves_a_recording_that_already_carries_the_title(monkeypatch, tmp_path):
    _mock_pipeline(monkeypatch, tmp_path)
    wav = _recording(tmp_path, name=f'{RENAME_TIMESTAMP} - Weekly-Planning.wav')

    result = asyncio.run(transcriber.transcribe(str(wav), config=_transcribe_config(tmp_path)))

    assert result['recording_path'] == str(wav)
    assert wav.read_bytes() == b'recorded-audio'
    _assert_outputs_intact(result)


def test_transcribe_keeps_the_name_when_the_title_slugifies_to_nothing(monkeypatch, tmp_path):
    _mock_pipeline(monkeypatch, tmp_path, title='!!! ???')
    wav = _recording(tmp_path)

    result = asyncio.run(transcriber.transcribe(str(wav), config=_transcribe_config(tmp_path)))

    assert result['recording_path'] == str(wav)
    assert wav.read_bytes() == b'recorded-audio'
    _assert_outputs_intact(result)


def test_transcribe_keeps_the_name_without_a_parseable_timestamp_prefix(monkeypatch, tmp_path):
    _mock_pipeline(monkeypatch, tmp_path)
    wav = _recording(tmp_path, name='meeting-audio.wav')

    result = asyncio.run(transcriber.transcribe(str(wav), config=_transcribe_config(tmp_path)))

    assert result['recording_path'] == str(wav)
    assert wav.read_bytes() == b'recorded-audio'
    _assert_outputs_intact(result)


def test_transcribe_does_not_overwrite_an_existing_destination(monkeypatch, tmp_path):
    _mock_pipeline(monkeypatch, tmp_path)
    wav = _recording(tmp_path)
    existing = tmp_path / f'{RENAME_TIMESTAMP} - Weekly-Planning.wav'
    existing.write_bytes(b'someone-elses-recording')

    result = asyncio.run(transcriber.transcribe(str(wav), config=_transcribe_config(tmp_path)))

    assert result['recording_path'] == str(wav)
    assert wav.read_bytes() == b'recorded-audio'
    assert existing.read_bytes() == b'someone-elses-recording'
    _assert_outputs_intact(result)


def test_transcribe_still_succeeds_when_the_rename_fails(monkeypatch, tmp_path):
    _mock_pipeline(monkeypatch, tmp_path)
    wav = _recording(tmp_path)

    def boom(src, dst):
        raise OSError('rename failed')

    monkeypatch.setattr(transcriber.naming.os, 'rename', boom)

    result = asyncio.run(transcriber.transcribe(str(wav), config=_transcribe_config(tmp_path)))

    assert result['recording_path'] == str(wav)
    assert wav.read_bytes() == b'recorded-audio'
    _assert_outputs_intact(result)


def test_transcribe_does_not_rename_when_the_run_fails(monkeypatch, tmp_path):
    _mock_pipeline(monkeypatch, tmp_path)
    monkeypatch.setattr(
        transcriber, '_generate_summary',
        Mock(side_effect=transcriber.TranscriptionError('summary failed')),
    )
    wav = _recording(tmp_path)

    with pytest.raises(transcriber.TranscriptionError):
        asyncio.run(transcriber.transcribe(str(wav), config=_transcribe_config(tmp_path)))

    assert wav.exists()
    assert wav.read_bytes() == b'recorded-audio'
    assert list(tmp_path.glob('*.wav')) == [wav]


def test_transcribe_writes_both_outputs_before_renaming(monkeypatch, tmp_path):
    _mock_pipeline(monkeypatch, tmp_path)
    wav = _recording(tmp_path)
    seen = {}

    real_rename = os.rename

    def observing_rename(src, dst):
        # Both output files must already be complete when the rename runs - the whole point
        # of doing it last is that nothing it can do puts the run's real work at risk.
        seen['transcripts'] = sorted(
            p.name for p in (tmp_path / 'transcripts').rglob('*.md')
        )
        seen['summaries'] = sorted(p.name for p in (tmp_path / 'summaries').rglob('*.md'))
        real_rename(src, dst)

    monkeypatch.setattr(transcriber.naming.os, 'rename', observing_rename)

    result = asyncio.run(transcriber.transcribe(str(wav), config=_transcribe_config(tmp_path)))

    assert len(seen['transcripts']) == 1
    assert len(seen['summaries']) == 1
    assert os.path.basename(result['transcript_path']) == seen['transcripts'][0]
    assert os.path.basename(result['summary_path']) == seen['summaries'][0]


def test_retranscribing_a_renamed_recording_reuses_its_start_timestamp(monkeypatch, tmp_path):
    _mock_pipeline(monkeypatch, tmp_path)
    wav = _recording(tmp_path)
    config = _transcribe_config(tmp_path)

    first = asyncio.run(transcriber.transcribe(str(wav), config=config))
    second = asyncio.run(transcriber.transcribe(first['recording_path'], config=config))

    # Same start timestamp, so same month folder and same output filenames - the rename in
    # between must not push the run onto the file's mtime.
    assert second['transcript_path'] == first['transcript_path']
    assert second['summary_path'] == first['summary_path']
    assert second['recording_path'] == first['recording_path']
