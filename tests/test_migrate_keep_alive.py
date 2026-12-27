"""migrate でのファイルのダウンロードの、接続の再利用（keep-alive）のテスト"""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import MagicMock, patch

import pytest
from lxml import etree

from togura import migrate

DATA = b"%PDF-1.7 " + bytes(range(256)) * 10
JPCOAR = "https://github.com/JPCOAR/schema/blob/master/2.0/"


class Server(ThreadingHTTPServer):
    """接続の数とリクエストの内容を記録するサーバ"""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.connections = 0
        self.requests: list[tuple[str, str | None]] = []
        self.drop = False
        self.url = f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        assert isinstance(self.server, Server)
        self.server.connections += 1

    def do_GET(self):
        assert isinstance(self.server, Server)
        self.server.requests.append((self.path, self.headers.get("Cookie")))
        redirect = self.path.startswith("/files/")
        body = b"" if redirect else DATA
        self.send_response(302 if redirect else 200)
        if redirect:
            self.send_header("Location", self.path.replace("/files/", "/storage/"))
            self.send_header("Set-Cookie", f"name={self.path[-5]}; Path=/")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        if self.server.drop:
            # Connection: close ヘッダを送信せずに切断する
            self.close_connection = True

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


def run_migrate(server, tmp_path, monkeypatch, paths):
    """paths のファイルを1件ずつ持つ資料を移行し、保存したファイルの内容を返す"""
    monkeypatch.setattr(migrate.time, "sleep", lambda seconds: None)
    records = []
    for number, path in enumerate(paths, 1):
        record = MagicMock()
        record.xml = etree.fromstring(
            f"""<record xmlns="http://www.openarchives.org/OAI/2.0/"><header>
            <identifier>oai:repo.example.jp:{number}</identifier></header><metadata>
            <j:jpcoar xmlns:j="{JPCOAR}"><j:file><j:URI>{server.url}{path}</j:URI></j:file>
            </j:jpcoar></metadata></record>"""
        )
        records.append(record)
    with patch.object(migrate, "Scythe") as scythe_cls:
        scythe_cls.return_value.list_records.return_value = iter(records)
        problems = migrate.migrate(
            f"{server.url}/oai",
            "jpcoar_2.0",
            "2000-01-01",
            "2100-01-01",
            str(tmp_path / "export"),
            False,
        )
    assert problems == []
    return [file.read_bytes() for file in (tmp_path / "export").glob("*/*.pdf")]


def test_reuses_connection_between_records(server, tmp_path, monkeypatch):
    paths = ["/storage/1.pdf", "/storage/2.pdf", "/storage/3.pdf"]
    assert run_migrate(server, tmp_path, monkeypatch, paths) == [DATA] * 3
    assert server.connections == 1


def test_cookies_are_not_shared_between_files(server, tmp_path, monkeypatch):
    """Cookieはリダイレクト先には送信し、次のファイルには送信しない"""
    paths = ["/files/1.pdf", "/files/2.pdf"]
    assert run_migrate(server, tmp_path, monkeypatch, paths) == [DATA] * 2
    assert server.requests == [
        ("/files/1.pdf", None),
        ("/storage/1.pdf", "name=1"),
        ("/files/2.pdf", None),
        ("/storage/2.pdf", "name=2"),
    ]


def test_reconnects_after_server_closes_connection(server, tmp_path, monkeypatch):
    server.drop = True
    paths = ["/storage/1.pdf", "/storage/2.pdf", "/storage/3.pdf"]
    assert run_migrate(server, tmp_path, monkeypatch, paths) == [DATA] * 3
    assert server.connections == 3
