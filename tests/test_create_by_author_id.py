"""work-file create-by-author-id コマンドのテスト（外部のWebAPIはモックする）"""

from typing import ClassVar

import openpyxl
import pandas as pd
import pytest
import requests
from pyalex.api import QueryError
from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura import importer, openalex, researchmap
from togura.cli import app
from togura.webapi import REQUEST_TIMEOUT, normalize_doi_url

runner = CliRunner()


def http_error(status_code):
    """OpenAlexのエラーの応答"""
    response = requests.Response()
    response.status_code = status_code
    return requests.HTTPError(str(status_code), response=response)


class FakeResponse:
    def __init__(self, data=None, status_code=200, text=None, headers=None):
        self.data = data
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")

    def json(self):
        if self.text is not None:
            raise ValueError("invalid json")
        return self.data


class FakeGet:
    """URLに対応するレスポンスを返す requests.get の代わり"""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []
        self.params = []

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, timeout))
        self.params.append(params)
        return self.responses[url]


class FakeQuery:
    def __init__(self, pages):
        self.pages = pages

    def paginate(self, per_page=None, n_max=10000):
        assert n_max is None
        return iter(self.pages)


class FakeWorks:
    """pyalex.Works の代わり"""

    pages: ClassVar[list] = []
    works: ClassVar[dict] = {}
    filters: ClassVar[list] = []

    def filter(self, **kwargs):
        FakeWorks.filters.append(kwargs)
        return FakeQuery(FakeWorks.pages)

    def __getitem__(self, doi):
        if doi not in FakeWorks.works:
            raise http_error(404)
        if isinstance(FakeWorks.works[doi], Exception):
            raise FakeWorks.works[doi]
        return FakeWorks.works[doi]


@pytest.fixture
def fake_works(monkeypatch):
    FakeWorks.pages, FakeWorks.works, FakeWorks.filters = [], {}, []
    monkeypatch.setattr(openalex, "Works", FakeWorks)
    return FakeWorks


@pytest.mark.parametrize(
    ("doi", "expected"),
    [
        ("10.5555/ABC", "https://doi.org/10.5555/abc"),
        ("https://doi.org/10.5555/ABC", "https://doi.org/10.5555/abc"),
        ("http://dx.doi.org/10.5555/abc", "https://doi.org/10.5555/abc"),
        (" HTTPS://DOI.ORG/10.5555/abc ", "https://doi.org/10.5555/abc"),
    ],
)
def test_normalize_doi_url(doi, expected):
    assert normalize_doi_url(doi) == expected


def test_orcid_works_all_pages(fake_works):
    """OpenAlexのすべてのページの論文を取得する"""
    fake_works.pages = [
        [{"doi": "https://doi.org/10.5555/1"}, {"doi": None}],
        [{"doi": "https://doi.org/10.5555/2"}],
    ]
    assert openalex.orcid_works("https://orcid.org/0000-0002-9986-7223") == [
        "https://doi.org/10.5555/1",
        "https://doi.org/10.5555/2",
    ]
    assert fake_works.filters == [
        {"authorships": {"author": {"orcid": "https://orcid.org/0000-0002-9986-7223"}}}
    ]


def test_researchmap_works(monkeypatch):
    get = FakeGet(
        {
            "https://api.researchmap.jp/tanabe": FakeResponse(
                {
                    "@graph": [
                        {"@type": "misc", "items": [{"identifiers": {"doi": ["x"]}}]},
                        {
                            "@type": "published_papers",
                            "items": [
                                {"identifiers": {"doi": ["10.5555/ABC"]}},
                                {"identifiers": {"cinii_na_id": ["110000001"]}},
                                {"identifiers": {}},
                            ],
                        },
                    ]
                }
            )
        }
    )
    monkeypatch.setattr(requests, "get", get)
    assert researchmap.researchmap_works("https://researchmap.jp/tanabe") == [
        "https://doi.org/10.5555/abc",
        "https://ci.nii.ac.jp/naid/110000001",
    ]
    # タイムアウトを指定する
    assert get.calls == [("https://api.researchmap.jp/tanabe", REQUEST_TIMEOUT)]


@pytest.mark.parametrize(
    "response",
    [FakeResponse(status_code=404), FakeResponse(text="<html>"), FakeResponse({})],
)
def test_researchmap_works_error(monkeypatch, response):
    """業績を取得できなければ、空の一覧を返す"""
    monkeypatch.setattr(
        requests,
        "get",
        FakeGet({"https://api.researchmap.jp/missing": response}),
    )
    assert researchmap.researchmap_works("https://researchmap.jp/missing") == []


