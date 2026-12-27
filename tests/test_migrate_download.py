"""migrate でのファイルのダウンロード（src/togura/migrate.py の download_file など）のテスト"""

import os
import stat
from pathlib import PureWindowsPath
from unittest.mock import MagicMock, patch

import httpx2
import pytest
from lxml import etree
from typer.testing import CliRunner

from togura import migrate
from togura.cli import app

FILE_URL = "https://repo.example.jp/files/1/fulltext.pdf"
CLIENT = migrate.download_client()
DATA = b"%PDF-1.7 " + bytes(range(256)) * 10


class FakeResponse:
    """httpx2.Client.send(stream=True) のレスポンスの代わり

    error を指定すると、chunks をすべて返したあとに例外を発生させる
    """

    def __init__(self, chunks, status_code=200, headers=None, error=None):
        self.history = []
        self.chunks = chunks
        self.status_code = status_code
        self.headers = httpx2.Headers(headers)
        self.error = error
        self.closed = False

    def iter_bytes(self, chunk_size=None):
        yield from self.chunks
        if self.error is not None:
            raise self.error

    def close(self):
        self.closed = True


def chunks_of(data, size=100):
    return [data[i : i + size] for i in range(0, len(data), size)]


def leftover_files(dir_name):
    return sorted(os.listdir(dir_name))


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """再試行の待ち時間で、テストが実際に待たないようにする"""
    monkeypatch.setattr(migrate.time, "sleep", lambda seconds: None)


@pytest.fixture
def get():
    """URLを受け取り、レスポンスを返す関数の代わり"""
    get = MagicMock()

    def send(client, request, *, stream=False):
        # 大きなファイルをメモリに読み込まないよう、ストリームで受信する
        assert stream
        return get(str(request.url))

    with patch.object(httpx2.Client, "send", send):
        yield get


def test_download_file(tmp_path, get):
    response = FakeResponse(chunks_of(DATA), headers={"Content-Length": str(len(DATA))})
    get.return_value = response
    path = migrate.download_file(CLIENT, FILE_URL, str(tmp_path))

    assert path == str(tmp_path / "fulltext.pdf")
    assert (tmp_path / "fulltext.pdf").read_bytes() == DATA
    # 一時ファイルは残らない
    assert leftover_files(tmp_path) == ["fulltext.pdf"]
    assert response.closed
    get.assert_called_once_with(FILE_URL)
    # 接続は10秒、データの受信の間隔は60秒でタイムアウトする
    assert CLIENT.timeout == httpx2.Timeout(60, connect=10)


def test_download_file_without_content_length(tmp_path, get):
    get.return_value = FakeResponse(chunks_of(DATA))
    migrate.download_file(CLIENT, FILE_URL, str(tmp_path))
    assert (tmp_path / "fulltext.pdf").read_bytes() == DATA


@pytest.mark.skipif(os.name != "posix", reason="POSIXのアクセス権のみ確認する")
def test_download_file_permissions(tmp_path, get):
    """一時ファイル（所有者のみ読み書き可能）ではなく、通常のファイルと同じアクセス権で保存する"""
    get.return_value = FakeResponse([DATA])
    old_umask = os.umask(0o022)
    try:
        migrate.download_file(CLIENT, FILE_URL, str(tmp_path))
    finally:
        os.umask(old_umask)
    assert stat.S_IMODE((tmp_path / "fulltext.pdf").stat().st_mode) == 0o644


def test_download_file_uses_url_path_as_filename(tmp_path, get):
    """クエリ文字列はファイル名に含めない"""
    get.return_value = FakeResponse([DATA])
    path = migrate.download_file(CLIENT, f"{FILE_URL}?download=1", str(tmp_path))
    assert path == str(tmp_path / "fulltext.pdf")


