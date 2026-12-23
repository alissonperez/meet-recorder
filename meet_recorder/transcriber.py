import base64
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime
from html.parser import HTMLParser

import httpx
from openai import APIStatusError, OpenAI
from meet_recorder import calendar, drive, naming
from meet_recorder.config import load_config

logger = logging.getLogger(__name__)

AUDIO_SAMPLE_RATE = 16000
AUDIO_BITRATE = '32k'
TITLE_MAX_LENGTH = 60
TITLE_MAX_ATTEMPTS = 3
EVENT_DESCRIPTION_MAX_LENGTH = 500
TRANSCRIPTION_MAX_ATTEMPTS = 3
# Backoff before attempt 2 and attempt 3 respectively: short enough not to stall the
# background thread, long enough to ride out a brief blip.
TRANSCRIPTION_RETRY_BACKOFF_SECONDS = (2, 5)
RETRYABLE_STATUS_CODES = (429,)
# Upper bound on a server-provided Retry-After, so a large value can't stall the run.
TRANSCRIPTION_MAX_RETRY_AFTER_SECONDS = 30
ERROR_BODY_MAX_LENGTH = 500
# Owned by naming.py, which also builds the renamed filenames this has to keep parsing.
FILENAME_TIMESTAMP_FORMAT = naming.RECORDING_TIMESTAMP_FORMAT
MONTH_FORMAT = '%Y-%m'

# Reasons for an AccountError.
INVALID_KEY = 'invalid_key'
INSUFFICIENT_CREDITS = 'insufficient_credits'
SPENDING_LIMIT = 'spending_limit'

# OpenRouter's `error.metadata.limit_source` values. A 402 for the in-flight budget clears by
# itself; a 403 is about the account only when it names one of the spending limits, as opposed
# to e.g. moderation, which blocks a single recording.
IN_FLIGHT_LIMIT_SOURCE = 'openrouter_in_flight_budget'
SPENDING_LIMIT_SOURCES = ('openrouter_key_limit', 'openrouter_workspace_budget', 'openrouter_guardrail_budget')


class TranscriptionError(Exception):
    def __init__(self, message, retryable=False):
        super().__init__(message)
        # True when the request failed with a retryable error (timeout, network, 429/5xx)
        # on every attempt, as opposed to a non-retryable one (bad request, auth, etc.).
        self.retryable = retryable


class AccountError(TranscriptionError):
    '''A failure that affects every request made with the key, not one recording.

    `reason` is INVALID_KEY, INSUFFICIENT_CREDITS, or SPENDING_LIMIT.'''

    def __init__(self, message, reason):
        super().__init__(message)
        self.reason = reason


def _limit_source(response):
    '''The `error.metadata.limit_source` of an error response, or None for any other body.'''
    try:
        value = response.json()
    except ValueError:
        return None
    for key in ('error', 'metadata', 'limit_source'):
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _account_failure_reason(response):
    '''The AccountError reason for an error response, or None for an ordinary failure.'''
    if response.status_code == 401:
        return INVALID_KEY
    if response.status_code == 402 and _limit_source(response) != IN_FLIGHT_LIMIT_SOURCE:
        return INSUFFICIENT_CREDITS
    if response.status_code == 403 and _limit_source(response) in SPENDING_LIMIT_SOURCES:
        return SPENDING_LIMIT
    return None


def _api_key():
    api_key = os.environ.get('OPENROUTER_API_KEY')
    if not api_key:
        raise AccountError('OPENROUTER_API_KEY is not set (add it to .env)', INVALID_KEY)
    return api_key


def _run_ffmpeg(args):
    try:
        subprocess.run(['ffmpeg', *args], capture_output=True, check=True)
    except FileNotFoundError:
        raise TranscriptionError('ffmpeg binary not found on PATH; install ffmpeg to enable transcription')
    except subprocess.CalledProcessError as e:
        stderr = e.stderr.decode(errors='replace') if e.stderr else ''
        raise TranscriptionError(f'ffmpeg failed: {stderr}')


def _get_audio_duration(path):
    try:
        result = subprocess.run(
            [
                'ffprobe', '-v', 'error',
                '-show_entries', 'format=duration',
                '-of', 'default=noprint_wrappers=1:nokey=1',
                path,
            ],
            capture_output=True, check=True, text=True,
        )
    except FileNotFoundError:
        raise TranscriptionError('ffprobe binary not found on PATH; install ffmpeg (includes ffprobe) to enable transcription')
    except subprocess.CalledProcessError as e:
        raise TranscriptionError(f'ffprobe failed: {e.stderr}')

    return float(result.stdout.strip())


