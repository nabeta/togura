"""work-file import コマンドのテスト（OpenAlexのWebAPIはモックする）"""

import json
import math
import subprocess
import sys
from pathlib import Path
from typing import ClassVar

import pandas as pd
import pytest
import requests
from pyalex.api import QueryError
from requests.adapters import HTTPAdapter
from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura import collection, importer, jpcoar, openalex
from togura.cli import app
from togura.webapi import REQUEST_TIMEOUT

runner = CliRunner()


def http_error(status_code):
    """OpenAlexのエラーの応答"""
    response = requests.Response()
    response.status_code = status_code
    return requests.HTTPError(str(status_code), response=response)


WORK_A = {
    "doi": "https://doi.org/10.5555/a",
    "title": "論文A: テスト/検証",
    "type": "article",
    "authorships": [
        {
            "author": {
                "display_name": "田辺 浩介",
                "orcid": "https://orcid.org/0000-0002-9986-7223",
            }
        },
        {"author": {"display_name": "鳥座 太郎", "orcid": None}},
    ],
    "open_access": {"is_oa": True},
    "primary_location": {
        "license_id": "https://openalex.org/licenses/cc-by",
        "license": "cc-by",
        "source": {
            "display_name": "鳥座大学紀要",
            "host_organization_name": "鳥座大学",
            "issn": ["1234-5678", "8765-4321"],
        },
    },
    "publication_date": "2023-04-01",
    "publication_year": 2023,
    "language": "ja",
    "biblio": {"volume": "12", "issue": "3", "first_page": "34", "last_page": "57"},
}

# 項目の少ない書誌情報
WORK_MINIMAL = {
    "doi": "https://doi.org/10.5555/b",
    "title": None,
    "type": "article",
    "authorships": [],
    "open_access": {"is_oa": False},
    "primary_location": None,
    "publication_date": None,
    "publication_year": 2024,
    "language": "xx",
    "biblio": {"volume": None, "issue": None, "first_page": None, "last_page": None},
}


class FakeWorks:
    """pyalex.Works の代わり"""

    works: ClassVar[dict] = {}
    requested: ClassVar[list] = []

    def __getitem__(self, doi):
        FakeWorks.requested.append(doi)
        if doi not in FakeWorks.works:
            raise http_error(404)
        if isinstance(FakeWorks.works[doi], Exception):
            raise FakeWorks.works[doi]
        return FakeWorks.works[doi]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """テストでは外部のWebAPIに接続しない"""

    def fail(*args, **kwargs):
        raise AssertionError(f"外部に接続しようとしました: {args}")

    monkeypatch.setattr(requests, "get", fail)


@pytest.fixture
def fake_works(monkeypatch):
    FakeWorks.works = {
        "https://doi.org/10.5555/a": WORK_A,
        "https://doi.org/10.5555/b": WORK_MINIMAL,
    }
    FakeWorks.requested = []
    monkeypatch.setattr(openalex, "Works", FakeWorks)
    return FakeWorks


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with open(tmp_path / "config.yaml", "w", encoding="utf-8") as f:
        YAML().dump(
            {
                "organization": "鳥座大学",
                "site_name": "鳥座大学機関リポジトリ",
                "base_url": "https://togura.example.jp",
                "email": "",
                "openalex_api_key": "",
                "jalc_site_id": "SI/togura.dummy",
                "logo_filename": "logo.png",
            },
            f,
        )
    (tmp_path / "work").mkdir()
    return tmp_path


def write_works_xlsx(project, rows):
    path = project / "works.xlsx"
    pd.DataFrame(rows, columns=importer.WORK_ID_COLUMNS).to_excel(path, index=False)
    return path


def test_cli_does_not_import_pandas():
    """pandasは多くのメモリを使用するため、Excelファイルを扱わないコマンドでは読み込まない"""
    code = "import sys, togura.cli; sys.exit('pandas' in sys.modules)"
    subprocess.run([sys.executable, "-c", code], check=True)


def load_yaml(path):
    with open(path, encoding="utf-8") as f:
        return YAML(typ="safe").load(f)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1001, "1001"),
        (1001.0, "1001"),
        (" 1002 ", "1002"),
        ("abc", "abc"),
        (math.nan, None),
        (None, None),
        ("", None),
    ],
)
def test_normalize_entry_id(value, expected):
    assert importer.normalize_entry_id(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://doi.org/10.5555/ABC", "https://doi.org/10.5555/abc"),
        ("http://dx.doi.org/10.5555/abc", "https://doi.org/10.5555/abc"),
        ("10.5555/abc", "https://doi.org/10.5555/abc"),
        ("https://ci.nii.ac.jp/naid/110000001", None),
        (math.nan, None),
    ],
)
def test_doi_url_from_cell(value, expected):
    assert importer.doi_url_from_cell(value) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("論文A: テスト/検証", "論文A_ テスト_検証"),
        ("1行目\n2行目", "1行目 2行目"),
        ("あ" * 60, "あ" * 50),
        (None, "__title_is_blank__"),
    ],
)
def test_dir_title(title, expected):
    assert importer.dir_title(title) == expected


