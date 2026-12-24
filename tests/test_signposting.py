"""signposting.py（FAIR Signposting Level 1）のテスト"""

import json
import shutil
from pathlib import Path

import pytest
from lxml import html as lxml_html
from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura import signposting
from togura.cli import app, create_project_files

PACKAGE_DIR = Path(__file__).resolve().parent.parent / "src" / "togura"
SAMPLE_YAML = PACKAGE_DIR / "samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
BASE_URL = "https://togura.example.jp"
ENTRY_URL = f"{BASE_URL}/1"


def hrefs(entry, rel, files=()):
    links = signposting.links({"id": "1", **entry}, files, BASE_URL)
    return [link["href"] for link in links if link["rel"] == rel]


def test_generate(tmp_path, monkeypatch):
    """詳細画面のhead要素に、Level 1で必須のリンクを出力する"""
    monkeypatch.chdir(tmp_path)
    create_project_files(tmp_path)
    with open(tmp_path / "config.yaml", "w", encoding="utf-8") as f:
        YAML().dump({"site_name": "a", "base_url": BASE_URL, "jalc_site_id": "SI/x"}, f)
    work = tmp_path / "work" / "1_article"
    work.mkdir()
    shutil.copy(SAMPLE_YAML, work / "jpcoar20.yaml")
    (work / "本文 1.pdf").write_bytes(b"%PDF")
    result = CliRunner().invoke(app, ["generate"])
    assert result.exit_code == 0, result.output

    page = (tmp_path / "public/1/ro-crate-preview.html").read_text(encoding="utf-8")
    links = [
        dict(link.attrib)
        for link in lxml_html.document_fromstring(page).xpath("/html/head/link")
        if link.get("rel") != "stylesheet"
    ]
    assert links == [
        {"rel": "cite-as", "href": "https://doi.org/10.15017/64495"},
        {"rel": "type", "href": "https://schema.org/ScholarlyArticle"},
        {"rel": "type", "href": "https://schema.org/AboutPage"},
        *(link for link in links if link["rel"] == "author"),
        {"rel": "license", "href": "https://spdx.org/licenses/CC-BY-4.0"},
        {
            "rel": "describedby",
            "href": f"{ENTRY_URL}/jpcoar20.xml",
            "type": "application/xml",
            "profile": "https://github.com/JPCOAR/schema/blob/master/2.0/",
        },
        {
            "rel": "describedby",
            "href": f"{ENTRY_URL}/ro-crate-metadata.json",
            "type": "application/ld+json",
            "profile": "https://w3id.org/ro/crate",
        },
        {
            "rel": "item",
            "href": f"{ENTRY_URL}/data/%E6%9C%AC%E6%96%87%201.pdf",
            "type": "application/pdf",
        },
        {
            "rel": "item",
            "href": "http://repository.dl.itc.u-tokyo.ac.jp/files/64495/JIS_12_3_34-57.pdf",
            "type": "application/pdf",
        },
    ]
    # リンク先のメタデータのファイルが出力されている
    for link in links:
        if link["rel"] == "describedby":
            name = link["href"].removeprefix(f"{BASE_URL}/")
            assert (tmp_path / "public" / name).is_file()


@pytest.mark.parametrize(
    "identifier", ["10.5555/a", "https://doi.org/10.5555/a", "doi:10.5555/a"]
)
def test_cite_as_registered_doi(identifier):
    entry = {"identifier_registration": {"identifier": identifier}}
    assert hrefs(entry, "cite-as") == ["https://doi.org/10.5555/a"]


def test_cite_as_without_registered_doi():
    """この詳細画面に転送されるとは限らない識別子は、cite-as に使用しない"""
    entry = {"identifier": ["http://hdl.handle.net/2115/64495"]}
    assert hrefs(entry, "cite-as") == [f"{ENTRY_URL}/ro-crate-preview.html"]