@pytest.mark.parametrize(
    ("name", "filename"),
    [
        # Windowsではバックスラッシュもフォルダの区切りになる
        ("a\\..\\..\\..\\evil.bat", "a_.._.._.._evil.bat"),
        ("..\\evil.bat", None),
        ("C:\\evil.bat", "C__evil.bat"),
        ("fulltext.pdf:stream", "fulltext.pdf_stream"),
        ("a%5C..%5Cb.pdf", "a%5C..%5Cb.pdf"),
        ("論文 (1).pdf", "論文 (1).pdf"),
    ],
)
def test_download_filename_replaces_unsafe_characters(name, filename):
    """OSに関わらず、フォルダの区切りやWindowsで使用できない文字をファイル名に含めない"""
    url = f"https://repo.example.jp/files/1/{name}"
    if filename is None:
        with pytest.raises(migrate.DownloadError, match="ファイル名"):
            migrate.download_filename(url)
    else:
        assert migrate.download_filename(url) == filename
        assert PureWindowsPath(filename).name == filename


def test_download_file_too_short(tmp_path, get):
    """受信したデータが Content-Length より短い（途中で切れた）場合は保存しない"""
    get.return_value = FakeResponse(
        chunks_of(DATA[:500]), headers={"Content-Length": str(len(DATA))}
    )
    with pytest.raises(migrate.DownloadError, match=f"Content-Length（{len(DATA)}"):
        migrate.download_file(CLIENT, FILE_URL, str(tmp_path))
    assert leftover_files(tmp_path) == []


def test_download_file_error_while_receiving(tmp_path, get):
    get.return_value = FakeResponse(
        chunks_of(DATA[:500]), error=httpx2.RemoteProtocolError("切断")
    )
    with pytest.raises(migrate.DownloadError, match="受信中に失敗しました"):
        migrate.download_file(CLIENT, FILE_URL, str(tmp_path))
    assert leftover_files(tmp_path) == []