def test_generate_entry():
    assert openalex.generate_entry(WORK_A) == {
        "title": [{"title": "論文A: テスト/検証"}],
        "type": "journal article",
        "identifier": ["https://doi.org/10.5555/a"],
        "creator": [
            {
                "creator_name": [{"name": "田辺 浩介"}],
                "name_identifier": [
                    {
                        "identifier_scheme": "ORCID",
                        "identifier": "https://orcid.org/0000-0002-9986-7223",
                    }
                ],
            },
            {"creator_name": [{"name": "鳥座 太郎"}]},
        ],
        "access_rights": "open access",
        "rights": [{"rights": "cc-by"}],
        "publisher": [{"publisher": "鳥座大学"}],
        "date": [{"date": "2023-04-01", "date_type": "Issued"}],
        "language": ["jpn"],
        "source_title": [{"source_title": "鳥座大学紀要"}],
        "source_identifier": [
            {"identifier_type": "ISSN", "identifier": "1234-5678"},
            {"identifier_type": "ISSN", "identifier": "8765-4321"},
        ],
        "volume": "12",
        "issue": "3",
        "page_start": "34",
        "page_end": "57",
    }


def test_generate_entry_minimal():
    """項目の少ない書誌情報でもエラーにならず、値のない項目は出力しない"""
    assert openalex.generate_entry(WORK_MINIMAL) == {
        "title": [],
        "type": "journal article",
        "identifier": ["https://doi.org/10.5555/b"],
        "creator": [],
        "access_rights": "restricted access",
        "date": [{"date": 2024, "date_type": "Issued"}],
    }


def test_import(project, fake_works):
    write_works_xlsx(
        project,
        [
            [
                1001,
                "https://doi.org/10.5555/a",
                2023,
                None,
                None,
                None,
                None,
                None,
                None,
            ],
            # 登録番号のない行
            [
                None,
                "https://doi.org/10.5555/c",
                2023,
                None,
                None,
                None,
                None,
                None,
                None,
            ],
            # DOIでもCiNii ResearchのURLでもない行
            [
                1002,
                "https://example.com/paper/1",
                2013,
                None,
                None,
                None,
                None,
                None,
                None,
            ],
            # 登録番号が数字でない行
            [
                "abc",
                "https://doi.org/10.5555/a",
                2023,
                None,
                None,
                None,
                None,
                None,
                None,
            ],
            # OpenAlexにない資料
            [
                1003,
                "https://doi.org/10.5555/x",
                2023,
                None,
                None,
                None,
                None,
                None,
                None,
            ],
            [
                1004,
                "https://doi.org/10.5555/B",
                2024,
                None,
                None,
                None,
                None,
                None,
                None,
            ],
        ],
    )
    result = runner.invoke(app, ["work-file", "import", "works.xlsx"])
    assert result.exit_code == 0, result.output
    assert "2件のメタデータファイルを作成しました。" in result.output

    # 空欄のある列でも、登録番号は 1001.0 ではなく 1001 になる
    assert sorted(p.name for p in (project / "work").iterdir()) == [
        "1001_論文A_ テスト_検証",
        "1004___title_is_blank__",
    ]
    assert fake_works.requested == [
        "https://doi.org/10.5555/a",
        "https://doi.org/10.5555/x",
        "https://doi.org/10.5555/b",
    ]

    path = project / "work" / "1001_論文A_ テスト_検証" / "jpcoar20.yaml"
    text = path.read_text(encoding="utf-8")
    assert text.startswith(importer.YAML_SCHEMA_HEADER)
    assert "null" not in text
    assert load_yaml(path) == openalex.generate_entry(WORK_A)
    assert str(path) in result.output


def test_import_entry_can_be_generated(project, fake_works):
    """作成したメタデータは generate でJPCOARスキーマのXMLに変換できる"""
    write_works_xlsx(
        project,
        [[1001, "https://doi.org/10.5555/a", None, None, None, None, None, None, None]],
    )
    runner.invoke(app, ["work-file", "import", "works.xlsx"])
    [path] = (project / "work").glob("1001_*/jpcoar20.yaml")
    with open(path, encoding="utf-8") as f:
        entry = YAML().load(f)
    entry["id"] = "1001"
    jpcoar.generate(entry, "https://togura.example.jp")