def _preprocess_audio(wav_path):
    tmp_dir = tempfile.mkdtemp(prefix='meet-recorder-transcribe-')
    mp3_path = os.path.join(tmp_dir, 'audio.mp3')

    _run_ffmpeg(['-y', '-i', wav_path, '-ac', '1', '-ar', str(AUDIO_SAMPLE_RATE), '-b:a', AUDIO_BITRATE, mp3_path])

    return mp3_path


def _split_into_chunks(mp3_path, chunk_duration):
    duration = _get_audio_duration(mp3_path)

    if duration <= chunk_duration:
        return [mp3_path]

    chunk_dir = os.path.dirname(mp3_path)
    chunks = []
    offset = 0.0
    index = 0

    while offset < duration:
        chunk_path = os.path.join(chunk_dir, f'chunk_{index:03d}.mp3')
        _run_ffmpeg(['-y', '-ss', str(offset), '-t', str(chunk_duration), '-i', mp3_path, '-c', 'copy', chunk_path])
        chunks.append(chunk_path)
        offset += chunk_duration
        index += 1

    return chunks


def _is_retryable(error):
    '''True for failures a short wait plausibly resolves: timeouts, network errors, 429/5xx.'''
    if isinstance(error, (httpx.TimeoutException, httpx.NetworkError)):
        return True
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        return status in RETRYABLE_STATUS_CODES or status >= 500
    return False


def _retry_after_seconds(error):
    '''The server-requested wait (Retry-After header, in seconds) for an HTTP error, if any.'''
    if not isinstance(error, httpx.HTTPStatusError):
        return None
    try:
        value = float(error.response.headers.get('Retry-After'))
    except (TypeError, ValueError, AttributeError):
        return None
    return min(max(value, 0), TRANSCRIPTION_MAX_RETRY_AFTER_SECONDS)


def _describe_error(error):
    '''Error text including the response body, which carries the actual reason for e.g.
    OpenRouter's "Provider returned 429" (an upstream rate limit, not the caller's).'''
    if isinstance(error, httpx.HTTPStatusError):
        body = getattr(error.response, 'text', None)
        if isinstance(body, str) and body.strip():
            return f'{error} | response: {body.strip()[:ERROR_BODY_MAX_LENGTH]}'
    return str(error)


def _post_with_retry(url, payload, headers):
    '''POST the transcription request, retrying retryable failures up to the attempt limit.

    Non-retryable failures (4xx other than 429, and anything else) raise on the first
    attempt without consuming the remaining budget. The wait before a retry is the fixed
    backoff, or the server's Retry-After when that is longer.'''
    for attempt in range(1, TRANSCRIPTION_MAX_ATTEMPTS + 1):
        try:
            response = httpx.post(url, json=payload, headers=headers, timeout=120)
            response.raise_for_status()
            return response
        except httpx.HTTPError as e:
            reason = _account_failure_reason(e.response) if isinstance(e, httpx.HTTPStatusError) else None
            if reason is not None:
                raise AccountError(f'Transcription request failed: {_describe_error(e)}', reason)
            retryable = _is_retryable(e)
            if not retryable or attempt == TRANSCRIPTION_MAX_ATTEMPTS:
                raise TranscriptionError(
                    f'Transcription request failed: {_describe_error(e)}', retryable=retryable,
                )
            backoff = max(TRANSCRIPTION_RETRY_BACKOFF_SECONDS[attempt - 1], _retry_after_seconds(e) or 0)
            logger.warning(
                f'Transcription request failed ({_describe_error(e)}); '
                f'retrying in {backoff}s (attempt {attempt + 1}/{TRANSCRIPTION_MAX_ATTEMPTS})'
            )
            time.sleep(backoff)


def _azure_diarization_payload():
    '''Payload fields that request Azure-backed speaker diarization (see OpenRouter's
    `provider.options` passthrough mechanism).'''
    return {
        'response_format': 'verbose_json',
        'timestamp_granularities': ['segment'],
        'provider': {'options': {'azure': {'diarization': {'enabled': True}}}},
    }


