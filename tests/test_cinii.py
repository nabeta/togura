"""CiNii ResearchのJSONからのメタデータの作成のテスト（CiNii Researchには接続しない）"""

import copy
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd
import pytest
import requests
import xmlschema
from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura import cinii, importer, jpcoar
from togura.cli import app
from togura.webapi import REQUEST_TIMEOUT

runner = CliRunner()
ROOT = Path(__file__).resolve().parent.parent
# ブラウザで保存したCiNii ResearchのJSON。リポジトリには含めない
CINII_DIR = ROOT / "tests" / "cinii"
JPCOAR_XSD = ROOT / "tests" / "jpcoar" / "schema" / "2.0" / "jpcoar_scm.xsd"
SCHEMA = json.loads(
    (ROOT / "src" / "togura" / "schema" / "jpcoar.json").read_text(encoding="utf-8")
)
CRID_URL = "https://cir.nii.ac.jp/crid/1390000000000000001"

# CiNii ResearchのJSONと同じ構造のレコード
RECORD = {
    "@context": {"@vocab": "https://cir.nii.ac.jp/schema/1.0/"},
    "@id": f"{CRID_URL}.json",
    "@type": "Article",
    "productIdentifier": [
        {"identifier": {"@type": "DOI", "@value": "10.5555/Togura_2021_001"}},
        {"identifier": {"@type": "NAID", "@value": "130000000001"}},
        {"identifier": {"@type": "URI", "@value": "https://example.com/a.pdf"}},
    ],
    "resourceType": "学術雑誌論文(journal article)",
    "dc:title": [
        {"@language": "en", "@value": "Togura test article"},
        {"@language": "ja", "@value": "鳥座のテスト論文"},
        {"@language": "ja-Kana", "@value": "トグラ ノ テスト ロンブン"},
    ],
    "dc:language": "ja",
    "description": [
        {
            "type": "abstract",
            "notation": [
                {
                    "@language": "ja",
                    "@value": "<p>　1段落目&amp;記号<br/>　2段落目</p>",
                },
            ],
            "abstractLicenseFlag": "disallow",
        }
    ],
    "creator": [
        {
            "@id": "https://cir.nii.ac.jp/crid/1420000000000000001",
            "@type": "Researcher",
            "personIdentifier": [
                {"@type": "KAKEN_RESEARCHERS", "@value": "70409788"},
                {"@type": "NRID", "@value": "1000070409788"},
                {"@type": "ORCID", "@value": "0000-0002-9986-7223"},
                {"@type": "RESEARCHMAP", "@value": "https://researchmap.jp/tanabe"},
            ],
            "foaf:name": [
                {"@language": "en", "@value": "TANABE Kosuke"},
                {"@language": "ja", "@value": "田辺 浩介"},
            ],
            "jpcoar:affiliationName": [
                {"@language": "ja", "@value": "鳥座大学"},
                {"@language": "en", "@value": "Togura University"},
            ],
        },
        # 名前のない作成者は出力しない
        {"@id": "https://cir.nii.ac.jp/crid/1420000000000000002", "foaf:name": []},
    ],
    "publication": {
        "publicationIdentifier": [
            {"@type": "PISSN", "@value": "09171436"},
            {"@type": "EISSN", "@value": "1881766X"},
            {"@type": "ISSN", "@value": "09171436"},
            {"@type": "LISSN", "@value": "09171436"},
            {"@type": "NDL_BIB_ID", "@value": "000000077326"},
            {"@type": "NCID", "@value": "AN10459774"},
        ],
        "prism:publicationName": [
            {"@language": "ja", "@value": "鳥座学会誌"},
            {"@language": "en", "@value": "Journal of Togura"},
            {"@language": "ja", "@value": "鳥座学会誌"},
        ],
        "dc:publisher": [{"@language": "ja", "@value": "鳥座学会"}],
        "prism:publicationDate": "2021-12-18",
        "prism:volume": "31",
        "prism:number": "4",
        "prism:startingPage": "497",
        "prism:endingPage": "502",
    },
    "dcterms:accessRights": "http://purl.org/coar/access_right/c_abf2",
    "foaf:topic": [
        {"@id": "https://cir.nii.ac.jp/all?q=a", "dc:title": "データリポジトリ"},
        {"@id": "https://cir.nii.ac.jp/all?q=b", "dc:title": "RO-Crate"},
        {"@id": "https://cir.nii.ac.jp/all?q=b", "dc:title": "RO-Crate"},
    ],
    "relatedProduct": [
        {
            "@id": "https://cir.nii.ac.jp/crid/2120000000000000001",
            "@type": "OtherWorks",
            "relationType": ["isSupplementedBy"],
            "jpcoar:relatedTitle": [{"@language": "ja", "@value": "関連データ"}],
        },
        {
            "@id": "https://cir.nii.ac.jp/crid/1390000000000000002",
            "@type": "Article",
            "relationType": ["cites", "unknownRelation"],
        },
    ],
}


