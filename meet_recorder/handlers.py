import logging
import os
import time

from icecream import ic

from meet_recorder import (
    calendar, calendar_apple, consolecolor as ccolor, drive, folder_ingest, meet_ingest, menubar, recorder, transcriber,
)
from meet_recorder.config import load_config
from meet_recorder.tools import handler


logger = logging.getLogger(__name__)

ACCOUNT_FAILURE_DESCRIPTIONS = {
    transcriber.INVALID_KEY: 'API key invalid, expired, or missing',
    transcriber.INSUFFICIENT_CREDITS: 'insufficient credits',
    transcriber.SPENDING_LIMIT: 'spending limit reached',
}


def _exit_on_account_failure(error):
    logger.error(f'Ingestion stopped, {ACCOUNT_FAILURE_DESCRIPTIONS[error.reason]}: {error}')
    raise SystemExit(1)


@handler
def handler_record(duration=30):
    '''Record microphone + system audio for `duration` seconds and save as a stereo WAV file'''

    ic('starting recording', duration)

    recorder.start_recording()
    logger.info(f'Recording started, will stop in {duration}s...')

    try:
        time.sleep(duration)
    finally:
        path = recorder.stop_recording_and_save()
        logger.info(f'Recording saved to {ccolor.green(path)}')


@handler
def handler_menubar():
    '''Launch the macOS menu bar app for starting/stopping recordings'''

    ic('starting menubar app')

    menubar.MenubarApp().run()


@handler
async def handler_transcribe(path):
    '''Transcribe an existing WAV recording and generate a title + summary'''

    ic('transcribing recording', path)

    result = await transcriber.transcribe(path)

    logger.info(f'Transcript saved to {ccolor.green(result["transcript_path"])}')
    logger.info(f'Summary saved to {ccolor.green(result["summary_path"])}')


@handler
def handler_calendar_auth(account):
    '''Run the one-time Google OAuth flow for a calendar account and save its token'''

    ic('authorizing calendar account', account)

    token_path = calendar.run_auth_flow(account)

    logger.info(f'Calendar token for {ccolor.green(account)} saved to {ccolor.green(token_path)}')


@handler
def handler_calendar_apple_setup():
    '''Grant this process macOS Calendar access and list the Calendar.app calendars to use
    in `apple_calendars` (run it in the same context as the app: Terminal, or launchd)'''

    ic('requesting macOS Calendar access')

    try:
        groups = calendar_apple.list_calendars(timeout=calendar_apple.SETUP_ACCESS_TIMEOUT_SECONDS)
    except calendar_apple.AppleCalendarError as e:
        logger.error(f'Calendar access not granted: {e}')
        logger.error(
            'Re-enable it in System Settings > Privacy & Security > Calendars for the app running '
            'this command (Terminal, or the Python binary when started by launchd), then run it again.'
        )
        raise SystemExit(1)

    logger.info(ccolor.green('macOS Calendar access granted'))
    if not groups:
        logger.warning('No calendars are visible to the Calendar store; is the account added in Calendar.app?')
        return

    print('Calendars by account (copy titles into apple_calendars):')
    for source_title, titles in groups:
        print()
        for title in titles:
            print(f'[{source_title}] "{title}"')


@handler
def handler_ingest_transcript(url, account, title=None):
    '''Ingest a standalone Google Doc transcript from a Drive link (e.g. an interview you
    didn't attend) into the standard transcript + summary pipeline'''

    ic('ingesting transcript doc', url, account, title)

    config = load_config()

    try:
        result = transcriber.ingest_doc(url, config, account, title=title)
    except drive.DriveError as e:
        logger.error(str(e))
        return

    logger.info(f'Transcript saved to {ccolor.green(result["transcript_path"])}')
    logger.info(f'Summary saved to {ccolor.green(result["summary_path"])}')


@handler
async def handler_meet_transcripts():
    '''Ingest Google Meet transcripts + Gemini notes from past calendar events into transcript + summary files'''

    ic('ingesting meet transcripts')

    config = load_config()

    try:
        results = meet_ingest.ingest_once(config)
    except drive.DriveScopeError as e:
        logger.error(str(e))
        return
    except transcriber.AccountError as e:
        _exit_on_account_failure(e)

    if not results:
        logger.info('Nothing to ingest')
        return

    for result in results:
        logger.info(f'Transcript saved to {ccolor.green(result["transcript_path"])}')
        logger.info(f'Summary saved to {ccolor.green(result["summary_path"])}')


@handler
def handler_folder_ingest():
    '''Ingest .txt/.md transcripts/notes dropped into the configured `folder_ingest` directories
    into transcript + summary files, moving each processed file into a `processed/` subfolder'''

    ic('ingesting folder transcripts')

    config = load_config()

    try:
        results = folder_ingest.ingest_once(config)
    except transcriber.AccountError as e:
        _exit_on_account_failure(e)

    if not results:
        logger.info('Nothing to ingest')
        return

    for result in results:
        logger.info(f'Transcript saved to {ccolor.green(result["transcript_path"])}')
        logger.info(f'Summary saved to {ccolor.green(result["summary_path"])}')


@handler
async def handler_recover():
    '''Scan for orphaned in-progress recordings left behind by a crash, then process/ignore/delete them'''

    ic('scanning for orphaned recordings')

    candidates = recorder.list_orphan_candidates()
    valid_orphans = recorder.discard_invalid_orphans(candidates)

    if not valid_orphans:
        logger.info('Nothing to recover')
        return

    count = len(valid_orphans)
    noun = 'gravação pendente' if count == 1 else 'gravações pendentes'
    choice = input(f'{count} {noun} encontrada(s). Processar (p), Ignorar (i) ou Apagar (a)? [p/i/a]: ').strip().lower()

    if choice == 'p':
        for orphan_dir in valid_orphans:
            mic_path = os.path.join(orphan_dir, 'mic.wav')
            sys_path = os.path.join(orphan_dir, 'sys.wav')
            path = recorder.merge_and_cleanup(mic_path, sys_path, orphan_dir)
            logger.info(f'Recovered recording saved to {ccolor.green(path)}')

            result = await transcriber.transcribe(path)
            logger.info(f'Transcript saved to {ccolor.green(result["transcript_path"])}')
            logger.info(f'Summary saved to {ccolor.green(result["summary_path"])}')
    elif choice == 'a':
        for orphan_dir in valid_orphans:
            recorder.delete_orphan(orphan_dir)
        logger.info('Pending recordings deleted')
    else:
        logger.info('Pending recordings left untouched')