def test_authors():
    def creator(*identifiers):
        return {
            "name_identifier": [
                {"identifier_scheme": scheme, "identifier": identifier}
                for scheme, identifier in identifiers
            ]
        }

    entry = {
        "creator": [
            creator(
                ("ISNI", "https://isni.org/isni/0000000121032683"),
                ("ORCID", "https://orcid.org/0000-0002-9986-7223"),
            ),
            creator(("ORCID", "0000-0002-1825-009x")),
            creator(("ORCID", "http://orcid.org/0000-0002-9986-7223")),
            creator(("ISNI", "https://isni.org/isni/0000000121032683")),
            # URLの形式の識別子がない作成者は出力しない
            creator(("e-Rad_Researcher", "12345678")),
            {},
        ]
    }
    assert hrefs(entry, "author") == [
        "https://orcid.org/0000-0002-9986-7223",
        "https://orcid.org/0000-0002-1825-009X",
        "https://isni.org/isni/0000000121032683",
    ]


@pytest.mark.parametrize(
    ("uris", "expected"),
    [
        ([], []),
        ([None, "CC BY"], []),
        (["https://creativecommons.org/licenses/by/4.0/"], ["CC-BY-4.0"]),
        (["http://creativecommons.org/licenses/by-nc-nd/3.0"], ["CC-BY-NC-ND-3.0"]),
        (["https://creativecommons.org/licenses/by-sa/4.0/deed.ja"], ["CC-BY-SA-4.0"]),
        (["https://creativecommons.org/publicdomain/zero/1.0/deed.en"], ["CC0-1.0"]),
        # SPDXの識別子にできないものは、そのまま出力する
        (
            ["https://creativecommons.org/licenses/by/2.1/jp/"],
            ["https://creativecommons.org/licenses/by/2.1/jp/"],
        ),
        (
            ["https://rightsstatements.org/vocab/InC/1.0/"],
            ["https://rightsstatements.org/vocab/InC/1.0/"],
        ),
        # 1件のみ出力し、クリエイティブ・コモンズ・ライセンスを優先する
        (
            [
                "https://example.jp/terms",
                "https://creativecommons.org/licenses/by/4.0/",
            ],
            ["CC-BY-4.0"],
        ),
    ],
)
def test_license(uris, expected):
    entry = {"rights": [{"rights_uri": uri} if uri else {} for uri in uris]}
    assert hrefs(entry, "license") == [
        url if url.startswith("https:") else f"https://spdx.org/licenses/{url}"
        for url in expected
    ]


def test_items():
    entry = {
        "file": [
            {"uri": f"{ENTRY_URL}/data/a.csv", "mime_type": "text/plain"},
            {"uri": "https://example.jp/b.pdf"},
            {"uri": "https://example.jp/t.png", "object_type": "thumbnail"},
            {"uri": "https://example.jp/manifest.json", "object_type": "iiif"},
            {"extent": ["1GB"]},
        ]
    }
    links = signposting.links({"id": "1", **entry}, ["a.csv", "x.unknown0"], BASE_URL)
    assert [
        (link["href"], link["type"]) for link in links if link["rel"] == "item"
    ] == [
        (f"{ENTRY_URL}/data/a.csv", "text/csv"),
        (f"{ENTRY_URL}/data/x.unknown0", None),
        ("https://example.jp/b.pdf", "application/pdf"),
    ]


def test_resource_types_match_schema():
    """対応表の資源タイプが、JPCOARスキーマの資源タイプの一覧にある"""
    schema = json.loads(
        (PACKAGE_DIR / "schema/jpcoar.json").read_text(encoding="utf-8")
    )
    assert set(signposting.SCHEMA_ORG_TYPE_OF) <= set(
        schema["properties"]["type"]["enum"]
    )
    assert hrefs({"type": "patent"}, "type")[0] == "https://schema.org/CreativeWork"


def test_base_url_with_trailing_slash():
    links = signposting.links({"id": "1"}, [], f"{BASE_URL}/")
    assert links[0]["href"] == f"{ENTRY_URL}/ro-crate-preview.html"