def test_generate_entry():
    assert cinii.generate_entry(RECORD) == {
        "title": [
            {"title": "Togura test article", "lang": "en"},
            {"title": "鳥座のテスト論文", "lang": "ja"},
            {"title": "トグラ ノ テスト ロンブン", "lang": "ja-Kana"},
        ],
        "type": "journal article",
        "identifier": ["https://doi.org/10.5555/Togura_2021_001", CRID_URL],
        "creator": [
            {
                "creator_name": [
                    {"name": "TANABE Kosuke", "lang": "en"},
                    {"name": "田辺 浩介", "lang": "ja"},
                ],
                # 研究者番号はNRIDのURL、ORCIDはURLにする。researchmapは対象外
                "name_identifier": [
                    {
                        "identifier_scheme": "e-Rad_Researcher",
                        "identifier": "https://nrid.nii.ac.jp/nrid/1000070409788",
                    },
                    {
                        "identifier_scheme": "ORCID",
                        "identifier": "https://orcid.org/0000-0002-9986-7223",
                    },
                ],
                "affiliation": [
                    {
                        "affiliation_name": [
                            {"name": "鳥座大学", "lang": "ja"},
                            {"name": "Togura University", "lang": "en"},
                        ]
                    }
                ],
            }
        ],
        "access_rights": "open access",
        "subject": [
            {"subject": "データリポジトリ", "subject_scheme": "Other"},
            {"subject": "RO-Crate", "subject_scheme": "Other"},
        ],
        # HTMLを除き、段落・改行を改行にする
        "description": [
            {
                "description": "1段落目&記号\n2段落目",
                "description_type": "Abstract",
                "lang": "ja",
            }
        ],
        "publisher": [{"publisher": "鳥座学会", "lang": "ja"}],
        "date": [{"date": "2021-12-18", "date_type": "Issued"}],
        "language": ["jpn"],
        # Toguraで使用できない関連の種類は出力しない
        "relation": [
            {
                "relation_type": "isSupplementedBy",
                "related_identifier": {
                    "identifier": "https://cir.nii.ac.jp/crid/2120000000000000001",
                    "identifier_type": "URI",
                },
                "related_title": [{"related_title": "関連データ", "lang": "ja"}],
            },
            {
                "relation_type": "Cites",
                "related_identifier": {
                    "identifier": "https://cir.nii.ac.jp/crid/1390000000000000002",
                    "identifier_type": "URI",
                },
            },
        ],
        # ISSNはハイフン付きにし、冊子体・電子版と同じISSN、ISSN-Lなどは除く
        "source_identifier": [
            {"identifier_type": "PISSN", "identifier": "0917-1436"},
            {"identifier_type": "EISSN", "identifier": "1881-766X"},
            {"identifier_type": "NCID", "identifier": "AN10459774"},
        ],
        # 同じ言語・値の収録物名は1回だけ
        "source_title": [
            {"source_title": "鳥座学会誌", "lang": "ja"},
            {"source_title": "Journal of Togura", "lang": "en"},
        ],
        "volume": "31",
        "issue": "4",
        "page_start": "497",
        "page_end": "502",
    }


def test_generate_entry_minimal():
    """項目の少ないレコードでもエラーにならず、値のない項目は出力しない"""
    record = {
        "@id": f"{CRID_URL}.json",
        "@type": "Product",
        "dc:title": [{"@value": "タイトルのみ"}],
    }
    assert cinii.generate_entry(record) == {
        "title": [{"title": "タイトルのみ"}],
        "type": "other",
        "identifier": [CRID_URL],
        "creator": [],
    }


