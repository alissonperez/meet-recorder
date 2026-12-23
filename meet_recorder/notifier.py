'''Desktop notifications that don't depend on how the app was launched.

`rumps.notification` needs an app bundle's Info.plist, which a Poetry virtualenv lacks, so
delivery goes through `terminal-notifier` when installed (it adds replacement, removal, and a
click action) and falls back to macOS's own `osascript`.

Both calls block until the notifier exits or times out: call them from a background thread.
'''

import logging
import shutil
import subprocess

logger = logging.getLogger(__name__)

# Longer than terminal-notifier's own 10s wait for the notification service, so it gets to
# report that failure itself instead of being killed.
TIMEOUT_SECONDS = 15

# Text arrives as `argv`, never interpolated into the script.
OSASCRIPT_LINES = (
    'on run argv',
    'display notification (item 3 of argv) with title (item 1 of argv) subtitle (item 2 of argv)',
    'end run',
)


class _DeliveryError(Exception):
    pass


def _run(args):
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT_SECONDS)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise _DeliveryError(str(e))
    if result.returncode != 0:
        stderr = result.stderr.decode(errors='replace').strip()
        raise _DeliveryError(f'exit status {result.returncode}: {stderr}')


def _escape(value):
    '''Protect a value from terminal-notifier's argument parsing.

    It reads values as property lists, so one beginning with `[`, `(`, `{`, `"`, `-` or `<` is
    rejected or altered. It strips one leading backslash from any value, so adding one is
    always safe.'''
    return f'\\{value}'


def _terminal_notifier():
    return shutil.which('terminal-notifier')


def send(title, subtitle, message, group=None, click_command=None):
    '''Show a notification through the first channel that works; never raises.

    `group` makes it replace the previous notification of the same group, and `click_command`
    is a shell command run on click. Both are ignored by the `osascript` fallback.'''
    binary = _terminal_notifier()
    if binary is not None:
        args = [
            binary, '-title', _escape(title), '-subtitle', _escape(subtitle), '-message', _escape(message),
        ]
        if group is not None:
            args += ['-group', group]
        if click_command is not None:
            args += ['-execute', _escape(click_command)]
        try:
            _run(args)
            return
        except _DeliveryError as e:
            logger.debug(f'terminal-notifier failed, falling back to osascript: {e}')

    script = [arg for line in OSASCRIPT_LINES for arg in ('-e', line)]
    try:
        _run(['/usr/bin/osascript', *script, title, subtitle, message])
    except _DeliveryError as e:
        logger.warning(f'Notification failed ({subtitle}: {message}): {e}')


def remove(group):
    '''Remove a group's notification from Notification Center, where supported; never raises.'''
    binary = _terminal_notifier()
    if binary is None:
        return
    try:
        _run([binary, '-remove', group])
    except _DeliveryError as e:
        logger.debug(f'Could not remove notification group {group}: {e}')
