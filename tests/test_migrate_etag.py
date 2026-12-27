"""migrate での、ETagによる変更のないファイルのダウンロードの省略のテスト"""

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import MagicMock, patch

import pytest
from lxml import etree
from typer.testing import CliRunner

from togura import migrate
from togura.cli import app

CLIENT = migrate.download_client()
JPCOAR = "https://github.com/JPCOAR/schema/blob/master/2.0/"
STATE = migrate.DOWNLOAD_STATE_FILENAME


class Server(ThreadingHTTPServer):
    """If-None-Match に対応し、受け取った値と応答のステータスコードを記録するサーバ"""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.data = b"%PDF-1.7 first"
        self.etag: str | None = '"v1"'
        self.status: int | None = None
        self.requests: list[tuple[str | None, int]] = []
        self.url = f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        server = self.server
        assert isinstance(server, Server)
        if self.path.startswith("/moved/"):
            self.send_response(302)
            self.send_header("Location", self.path.replace("/moved/", "/files/"))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        condition = self.headers.get("If-None-Match")
        status = server.status or 200
        if server.status is None and condition and condition == server.etag:
            status = 304
        server.requests.append((condition, status))
        body = server.data if status == 200 else b""
        self.send_response(status)
        if server.etag is not None:
            self.send_header("ETag", server.etag)
        if status != 304:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


@pytest.fixture
def server(monkeypatch):
    # プロキシが設定された環境でも、ローカルのサーバに直接接続する
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    with Server() as server:
        threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        ).start()
        yield server
        server.shutdown()


def download(server, tmp_path, path="/files/a.pdf", **kwargs):
    return migrate.download_file(CLIENT, f"{server.url}{path}", str(tmp_path), **kwargs)


def read_state(tmp_path):
    return json.loads((tmp_path / STATE).read_text(encoding="utf-8"))


@pytest.mark.parametrize("etag", ['"v1"', 'W/"v1"'])
@pytest.mark.parametrize("path", ["/files/a.pdf", "/moved/a.pdf"])
def test_unchanged_file_is_not_downloaded(server, tmp_path, etag, path):
    server.etag = etag
    first = download(server, tmp_path, path)
    assert download(server, tmp_path, path) == first
    assert server.requests == [(None, 200), (etag, 304)]
    assert (tmp_path / "a.pdf").read_bytes() == server.data
    # 一時ファイルが残らない
    assert sorted(p.name for p in tmp_path.iterdir()) == [STATE, "a.pdf"]


def test_changed_file_is_downloaded(server, tmp_path):
    download(server, tmp_path)
    server.data, server.etag = b"%PDF-1.7 second", '"v2"'
    download(server, tmp_path)
    assert (tmp_path / "a.pdf").read_bytes() == server.data
    download(server, tmp_path)
    assert server.requests == [(None, 200), ('"v1"', 200), ('"v2"', 304)]


@pytest.mark.parametrize("deleted", [False, True])
def test_locally_changed_file_is_downloaded(server, tmp_path, deleted):
    download(server, tmp_path)
    file = tmp_path / "a.pdf"
    if deleted:
        file.unlink()
    else:
        file.write_bytes(b"edited")
    download(server, tmp_path)
    assert server.requests[-1] == (None, 200)
    assert file.read_bytes() == server.data


def test_same_filename_from_another_url(server, tmp_path):
    download(server, tmp_path, "/files/1/a.pdf")
    download(server, tmp_path, "/files/2/a.pdf")
    assert server.requests == [(None, 200), (None, 200)]


def test_server_without_etag(server, tmp_path):
    server.etag = None
    download(server, tmp_path)
    download(server, tmp_path)
    assert server.requests == [(None, 200), (None, 200)]
    assert not (tmp_path / STATE).exists()


def test_old_state_is_removed_when_etag_disappears(server, tmp_path):
    download(server, tmp_path)
    server.etag = None
    download(server, tmp_path)
    assert read_state(tmp_path) == {}


@pytest.mark.parametrize(
    "content",
    [b"{", b"\xff", b"[]", b'{"a.pdf": 1}', b'{"a.pdf": {}}'],
)
def test_broken_state_is_ignored(server, tmp_path, content):
    download(server, tmp_path)
    (tmp_path / STATE).write_bytes(content)
    download(server, tmp_path)
    assert server.requests[-1] == (None, 200)
    assert read_state(tmp_path)["a.pdf"]["etag"] == '"v1"'


@pytest.mark.parametrize(
    "status, error",
    [(403, migrate.DownloadSkipped), (503, migrate.DownloadError)],
)
def test_failure_keeps_file_and_state(server, tmp_path, status, error):
    download(server, tmp_path)
    state = read_state(tmp_path)
    server.status = status
    with pytest.raises(error):
        download(server, tmp_path)
    assert (tmp_path / "a.pdf").read_bytes() == server.data
    assert read_state(tmp_path) == state


def test_unexpected_not_modified_is_skipped(server, tmp_path):
    """If-None-Match を送信していないのに 304 が返された場合は、保存済みとみなさない"""
    server.status = 304
    with pytest.raises(migrate.DownloadSkipped):
        download(server, tmp_path)


def test_force(server, tmp_path):
    download(server, tmp_path)
    download(server, tmp_path, force=True)
    assert server.requests == [(None, 200), (None, 200)]


@pytest.mark.parametrize("force", [False, True])
def test_migrate_twice(server, tmp_path, caplog, force):
    caplog.set_level(logging.INFO)
    record = MagicMock()
    record.xml = etree.fromstring(
        f"""<record xmlns="http://www.openarchives.org/OAI/2.0/"><header>
        <identifier>oai:repo.example.jp:1</identifier></header><metadata>
        <j:jpcoar xmlns:j="{JPCOAR}"><j:file><j:URI>{server.url}/files/a.pdf</j:URI>
        </j:file></j:jpcoar></metadata></record>"""
    )
    args = ["migrate", "--base-url", f"{server.url}/oai"]
    args += ["--export-dir", str(tmp_path / "export")]
    if force:
        args.append("--force-download")
    with patch.object(migrate, "Scythe") as scythe_cls:
        scythe_cls.return_value.list_records.side_effect = lambda **_: iter([record])
        for _ in range(2):
            assert CliRunner().invoke(app, args).exit_code == 0
    assert [status for _, status in server.requests] == [200, 200 if force else 304]
    assert ("not modified" in caplog.text) is not force
