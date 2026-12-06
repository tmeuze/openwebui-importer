import importlib.util
import io
import json
import os
import sys
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(__file__))
SCRIPT = os.path.join(ROOT_DIR, "scripts", "download_export_from_manifest.py")

_spec = importlib.util.spec_from_file_location("download_export_from_manifest", SCRIPT)
dce = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dce)

CREATED = datetime(2026, 12, 6, 7, 0, 15, tzinfo=timezone.utc)
CREATED_TEXT = "2026-12-06T07:00:15.971832+00:00"


def _zip_bytes(name="conversations.json", body="[]"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, body)
    return buf.getvalue()


class FakeResponse(io.BytesIO):
    def __init__(self, body, url):
        super().__init__(body)
        self._url = url

    def geturl(self):
        return self._url


def _opener(payloads, calls=None, headers=None):
    def open_url(req, timeout=None):
        url = req.full_url
        if calls is not None:
            calls.append(url)
        if headers is not None:
            headers.update(req.headers)
        return FakeResponse(payloads[url], url)

    return open_url


def test_request_sends_a_browser_user_agent(tmp_path):
    url = "https://claude.ai/export/a/download/b"
    seen = {}
    dce.download_one(url, str(tmp_path / "a.zip"), _opener({url: _zip_bytes()}, headers=seen))
    # urllib stores header names capitalised, e.g. "User-agent".
    user_agent = {k.lower(): v for k, v in seen.items()}.get("user-agent", "")
    assert user_agent == dce.USER_AGENT
    assert "Python-urllib" not in user_agent


def _manifest(tmp_path, files, created_at=CREATED_TEXT):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"created_at": created_at, "data_files": files}), encoding="utf-8")
    return str(path)


def _entry(category, url):
    return {"category": category, "part": 0, "filename": f"{category}-000.zip", "export_url": url}


class _Tty:
    def isatty(self):
        return True


def test_refuses_links_outside_claude_ai(tmp_path):
    dest = tmp_path / "x.zip"
    with pytest.raises(ValueError):
        dce.download_one("https://example.com/export.zip", str(dest), _opener({}))
    assert not dest.exists()


def test_refuses_plain_http(tmp_path):
    with pytest.raises(ValueError):
        dce.download_one("http://claude.ai/export/x.zip", str(tmp_path / "x.zip"), _opener({}))


def test_redirect_off_claude_ai_is_refused(tmp_path):
    url = "https://claude.ai/export/a/download/b"

    def opener(u, timeout=None):
        return FakeResponse(_zip_bytes(), "https://evil.example/steal.zip")

    dest = tmp_path / "a.zip"
    with pytest.raises(ValueError, match="redirected"):
        dce.download_one(url, str(dest), opener)
    assert not dest.exists()
    assert not (tmp_path / "a.zip.part").exists()


def test_non_zip_response_is_rejected(tmp_path):
    url = "https://claude.ai/export/a/download/b"
    dest = tmp_path / "a.zip"
    with pytest.raises(ValueError, match="not a zip"):
        dce.download_one(url, str(dest), _opener({url: b"<html>expired</html>"}))
    assert not dest.exists()
    assert not (tmp_path / "a.zip.part").exists()


def test_safe_filename_drops_directories():
    assert dce.safe_filename({"filename": "../../etc/evil.zip"}) == "evil.zip"
    with pytest.raises(ValueError):
        dce.safe_filename({"filename": ".."})


def test_downloads_every_file_with_yes(tmp_path):
    urls = {
        "https://claude.ai/export/x/download/1": _zip_bytes("conversations.json"),
        "https://claude.ai/export/x/download/2": _zip_bytes("design.json"),
    }
    manifest = _manifest(tmp_path, [
        _entry("conversations", "https://claude.ai/export/x/download/1"),
        _entry("design_chats", "https://claude.ai/export/x/download/2"),
    ])
    outdir = tmp_path / "out"
    code = dce.main([manifest, "--outdir", str(outdir), "--yes"],
                    opener=_opener(urls), now=CREATED + timedelta(hours=1))
    assert code == 0
    assert zipfile.is_zipfile(outdir / "conversations-000.zip")
    assert zipfile.is_zipfile(outdir / "design_chats-000.zip")


def test_existing_zip_is_kept_and_not_fetched_again(tmp_path):
    url = "https://claude.ai/export/x/download/1"
    outdir = tmp_path / "out"
    outdir.mkdir()
    (outdir / "conversations-000.zip").write_bytes(_zip_bytes())
    calls = []
    manifest = _manifest(tmp_path, [_entry("conversations", url)])
    code = dce.main([manifest, "--outdir", str(outdir), "--yes"],
                    opener=_opener({}, calls), now=CREATED + timedelta(hours=1))
    assert code == 0
    assert calls == []


def test_expired_manifest_downloads_nothing(tmp_path):
    url = "https://claude.ai/export/x/download/1"
    calls = []
    manifest = _manifest(tmp_path, [_entry("conversations", url)])
    outdir = tmp_path / "out"
    code = dce.main([manifest, "--outdir", str(outdir), "--yes"],
                    opener=_opener({}, calls), now=CREATED + timedelta(hours=25))
    assert code == 1
    assert calls == []
    assert not outdir.exists()


def test_non_interactive_run_without_yes_downloads_nothing(tmp_path, monkeypatch):
    url = "https://claude.ai/export/x/download/1"
    calls = []
    manifest = _manifest(tmp_path, [_entry("conversations", url)])
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    code = dce.main([manifest, "--outdir", str(tmp_path / "out")],
                    opener=_opener({}, calls), now=CREATED + timedelta(hours=1))
    assert code == 2
    assert calls == []


def test_declining_the_prompt_downloads_nothing(tmp_path, monkeypatch):
    url = "https://claude.ai/export/x/download/1"
    calls = []
    manifest = _manifest(tmp_path, [_entry("conversations", url)])
    monkeypatch.setattr(sys, "stdin", _Tty())
    code = dce.main([manifest, "--outdir", str(tmp_path / "out")],
                    opener=_opener({}, calls), now=CREATED + timedelta(hours=1),
                    input_fn=lambda _prompt: "n")
    assert code == 0
    assert calls == []


def test_accepting_the_prompt_downloads(tmp_path, monkeypatch):
    url = "https://claude.ai/export/x/download/1"
    manifest = _manifest(tmp_path, [_entry("conversations", url)])
    monkeypatch.setattr(sys, "stdin", _Tty())
    outdir = tmp_path / "out"
    code = dce.main([manifest, "--outdir", str(outdir)],
                    opener=_opener({url: _zip_bytes()}), now=CREATED + timedelta(hours=1),
                    input_fn=lambda _prompt: "y")
    assert code == 0
    assert zipfile.is_zipfile(outdir / "conversations-000.zip")