@pytest.mark.parametrize(
    ("resource_type", "record_type", "expected"),
    [
        ("学術雑誌論文(journal article)", "Article", "journal article"),
        (
            "紀要論文(departmental bulletin paper)",
            "Article",
            "departmental bulletin paper",
        ),
        ("博士論文（doctoral thesis）", "Dissertation", "doctoral thesis"),
        # 英語の資源タイプがない、またはToguraで使用できない場合は @type から決める
        ("学位論文", "Dissertation", "thesis"),
        ("本", "Book", "book"),
        ("研究データ(research data)", "Dataset", "dataset"),
        ("文献書誌", "Article", "article"),
        ("学会発表", "Product", "other"),
        (None, None, "other"),
    ],
)
def test_resource_type(resource_type, record_type, expected):
    record = {"resourceType": resource_type, "@type": record_type}
    assert cinii.resource_type(record) == expected
    assert expected in SCHEMA["properties"]["type"]["enum"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("09171436", "0917-1436"),
        ("1881766x", "1881-766X"),
        ("0917-1436", "0917-1436"),
    ],
)
def test_format_issn(value, expected):
    assert cinii.format_issn(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"), [("ja", "jpn"), ("en", "eng"), ("jpn", "jpn"), ("zz", None)]
)
def test_language_code(value, expected):
    assert cinii.language_code(value) == expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://cir.nii.ac.jp/crid/1390009683039327488", True),
        (" https://ci.nii.ac.jp/naid/130008161494 ", True),
        ("https://cir.nii.ac.jp/all?q=test", False),
        ("https://doi.org/10.5555/a", False),
        (None, False),
    ],
)
def test_is_cinii_url(url, expected):
    assert cinii.is_cinii_url(url) is expected


# --- CiNii Researchからの取得 ---


class FakeResponse:
    def __init__(self, data=None, status_code=200, headers=None, text=None):
        self.data = data
        self.status_code = status_code
        self.headers = headers or {}
        self.text = text

    def json(self):
        if self.text is not None:
            raise ValueError("invalid json")
        return self.data


@pytest.fixture
def requests_get(monkeypatch):
    """requests.get の代わり。呼び出された内容を記録し、response を返す"""
    calls = []
    state = {"response": FakeResponse(RECORD), "calls": calls}

    def get(url, params=None, headers=None, timeout=None):
        calls.append((url, params, headers, timeout))
        if isinstance(state["response"], Exception):
            raise state["response"]
        return state["response"]

    monkeypatch.setattr(requests, "get", get)
    return state


@pytest.mark.parametrize(
    ("url", "request_url"),
    [
        (CRID_URL, f"{CRID_URL}.json"),
        (f"{CRID_URL}/", f"{CRID_URL}.json"),
        (f"{CRID_URL}.json", f"{CRID_URL}.json"),
        # CiNii ArticlesのURLは転送先からJSONを取得する
        (
            "https://ci.nii.ac.jp/naid/130000000001",
            "https://ci.nii.ac.jp/naid/130000000001.json",
        ),
        # http:// のURLでも、常にHTTPSで接続する
        (CRID_URL.replace("https://", "http://"), f"{CRID_URL}.json"),
        (CRID_URL.replace("https://", "HTTP://"), f"{CRID_URL}.json"),
        (
            CRID_URL.replace("https://cir.nii.ac.jp", "http://cir.nii.ac.jp:80"),
            f"{CRID_URL}.json",
        ),
        (
            "http://ci.nii.ac.jp/naid/130000000001",
            "https://ci.nii.ac.jp/naid/130000000001.json",
        ),
        # バックスラッシュを含むURLでも、CiNii以外のホストには接続しない
        (
            CRID_URL.replace("https://", "https://evil.example\\@"),
            f"{CRID_URL}.json",
        ),
    ],
)
def test_fetch_record(requests_get, url, request_url):
    assert cinii.fetch_record(url) == RECORD
    # APIキーがなければ appid は付けない
    assert requests_get["calls"] == [
        (request_url, None, {"Accept": "application/ld+json"}, REQUEST_TIMEOUT)
    ]


@pytest.mark.parametrize("api_key", ["secret-key", " secret-key "])
def test_fetch_record_api_key(requests_get, api_key):
    """APIキーはURLのパラメータ appid として送信する"""
    cinii.fetch_record(CRID_URL, api_key)
    [(_url, params, _headers, _timeout)] = requests_get["calls"]
    assert params == {"appid": "secret-key"}


def test_fetch_record_error_hides_api_key(requests_get):
    """接続できない場合のエラーメッセージに、APIキーを含めない"""
    requests_get["response"] = requests.ConnectionError(
        f"Max retries exceeded with url: {CRID_URL}.json?appid=secret-key"
    )
    with pytest.raises(cinii.CiNiiAccessError) as e:
        cinii.fetch_record(CRID_URL, "secret-key")
    assert "secret-key" not in str(e.value)
    assert e.value.__cause__ is None
    assert "ConnectionError" in str(e.value)


@pytest.mark.parametrize(
    ("response", "message"),
    [
        # AWS WAFによるアクセスの制限
        (
            FakeResponse(
                status_code=202, headers={"x-amzn-waf-action": "challenge"}, text=""
            ),
            "CiNii Researchがアクセスを制限しているため",
        ),
        (FakeResponse(status_code=404), "（HTTP 404）"),
        (FakeResponse(text="<html>"), "JSONではありませんでした"),
        (requests.ConnectionError("refused"), "に接続できませんでした"),
    ],
)
def test_fetch_record_error(requests_get, response, message):
    requests_get["response"] = response
    with pytest.raises(cinii.CiNiiAccessError, match=message):
        cinii.fetch_record(CRID_URL)