def test_download_file_unexpected_error_removes_part_file(tmp_path, get):
    get.return_value = FakeResponse([DATA[:500]], error=KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        migrate.download_file(CLIENT, FILE_URL, str(tmp_path))
    assert leftover_files(tmp_path) == []


def test_download_file_failure_keeps_existing_file(tmp_path, get):
    """再度移行した際にダウンロードに失敗しても、保存済みのファイルは変更しない"""
    (tmp_path / "fulltext.pdf").write_bytes(DATA)
    get.return_value = FakeResponse([b"%PDF"], headers={"Content-Length": "1000"})
    with pytest.raises(migrate.DownloadError):
        migrate.download_file(CLIENT, FILE_URL, str(tmp_path))
    assert (tmp_path / "fulltext.pdf").read_bytes() == DATA
    assert leftover_files(tmp_path) == ["fulltext.pdf"]


def test_download_file_connection_error(tmp_path, get):
    get.side_effect = httpx2.ConnectTimeout("タイムアウト")
    with pytest.raises(migrate.DownloadError, match="接続に失敗しました"):
        migrate.download_file(CLIENT, FILE_URL, str(tmp_path))
    assert leftover_files(tmp_path) == []


def test_download_file_compressed_response(tmp_path, get):
    """圧縮されたレスポンスは、Content-Length が展開後の大きさと異なるため、大きさを確認しない"""
    get.return_value = FakeResponse(
        [DATA], headers={"Content-Length": "100", "Content-Encoding": "gzip"}
    )
    migrate.download_file(CLIENT, FILE_URL, str(tmp_path))
    assert (tmp_path / "fulltext.pdf").read_bytes() == DATA


@pytest.mark.parametrize("status_code", [302, 403, 404])
def test_download_file_skips_non_ok_status(tmp_path, get, status_code):
    get.return_value = FakeResponse([b"<html>"], status_code=status_code)
    with pytest.raises(migrate.DownloadSkipped, match=str(status_code)):
        migrate.download_file(CLIENT, FILE_URL, str(tmp_path))
    assert leftover_files(tmp_path) == []


@pytest.mark.parametrize(
    "url",
    [
        "https://repo.example.jp/files/1/",
        "https://repo.example.jp/files/1/..",
        "https://repo.example.jp/files/1/.htaccess",
        "https://repo.example.jp/files/1/jpcoar20.yaml",
    ],
)
def test_download_file_rejects_unsafe_filename(tmp_path, get, url):
    with pytest.raises(migrate.DownloadError, match="ファイル名"):
        migrate.download_file(CLIENT, url, str(tmp_path))
    get.assert_not_called()


# migrate 関数・migrate コマンド


def oai_record_with_files(urls, rights=None, rights_uri=None):
    """本文ファイルのURLを含む、JPCOARスキーマ2.0のOAI-PMHのレコード"""
    oai = "http://www.openarchives.org/OAI/2.0/"
    jpcoar = "https://github.com/JPCOAR/schema/blob/master/2.0/"
    dc = "http://purl.org/dc/elements/1.1/"
    record_el = etree.Element(f"{{{oai}}}record", nsmap={None: oai})
    header = etree.SubElement(record_el, f"{{{oai}}}header")
    etree.SubElement(header, f"{{{oai}}}identifier").text = "oai:repo.example.jp:1"
    metadata = etree.SubElement(record_el, f"{{{oai}}}metadata")
    root = etree.SubElement(
        metadata, f"{{{jpcoar}}}jpcoar", nsmap={"jpcoar": jpcoar, "dc": dc}
    )
    etree.SubElement(root, f"{{{dc}}}title").text = "テスト"
    if rights is not None or rights_uri is not None:
        right = etree.SubElement(root, f"{{{dc}}}rights")
        right.text = rights
        if rights_uri is not None:
            rdf = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
            right.set(f"{{{rdf}}}resource", rights_uri)
    for url in urls:
        file = etree.SubElement(root, f"{{{jpcoar}}}file")
        etree.SubElement(file, f"{{{jpcoar}}}URI").text = url
    record = MagicMock()
    record.xml = record_el
    return record


def run_migrate(tmp_path, monkeypatch, urls):
    monkeypatch.chdir(tmp_path)
    with patch.object(migrate, "Scythe") as scythe_cls:
        scythe_cls.return_value.list_records.return_value = iter(
            [oai_record_with_files(urls)]
        )
        return migrate.migrate(
            "https://repo.example.jp/oai",
            "jpcoar_2.0",
            "2000-01-01",
            "2100-01-01",
            "export",
            False,
        )


def test_migrate_continues_after_failed_download(tmp_path, monkeypatch, get):
    urls = [
        "https://repo.example.jp/files/1/broken.pdf",
        "https://repo.example.jp/files/1/restricted.pdf",
        "https://repo.example.jp/files/1/ok.pdf",
    ]
    responses = {
        urls[0]: FakeResponse([b"%PDF"], headers={"Content-Length": "1000"}),
        urls[1]: FakeResponse([], status_code=403),
        urls[2]: FakeResponse([DATA], headers={"Content-Length": str(len(DATA))}),
    }
    get.side_effect = lambda url, **kwargs: responses[url]

    problems = run_migrate(tmp_path, monkeypatch, urls)

    [entry_dir] = list((tmp_path / "export").iterdir())
    # 失敗したファイルは保存せず、ほかのファイルとメタデータは保存する
    assert leftover_files(entry_dir) == ["jpcoar20.yaml", "ok.pdf"]
    assert [(p.url, p.error) for p in problems] == [
        (urls[0], True),
        (urls[1], False),
    ]


def test_migrate_command_reports_problems(monkeypatch, caplog):
    problems = [
        migrate.DownloadProblem(
            "https://repo.example.jp/files/1/broken.pdf",
            "./export/1_テスト",
            "受信中に失敗しました",
            error=True,
        ),
        migrate.DownloadProblem(
            "https://repo.example.jp/files/1/restricted.pdf",
            "./export/1_テスト",
            "HTTPのステータスコードが 403 です",
            error=False,
        ),
    ]
    monkeypatch.setattr(migrate, "migrate", lambda *args, **kwargs: problems)
    result = CliRunner().invoke(
        app,
        [
            "migrate",
            "--base-url",
            "https://repo.example.jp/oai",
            "--export-dir",
            "export",
        ],
    )
    assert result.exit_code == 1
    assert "1件のファイルは、アクセスが制限されているなどの理由" in caplog.text
    assert "restricted.pdf（HTTPのステータスコードが 403 です）" in caplog.text
    assert "1件のファイルを正しくダウンロードできませんでした" in result.output
    assert "broken.pdf（受信中に失敗しました）" in result.output
    assert "移行処理が完了しました" not in result.output


def test_migrate_command_only_skipped_files(monkeypatch, caplog):
    """ステータスコードが200以外でスキップしたファイルのみの場合は、警告を表示して正常に終了する"""
    problems = [
        migrate.DownloadProblem(
            "https://repo.example.jp/files/1/restricted.pdf",
            "./export/1_テスト",
            "HTTPのステータスコードが 403 です",
            error=False,
        )
    ]
    monkeypatch.setattr(migrate, "migrate", lambda *args, **kwargs: problems)
    result = CliRunner().invoke(
        app,
        [
            "migrate",
            "--base-url",
            "https://repo.example.jp/oai",
            "--export-dir",
            "export",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "restricted.pdf" in caplog.text
    assert "移行処理が完了しました" in result.output


# 再試行


class Sleeps(list):
    """time.sleep の代わりに、待ち時間を記録する"""

    def __call__(self, seconds):
        self.append(seconds)


def ok_response():
    return FakeResponse([DATA], headers={"Content-Length": str(len(DATA))})


@pytest.mark.parametrize(
    "failure",
    [
        httpx2.ConnectError("接続できません"),
        FakeResponse([b"%PDF"], headers={"Content-Length": "1000"}),
        FakeResponse([b"%PDF"], error=httpx2.RemoteProtocolError("切断")),
        FakeResponse([], status_code=500),
        FakeResponse([], status_code=502),
        FakeResponse([], status_code=503),
        FakeResponse([], status_code=504),
        FakeResponse([], status_code=429),
    ],
    ids=[
        "connection",
        "too_short",
        "broken",
        "500",
        "502",
        "503",
        "504",
        "429",
    ],
)
def test_retry_succeeds_after_temporary_failure(tmp_path, get, failure):
    get.side_effect = [failure, ok_response()]
    sleeps = Sleeps()
    path = migrate.download_file_with_retry(
        CLIENT, FILE_URL, str(tmp_path), sleep=sleeps
    )
    assert (tmp_path / "fulltext.pdf").read_bytes() == DATA
    assert path == str(tmp_path / "fulltext.pdf")
    assert sleeps == [2]
    assert get.call_count == 2
    assert leftover_files(tmp_path) == ["fulltext.pdf"]


def test_retry_gives_up(tmp_path, get):
    get.side_effect = [FakeResponse([], status_code=503) for _ in range(4)]
    sleeps = Sleeps()
    with pytest.raises(migrate.DownloadError) as excinfo:
        migrate.download_file_with_retry(CLIENT, FILE_URL, str(tmp_path), sleep=sleeps)
    assert str(excinfo.value) == "HTTPのステータスコードが 503 です（4回試行しました）"
    # 待ち時間は2秒・4秒・8秒と倍にする
    assert sleeps == [2, 4, 8]
    assert get.call_count == 4
    assert leftover_files(tmp_path) == []


def test_retry_count(tmp_path, get):
    get.side_effect = [httpx2.ConnectError("x") for _ in range(6)]
    sleeps = Sleeps()
    with pytest.raises(migrate.DownloadError, match="6回試行しました"):
        migrate.download_file_with_retry(
            CLIENT, FILE_URL, str(tmp_path), retries=5, sleep=sleeps
        )
    # 待ち時間の上限は60秒
    assert sleeps == [2, 4, 8, 16, 32]


def test_no_retry(tmp_path, get):
    get.side_effect = [FakeResponse([], status_code=503)]
    sleeps = Sleeps()
    with pytest.raises(migrate.DownloadError) as excinfo:
        migrate.download_file_with_retry(
            CLIENT, FILE_URL, str(tmp_path), retries=0, sleep=sleeps
        )
    assert str(excinfo.value) == "HTTPのステータスコードが 503 です"
    assert sleeps == []


@pytest.mark.parametrize(
    ("retry_after", "expected"),
    [("5", 5), ("0", 0), ("3600", 60), ("Wed, 21 Oct 2026 07:28:00 GMT", 2)],
)
def test_retry_after_header(tmp_path, get, retry_after, expected):
    get.side_effect = [
        FakeResponse([], status_code=503, headers={"Retry-After": retry_after}),
        ok_response(),
    ]
    sleeps = Sleeps()
    migrate.download_file_with_retry(CLIENT, FILE_URL, str(tmp_path), sleep=sleeps)
    assert sleeps == [expected]


@pytest.mark.parametrize("status_code", [302, 403, 404])
def test_no_retry_for_non_temporary_status(tmp_path, get, status_code):
    get.side_effect = [FakeResponse([], status_code=status_code)]
    sleeps = Sleeps()
    with pytest.raises(migrate.DownloadSkipped):
        migrate.download_file_with_retry(CLIENT, FILE_URL, str(tmp_path), sleep=sleeps)
    assert sleeps == []
    assert get.call_count == 1


def test_no_retry_for_unsafe_filename(tmp_path, get):
    sleeps = Sleeps()
    with pytest.raises(migrate.DownloadError, match="ファイル名"):
        migrate.download_file_with_retry(
            CLIENT, "https://repo.example.jp/files/1/", str(tmp_path), sleep=sleeps
        )
    assert sleeps == []
    get.assert_not_called()


def test_retry_keeps_existing_file_on_failure(tmp_path, get):
    (tmp_path / "fulltext.pdf").write_bytes(b"saved")
    get.side_effect = [FakeResponse([], status_code=500) for _ in range(4)]
    with pytest.raises(migrate.DownloadError):
        migrate.download_file_with_retry(
            CLIENT, FILE_URL, str(tmp_path), sleep=Sleeps()
        )
    assert (tmp_path / "fulltext.pdf").read_bytes() == b"saved"


def test_migrate_retries_downloads(tmp_path, monkeypatch, get):
    url = "https://repo.example.jp/files/1/fulltext.pdf"
    failed_url = "https://repo.example.jp/files/1/unavailable.pdf"
    responses = {
        url: [FakeResponse([], status_code=503), ok_response()],
        failed_url: [FakeResponse([], status_code=503) for _ in range(3)],
    }
    get.side_effect = lambda u, **kwargs: responses[u].pop(0)
    sleeps = Sleeps()
    monkeypatch.setattr(migrate.time, "sleep", sleeps)
    monkeypatch.chdir(tmp_path)
    with patch.object(migrate, "Scythe") as scythe_cls:
        scythe_cls.return_value.list_records.return_value = iter(
            [oai_record_with_files([url, failed_url])]
        )
        problems = migrate.migrate(
            "https://repo.example.jp/oai",
            "jpcoar_2.0",
            "2000-01-01",
            "2100-01-01",
            "export",
            False,
            retries=2,
        )
    [entry_dir] = list((tmp_path / "export").iterdir())
    assert leftover_files(entry_dir) == ["fulltext.pdf", "jpcoar20.yaml"]
    # 再試行しても503が続いたファイルは、エラーとする
    assert [(p.url, p.reason, p.error) for p in problems] == [
        (failed_url, "HTTPのステータスコードが 503 です（3回試行しました）", True)
    ]
    assert sleeps == [2, 2, 4]


def test_migrate_command_retries_option(monkeypatch):
    calls = []
    monkeypatch.setattr(
        migrate, "migrate", lambda *args, **kwargs: calls.append(kwargs) or []
    )
    args = ["migrate", "--base-url", "https://repo.example.jp/oai", "--export-dir", "x"]
    assert CliRunner().invoke(app, args).exit_code == 0
    assert CliRunner().invoke(app, [*args, "--retries", "0"]).exit_code == 0
    assert calls == [
        {"retries": 3, "cc_only": False, "timeout": 120, "force_download": False},
        {"retries": 0, "cc_only": False, "timeout": 120, "force_download": False},
    ]
    result = CliRunner().invoke(app, [*args, "--retries", "-1"])
    assert result.exit_code != 0


# --cc-only


@pytest.mark.parametrize(
    "right",
    [
        {"rights_uri": "https://creativecommons.org/licenses/by/4.0/deed.ja"},
        {"rights_uri": "http://creativecommons.org/licenses/by-nc-nd/4.0/"},
        {"rights_uri": "https://creativecommons.org/publicdomain/zero/1.0/"},
        {"rights_uri": "https://creativecommons.org/publicdomain/mark/1.0/deed.ja"},
    ],
)
def test_is_cc_licensed(right):
    assert migrate.is_cc_licensed([{"rights": "© 2021 著者"}, right])


@pytest.mark.parametrize(
    "rights",
    [
        None,
        [],
        [{"lang": "ja"}],
        [{"rights": "All rights reserved"}],
        # 文章の中にのみURLが記述されている場合
        [
            {
                "rights": "© 2021. This manuscript version is made available under the "
                "CC-BY-NC-ND 4.0 license http://creativecommons.org/licenses/by-nc-nd/4.0/"
            }
        ],
        # URLがなく、名称のみの場合
        [{"rights": "CC BY 4.0"}],
        [{"rights": "CC0"}],
        [{"rights": "Creative Commons Attribution-NonCommercial 4.0 International"}],
        [{"rights": "Public Domain"}],
        [{"rights": "This work is not available under CC BY 4.0"}],
        [{"rights_uri": "https://creativecommons.org/"}],
        [{"rights": "This work is not in the public domain"}],
        [{"rights_uri": "https://rightsstatements.org/vocab/InC/1.0/"}],
    ],
)
def test_is_not_cc_licensed(rights):
    assert not migrate.is_cc_licensed(rights)


@pytest.mark.parametrize("metadata_only", [False, True])
@pytest.mark.parametrize(
    "rights_uri, licensed",
    [
        ("https://creativecommons.org/licenses/by/4.0/", True),
        ("https://rightsstatements.org/vocab/InC/1.0/", False),
        (None, False),
    ],
)
def test_migrate_cc_only(
    tmp_path, monkeypatch, get, rights_uri, licensed, metadata_only
):
    get.return_value = ok_response()
    monkeypatch.chdir(tmp_path)
    with patch.object(migrate, "Scythe") as scythe_cls:
        scythe_cls.return_value.list_records.return_value = iter(
            [oai_record_with_files([FILE_URL], rights_uri=rights_uri)]
        )
        problems = migrate.migrate(
            "https://repo.example.jp/oai",
            "jpcoar_2.0",
            "2000-01-01",
            "2100-01-01",
            "export",
            metadata_only,
            cc_only=True,
        )
    assert problems == []
    if not licensed:
        # 対象外の資料は、フォルダもメタデータも作成しない
        assert not (tmp_path / "export").exists()
        get.assert_not_called()
        return
    [entry_dir] = list((tmp_path / "export").iterdir())
    expected = ["jpcoar20.yaml"] if metadata_only else ["fulltext.pdf", "jpcoar20.yaml"]
    assert leftover_files(entry_dir) == expected


def test_migrate_command_cc_only_option(monkeypatch):
    calls = []
    monkeypatch.setattr(
        migrate, "migrate", lambda *args, **kwargs: calls.append(kwargs) or []
    )
    args = ["migrate", "--base-url", "https://repo.example.jp/oai", "--export-dir", "x"]
    assert CliRunner().invoke(app, [*args, "--cc-only"]).exit_code == 0
    assert calls == [
        {"retries": 3, "cc_only": True, "timeout": 120, "force_download": False}
    ]


def test_no_retry_for_invalid_url(tmp_path, get):
    """URLが正しくない場合も、例外で終了せず、再試行しない"""
    sleeps = Sleeps()
    with pytest.raises(migrate.DownloadError, match="URLが正しくありません"):
        migrate.download_file_with_retry(
            CLIENT, "https://repo.example.jp:port/a.pdf", str(tmp_path), 3, sleeps
        )
    assert sleeps == []
    get.assert_not_called()


def test_download_file_error_without_message(tmp_path, get):
    get.side_effect = httpx2.ReadTimeout("")
    with pytest.raises(migrate.DownloadError, match="ReadTimeout"):
        migrate.download_file(CLIENT, FILE_URL, str(tmp_path))