def test_import_does_not_overwrite(project, fake_works):
    """同じ登録番号の資料がすでにあれば、上書きしない"""
    existing = project / "work" / "1001_編集済み" / "jpcoar20.yaml"
    existing.parent.mkdir()
    existing.write_text("title:\n- title: 編集済み\n", encoding="utf-8")
    write_works_xlsx(
        project,
        [[1001, "https://doi.org/10.5555/a", None, None, None, None, None, None, None]],
    )
    result = runner.invoke(app, ["work-file", "import", "works.xlsx"])
    assert result.exit_code == 0, result.output
    assert "0件のメタデータファイルを作成しました。" in result.output
    assert existing.read_text(encoding="utf-8") == "title:\n- title: 編集済み\n"
    assert [p.name for p in (project / "work").iterdir()] == ["1001_編集済み"]
    assert fake_works.requested == []


def test_import_duplicate_id(project, fake_works):
    """同じ登録番号が複数あれば、最初の行のみ作成する"""
    write_works_xlsx(
        project,
        [
            [
                1001,
                "https://doi.org/10.5555/a",
                None,
                None,
                None,
                None,
                None,
                None,
                None,
            ],
            [
                1001,
                "https://doi.org/10.5555/b",
                None,
                None,
                None,
                None,
                None,
                None,
                None,
            ],
        ],
    )
    result = runner.invoke(app, ["work-file", "import", "works.xlsx"])
    assert "1件のメタデータファイルを作成しました。" in result.output
    assert [p.name for p in (project / "work").iterdir()] == ["1001_論文A_ テスト_検証"]


def test_import_reads_work_dir_once(project, fake_works, monkeypatch):
    """作成済みの資料は、行ごとではなく最初に1回だけ調べる"""
    calls = []

    def entry_dirs(root):
        calls.append(root)
        return original(root)

    original = collection.entry_dirs
    monkeypatch.setattr(collection, "entry_dirs", entry_dirs)
    write_doi_rows(project, "a", "b", "a")
    result = runner.invoke(app, ["work-file", "import", "works.xlsx"])
    assert "3件のメタデータファイルを作成しました。" in result.output
    assert calls == [project / "work"]


def test_import_missing_columns(project):
    pd.DataFrame({"doi": ["https://doi.org/10.5555/a"]}).to_excel(
        project / "works.xlsx", index=False
    )
    result = runner.invoke(app, ["work-file", "import", "works.xlsx"])
    assert result.exit_code == 1
    assert "エラー: works.xlsx に id、url 列がありません。" in result.output


def write_doi_rows(project, *names):
    """登録番号1001から順に、DOIの行を作成する"""
    pd.DataFrame(
        {
            "id": range(1001, 1001 + len(names)),
            "url": [f"https://doi.org/10.5555/{name}" for name in names],
        }
    ).to_excel(project / "works.xlsx", index=False)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (requests.ConnectionError("down"), "OpenAlexに接続できませんでした"),
        (requests.ConnectTimeout(), "OpenAlexに接続できませんでした"),
        (QueryError("Invalid API key"), "APIキーが正しくありません"),
        (http_error(401), "APIキーが正しくありません"),
        (http_error(429), "アクセスが多すぎる"),
    ],
)
def test_import_stops_when_openalex_is_unavailable(project, fake_works, error, message):
    """途中で終了しても作成済みのファイルを表示し、再度実行すると残りを作成する"""
    fake_works.works["https://doi.org/10.5555/x"] = error
    write_doi_rows(project, "a", "x", "b")
    result = runner.invoke(app, ["work-file", "import", "works.xlsx"])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert message in result.output
    assert "途中で終了しました" in result.output
    assert "1件のメタデータファイルを作成しました。" in result.output
    assert [p.name[:4] for p in (project / "work").iterdir()] == ["1001"]
    assert "https://doi.org/10.5555/b" not in fake_works.requested

    fake_works.works["https://doi.org/10.5555/x"] = WORK_A
    result = runner.invoke(app, ["work-file", "import", "works.xlsx"])
    assert result.exit_code == 0, result.output
    assert "2件のメタデータファイルを作成しました。" in result.output


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (requests.ReadTimeout(), "取得できませんでした（ReadTimeout）"),
        (http_error(500), "取得できませんでした（HTTP 500）"),
        (http_error(404), "見つかりませんでした"),
    ],
)
def test_import_skips_openalex_error(project, fake_works, caplog, error, message):
    """1件だけの問題の場合は、その資料をスキップして続ける"""
    fake_works.works["https://doi.org/10.5555/x"] = error
    write_doi_rows(project, "x", "a")
    result = runner.invoke(app, ["work-file", "import", "works.xlsx"])
    assert result.exit_code == 0, result.output
    assert message in caplog.text
    assert [p.name[:4] for p in (project / "work").iterdir()] == ["1002"]


