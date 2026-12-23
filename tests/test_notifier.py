import logging
import subprocess
from types import SimpleNamespace

import pytest

from meet_recorder import notifier

BINARY = '/opt/homebrew/bin/terminal-notifier'


@pytest.fixture
def calls(monkeypatch):
    '''Stub subprocess.run; `outcomes` maps a binary to an exit status or an exception.'''
    recorded = SimpleNamespace(args=[], kwargs=[], outcomes={})

    def fake_run(args, **kwargs):
        recorded.args.append(args)
        recorded.kwargs.append(kwargs)
        outcome = recorded.outcomes.get(args[0], 0)
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(returncode=outcome, stderr=b'nope')

    monkeypatch.setattr(notifier.subprocess, 'run', fake_run)
    monkeypatch.setattr(notifier.shutil, 'which', lambda name: BINARY)
    return recorded


def _binaries(calls):
    return [args[0] for args in calls.args]


def test_send_uses_terminal_notifier_exactly_once(calls):
    notifier.send('App', 'Sub', 'Body')

    assert calls.args == [[BINARY, '-title', '\\App', '-subtitle', '\\Sub', '-message', '\\Body']]
    assert calls.kwargs[0]['stdin'] == subprocess.DEVNULL
    assert calls.kwargs[0]['timeout'] == notifier.TIMEOUT_SECONDS
    assert not calls.kwargs[0].get('shell')


def test_send_passes_group_and_click_command(calls):
    notifier.send('App', 'Sub', 'Body', group='g', click_command='/usr/bin/open x')

    assert calls.args[0][-4:] == ['-group', 'g', '-execute', '\\/usr/bin/open x']


def test_send_falls_back_when_terminal_notifier_is_missing(calls, monkeypatch):
    monkeypatch.setattr(notifier.shutil, 'which', lambda name: None)

    notifier.send('App', 'Sub', 'Body', group='g', click_command='x')

    assert _binaries(calls) == ['/usr/bin/osascript']
    assert calls.args[0][-3:] == ['App', 'Sub', 'Body']


@pytest.mark.parametrize('outcome', [2, OSError('gone'), subprocess.TimeoutExpired('x', 1)])
def test_send_falls_back_when_terminal_notifier_fails(calls, outcome):
    calls.outcomes[BINARY] = outcome

    notifier.send('App', 'Sub', 'Body')

    assert _binaries(calls) == [BINARY, '/usr/bin/osascript']


def test_send_logs_the_text_when_every_channel_fails(calls, caplog):
    calls.outcomes = {BINARY: 1, '/usr/bin/osascript': OSError('gone')}

    with caplog.at_level(logging.WARNING):
        notifier.send('App', 'Sub', 'Body')

    assert 'Sub: Body' in caplog.text


@pytest.mark.parametrize('text', ['[x]', '(x)', '{x}', '"x"', '-x', '<x>', '\\x', 'ação "é" $(id) `id`'])
def test_special_characters_are_passed_as_plain_arguments(calls, text):
    calls.outcomes[BINARY] = 1

    notifier.send('App', text, text)

    preferred, fallback = calls.args
    assert preferred[-1] == '\\' + text
    assert fallback[-1] == text
    # The script itself is constant: the text never becomes part of it.
    assert [arg for arg in fallback if arg in notifier.OSASCRIPT_LINES] == list(notifier.OSASCRIPT_LINES)


def test_remove_targets_the_group(calls):
    notifier.remove('g')

    assert calls.args == [[BINARY, '-remove', 'g']]


def test_remove_is_a_no_op_without_terminal_notifier(calls, monkeypatch):
    monkeypatch.setattr(notifier.shutil, 'which', lambda name: None)

    notifier.remove('g')

    assert calls.args == []


def test_remove_never_raises(calls):
    calls.outcomes[BINARY] = OSError('gone')

    notifier.remove('g')
