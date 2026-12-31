"""FileTransport's response-ownership rules: several Python clients can
share one bridge folder (two run_bots, a diagnostic script, a leaked
poller from a reconnect), so each must take only the responses to its
own requests. Taking every file made each client steal the others'
answers — seen live as most requests timing out.
"""

import json
import os
import time

import pytest

from mt5.eabridge import transport_file
from mt5.eabridge.transport_file import FileTransport


def _request_line(request_id):
    return json.dumps({"type": "request", "id": request_id, "command": "account_info", "params": {}})


def _write_response(transport, request_id):
    path = transport.from_ea_dir / f"{request_id}.json"
    path.write_text(json.dumps({"type": "response", "id": request_id, "ok": True}))
    return path


@pytest.fixture
def transport(tmp_path):
    t = FileTransport(tmp_path)
    t.to_ea_dir.mkdir(parents=True)
    t.from_ea_dir.mkdir(parents=True)
    t.received = []
    t._on_line = t.received.append
    return t


def test_takes_the_response_to_its_own_request(transport):
    transport.send_line(_request_line("mine"))
    path = _write_response(transport, "mine")
    transport._poll_responses()
    assert len(transport.received) == 1
    assert not path.exists()


def test_leaves_another_clients_response_alone(transport):
    path = _write_response(transport, "someone-elses")
    transport._poll_responses()
    assert transport.received == []
    assert path.exists()


def test_deletes_an_unclaimed_response_once_it_is_stale(transport):
    path = _write_response(transport, "abandoned")
    old = time.time() - transport_file.ORPHAN_RESPONSE_MAX_AGE_SECONDS - 10
    os.utime(path, (old, old))
    transport._poll_responses()
    assert transport.received == []
    assert not path.exists()


def test_forgets_a_request_id_whose_response_never_came(transport, monkeypatch):
    transport.send_line(_request_line("lost"))
    later = time.time() + transport_file.ORPHAN_RESPONSE_MAX_AGE_SECONDS + 10
    monkeypatch.setattr(transport_file.time, "time", lambda: later)
    transport._poll_responses()
    assert "lost" not in transport._outstanding_ids


def test_two_clients_on_one_folder_each_get_their_own_response(tmp_path):
    a, b = FileTransport(tmp_path), FileTransport(tmp_path)
    a.to_ea_dir.mkdir(parents=True)
    a.from_ea_dir.mkdir(parents=True)
    got_a, got_b = [], []
    a._on_line, b._on_line = got_a.append, got_b.append

    a.send_line(_request_line("for-a"))
    b.send_line(_request_line("for-b"))
    _write_response(a, "for-a")
    _write_response(a, "for-b")

    b._poll_responses()  # b polls first and must not swallow a's answer
    a._poll_responses()
    assert [json.loads(x)["id"] for x in got_a] == ["for-a"]
    assert [json.loads(x)["id"] for x in got_b] == ["for-b"]
