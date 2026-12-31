"""Обновление по команде пользователя. Все ответы GitHub в тестах синтетические."""
from hashlib import sha256
from io import BytesIO
import json
from types import SimpleNamespace
from urllib.request import Request

import pytest

from review import updates as u
from test_sharing import admin, app, owner


BASE = "/api/updates"
CHECK = BASE + "/check"
DOWNLOAD = BASE + "/download"
DATA = b"synthetic " * 33000
DIGEST = sha256(DATA).hexdigest()
PAYLOAD = {"version": "1.10.0", "sha256": DIGEST}
PLATFORMS = [
    ("win32", "AMD64", "Sverka-Setup.exe"),
    ("darwin", "arm64", "Sverka-macOS-Apple-Silicon.dmg"),
    ("darwin", "x86_64", "Sverka-macOS-Intel.dmg"),
    ("linux", "x86_64", "Sverka-Linux-x64.AppImage"),
]


def metadata(**changes):
    assets = [dict(name=name, state="uploaded", size=len(DATA), digest="sha256:" + DIGEST)
              for _, _, name in PLATFORMS]
    return dict(dict(tag_name="v1.10.0", draft=False, prerelease=False, assets=assets), **changes)


def stream(content, *, status=200, size=None):
    response = BytesIO(content)
    response.status = status
    response.headers = {"Content-Length": str(len(content) if size is None else size)}
    return response


def system(monkeypatch, os_name, cpu):
    monkeypatch.setattr(u, "sys", SimpleNamespace(platform=os_name))
    monkeypatch.setattr(u, "platform", SimpleNamespace(machine=lambda: cpu))


@pytest.fixture(autouse=True)
def net(monkeypatch):
    state = SimpleNamespace(now=1000, urls=[], body=metadata(), package=lambda: stream(DATA))

    def open_response(req, timeout):
        assert timeout > 0
        assert req.get_method() == "GET" and req.data is None
        assert set(k.lower() for k, _ in req.header_items()) == {"user-agent", "accept-encoding"}
        state.urls.append(req.full_url)
        if req.full_url == u.LATEST:
            if isinstance(state.body, Exception):
                raise state.body
            raw = state.body if isinstance(state.body, bytes) else json.dumps(state.body).encode()
            return stream(raw)
        return state.package()

    system(monkeypatch, "win32", "AMD64")
    monkeypatch.setattr(u, "build_opener", lambda redirects: SimpleNamespace(open=open_response))
    monkeypatch.setattr(u, "monotonic", lambda: state.now)
    monkeypatch.setattr(u, "VERSION", "1.2.0")
    return state


@pytest.mark.parametrize("os_name,cpu,name", PLATFORMS)
def test_all_platforms_use_only_their_verified_installer(monkeypatch, net, owner, os_name, cpu, name):
    system(monkeypatch, os_name, cpu)
    client = owner.client
    assert client.get(BASE).json["current"] == "1.2.0"
    assert client.post(DOWNLOAD, json=PAYLOAD).status_code == 409
    assert not net.urls
    info = client.post(CHECK, json={}).json
    assert info["available"] and info["latest"] == "1.10.0"
    assert info["asset"] == {"name": name, "size": len(DATA), "sha256": DIGEST}
    assert info["page"] == u.RELEASES + "/tag/v1.10.0"
    with client.post(DOWNLOAD, json=PAYLOAD) as result:
        assert result.status_code == 200 and result.data == DATA
        assert result.content_length == len(DATA)
        assert result.headers["Content-Disposition"] == "attachment; filename=" + name
        assert result.headers["Cache-Control"] == "no-store"
    assert net.urls == [u.LATEST, u.RELEASES + "/download/v1.10.0/" + name]


def test_requires_logged_in_account_and_local_request(net, app, admin):
    guest = app.test_client()
    assert guest.get(BASE).status_code == 401
    assert guest.post(CHECK, json={}).status_code == 401
    assert guest.post(DOWNLOAD, json=PAYLOAD).status_code == 401
    client = admin.client
    assert client.post(CHECK, json={}, headers={"Origin": "https://example.org"}).status_code == 403
    assert client.post(CHECK, json={}, headers={"X-Sverka-User": "other"}).status_code == 401
    assert client.post(CHECK, json={"contract": "test"}).status_code == 400
    assert client.get(CHECK).status_code == 405
    assert not net.urls


