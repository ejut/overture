import hashlib
import time

import httpx
import pytest

from overture.config import Settings
from overture.integrations.navidrome import NavidromeClient, NavidromeError, RescanNotifier


def client(handler: httpx.MockTransport) -> NavidromeClient:
    return NavidromeClient("http://nd:4533/", "ella", "s3cret", transport=handler)


def ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"subsonic-response": {"status": "ok", "version": "1.16.1"}})


def test_start_scan_uses_token_auth_and_never_sends_the_password() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok(request)

    client(httpx.MockTransport(handler)).start_scan()
    (req,) = seen
    q = req.url.params
    assert req.url.path == "/rest/startScan" and req.url.host == "nd"
    assert q["u"] == "ella" and q["f"] == "json" and q["fullScan"] == "false"
    assert q["t"] == hashlib.md5(("s3cret" + q["s"]).encode()).hexdigest()
    assert "s3cret" not in str(req.url)


def test_subsonic_error_in_a_200_response_is_raised() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = {"status": "failed", "error": {"code": 40, "message": "Wrong username or password"}}
        return httpx.Response(200, json={"subsonic-response": body})

    with pytest.raises(NavidromeError, match="Wrong username"):
        client(httpx.MockTransport(handler)).ping()


def test_transport_errors_do_not_leak_the_auth_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(NavidromeError) as exc:
        client(httpx.MockTransport(handler)).ping()
    assert "t=" not in str(exc.value) and "ConnectError" in str(exc.value)


def test_from_settings_requires_all_credentials() -> None:
    assert NavidromeClient.from_settings(Settings()) is None
    assert (
        NavidromeClient.from_settings(Settings(navidrome_url="http://x", navidrome_user="u"))
        is None
    )
    full = Settings(navidrome_url="http://x", navidrome_user="u", navidrome_password="p")
    assert NavidromeClient.from_settings(full) is not None


def notifier(
    calls: list[int], *, debounce: float, max_wait: float = 60.0, fail: bool = False
) -> RescanNotifier:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if fail:
            return httpx.Response(500)
        return ok(request)

    settings = Settings(
        navidrome_url="http://nd",
        navidrome_user="u",
        navidrome_password="p",
        rescan_debounce_seconds=debounce,
    )
    return RescanNotifier(
        lambda: settings,
        max_wait=max_wait,
        client_factory=lambda s: NavidromeClient(
            "http://nd", "u", "p", transport=httpx.MockTransport(handler)
        ),
    )


def wait_for(cond, timeout: float = 3.0) -> None:  # type: ignore[no-untyped-def]
    end = time.monotonic() + timeout
    while time.monotonic() < end and not cond():
        time.sleep(0.01)


def test_burst_of_requests_causes_one_scan() -> None:
    calls: list[int] = []
    n = notifier(calls, debounce=0.1)
    for _ in range(5):
        n.request()
        time.sleep(0.02)
    assert n.pending()
    wait_for(lambda: n.last is not None)
    time.sleep(0.2)
    assert len(calls) == 1 and n.last and n.last.ok and not n.pending()


def test_max_wait_caps_postponement() -> None:
    calls: list[int] = []
    n = notifier(calls, debounce=0.3, max_wait=0.25)
    start = time.monotonic()
    n.request()
    time.sleep(0.15)
    n.request()  # would push to +0.45s, but the cap is 0.25s after the first request
    wait_for(lambda: n.last is not None)
    assert time.monotonic() - start < 0.4


def test_unconfigured_is_a_noop() -> None:
    n = RescanNotifier(lambda: Settings())
    n.request()
    assert not n.pending() and n.last is None
    assert n.rescan_now().ok is False


def test_failure_is_recorded_not_raised() -> None:
    n = notifier([], debounce=0.01, fail=True)
    outcome = n.rescan_now()
    assert not outcome.ok and n.last is outcome


def test_stop_drops_pending() -> None:
    calls: list[int] = []
    n = notifier(calls, debounce=0.05)
    n.request()
    n.stop()
    time.sleep(0.15)
    assert calls == [] and not n.pending()
