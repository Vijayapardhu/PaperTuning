"""arXiv client behaviour tests (plain asserts, no framework).

Run:  python tests/test_arxiv_retry.py

Covers the fix for the 30s-timeout streak in run.log:
  * the read timeout is 60s with a 10s connect deadline (long arXiv queries were
    aborted at 30s);
  * a timeout is retried once with jittered backoff before arXiv is marked failed;
  * 429/503 still back off and retry, and a 200 response is returned as XML.
"""

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import utils.scholar_utils as su  # noqa: E402


class _Recorder:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _ok():
    return SimpleNamespace(status_code=200, content=b"<root><entry/></root>", headers={})


def _reset():
    su._ARXIV_FAILURE_STREAK = 0
    su._ARXIV_DISABLED_UNTIL = 0.0
    su._ARXIV_LAST_CALL_AT = 0.0


def _run(outcomes):
    _reset()
    recorder = _Recorder(outcomes)
    original_get = su.requests.get
    original_sleep = su.time.sleep
    sleeps = []
    su.requests.get = recorder
    su.time.sleep = lambda seconds: sleeps.append(seconds)
    try:
        element = su._arxiv_request({"search_query": "all:intent", "max_results": 1})
        streak = su._ARXIV_FAILURE_STREAK
    finally:
        su.requests.get = original_get
        su.time.sleep = original_sleep
        _reset()
    return element, recorder.calls, sleeps, streak


def test_timeout_is_60s_with_fast_connect():
    element, calls, _, _ = _run([_ok()])
    assert element is not None
    assert calls[0]["timeout"] == (su._ARXIV_CONNECT_TIMEOUT, su._ARXIV_TIMEOUT_SECONDS), calls
    assert calls[0]["timeout"] == (10.0, 60.0), calls
    print("TEST 1 PASS: arXiv timeout=(10s connect, 60s read)")


def test_timeout_retried_once_with_backoff():
    element, calls, sleeps, _ = _run([TimeoutError("read timed out"), _ok()])
    assert element is not None, "retry after a timeout did not succeed"
    assert len(calls) == 2, [c["timeout"] for c in calls]
    # The first sleep is the retry backoff; later sleeps are arXiv's 3s request
    # spacing between attempts.
    assert 10.0 <= sleeps[0] <= 12.0, sleeps
    print("TEST 2 PASS: timeout retried once after %.1fs backoff; second call succeeded"
          % sleeps[0])


def test_two_timeouts_mark_failure():
    element, calls, _, streak = _run(
        [TimeoutError("read timed out"), TimeoutError("read timed out")]
    )
    assert element is None, "two timeouts must give up"
    assert len(calls) == su._ARXIV_TIMEOUT_ATTEMPTS, len(calls)
    assert streak == 1, streak
    print("TEST 3 PASS: two consecutive timeouts give up and record one failure")


def test_429_retries_then_succeeds():
    too_many = SimpleNamespace(status_code=429, content=b"", headers={"Retry-After": "1"})
    element, calls, sleeps, _ = _run([too_many, _ok()])
    assert element is not None, "429 retry did not succeed"
    assert len(calls) == 2, len(calls)
    assert sleeps and 1.0 <= sleeps[0] <= 2.1, sleeps
    print("TEST 4 PASS: 429 honours Retry-After (%.1fs) and retries" % sleeps[0])


def main():
    test_timeout_is_60s_with_fast_connect()
    test_timeout_retried_once_with_backoff()
    test_two_timeouts_mark_failure()
    test_429_retries_then_succeeds()
    print("\nALL 4 ARXIV TESTS PASSED")


if __name__ == "__main__":
    main()