def test_works_from_author_id(monkeypatch):
    """重複を除いて並べ替え、ORCID・researchmap以外のURLは対象外とする"""
    monkeypatch.setattr(
        openalex,
        "orcid_works",
        lambda url: ["https://doi.org/10.5555/b", "https://doi.org/10.5555/a"],
    )
    monkeypatch.setattr(
        researchmap,
        "researchmap_works",
        lambda url: [
            "https://doi.org/10.5555/a",
            "https://ci.nii.ac.jp/naid/110000001",
        ],
    )
    assert importer.works_from_author_id(
        [
            "https://orcid.org/0000-0002-9986-7223",
            "https://researchmap.jp/tanabe",
            "https://example.com/someone",
        ]
    ) == [
        "https://ci.nii.ac.jp/naid/110000001",
        "https://doi.org/10.5555/a",
        "https://doi.org/10.5555/b",
    ]


def test_fetch_openalex_work(fake_works):
    fake_works.works["https://doi.org/10.5555/a"] = {
        "doi": "https://doi.org/10.5555/a",
        "publication_year": 2023,
        "open_access": {"oa_status": "gold", "oa_url": "https://example.com/a.pdf"},
        "best_oa_location": {"license": "cc-by", "version": "publishedVersion"},
        "title": "論文A",
        "id": "https://openalex.org/W1",
    }
    # オープンアクセスでない論文
    fake_works.works["https://doi.org/10.5555/b"] = {
        "doi": "https://doi.org/10.5555/b",
        "publication_year": 2024,
        "open_access": {"oa_status": "closed", "oa_url": None},
        "best_oa_location": None,
        "title": "論文B",
        "id": "https://openalex.org/W2",
    }
    assert importer.fetch_work("https://doi.org/10.5555/a") == {
        "id": None,
        "url": "https://doi.org/10.5555/a",
        "publication_year": 2023,
        "oa_status": "gold",
        "oa_url": "https://example.com/a.pdf",
        "license": "cc-by",
        "version": "publishedVersion",
        "title": "論文A",
        "openalex_url": "https://openalex.org/W1",
    }
    row = importer.fetch_work("https://doi.org/10.5555/b")
    assert (row["oa_status"], row["license"], row["version"]) == ("closed", None, None)
    # OpenAlexにない論文はURLのみ
    assert importer.fetch_work("https://doi.org/10.5555/missing") == importer.work_row(
        "https://doi.org/10.5555/missing"
    )


def test_fetch_cinii_work(monkeypatch):
    url = "https://ci.nii.ac.jp/naid/110000001"
    get = FakeGet(
        {
            f"{url}.json": FakeResponse(
                {
                    "publication": {"prism:publicationDate": "2013-04-01"},
                    "dc:title": [{"@value": "論文C"}],
                }
            )
        }
    )
    monkeypatch.setattr(requests, "get", get)
    row = importer.fetch_work(url)
    assert (row["url"], row["publication_year"], row["title"]) == (url, 2013, "論文C")
    assert get.calls == [(f"{url}.json", REQUEST_TIMEOUT)]


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse({"dc:title": [{"@value": "出版日なし"}]}),
        FakeResponse(text="<html>"),
        FakeResponse(status_code=500),
    ],
)
def test_fetch_cinii_work_partial(monkeypatch, response):
    """出版日がない場合や取得できない場合も、URLを記入した行を返す"""
    url = "https://ci.nii.ac.jp/naid/110000002"
    monkeypatch.setattr(requests, "get", FakeGet({f"{url}.json": response}))
    row = importer.fetch_work(url)
    assert row["url"] == url
    assert row["publication_year"] is None


def test_fetch_cinii_work_blocked(monkeypatch, caplog):
    """CiNii Researchがアクセスを制限している場合は、そのことを表示してURLのみを記入する"""
    url = "https://ci.nii.ac.jp/naid/110000002"
    response = FakeResponse(
        status_code=202, headers={"x-amzn-waf-action": "challenge"}, text=""
    )
    monkeypatch.setattr(requests, "get", FakeGet({f"{url}.json": response}))
    assert importer.fetch_work(url) == importer.work_row(url)
    assert "CiNii Researchがアクセスを制限しているため" in caplog.text


