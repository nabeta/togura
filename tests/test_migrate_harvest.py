"""migrate での資料の一覧の取得（src/togura/migrate.py の harvest_records）のテスト"""

from types import SimpleNamespace

import httpx2
import pytest
from typer.testing import CliRunner

from togura import migrate
from togura.cli import app

BASE_URL = "https://repo.example.jp/oai"
OAI = "http://www.openarchives.org/OAI/2.0/"


def page(number, token=""):
    """資料を1件含む ListRecords のレスポンス"""
    xml = f"""<OAI-PMH xmlns="{OAI}"><ListRecords><record><header>
    <identifier>oai:repo.example.jp:{number}</identifier><datestamp>2025-01-01</datestamp>
    </header><metadata><jpcoar xmlns="https://github.com/JPCOAR/schema/blob/master/2.0/"/></metadata></record><resumptionToken>{token}</resumptionToken></ListRecords></OAI-PMH>"""
    return httpx2.Response(200, text=xml)


def error(status_code, **headers):
    return httpx2.Response(status_code, headers=headers)


@pytest.fixture
def server(monkeypatch):
    """responses のレスポンスを順に返す（例外の場合は発生させる）サーバの代わり"""

    server = SimpleNamespace(responses=[], queries=[], timeouts=[], sleeps=[])

    def get(client, url, params):
        server.queries.append(params)
        server.timeouts.append(client.timeout.read)
        response = server.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        response.request = httpx2.Request("GET", url)
        return response

    monkeypatch.setattr(httpx2.Client, "get", get)
    monkeypatch.setattr(migrate.time, "sleep", server.sleeps.append)
    return server


def harvest(retries=3):
    records = migrate.harvest_records(
        BASE_URL, 90, retries, metadata_prefix="jpcoar_2.0", ignore_deleted=True
    )
    return [record.header.identifier.split(":")[-1] for record in records]


def test_harvest_retries_timeout_on_same_page(server):
    """2ページ目でタイムアウトした場合、同じページから再試行する"""
    server.responses = [
        page(1, "token"),
        httpx2.ReadTimeout("timed out"),
        httpx2.ConnectTimeout("timed out"),
        page(2),
    ]
    assert harvest() == ["1", "2"]
    assert [q.get("resumptionToken") for q in server.queries] == [
        None,
        "token",
        "token",
        "token",
    ]
    assert set(server.timeouts) == {90}
    assert 1 <= server.sleeps[0] <= 2 <= server.sleeps[1] <= 4


@pytest.mark.parametrize("status_code", sorted(migrate.RETRY_STATUS_CODES))
def test_harvest_retries_server_error(server, status_code):
    server.responses = [error(status_code), page(1)]
    assert harvest() == ["1"]
    assert server.sleeps == [migrate.OAI_RETRY_WAIT]


@pytest.mark.parametrize("retries", [0, 2])
def test_harvest_gives_up_after_retries(server, retries):
    server.responses = [httpx2.ReadTimeout("timed out") for _ in range(5)]
    with pytest.raises(migrate.HarvestError, match="90秒以内") as e:
        harvest(retries)
    assert e.value.timed_out
    assert len(server.queries) == retries + 1


@pytest.mark.parametrize(
    "response",
    [
        httpx2.ConnectError("connection refused"),
        error(404),
        error(503, **{"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}),
    ],
)
def test_harvest_other_errors(server, response):
    server.responses = [response] * 4
    with pytest.raises(migrate.HarvestError) as e:
        harvest()
    assert not e.value.timed_out


def test_migrate_command_timeout(server, tmp_path, monkeypatch):
    """それまでに取得した資料を保存し、対処方法を表示して終了する"""
    server.responses = [page(1, "token"), httpx2.ReadTimeout("timed out")]
    monkeypatch.chdir(tmp_path)
    args = ["migrate", "--base-url", BASE_URL, "--export-dir", "x"]
    result = CliRunner().invoke(app, [*args, "--retries", "0", "--timeout", "30"])
    assert result.exit_code == 1
    assert "30秒以内に応答がありませんでした" in result.output
    assert "--timeout の値を大きくする" in result.output
    assert set(server.timeouts) == {30}
    assert len(list((tmp_path / "x").iterdir())) == 1


def test_migrate_command_rejects_zero_timeout():
    args = ["migrate", "--base-url", BASE_URL, "--export-dir", "x", "--timeout", "0"]
    assert CliRunner().invoke(app, args).exit_code == 2


@pytest.mark.parametrize(
    ("options", "expected"),
    [([], "jpcoar_2.0"), (["--metadata-prefix", "jpcoar_1.0"], "jpcoar_1.0")],
)
def test_migrate_command_metadata_prefix(
    server, tmp_path, monkeypatch, options, expected
):
    """指定しない場合は jpcoar_2.0 を取得する"""
    server.responses = [page(1)]
    monkeypatch.chdir(tmp_path)
    args = ["migrate", "--base-url", BASE_URL, "--export-dir", "x", *options]
    assert CliRunner().invoke(app, args).exit_code == 0
    assert [q["metadataPrefix"] for q in server.queries] == [expected]


def test_migrate_command_dates(server, tmp_path, monkeypatch):
    """YYYY-MM-DD 形式の日付を、そのまま移行元に送る"""
    server.responses = [page(1)]
    monkeypatch.chdir(tmp_path)
    args = ["migrate", "--base-url", BASE_URL, "--export-dir", "x"]
    dates = ["--date-from", "2025-08-01", "--date-until", "2025-08-31"]
    result = CliRunner().invoke(app, [*args, *dates])
    assert result.exit_code == 0, result.output
    assert [(q["from"], q["until"]) for q in server.queries] == [
        ("2025-08-01", "2025-08-31")
    ]


@pytest.mark.parametrize("option", ["--date-from", "--date-until"])
@pytest.mark.parametrize(
    "value",
    [
        "2025-08-01T00:00:00Z",
        "2025/08/01",
        "20250801",
        "2025-8-1",
        "2025-08",
        "2025-02-30",
        "２０２５-０８-０１",
        "yesterday",
        "",
    ],
)
def test_migrate_command_rejects_invalid_dates(server, option, value):
    args = ["migrate", "--base-url", BASE_URL, "--export-dir", "x", option, value]
    assert CliRunner().invoke(app, args).exit_code == 2
    assert server.queries == []


@pytest.mark.parametrize(
    "options",
    [
        ["--date-from", "2025-09-01", "--date-until", "2025-08-31"],
        # 片方のみを指定した場合は、もう片方の初期値と比較する
        ["--date-from", "9999-12-31"],
        ["--date-until", "2000-01-01"],
    ],
)
def test_migrate_command_rejects_date_from_after_date_until(server, options):
    args = ["migrate", "--base-url", BASE_URL, "--export-dir", "x", *options]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 2
    assert "開始日" in result.output
    assert server.queries == []


def test_migrate_command_same_date_from_and_date_until(server, tmp_path, monkeypatch):
    """開始日と終了日が同じ場合は、その日の資料を移行する"""
    server.responses = [page(1)]
    monkeypatch.chdir(tmp_path)
    args = ["migrate", "--base-url", BASE_URL, "--export-dir", "x"]
    dates = ["--date-from", "2025-08-01", "--date-until", "2025-08-01"]
    result = CliRunner().invoke(app, [*args, *dates])
    assert result.exit_code == 0, result.output