# Diarization request shape is provider-specific, so it's opt-in per model rather than
# unconditionally attached whenever transcription_diarization is set: sending Azure-only
# fields (or any diarization request at all) to a model/provider that doesn't understand
# them fails the whole transcription with a 400, instead of just transcribing without
# speaker labels.
DIARIZATION_PAYLOAD_BUILDERS = {
    'microsoft/mai-transcribe-2': _azure_diarization_payload,
}


def _diarized_text(data):
    '''Build speaker-labeled text from a verbose_json response with per-segment `speaker`
    (set by OpenRouter when Azure diarization is enabled), joining consecutive segments from
    the same speaker into one line. Falls back to the plain `text` field when the response
    carries no segments (e.g. the provider silently ignored the diarization request).'''
    segments = data.get('segments') or []
    if not segments:
        return data.get('text', '')

    lines = []
    current_speaker = object()  # sentinel: never equals a real speaker value
    current_parts = []

    def flush():
        if current_parts:
            lines.append(f'Speaker {current_speaker}: {"".join(current_parts).strip()}')

    for segment in segments:
        speaker = segment.get('speaker')
        if speaker != current_speaker:
            flush()
            current_speaker = speaker
            current_parts = []
        current_parts.append(segment.get('text', ''))
    flush()

    return '\n'.join(lines)


def _transcribe_chunk_with_model(chunk_path, model, config, event=None):
    with open(chunk_path, 'rb') as f:
        audio_b64 = base64.b64encode(f.read()).decode('ascii')

    payload = {
        'model': model,
        'input_audio': {'data': audio_b64, 'format': 'mp3'},
        'language': 'pt',
    }

    diarization_requested = False
    if config.transcription_diarization:
        build_diarization_payload = DIARIZATION_PAYLOAD_BUILDERS.get(model)
        if build_diarization_payload is None:
            logger.warning(
                f'transcription_diarization is enabled but "{model}" has no '
                'known diarization support configured; transcribing without speaker labels'
            )
        else:
            payload.update(build_diarization_payload())
            diarization_requested = True

    prompt = config.transcription_prompt or ''
    if event is not None:
        prompt = _event_context(event) + prompt
    if prompt:
        payload['prompt'] = prompt

    url = f'{config.base_url.rstrip("/")}/audio/transcriptions'
    # A missing API key raises AccountError here, before any request is made,
    # so it never consumes a retry attempt.
    headers = {'Authorization': f'Bearer {_api_key()}', 'Content-Type': 'application/json'}

    response = _post_with_retry(url, payload, headers)
    data = response.json()

    if diarization_requested:
        return _diarized_text(data)
    return data.get('text', '')


def _transcribe_chunk(chunk_path, config, event=None):
    '''Transcribe one chunk with the primary model; if that keeps failing with a retryable
    error (e.g. the upstream provider rate-limiting with 429s), retry the chunk once with
    the configured fallback model. Non-retryable failures never fall back.'''
    try:
        return _transcribe_chunk_with_model(chunk_path, config.transcription_model, config, event)
    except TranscriptionError as e:
        fallback = getattr(config, 'transcription_fallback_model', None)
        if not e.retryable or not fallback or fallback == config.transcription_model:
            raise
        logger.warning(
            f'Transcription with "{config.transcription_model}" failed after retries ({e}); '
            f'falling back to "{fallback}" for this chunk'
        )
        return _transcribe_chunk_with_model(chunk_path, fallback, config, event)


def _transcribe_audio(mp3_path, config, event=None):
    chunks = _split_into_chunks(mp3_path, config.chunk_duration)
    texts = [_transcribe_chunk(chunk, config, event) for chunk in chunks]

    return '\n'.join(texts)


def _chat_completion(model, system_prompt, user_content, config):
    client = OpenAI(base_url=config.base_url, api_key=_api_key())

    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_content},
            ],
        )
    except Exception as e:
        message = f'Chat completion request failed: {e}'
        reason = _account_failure_reason(e.response) if isinstance(e, APIStatusError) else None
        if reason is not None:
            raise AccountError(message, reason)
        raise TranscriptionError(message)

    return response.choices[0].message.content.strip()