@pytest.mark.parametrize("content", [b"id,url\n", b"PK\x03\x04broken", b""])
@pytest.mark.parametrize("name", ["works.xlsx", "works.csv", "works.xls"])
def test_import_not_excel(project, name, content):
    (project / name).write_bytes(content)
    result = runner.invoke(app, ["work-file", "import", name])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert f"エラー: {name} を読み込めませんでした。" in result.output


@pytest.mark.parametrize(
    ("status_code", "body", "expected"),
    [
        (404, {"error": "Not found"}, None),
        (401, {"error": "Invalid API key"}, openalex.OpenAlexApiKeyError),
        (429, {"error": "Rate limit"}, openalex.OpenAlexUnavailableError),
        (503, {"error": "Unavailable"}, openalex.OpenAlexError),
        (200, {"id": "https://openalex.org/W1"}, {"id": "https://openalex.org/W1"}),
    ],
)
def test_openalex_responses(monkeypatch, status_code, body, expected):
    """pyalexを使用して、タイムアウトを指定して接続し、応答に応じて処理する"""
    requested = []

    def send(self, request, timeout=None, **kwargs):
        requested.append((request.url, timeout))
        response = requests.Response()
        response.status_code = status_code
        response._content = json.dumps(body).encode()
        response.request, response.url = request, request.url
        return response

    monkeypatch.setattr(HTTPAdapter, "send", send)
    doi_url = "https://doi.org/10.5555/a"
    if isinstance(expected, type):
        with pytest.raises(expected) as e:
            openalex.find_work(doi_url)
        assert e.type is expected
    else:
        assert openalex.find_work(doi_url) == expected
    [(url, timeout)] = requested
    assert url.startswith("https://api.openalex.org/works/")
    assert timeout == REQUEST_TIMEOUT


def test_openalex_paginate_timeout(monkeypatch):
    """著者の論文の一覧を取得する場合も、すべてのページでタイムアウトを指定する"""
    timeouts = []

    def send(self, request, timeout=None, **kwargs):
        timeouts.append(timeout)
        last = len(timeouts) == 2
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(
            {
                "results": [{"doi": f"https://doi.org/10.5555/{len(timeouts)}"}],
                "meta": {"next_cursor": None if last else "next"},
            }
        ).encode()
        response.request, response.url = request, request.url
        return response

    monkeypatch.setattr(HTTPAdapter, "send", send)
    assert openalex.orcid_works("https://orcid.org/0000-0002-9986-7223") == [
        "https://doi.org/10.5555/1",
        "https://doi.org/10.5555/2",
    ]
    assert timeouts == [REQUEST_TIMEOUT] * 2


def test_import_missing_file(project):
    result = runner.invoke(app, ["work-file", "import", "missing.xlsx"])
    assert result.exit_code == 2


# --- 資源タイプ ---

SCHEMA_RESOURCE_TYPES = json.loads(
    (
        Path(__file__).resolve().parent.parent / "src/togura/schema/jpcoar.json"
    ).read_text(encoding="utf-8")
)["properties"]["type"]["enum"]


@pytest.mark.parametrize(
    ("openalex_type", "expected"),
    [
        ("article", "journal article"),
        ("book", "book"),
        ("book-chapter", "book part"),
        ("dataset", "dataset"),
        ("dissertation", "thesis"),
        ("editorial", "editorial"),
        ("peer-review", "peer review"),
        ("preprint", "article"),
        ("report", "report"),
        ("review", "review article"),
        ("letter", "other"),
        ("erratum", "other"),
        ("other", "other"),
    ],
)
def test_openalex_resource_type(openalex_type, expected):
    assert openalex.resource_type({"type": openalex_type}) == expected


def test_openalex_resource_type_conference_paper():
    """会議録に収録された論文は会議発表論文とする"""
    work = {"type": "article", "primary_location": {"source": {"type": "conference"}}}
    assert openalex.resource_type(work) == "conference paper"
    # 雑誌の論文は学術雑誌論文のまま
    work["primary_location"]["source"]["type"] = "journal"
    assert openalex.resource_type(work) == "journal article"


@pytest.mark.parametrize("openalex_type", ["unknown-type", None])
def test_openalex_resource_type_unknown(openalex_type, caplog):
    """対応する資源タイプがないタイプは other とし、警告を記録する"""
    work = {"type": openalex_type, "doi": "https://doi.org/10.5555/z"}
    assert openalex.resource_type(work) == "other"
    assert "https://doi.org/10.5555/zのタイプ" in caplog.text


def test_openalex_resource_types_are_valid():
    """変換後の資源タイプは、すべてスキーマとJPCOARスキーマのXMLで使用できる"""
    for resource_type in [
        *openalex.RESOURCE_TYPES.values(),
        "conference paper",
    ]:
        assert resource_type in SCHEMA_RESOURCE_TYPES
        assert jpcoar.resource_type_uri(resource_type) is not None