# --- work-file import ---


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
    pd.DataFrame(
        [[entry_id, url] + [None] * 7 for entry_id, url in rows],
        columns=importer.WORK_ID_COLUMNS,
    ).to_excel(project / "works.xlsx", index=False)


def test_import_cinii(project, requests_get):
    write_works_xlsx(project, [[1001, CRID_URL]])
    result = runner.invoke(app, ["work-file", "import", "works.xlsx"])
    assert result.exit_code == 0, result.output
    # config.yaml にAPIキーがなければ appid は付けない
    assert [call[1] for call in requests_get["calls"]] == [None]
    assert "1件のメタデータファイルを作成しました。" in result.output
    [path] = (project / "work").glob("1001_*/jpcoar20.yaml")
    # フォルダ名には最初のタイトルを使用する
    assert path.parent.name == "1001_Togura test article"
    assert path.read_text(encoding="utf-8").startswith(importer.YAML_SCHEMA_HEADER)
    with open(path, encoding="utf-8") as f:
        assert YAML(typ="safe").load(f) == cinii.generate_entry(RECORD)


def test_import_cinii_http_url(project, requests_get):
    """Excelファイルに http:// のURLが書かれていても、HTTPSで取得する"""
    write_works_xlsx(project, [[1001, CRID_URL.replace("https://", "http://")]])
    result = runner.invoke(app, ["work-file", "import", "works.xlsx"])
    assert result.exit_code == 0, result.output
    assert [call[0] for call in requests_get["calls"]] == [f"{CRID_URL}.json"]
    assert "1件のメタデータファイルを作成しました。" in result.output


def test_import_cinii_blocked(project, requests_get, caplog):
    """CiNii Researchがアクセスを制限している場合は、スキップする"""
    requests_get["response"] = FakeResponse(
        status_code=202, headers={"x-amzn-waf-action": "challenge"}, text=""
    )
    write_works_xlsx(project, [[1001, CRID_URL]])
    result = runner.invoke(app, ["work-file", "import", "works.xlsx"])
    assert result.exit_code == 0, result.output
    assert "0件のメタデータファイルを作成しました。" in result.output
    assert list((project / "work").iterdir()) == []
    assert "CiNii Researchがアクセスを制限しているため" in caplog.text


# --- 保存したCiNii ResearchのJSON（tests/cinii）---

SAVED_RECORDS = sorted(CINII_DIR.glob("*.json")) if CINII_DIR.is_dir() else []


@pytest.mark.skipif(
    not SAVED_RECORDS, reason="CiNii ResearchのJSONが tests/cinii にありません"
)
@pytest.mark.parametrize("path", SAVED_RECORDS, ids=lambda p: p.stem)
def test_saved_record(path):
    """保存したJSONから作成したメタデータを、JPCOARスキーマのXMLに変換できる"""
    record = json.loads(path.read_text(encoding="utf-8"))
    entry = cinii.generate_entry(copy.deepcopy(record))

    assert entry["title"]
    assert entry["type"] in SCHEMA["properties"]["type"]["enum"]
    assert f"https://cir.nii.ac.jp/crid/{path.stem}" in entry["identifier"]
    assert entry.get("access_rights") in [
        None,
        *SCHEMA["properties"]["access_rights"]["enum"],
    ]
    for relation in entry.get("relation", []):
        assert relation["relation_type"] in cinii.RELATION_TYPES

    entry["id"] = "1001"
    root = jpcoar.generate(entry, "https://togura.example.jp")
    if JPCOAR_XSD.is_file():
        xmlschema.XMLSchema(str(JPCOAR_XSD), allow="local").validate(
            ET.tostring(root, encoding="unicode")
        )


def test_import_cinii_api_key(project, requests_get):
    """config.yaml の cinii_api_key を appid として送信する"""
    yaml = YAML()
    with open(project / "config.yaml", encoding="utf-8") as f:
        config = yaml.load(f)
    config["cinii_api_key"] = "secret-key"
    with open(project / "config.yaml", "w", encoding="utf-8") as f:
        yaml.dump(config, f)

    write_works_xlsx(project, [[1001, CRID_URL]])
    result = runner.invoke(app, ["work-file", "import", "works.xlsx"])
    assert result.exit_code == 0, result.output
    assert [call[1] for call in requests_get["calls"]] == [{"appid": "secret-key"}]
    # APIキーは表示しない
    assert "secret-key" not in result.output