def _generate_title(summary_text, config):
    prompt = config.title_prompt
    title = ''

    for attempt in range(TITLE_MAX_ATTEMPTS):
        if attempt > 0:
            prompt = f'{config.title_prompt}\n\nO título anterior excedeu {TITLE_MAX_LENGTH} caracteres. Gere um título mais curto.'

        title = _chat_completion(config.title_model, prompt, summary_text, config)

        if len(title) <= TITLE_MAX_LENGTH:
            return title

    logger.warning(f'Title exceeded {TITLE_MAX_LENGTH} chars after {TITLE_MAX_ATTEMPTS} attempts, truncating')
    return title[:TITLE_MAX_LENGTH]


class _HTMLTextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self._chunks = []

    def handle_data(self, data):
        self._chunks.append(data)

    def text(self):
        return ''.join(self._chunks)


def _strip_html(text):
    parser = _HTMLTextExtractor()
    parser.feed(text)
    return parser.text()


def _clean_event_description(description):
    text = _strip_html(description)
    text = re.sub(r'\n\s*\n+', '\n', text).strip()
    if len(text) > EVENT_DESCRIPTION_MAX_LENGTH:
        text = text[:EVENT_DESCRIPTION_MAX_LENGTH].rstrip() + '…'
    return text


def _event_context(event):
    lines = [f'Título da reunião: {event.title}']
    description = getattr(event, 'description', None)
    if description:
        cleaned = _clean_event_description(description)
        if cleaned:
            lines.append(f'Descrição: {cleaned}')
    if event.attendees:
        lines.append('Participantes: ' + ', '.join(event.attendees))
    return '\n'.join(lines) + '\n\n'


def _gemini_context(gemini_text):
    return f'Notas do Gemini (contexto adicional):\n{gemini_text}\n\n'


def _generate_summary(transcript_text, config, event=None, summary_prompt=None, gemini_context=None):
    prompt = summary_prompt if summary_prompt is not None else config.summary_prompt

    user_content = transcript_text
    if gemini_context:
        user_content = _gemini_context(gemini_context) + user_content
    if event is not None:
        user_content = _event_context(event) + user_content

    return _chat_completion(config.summary_model, prompt, user_content, config)


def _resolve_timestamp(wav_path):
    # Only the prefix, so a recording a previous run renamed to '<timestamp> - Title.wav'
    # still yields its true start time instead of falling back to the mtime - i.e. the moment
    # the recording stopped, which would then drive calendar matching and the output names.
    prefix = naming.timestamp_prefix(wav_path)
    if prefix is None:
        return datetime.fromtimestamp(os.path.getmtime(wav_path))

    return datetime.strptime(prefix, FILENAME_TIMESTAMP_FORMAT)


def _format_display_timestamp(timestamp):
    return timestamp.astimezone().replace(microsecond=0).isoformat().replace(':', '-')


def _build_base_filename(timestamp, title, suffix=None):
    ts_str = _format_display_timestamp(timestamp)
    title_slug = naming.slugify_title(title)
    suffix_str = f' {suffix}' if suffix else ''

    return f'{ts_str}{suffix_str} - {title_slug}'


def _write_markdown(base_dir, timestamp, base_filename, content):
    month_dir = os.path.join(base_dir, timestamp.strftime(MONTH_FORMAT))
    os.makedirs(month_dir, exist_ok=True)

    path = os.path.join(month_dir, f'{base_filename}.md')
    with open(path, 'w') as f:
        f.write(content)

    return path


def _yaml_str(value):
    # JSON string escaping is a subset of YAML double-quoted scalars, so this keeps
    # frontmatter valid for values with colons, quotes, etc. ensure_ascii=False
    # preserves accented characters common in Portuguese titles/names.
    return json.dumps(value, ensure_ascii=False)


def _frontmatter(title, event):
    lines = [f'title: {_yaml_str(title)}']

    if event is not None:
        lines.append(f'calendar: {_yaml_str(event.calendar)}')
        if event.start_raw:
            lines.append(f'event_start: {_yaml_str(event.start_raw)}')
        if event.end_raw:
            lines.append(f'event_end: {_yaml_str(event.end_raw)}')
        if event.attendees:
            lines.append('attendees:')
            lines.extend(f'  - {_yaml_str(name)}' for name in event.attendees)

    return '---\n' + '\n'.join(lines) + '\n---'


def _transcript_markdown(title, transcript_text, event=None):
    return f'{_frontmatter(title, event)}\n\n{transcript_text}\n'


def _summary_markdown(title, summary_text, event=None):
    return f'{_frontmatter(title, event)}\n\n{summary_text}\n'