# --- コマンド ---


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
    return tmp_path


def test_create_by_author_id(project, monkeypatch):
    pd.DataFrame(
        {
            "url": [
                "https://orcid.org/0000-0002-9986-7223",
                None,
                " https://researchmap.jp/tanabe ",
            ]
        }
    ).to_excel(project / "authors.xlsx", index=False)

    received = []

    def works_from_author_id(urls):
        received.extend(urls)
        return ["https://doi.org/10.5555/a", "https://ci.nii.ac.jp/naid/110000001"]

    monkeypatch.setattr(importer, "works_from_author_id", works_from_author_id)
    monkeypatch.setattr(
        importer,
        "fetch_work",
        lambda url: importer.work_row(
            url, publication_year=2023 if "doi" in url else 2013
        ),
    )
    result = runner.invoke(
        app, ["work-file", "create-by-author-id", "authors.xlsx", "works.xlsx"]
    )
    assert result.exit_code == 0, result.output
    assert "works.xlsx を作成しました。" in result.output
    # 空欄の行は除き、前後の空白は削除する
    assert received == [
        "https://orcid.org/0000-0002-9986-7223",
        "https://researchmap.jp/tanabe",
    ]

    df = pd.read_excel(project / "works.xlsx")
    assert list(df.columns) == importer.WORK_ID_COLUMNS
    # 出版年の順に並べる
    assert list(df["url"]) == [
        "https://ci.nii.ac.jp/naid/110000001",
        "https://doi.org/10.5555/a",
    ]
    assert df["id"].isna().all()


@pytest.mark.parametrize(
    "title",
    [
        '=HYPERLINK("https://example.com/","Title")',
        "=1+1",
        "+1",
        "-1",
        "@SUM(1)",
        # Excelのエラー値と同じ文字列
        "#N/A",
    ],
)
def test_write_work_ids_formula(tmp_path, title):
    """= で始まるタイトルなどを、数式ではなく文字列として書き出す"""
    path = tmp_path / "works.xlsx"
    url = "https://doi.org/10.5555/a"
    importer.write_work_ids(path, [importer.work_row(url, title=title)])
    sheet = openpyxl.load_workbook(path).active
    cell = sheet.cell(2, importer.WORK_ID_COLUMNS.index("title") + 1)
    assert (cell.value, cell.data_type) == (title, "s")
    assert cell.quotePrefix is (title != "#N/A")
    # 通常の値の書式は変更しない
    url_cell = sheet.cell(2, importer.WORK_ID_COLUMNS.index("url") + 1)
    assert (url_cell.value, url_cell.quotePrefix) == (url, False)


def test_write_work_ids_control_characters(tmp_path):
    """Excelファイルに書き出せない制御文字を取り除き、ほかの資料も書き出す"""
    path = tmp_path / "works.xlsx"
    importer.write_work_ids(
        path,
        [
            importer.work_row("https://doi.org/10.5555/b", publication_year=2024),
            importer.work_row(
                "https://doi.org/10.5555/a", publication_year=2023, title="A\x01\x0bB"
            ),
        ],
    )
    df = pd.read_excel(path)
    assert list(df["url"]) == ["https://doi.org/10.5555/a", "https://doi.org/10.5555/b"]
    assert df["title"][0] == "AB"


def test_create_by_author_id_without_url_column(project):
    pd.DataFrame({"orcid": ["https://orcid.org/0000-0002-9986-7223"]}).to_excel(
        project / "authors.xlsx", index=False
    )
    result = runner.invoke(
        app, ["work-file", "create-by-author-id", "authors.xlsx", "works.xlsx"]
    )
    assert result.exit_code == 1
    assert "エラー: authors.xlsx に url 列がありません。" in result.output
    assert not (project / "works.xlsx").exists()


def test_create_by_author_id_missing_file(project):
    result = runner.invoke(
        app, ["work-file", "create-by-author-id", "missing.xlsx", "works.xlsx"]
    )
    assert result.exit_code == 2
    assert "missing.xlsx" in result.output


def write_authors(project):
    pd.DataFrame({"url": ["https://orcid.org/0000-0002-9986-7223"]}).to_excel(
        project / "authors.xlsx", index=False
    )


def create_by_author_id(*args):
    return runner.invoke(app, ["work-file", "create-by-author-id", *args])