@pytest.mark.parametrize("tag", ["v1.2.0", "v1.1.9", "v0.10.0"])
def test_same_or_older_version_not_offered(tag):
    result = u.describe(metadata(tag_name=tag))
    assert not result["available"] and result["asset"] is None


@pytest.mark.parametrize("changes", [
    {"draft": True}, {"prerelease": True}, {"tag_name": "v1.2.2-beta"},
    {"tag_name": "v2.00.0"}, {"tag_name": "v2.0.0/other"}, {"assets": None},
])
def test_bad_release_metadata(changes):
    with pytest.raises(ValueError):
        u.describe(metadata(**changes))


@pytest.mark.parametrize("change", [
    {"size": 0}, {"size": True}, {"size": u.MAX_SIZE + 1}, {"digest": None},
    {"digest": "sha256:" + "0" * 63}, {"state": "starter"}, {"name": "other.exe"},
])
def test_unsupported_or_unverified_packages_not_downloadable(change):
    data = metadata()
    data["assets"][0].update(change)
    assert u.describe(data)["asset"] is None


def test_duplicate_or_unsupported_package(monkeypatch):
    data = metadata()
    data["assets"].append(data["assets"][0])
    assert u.describe(data)["asset"] is None
    system(monkeypatch, "linux", "aarch64")
    assert u.describe(metadata())["asset"] is None


@pytest.mark.parametrize("url", [
    "http://release-assets.githubusercontent.com/file",
    "https://example.org/file", "https://objects.githubusercontent.com.example.org/file",
])
def test_refuse_untrusted_redirects(url):
    with pytest.raises(ValueError):
        u._Redirects().redirect_request(Request(u.RELEASES), None, 302, "", {}, url)


def test_api_is_not_redirected_and_release_redirect_works():
    valid = "https://release-assets.githubusercontent.com/file"
    with pytest.raises(ValueError):
        u._Redirects().redirect_request(Request(u.LATEST), None, 302, "", {}, valid)
    assert u._Redirects().redirect_request(Request(u.RELEASES), None, 302, "", {}, valid).full_url == valid


def test_manual_check_cache_expires_and_new_version_must_be_verified(net, admin):
    client = admin.client
    for _ in range(2):
        assert client.post(CHECK, json={}).status_code == 200
    assert net.urls == [u.LATEST]
    assert client.post(DOWNLOAD, json=dict(PAYLOAD, url="https://example.org")).status_code == 400
    assert client.post(DOWNLOAD, json=dict(PAYLOAD, version="0.9.9")).status_code == 409
    assert client.post(DOWNLOAD, json=dict(PAYLOAD, sha256="0"*64)).status_code == 409
    net.now += u.DOWNLOAD_WINDOW
    assert client.post(DOWNLOAD, json=PAYLOAD).status_code == 409
    assert net.urls == [u.LATEST]
    net.body = metadata(tag_name="v2.0.0")
    assert client.post(CHECK, json={}).json["latest"] == "2.0.0"
    assert client.post(DOWNLOAD, json=PAYLOAD).status_code == 409
    assert net.urls == [u.LATEST, u.LATEST]


def test_resilient_to_offline_and_malformed_refresh(net, admin):
    client = admin.client
    assert client.post(CHECK, json={}).status_code == 200
    net.now += u.CHECK_INTERVAL
    for problem in (OSError("private"), TimeoutError(), b"{", b" " * (u.MAX_INFO + 1)):
        net.body = problem
        response = client.post(CHECK, json={})
        assert response.status_code == 502 and "private" not in response.json["error"]
        assert client.post(DOWNLOAD, json=PAYLOAD).status_code == 409
    net.body = metadata()
    assert client.post(CHECK, json={}).status_code == 200


def test_incomplete_bad_checksum_and_invalid_http_never_delivered(net, admin):
    client = admin.client
    for bad in (stream(DATA, status=206), stream(DATA[:-1], size=len(DATA)),
                stream(DATA + b"extra", size=len(DATA)), stream(b"!" + DATA[1:]),
                stream(DATA, size=1)):
        assert client.post(CHECK, json={}).status_code == 200
        net.package = lambda: bad
        response = client.post(DOWNLOAD, json=PAYLOAD)
        assert bad.closed and response.status_code == 502
        assert "Content-Disposition" not in response.headers and response.is_json
        assert client.post(DOWNLOAD, json=PAYLOAD).status_code == 409
