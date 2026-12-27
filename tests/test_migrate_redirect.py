"""migrate でのファイルのダウンロードの、リダイレクトのテスト（ローカルのHTTPサーバを使用する）"""

import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from togura import migrate

CLIENT = migrate.download_client()
DATA = b"%PDF-1.7 " + bytes(range(256)) * 10
HTML = b"<html>login</html>"
# パス: (ステータスコード, Content-Type, 転送先または本文)
ROUTES = {
    "/files/moved.pdf": (302, None, "/storage/abc123?signature=x"),
    "/files/twice.pdf": (301, None, "/files/moved.pdf"),
    "/files/restricted.pdf": (302, None, "/login?next=/files/restricted.pdf"),
    "/files/page.html": (302, None, "/login"),
    "/files/missing.pdf": (302, None, "/none"),
    "/files/busy.pdf": (302, None, "/busy"),
    "/files/loop.pdf": (302, None, "/files/loop.pdf"),
    # Locationヘッダに、エンコードされていない日本語（UTF-8）を含む
    "/files/japanese.pdf": (302, None, "/storage/論文.pdf".encode().decode("latin-1")),
    "/files/broken.pdf": (302, None, "/truncated"),
    "/storage/%E8%AB%96%E6%96%87.pdf": (200, "application/pdf", DATA),
    "/files/%E8%AB%96%E6%96%87.pdf": (200, "application/pdf", DATA),
    "/truncated": (200, "application/pdf", DATA),
    "/files/direct.pdf": (200, "text/html", DATA),
    "/storage/abc123": (200, "application/pdf", DATA),
    "/login": (200, "text/html; charset=utf-8", HTML),
    "/busy": (503, None, b""),
}


class Server(ThreadingHTTPServer):
    """リクエストのパスを記録するサーバ"""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.paths: list[str] = []
        self.url = f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        assert isinstance(self.server, Server)
        self.server.paths.append(self.path)
        status, content_type, body = ROUTES.get(
            self.path.split("?")[0], (404, None, b"")
        )
        self.send_response(status)
        if isinstance(body, str):
            self.send_header("Location", body)
            body = b""
        if content_type:
            self.send_header("Content-Type", content_type)
        # /truncated は、Content-Length よりも短いデータを送信して切断する
        extra = 100 if self.path == "/truncated" else 0
        self.send_header("Content-Length", str(len(body) + extra))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


@pytest.fixture
def server(monkeypatch):
    # プロキシが設定された環境でも、ローカルのサーバに直接接続する
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    with Server() as server:
        # shutdown() の待ち時間を短くするため、確認の間隔を短くする
        threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        ).start()
        yield server
        server.shutdown()


@pytest.mark.parametrize("name", ["moved.pdf", "twice.pdf", "japanese.pdf"])
def test_follows_redirect(server, tmp_path, name):
    """転送先からダウンロードし、転送元のURLのファイル名で保存する"""
    path = migrate.download_file(CLIENT, f"{server.url}/files/{name}", str(tmp_path))
    assert path == str(tmp_path / name)
    assert (tmp_path / name).read_bytes() == DATA
    assert os.listdir(tmp_path) == [name]


def test_skips_redirect_to_login_page(server, tmp_path):
    """ログイン画面のHTMLを、本文ファイルとして保存しない"""
    (tmp_path / "restricted.pdf").write_bytes(b"saved")
    with pytest.raises(migrate.DownloadSkipped, match="ログイン画面など"):
        migrate.download_file(
            CLIENT, f"{server.url}/files/restricted.pdf", str(tmp_path)
        )
    assert os.listdir(tmp_path) == ["restricted.pdf"]
    assert (tmp_path / "restricted.pdf").read_bytes() == b"saved"


def test_html_file_can_be_redirected(server, tmp_path):
    migrate.download_file(CLIENT, f"{server.url}/files/page.html", str(tmp_path))
    assert (tmp_path / "page.html").read_bytes() == HTML


def test_content_type_is_ignored_without_redirect(server, tmp_path):
    migrate.download_file(CLIENT, f"{server.url}/files/direct.pdf", str(tmp_path))
    assert (tmp_path / "direct.pdf").read_bytes() == DATA


def test_redirect_to_missing_file(server, tmp_path):
    with pytest.raises(migrate.DownloadSkipped, match="404"):
        migrate.download_file(CLIENT, f"{server.url}/files/missing.pdf", str(tmp_path))
    assert os.listdir(tmp_path) == []


def test_retries_error_after_redirect(server, tmp_path):
    """転送先のサーバが混雑している場合は、元のURLから再試行する"""
    with pytest.raises(migrate.DownloadError, match="503"):
        migrate.download_file_with_retry(
            CLIENT,
            f"{server.url}/files/busy.pdf",
            str(tmp_path),
            1,
            sleep=lambda _: None,
        )
    assert server.paths == ["/files/busy.pdf", "/busy"] * 2


def test_redirect_loop_is_not_retried(server, tmp_path):
    with pytest.raises(migrate.DownloadError, match="リダイレクトの回数") as e:
        migrate.download_file(CLIENT, f"{server.url}/files/loop.pdf", str(tmp_path))
    assert not e.value.retryable
    assert os.listdir(tmp_path) == []


def test_truncated_file_is_not_saved(server, tmp_path):
    with pytest.raises(migrate.DownloadError) as e:
        migrate.download_file(CLIENT, f"{server.url}/files/broken.pdf", str(tmp_path))
    assert e.value.retryable
    assert os.listdir(tmp_path) == []


def test_japanese_url(server, tmp_path):
    migrate.download_file(CLIENT, f"{server.url}/files/論文.pdf", str(tmp_path))
    assert (tmp_path / "論文.pdf").read_bytes() == DATA