def test_create_by_author_id_does_not_overwrite(project, fake_works):
    """記入済みの登録番号が失われないよう、--overwrite がなければ上書きしない"""
    write_authors(project)
    works = project / "works.xlsx"
    pd.DataFrame({"id": [1001], "url": ["https://doi.org/10.5555/a"]}).to_excel(
        works, index=False
    )
    before = works.read_bytes()
    result = create_by_author_id("authors.xlsx", "works.xlsx")
    assert result.exit_code == 1
    assert "works.xlsx はすでにあります" in result.output
    assert "--overwrite" in result.output
    assert works.read_bytes() == before
    # 外部に接続する前に確認する
    assert fake_works.filters == []

    result = create_by_author_id("authors.xlsx", "works.xlsx", "--overwrite")
    assert result.exit_code == 0, result.output
    assert list(pd.read_excel(works).columns) == importer.WORK_ID_COLUMNS


def test_create_by_author_id_same_file(project):
    """--overwrite を指定しても、著者識別子一覧は上書きしない"""
    write_authors(project)
    before = (project / "authors.xlsx").read_bytes()
    result = create_by_author_id("authors.xlsx", "./authors.xlsx", "--overwrite")
    assert result.exit_code == 1
    assert "同じファイルが指定されています" in result.output
    assert (project / "authors.xlsx").read_bytes() == before


def test_create_by_author_id_not_excel(project):
    (project / "authors.xlsx").write_text("url\n", encoding="utf-8")
    result = create_by_author_id("authors.xlsx", "works.xlsx")
    assert result.exit_code == 1
    assert "エラー: authors.xlsx を読み込めませんでした。" in result.output


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (requests.ConnectionError("down"), "OpenAlexに接続できませんでした"),
        (QueryError("Invalid API key"), "APIキーが正しくありません"),
        (http_error(429), "アクセスが多すぎる"),
        (http_error(500), "取得できませんでした（HTTP 500）"),
    ],
)
def test_create_by_author_id_openalex_error(project, monkeypatch, error, message):
    """著者の論文の一覧を取得できなければ、ファイルを作成せずに終了する"""

    class BrokenWorks:
        def filter(self, **kwargs):
            return self

        def paginate(self, **kwargs):
            raise error

    monkeypatch.setattr(openalex, "Works", BrokenWorks)
    write_authors(project)
    result = create_by_author_id("authors.xlsx", "works.xlsx")
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert message in result.output
    assert not (project / "works.xlsx").exists()


@pytest.mark.parametrize(
    "error", [requests.ReadTimeout(), requests.ConnectionError(), http_error(429)]
)
def test_fetch_openalex_work_error(fake_works, caplog, error):
    """一部の論文の書誌情報を取得できない場合は、URLのみを記入する"""
    url = "https://doi.org/10.5555/a"
    fake_works.works[url] = error
    assert importer.fetch_work(url) == importer.work_row(url)
    assert "見つかりませんでした" not in caplog.text
    assert "URLのみを記入しました" in caplog.text


def test_fetch_openalex_work_api_key_error(fake_works):
    url = "https://doi.org/10.5555/a"
    fake_works.works[url] = QueryError("Invalid API key")
    with pytest.raises(openalex.OpenAlexApiKeyError):
        importer.fetch_work(url)


def test_fetch_cinii_work_api_key(tmp_path, monkeypatch):
    """config.yaml の cinii_api_key を appid として送信する"""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text(
        "base_url: https://togura.example.jp\ncinii_api_key: secret-key\n",
        encoding="utf-8",
    )
    url = "https://ci.nii.ac.jp/naid/110000001"
    get = FakeGet({f"{url}.json": FakeResponse({"dc:title": [{"@value": "論文C"}]})})
    monkeypatch.setattr(requests, "get", get)
    importer.fetch_work(url)
    assert get.params == [{"appid": "secret-key"}]


def test_fetch_cinii_work_without_api_key(monkeypatch, tmp_path):
    """APIキーがなければ appid は付けない（config.yaml がない場合も）"""
    monkeypatch.chdir(tmp_path)
    url = "https://ci.nii.ac.jp/naid/110000001"
    get = FakeGet({f"{url}.json": FakeResponse({"dc:title": [{"@value": "論文C"}]})})
    monkeypatch.setattr(requests, "get", get)
    importer.fetch_work(url)
    assert get.params == [None]