async def transcribe(wav_path, config=None):
    if config is None:
        config = load_config()

    timestamp = _resolve_timestamp(wav_path)
    event = calendar.find_event(timestamp, config)
    tmp_dir = None

    try:
        mp3_path = _preprocess_audio(wav_path)
        tmp_dir = os.path.dirname(mp3_path)

        transcript_text = _transcribe_audio(mp3_path, config, event)
        summary_text = _generate_summary(transcript_text, config, event)
        title = event.title if event is not None else _generate_title(summary_text, config)

        transcript_path = _write_markdown(
            config.transcript_dir, timestamp, _build_base_filename(timestamp, title),
            _transcript_markdown(title, transcript_text, event),
        )
        summary_path = _write_markdown(
            config.summary_dir, timestamp, _build_base_filename(timestamp, title, suffix='RESUMO'),
            _summary_markdown(title, summary_text, event),
        )

        # Last step, and only now that both output files are written: the recording takes the
        # title they were named with, so the audio and its transcript are findable under the
        # same meeting name. Never raises - the run has already produced everything the user
        # asked for, so a failure here is cosmetic and must not turn a success into a retry.
        recording_path = naming.rename_recording_with_title(wav_path, title)

        return {
            'transcript_path': transcript_path,
            'summary_path': summary_path,
            'recording_path': recording_path,
        }
    finally:
        if tmp_dir and os.path.isdir(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)


def ingest_doc(url, config, account, title=None):
    '''Export a standalone Google Doc transcript (not tied to a calendar occurrence) and run it
    through the standard summary/output pipeline. For transcripts of meetings the user did not
    attend (e.g. an interview), where a title can't be inferred from a calendar event.

    Raises TranscriptionError if `url` is not a recognizable Google Doc link, and
    drive.DriveScopeError/DriveAccessError on export failures.'''
    doc_id = drive.doc_id_from_url(url)
    if doc_id is None:
        raise TranscriptionError(f'Could not extract a Google Doc id from URL: {url}')

    transcript_text = drive.export_doc_markdown(account, doc_id)
    return ingest_text(transcript_text, config, title=title)


def ingest_text(transcript_text, config, title=None, timestamp=None):
    '''Run already-available transcript text through the standard summary/title/output
    pipeline (no calendar event, no audio). The title is LLM-generated unless given, and the
    output is timestamped `timestamp` (default: now).'''
    summary_text = _generate_summary(transcript_text, config)
    resolved_title = title or _generate_title(summary_text, config)
    timestamp = timestamp or datetime.now()

    transcript_path = _write_markdown(
        config.transcript_dir, timestamp, _build_base_filename(timestamp, resolved_title),
        _transcript_markdown(resolved_title, transcript_text),
    )
    summary_path = _write_markdown(
        config.summary_dir, timestamp, _build_base_filename(timestamp, resolved_title, suffix='RESUMO'),
        _summary_markdown(resolved_title, summary_text),
    )

    return {'transcript_path': transcript_path, 'summary_path': summary_path}


def write_meet_output(event, transcript_text, config, gemini_context=None):
    '''Write transcript + summary files from ready (Meet-sourced) transcript text.

    Reuses the recording pipeline's summary/output layer: the summary is generated with the
    speaker-aware `meet_summary_prompt` (fed the Gemini notes as extra context when present),
    the title is the calendar event title, and the timestamp is the occurrence start time.
    Existing files at the target paths are overwritten by design.'''
    logger.info(
        f'"{event.title}": generating Meet summary with {config.summary_model} '
        f'({len(transcript_text)} transcript chars, '
        f'gemini context: {"yes" if gemini_context else "no"})'
    )
    summary_text = _generate_summary(
        transcript_text, config, event=event,
        summary_prompt=config.meet_summary_prompt, gemini_context=gemini_context,
    )
    title = event.title
    timestamp = event.start_dt

    transcript_path = _write_markdown(
        config.transcript_dir, timestamp, _build_base_filename(timestamp, title),
        _transcript_markdown(title, transcript_text, event),
    )
    logger.debug(f'"{event.title}": wrote Meet transcript -> {transcript_path}')

    summary_path = _write_markdown(
        config.summary_dir, timestamp, _build_base_filename(timestamp, title, suffix='RESUMO'),
        _summary_markdown(title, summary_text, event),
    )
    logger.debug(f'"{event.title}": wrote Meet summary -> {summary_path}')

    return {'transcript_path': transcript_path, 'summary_path': summary_path}
