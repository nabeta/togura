import datetime
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import xmlschema
from ruamel.yaml import YAML

from togura import jalc


def test_add_creator():
    yaml = YAML()
    path = f"{Path(__file__).parent}/../src/togura/samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
    root = ET.Element("root")
    with open(path, "r", encoding="utf-8") as file:
        entry = yaml.load(file)
        body = ET.SubElement(root, "body")
        content = ET.SubElement(body, "content", {"sequence": "0"})
        assert jalc.add_creator(entry, root, content) is not None


def test_add_contributor():
    yaml = YAML()
    path = f"{Path(__file__).parent}/../src/togura/samples/05_doctoral_thesis_oa/jpcoar20.yaml"
    root = ET.Element("root")
    with open(path, "r", encoding="utf-8") as file:
        entry = yaml.load(file)
        body = ET.SubElement(root, "body")
        head = ET.SubElement(root, "head")
        content = ET.SubElement(body, "content", {"sequence": "0"})
        content_classification = ET.SubElement(head, "content_classification")
        content_classification.text = "03"
        assert (
            jalc.add_contributor(entry, root, content, content_classification)
            is not None
        )


def test_add_date():
    yaml = YAML()
    path = f"{Path(__file__).parent}/../src/togura/samples/05_doctoral_thesis_oa/jpcoar20.yaml"
    root = ET.Element("root")
    with open(path, "r", encoding="utf-8") as file:
        entry = yaml.load(file)
        body = ET.SubElement(root, "body")
        head = ET.SubElement(root, "head")
        content = ET.SubElement(body, "content", {"sequence": "0"})
        content_classification = ET.SubElement(head, "content_classification")
        content_classification.text = "03"
        classification = "article"
        assert (
            jalc.add_date(entry, root, content, content_classification, classification)
            is not None
        )


def test_add_funding_reference():
    yaml = YAML()
    path = f"{Path(__file__).parent}/../src/togura/samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
    root = ET.Element("root")
    with open(path, "r", encoding="utf-8") as file:
        entry = yaml.load(file)
        body = ET.SubElement(root, "body")
        content = ET.SubElement(body, "content", {"sequence": "0"})
        assert jalc.add_funding_reference(entry, root, content) is not None


# --- jpcoar20.yaml から jalc.xml への変換 ---

ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = ROOT / "src" / "togura" / "samples"
JALC_SCHEMA_DIR = ROOT / "tests" / "jalc"
BASE_URL = "https://togura.example.jp"
ENTRY_ID = "1"

# content_classification に対応するJaLCのXSDスキーマ
JALC_SCHEMAS = {
    "01": "article.xsd",
    "02": "book.xsd",
    "03": "research_data.xsd",
    "04": "e-learning.xsd",
}


# JaLC XMLが出力されるサンプル（ID登録があり、資源タイプがJaLCのコンテンツ種別に対応するもの）
JALC_SAMPLES = [
    "01_departmental_bulletin_paper_oa",
    "05_doctoral_thesis_oa",
    "06_doctoral_thesis_published",
    "07_dataset",
    "12_digital_archive",
]


@pytest.fixture
def project(tmp_path, monkeypatch):
    """設定ファイルを置いたフォルダに移動する"""
    monkeypatch.chdir(tmp_path)
    with open(tmp_path / "config.yaml", "w", encoding="utf-8") as file:
        YAML().dump(
            {
                "organization": "鳥座大学",
                "site_name": "鳥座大学機関リポジトリ",
                "base_url": BASE_URL,
                "email": "",
                "jalc_site_id": "SI/togura.dummy",
                "logo_filename": "logo.png",
            },
            file,
        )
    return tmp_path


def generate_jalc(project: Path, entry: dict) -> Path:
    """資料のフォルダを作成してJaLC XMLを出力し、出力先のパスを返す"""
    data_dir = project / "work" / f"{ENTRY_ID}_sample"
    data_dir.mkdir(parents=True)
    with open(data_dir / "jpcoar20.yaml", "w", encoding="utf-8") as file:
        YAML().dump(entry, file)
    output_dir = project / "public"
    (output_dir / ENTRY_ID).mkdir(parents=True)
    jalc.generate(str(data_dir), str(output_dir), BASE_URL)
    return output_dir / ENTRY_ID / "jalc.xml"


def find_element(
    parent: "ET.Element | ET.ElementTree[ET.Element]", path: str
) -> ET.Element:
    """要素を取得する。見つからなければテストを失敗させる"""
    element = parent.find(path)
    assert element is not None, f"{path} が見つかりません"
    return element


def load_sample(name: str) -> dict:
    with open(SAMPLES_DIR / name / "jpcoar20.yaml", encoding="utf-8") as file:
        return YAML().load(file)


# JaLCのXSDスキーマはリポジトリに含めていないため、tests/jalc に置いた場合のみ検証する
@pytest.mark.skipif(
    not JALC_SCHEMA_DIR.is_dir(),
    reason="JaLCのXSDスキーマが tests/jalc にありません",
)
@pytest.mark.parametrize("name", JALC_SAMPLES)
def test_generate_valid_against_schema(project, name):
    """出力したJaLC XMLがJaLCのXSDスキーマに適合する"""
    validate_with_schema(generate_jalc(project, load_sample(name)))


def validate_with_schema(xml_path: Path) -> None:
    """content_classification に対応するJaLCのXSDスキーマで検証する"""
    classification = ET.parse(xml_path).findtext("head/content_classification")
    assert classification is not None
    schema = xmlschema.XMLSchema(str(JALC_SCHEMA_DIR / JALC_SCHEMAS[classification]))
    schema.validate(str(xml_path))


def validate_with_schema_if_available(xml_path: Path) -> None:
    """tests/jalc にXSDスキーマがある場合のみ検証する"""
    if JALC_SCHEMA_DIR.is_dir():
        validate_with_schema(xml_path)


def test_generate_departmental_bulletin_paper(project):
    """紀要論文のサンプルの各項目が正しく変換される"""
    xml_path = generate_jalc(project, load_sample("01_departmental_bulletin_paper_oa"))
    root = ET.parse(xml_path).getroot()

    assert [e.text for e in find_element(root, "head")] == ["0", "0", "01", "01"]
    assert root.findtext("body/site_id") == "SI/togura.dummy"

    content = find_element(root, "body/content")
    assert content.attrib == {"sequence": "0", "classification": "article"}
    assert content.findtext("doi") == "10.15017/64495"
    assert content.findtext("url") == f"{BASE_URL}/{ENTRY_ID}/ro-crate-preview.html"
    # PISSNはISSNとして出力される
    assert [
        (e.get("type"), e.text) for e in content.findall("journal_id_list/journal_id")
    ] == [("ISSN", "1880-697X"), ("NCID", "AA12032633")]
    # 言語は2文字のコードになる（ja-Kana、ja-Latn は ja）
    assert [
        (e.get("lang"), e.findtext("title"))
        for e in content.findall("title_list/titles")
    ] == [
        ("ja", "情報爆発時代の研究基盤構想"),
        (
            "en",
            "Research Project on Cyber Infrastructure for Information-explosion Era",
        ),
        ("ja", "ジョウホウ バクハツ ジダイ ノ ケンキュウ キバン コウソウ"),
        ("ja", "Joho bakuhatsu jidai no kenkyu kiban koso"),
    ]

    creators = content.findall("creator_list/creator")
    assert len(creators) == 1
    assert creators[0].get("sequence") == "0"
    assert [
        (e.get("lang"), e.findtext("first_name")) for e in creators[0].findall("names")
    ] == [("ja", "安達, 淳"), ("en", "Adachi, Jun"), ("ja", "アダチ, ジュン")]
    affiliation = find_element(creators[0], "affiliations/affiliation")
    assert [
        (e.get("lang"), e.text) for e in affiliation.findall("affiliation_name")
    ] == [("ja", "東京大学"), ("en", "The University of Tokyo")]
    assert find_element(affiliation, "affiliation_identifier").attrib == {
        "type": "ISNI"
    }
    assert (
        affiliation.findtext("affiliation_identifier")
        == "http://www.isni.org/isni/0000000121691048"
    )
    id_code = find_element(creators[0], "researcher_id/id_code")
    assert id_code.get("type") == "ORCID"
    assert id_code.text == "https://orcid.org/0000-0001-0002-0003"

    assert [e.text for e in find_element(content, "publication_date")] == [
        "2015",
        "10",
        "01",
    ]
    assert content.findtext("date") == "20151001"
    assert content.findtext("volume") == "12"
    assert content.findtext("issue") == "3"
    assert content.findtext("first_page") == "34"
    assert content.findtext("last_page") == "57"

    fund = find_element(content, "fund_list/fund")
    assert fund.findtext("funder_name") == "日本学術振興会"
    # e-Rad_funder は Other として出力される
    assert find_element(fund, "funder_identifier").attrib == {"type": "Other"}
    assert fund.findtext("funder_identifier") == "1025"
    assert fund.findtext("award_number_group/award_number") == "JP18049069"

    # 紀要論文には出版者を出力しない
    assert content.find("publisher") is None


def test_generate_without_identifier_registration(project):
    """ID登録が記述されていなければ出力しない"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    del entry["identifier_registration"]
    assert not generate_jalc(project, entry).exists()


@pytest.mark.parametrize("creator", [None, []])
def test_generate_without_creator(project, creator):
    """作成者のない資料では、creator_list を出力しない"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    if creator is None:
        del entry["creator"]
    else:
        entry["creator"] = creator
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find(".//creator_list") is None
    validate_with_schema_if_available(xml_path)


def test_generate_unsupported_type(project):
    """JaLCのコンテンツ種別に対応しない資源タイプは出力しない"""
    entry = load_sample("12_digital_archive")
    assert entry["identifier_registration"]
    entry["type"] = "image"
    assert not generate_jalc(project, entry).exists()


def test_generate_digital_archive(project):
    """デジタルアーカイブの図書を書籍（book_classification 01）として出力する"""
    xml_path = generate_jalc(project, load_sample("12_digital_archive"))
    root = ET.parse(xml_path).getroot()
    assert root.findtext("head/content_classification") == "02"
    content = find_element(root, "body/content")
    assert content.findtext("doi") == "10.20730/200017323"
    assert content.findtext("book_classification") == "01"
    assert content.findtext("title_list/titles/title") == "和訓栞"
    # 日付の範囲（1777/1830）は開始年を発行年とし、月・日は出力しない
    assert [(e.tag, e.text) for e in find_element(content, "publication_date")] == [
        ("year", "1777")
    ]
    # 出版者（publisher）がないため、出版者情報の最初の出版者名を使用する
    assert content.findtext("publisher/publisher_name") == "須原屋, 茂兵衞"
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2021-12-18", (2021, 12, 18)),
        ("2021-12", (2021, 12, None)),
        ("2021", (2021, None, None)),
        (2021, (2021, None, None)),
        ("1777/1830", (1777, None, None)),
        ("2021-04-01/2022-03-31", (2021, 4, 1)),
        (datetime.date(2021, 12, 18), (2021, 12, 18)),
        (datetime.datetime(2021, 12, 18, 10, 0), (2021, 12, 18)),
        ("2021-02-30", (None, None, None)),
        ("安永6", (None, None, None)),
    ],
)
def test_parse_date(value, expected):
    assert jalc.parse_date(value) == expected


@pytest.mark.parametrize(
    ("date", "expected"),
    [
        ("2015-10-01", [("year", "2015"), ("month", "10"), ("day", "01")]),
        ("2015-10", [("year", "2015"), ("month", "10")]),
        ("2015", [("year", "2015")]),
    ],
)
def test_generate_publication_date(project, date, expected):
    """発行日の月・日は、わかる場合のみ出力する"""
    entry = load_sample("05_doctoral_thesis_oa")
    entry["date"] = [{"date": date, "date_type": "Issued"}]
    xml_path = generate_jalc(project, entry)
    publication_date = find_element(ET.parse(xml_path), "body/content/publication_date")
    assert [(e.tag, e.text) for e in publication_date] == expected
    validate_with_schema_if_available(xml_path)


def test_generate_article_partial_date(project):
    """論文の date（YYYYMMDD）は、年月日がすべてわかる場合のみ出力する"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["date"] = [{"date": "2015-10", "date_type": "Issued"}]
    xml_path = generate_jalc(project, entry)
    content = find_element(ET.parse(xml_path), "body/content")
    assert [e.tag for e in find_element(content, "publication_date")] == [
        "year",
        "month",
    ]
    assert content.find("date") is None


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        # 出版者を優先する
        (
            {
                "publisher": [{"publisher": "鳥座出版", "lang": "ja"}],
                "jpcoar_publisher": [
                    {"publisher_name": [{"publisher_name": "須原屋", "lang": "ja"}]}
                ],
            },
            "鳥座出版",
        ),
        (
            {
                "jpcoar_publisher": [
                    {"publisher_name": [{"publisher_name": "須原屋", "lang": "ja"}]}
                ]
            },
            "須原屋",
        ),
        # どちらもなければ、設定ファイルの組織名
        ({}, "鳥座大学"),
    ],
)
def test_generate_publisher_name(project, fields, expected):
    entry = load_sample("12_digital_archive")
    entry.pop("publisher", None)
    entry.pop("jpcoar_publisher", None)
    entry.update(fields)
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).findtext("body/content/publisher/publisher_name") == (
        expected
    )


# --- 寄与者 ---


def contributors_of(xml_path: Path) -> list:
    return ET.parse(xml_path).findall("body/content/contributor_list/contributor")


def test_generate_dataset_contributors(project):
    """研究データの寄与者が contributor_list に出力される"""
    xml_path = generate_jalc(project, load_sample("07_dataset"))
    contributors = contributors_of(xml_path)

    assert [(c.get("sequence"), c.get("contributor_type")) for c in contributors] == [
        ("0", "ProjectLeader"),
        ("1", "DataCollector"),
        ("2", "ContactPerson"),
    ]
    first = contributors[0]
    # XSDスキーマの順序（names、affiliations、researcher_id）で出力される
    assert [e.tag for e in first] == [
        "names",
        "names",
        "names",
        "affiliations",
        "researcher_id",
    ]
    assert [
        (e.get("lang"), e.findtext("first_name")) for e in first.findall("names")
    ] == [
        ("ja", "夏目, 漱石"),
        ("en", "Natsume, Soseki"),
        ("ja", "ナツメ, ソウセキ"),
    ]
    affiliation = find_element(first, "affiliations/affiliation")
    assert affiliation.get("sequence") == "0"
    assert [
        (e.get("lang"), e.text) for e in affiliation.findall("affiliation_name")
    ] == [("ja", "東京大学"), ("en", "The University of Tokyo")]
    assert find_element(affiliation, "affiliation_identifier").get("type") == "ISNI"
    id_code = find_element(first, "researcher_id/id_code")
    assert (id_code.get("type"), id_code.text) == (
        "ORCID",
        "https://orcid.org/0000-0001-0002-0003",
    )
    validate_with_schema_if_available(xml_path)


def test_generate_contributor_without_contributor_type(project):
    """寄与者の種別がなければ必須の contributor_type に Other を出力する"""
    entry = load_sample("07_dataset")
    del entry["contributor"][0]["contributor_type"]
    xml_path = generate_jalc(project, entry)
    assert [c.get("contributor_type") for c in contributors_of(xml_path)] == [
        "Other",
        "DataCollector",
        "ContactPerson",
    ]
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize(
    ("scheme", "expected"),
    [
        ("ISNI", "ISNI"),
        ("GRID", "GRID"),
        ("ROR", "ROR"),
        ("Ringgold", "RINGGOLD"),
        ("kakenhi", "Other"),
    ],
)
def test_generate_contributor_affiliation_identifier_type(project, scheme, expected):
    """所属機関識別子のスキームをJaLCで使用できる type に変換する"""
    entry = load_sample("07_dataset")
    entry["contributor"][0]["affiliation"][0]["name_identifier"][0][
        "identifier_scheme"
    ] = scheme
    xml_path = generate_jalc(project, entry)
    identifier = contributors_of(xml_path)[0].find(
        "affiliations/affiliation/affiliation_identifier"
    )
    assert identifier.get("type") == expected
    validate_with_schema_if_available(xml_path)


def test_generate_contributor_affiliation_without_identifier(project):
    """所属機関識別子がない所属も出力できる"""
    entry = load_sample("07_dataset")
    del entry["contributor"][0]["affiliation"][0]["name_identifier"]
    xml_path = generate_jalc(project, entry)
    affiliation = contributors_of(xml_path)[0].find("affiliations/affiliation")
    assert affiliation.findtext("affiliation_name") == "東京大学"
    assert affiliation.find("affiliation_identifier") is None
    validate_with_schema_if_available(xml_path)


def test_generate_thesis_without_contributors(project):
    """JaLCのXSDスキーマで寄与者を記述できない種別（学位論文）には出力しない"""
    entry = load_sample("05_doctoral_thesis_oa")
    assert entry["contributor"]
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find("body/content/contributor_list") is None
    validate_with_schema_if_available(xml_path)


# --- 助成情報 ---


def funds_of(xml_path: Path) -> list:
    return ET.parse(xml_path).findall("body/content/fund_list/fund")


def test_generate_article_fund(project):
    """論文の助成情報が fund_list に出力される"""
    xml_path = generate_jalc(project, load_sample("01_departmental_bulletin_paper_oa"))
    funds = funds_of(xml_path)
    assert len(funds) == 1
    fund = funds[0]
    assert [e.tag for e in fund] == [
        "funder_name",
        "funder_identifier",
        "award_number_group",
    ]
    assert find_element(fund, "funder_name").attrib == {"lang": "ja"}
    assert fund.findtext("funder_name") == "日本学術振興会"
    assert find_element(fund, "funder_identifier").attrib == {"type": "Other"}
    assert fund.findtext("funder_identifier") == "1025"
    # 論文ではプログラム情報と研究課題名は出力しない
    assert [e.tag for e in find_element(fund, "award_number_group")] == ["award_number"]
    award_number = find_element(fund, "award_number_group/award_number")
    assert (award_number.get("type"), award_number.text) == ("JGN", "JP18049069")
    validate_with_schema_if_available(xml_path)


def test_generate_dataset_fund(project):
    """研究データではプログラム情報と研究課題名も出力される"""
    entry = load_sample("07_dataset")
    entry["funding_reference"][0]["funding_stream_identifier"] = {
        "funding_stream_identifier": "JP-PROGRAM-1",
        "funding_stream_identifier_type": "JGN_fundingStream",
    }
    xml_path = generate_jalc(project, entry)
    group = funds_of(xml_path)[0].find("award_number_group")
    # XSDスキーマの順序で出力される
    assert [(e.tag, e.text) for e in group] == [
        ("program_id", "JP-PROGRAM-1"),
        ("program_name", "科学研究費助成事業"),
        ("project_name", "情報爆発時代の情報検索基盤技術"),
        ("award_number", "JP18049069"),
    ]
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize(
    ("identifier_type", "expected"),
    [
        ("Crossref Funder", "FundRef"),
        ("GRID", "GRID"),
        ("ISNI", "ISNI"),
        ("ROR", "ROR"),
        ("e-Rad_funder", "Other"),
        ("Other", "Other"),
        (None, "Other"),
    ],
)
def test_generate_funder_identifier_type(project, identifier_type, expected):
    """助成機関識別子のタイプをJaLCで使用できる type に変換する"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    funder_identifier = entry["funding_reference"][0]["funder_identifier"]
    if identifier_type is None:
        del funder_identifier["funder_identifier_type"]
    else:
        funder_identifier["funder_identifier_type"] = identifier_type
    xml_path = generate_jalc(project, entry)
    assert funds_of(xml_path)[0].find("funder_identifier").get("type") == expected
    validate_with_schema_if_available(xml_path)


def test_generate_fund_first_funder_name(project):
    """funder_name は1件のみ記述できるため、最初の名称を出力する"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["funding_reference"][0]["funder_name"].append(
        {"funder_name": "Japan Society for the Promotion of Science", "lang": "en"}
    )
    xml_path = generate_jalc(project, entry)
    funder_names = funds_of(xml_path)[0].findall("funder_name")
    assert [e.text for e in funder_names] == ["日本学術振興会"]
    validate_with_schema_if_available(xml_path)


def test_generate_fund_without_optional_items(project):
    """助成機関識別子と研究課題番号がなくても出力できる"""
    entry = load_sample("07_dataset")
    del entry["funding_reference"][0]["funder_identifier"]
    del entry["funding_reference"][0]["award_number"]
    xml_path = generate_jalc(project, entry)
    fund = funds_of(xml_path)[0]
    # award_number_group には award_number が必須のため、出力しない
    assert [e.tag for e in fund] == ["funder_name"]
    validate_with_schema_if_available(xml_path)


def test_generate_fund_without_funder_name(project):
    """助成機関名がない助成情報は出力しない"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    del entry["funding_reference"][0]["funder_name"]
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find("body/content/fund_list") is None
    validate_with_schema_if_available(xml_path)


# --- 収録物識別子・収録物名 ---


def test_generate_journal_id_list(project):
    """論文の収録物識別子が journal_id_list に出力される"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["source_identifier"] = [
        {"identifier_type": "PISSN", "identifier": "1880-697X"},
        {"identifier_type": "EISSN", "identifier": "1880-6988"},
        {"identifier_type": "ISSN", "identifier": "1880-7003"},
        {"identifier_type": "NCID", "identifier": "AA12032633"},
    ]
    xml_path = generate_jalc(project, entry)
    journal_ids = ET.parse(xml_path).findall("body/content/journal_id_list/journal_id")
    # PISSN、EISSNは issn_type で冊子体と電子版を区別する
    assert [(e.attrib, e.text) for e in journal_ids] == [
        ({"type": "ISSN", "issn_type": "print"}, "1880-697X"),
        ({"type": "ISSN", "issn_type": "online"}, "1880-6988"),
        ({"type": "ISSN"}, "1880-7003"),
        ({"type": "NCID"}, "AA12032633"),
    ]
    validate_with_schema_if_available(xml_path)


def test_generate_journal_id_unknown_type(project):
    """JaLCにない識別子タイプは出力しない"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["source_identifier"].append(
        {"identifier_type": "ISSN-L", "identifier": "1880-697X"}
    )
    xml_path = generate_jalc(project, entry)
    journal_ids = ET.parse(xml_path).findall("body/content/journal_id_list/journal_id")
    assert [e.text for e in journal_ids] == ["1880-697X", "AA12032633"]
    validate_with_schema_if_available(xml_path)


def test_generate_article_without_source_title(project):
    """論文のXSDスキーマには収録物名の要素がないため、出力しない"""
    xml_path = generate_jalc(project, load_sample("01_departmental_bulletin_paper_oa"))
    root = ET.parse(xml_path).getroot()
    assert root.find(".//series_title") is None
    texts = {e.text for e in root.iter()}
    assert "東京大学大学院情報学環紀要 情報学研究" not in texts
    assert "Journal of information studies" not in texts
    validate_with_schema_if_available(xml_path)


def test_generate_thesis_series_title(project):
    """学位論文では、同じ言語の収録物名をシリーズ名として出力する"""
    entry = load_sample("05_doctoral_thesis_oa")
    entry["source_title"] = [
        {"source_title": "鳥座大学学位論文集", "lang": "ja"},
        {"source_title": "Togura University Dissertations", "lang": "en"},
    ]
    entry["source_identifier"] = [
        {"identifier_type": "PISSN", "identifier": "1880-697X"}
    ]
    xml_path = generate_jalc(project, entry)
    content = find_element(ET.parse(xml_path), "body/content")
    titles = content.findall("title_list/titles")
    assert [(e.get("lang"), e.findtext("series_title"), e[0].tag) for e in titles] == [
        ("en", "Togura University Dissertations", "series_title"),
        ("ja", "鳥座大学学位論文集", "series_title"),
        # ja-Kana のタイトルには同じ言語の収録物名がない
        ("ja", None, "title"),
    ]
    # 図書のXSDスキーマには journal_id_list がない
    assert content.find("journal_id_list") is None
    validate_with_schema_if_available(xml_path)


def test_generate_dataset_without_source(project):
    """研究データには収録物識別子・収録物名を出力しない"""
    entry = load_sample("07_dataset")
    entry["source_title"] = [{"source_title": "データ集", "lang": "ja"}]
    entry["source_identifier"] = [
        {"identifier_type": "PISSN", "identifier": "1880-697X"}
    ]
    xml_path = generate_jalc(project, entry)
    root = ET.parse(xml_path).getroot()
    assert root.find(".//journal_id_list") is None
    assert root.find(".//series_title") is None
    validate_with_schema_if_available(xml_path)


# --- 主題 ---


def keywords_of(xml_path: Path) -> list:
    return ET.parse(xml_path).findall("body/content/keyword_list/keyword")


def test_generate_article_keyword_list(project):
    """論文の主題が keyword_list に出力される"""
    xml_path = generate_jalc(project, load_sample("01_departmental_bulletin_paper_oa"))
    assert [(e.attrib, e.text) for e in keywords_of(xml_path)] == [
        ({"sequence": "0", "lang": "ja"}, "情報爆発"),
        ({"sequence": "1", "lang": "ja"}, "データマイニング"),
    ]
    validate_with_schema_if_available(xml_path)


def test_generate_keyword_list_items(project):
    """言語は2文字のコードにし、主題のない項目は出力しない"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["subject"] = [
        {"subject": "情報爆発", "lang": "ja", "subject_scheme": "Other"},
        {"subject": "", "lang": "ja"},
        {"subject": "ジョウホウ バクハツ", "lang": "ja-Kana"},
        {"subject": "Data mining"},
    ]
    xml_path = generate_jalc(project, entry)
    assert [(e.attrib, e.text) for e in keywords_of(xml_path)] == [
        ({"sequence": "0", "lang": "ja"}, "情報爆発"),
        ({"sequence": "1", "lang": "ja"}, "ジョウホウ バクハツ"),
        ({"sequence": "2"}, "Data mining"),
    ]
    validate_with_schema_if_available(xml_path)


def test_generate_learning_material_keyword_list(project):
    """教材の主題も keyword_list に出力される"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["type"] = "learning material"
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).findtext("head/content_classification") == "04"
    assert [e.text for e in keywords_of(xml_path)] == ["情報爆発", "データマイニング"]
    # 教材には巻号・ページを出力せず、出版者を出力する
    content = find_element(ET.parse(xml_path), "body/content")
    assert content.find("volume") is None
    assert content.findtext("publisher/publisher_name") == "東京大学大学院情報学環"
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize("subject", [None, []])
def test_generate_without_subject(project, subject):
    """主題がなければ keyword_list を出力しない"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    if subject is None:
        del entry["subject"]
    else:
        entry["subject"] = subject
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find("body/content/keyword_list") is None
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize("name", ["05_doctoral_thesis_oa", "07_dataset"])
def test_generate_keyword_list_not_allowed(project, name):
    """XSDスキーマに keyword_list がない学位論文・研究データには出力しない"""
    entry = load_sample(name)
    entry["subject"] = [{"subject": "情報爆発", "lang": "ja"}]
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find("body/content/keyword_list") is None
    validate_with_schema_if_available(xml_path)


def test_generate_keyword_list_without_classification(project):
    """分類記号のスキームの主題は keyword_list に出力しない"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["subject"] = [
        {"subject": "007", "subject_scheme": "NDC"},
        {"subject": "情報爆発", "lang": "ja", "subject_scheme": "BSH"},
        {"subject": "UM115", "subject_scheme": "NDLC"},
        {"subject": "004", "subject_scheme": "DDC"},
        {"subject": "Data mining", "lang": "en", "subject_scheme": "LCSH"},
        {"subject": "004.6", "subject_scheme": "UDC"},
        {"subject": "QA76.9", "subject_scheme": "LCC"},
    ]
    xml_path = generate_jalc(project, entry)
    # 番号は出力する主題だけで振り直す
    assert [(e.attrib, e.text) for e in keywords_of(xml_path)] == [
        ({"sequence": "0", "lang": "ja"}, "情報爆発"),
        ({"sequence": "1", "lang": "en"}, "Data mining"),
    ]
    validate_with_schema_if_available(xml_path)


def test_generate_keyword_list_only_classification(project):
    """分類記号の主題しかなければ keyword_list を出力しない"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["subject"] = [{"subject": "007", "subject_scheme": "NDC"}]
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find("body/content/keyword_list") is None


def subjects_of(xml_path: Path) -> list:
    return ET.parse(xml_path).findall("body/content/subject_list/subject")


def test_generate_dataset_subject_list(project):
    """研究データの主題が subject_list に出力される"""
    xml_path = generate_jalc(project, load_sample("07_dataset"))
    assert [(e.attrib, e.text) for e in subjects_of(xml_path)] == [
        ({"lang": "ja", "subject_scheme": "e-Rad_field"}, "自然科学一般"),
        ({"lang": "en", "subject_scheme": "e-Rad_field"}, "Natural Science"),
        ({"lang": "en", "subject_scheme": "Other"}, "Climatology"),
        ({"lang": "en", "subject_scheme": "Other"}, "Meteorology"),
        ({"lang": "en", "subject_scheme": "Other"}, "Atmosphere"),
    ]
    # 研究データのXSDスキーマには keyword_list がない
    assert ET.parse(xml_path).find("body/content/keyword_list") is None
    validate_with_schema_if_available(xml_path)


def test_generate_subject_list_items(project):
    """分類記号の主題も出力し、主題のない項目は出力しない"""
    entry = load_sample("07_dataset")
    entry["subject"] = [
        {"subject": "007", "subject_scheme": "NDC"},
        {"subject": "", "lang": "ja"},
        {"subject": "キコウガク", "lang": "ja-Kana"},
        {
            "subject": "Climatology",
            "lang": "en",
            "subject_scheme": "LCSH",
            "subject_uri": "https://id.loc.gov/authorities/subjects/sh85027525",
        },
    ]
    xml_path = generate_jalc(project, entry)
    # subject_uri は主題の値のURIのため、スキームのURI（scheme_uri）には出力しない
    assert [(e.attrib, e.text) for e in subjects_of(xml_path)] == [
        ({"subject_scheme": "NDC"}, "007"),
        ({"lang": "ja"}, "キコウガク"),
        ({"lang": "en", "subject_scheme": "LCSH"}, "Climatology"),
    ]
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize("subject", [None, [], [{"subject": ""}]])
def test_generate_dataset_without_subject(project, subject):
    """出力する主題がなければ subject_list を出力しない"""
    entry = load_sample("07_dataset")
    if subject is None:
        del entry["subject"]
    else:
        entry["subject"] = subject
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find("body/content/subject_list") is None
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize(
    "name", ["01_departmental_bulletin_paper_oa", "05_doctoral_thesis_oa"]
)
def test_generate_subject_list_not_allowed(project, name):
    """XSDスキーマに subject_list がない論文・学位論文には出力しない"""
    entry = load_sample(name)
    entry["subject"] = [{"subject": "情報爆発", "lang": "ja"}]
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find("body/content/subject_list") is None
    validate_with_schema_if_available(xml_path)


# --- 内容記述 ---


def abstracts_of(xml_path: Path) -> list:
    return ET.parse(xml_path).findall("body/content/abstract_list/abstract")


def test_generate_article_abstract_list(project):
    """論文の抄録が abstract_list に出力される"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["description"] = [
        {
            "description": "情報爆発時代の研究基盤について述べる。",
            "lang": "ja",
            "description_type": "Abstract",
        },
        {
            "description": "This paper describes a research infrastructure.",
            "lang": "en",
            "description_type": "Abstract",
        },
        {
            "description": "ジョウホウ バクハツ",
            "lang": "ja-Kana",
            "description_type": "Abstract",
        },
        {"description": "No language", "description_type": "Abstract"},
    ]
    xml_path = generate_jalc(project, entry)
    # 言語は2文字のコードにする
    assert [(e.attrib, e.text) for e in abstracts_of(xml_path)] == [
        ({"lang": "ja"}, "情報爆発時代の研究基盤について述べる。"),
        ({"lang": "en"}, "This paper describes a research infrastructure."),
        ({"lang": "ja"}, "ジョウホウ バクハツ"),
        ({}, "No language"),
    ]
    validate_with_schema_if_available(xml_path)


def test_generate_abstract_list_only_abstract(project):
    """内容記述の種別が Abstract のものだけを出力する"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["description"] = [
        {"description": "目次", "lang": "ja", "description_type": "TableOfContents"},
        {"description": "抄録", "lang": "ja", "description_type": "Abstract"},
        {"description": "手法", "lang": "ja", "description_type": "Methods"},
        {"description": "技術情報", "lang": "ja", "description_type": "TechnicalInfo"},
        {"description": "その他", "lang": "ja", "description_type": "Other"},
        {"description": "種別なし", "lang": "ja"},
        {"description": "", "lang": "ja", "description_type": "Abstract"},
    ]
    xml_path = generate_jalc(project, entry)
    assert [e.text for e in abstracts_of(xml_path)] == ["抄録"]
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize(
    "description",
    [None, [], [{"description": "その他", "description_type": "Other"}]],
)
def test_generate_without_abstract(project, description):
    """抄録がなければ abstract_list を出力しない"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    if description is None:
        entry.pop("description", None)
    else:
        entry["description"] = description
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find("body/content/abstract_list") is None
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize("name", ["05_doctoral_thesis_oa", "07_dataset"])
def test_generate_abstract_list_not_allowed(project, name):
    """XSDスキーマに abstract_list がない学位論文・研究データには出力しない"""
    entry = load_sample(name)
    entry["description"] = [
        {"description": "抄録", "lang": "ja", "description_type": "Abstract"}
    ]
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find("body/content/abstract_list") is None
    validate_with_schema_if_available(xml_path)


def descriptions_of(xml_path: Path) -> list:
    return ET.parse(xml_path).findall("body/content/description_list/description")


def test_generate_dataset_description_list(project):
    """研究データの内容記述が種別とともに description_list に出力される"""
    entry = load_sample("07_dataset")
    entry["description"] = [
        {"description": "気候データ", "lang": "ja", "description_type": "Abstract"},
        {"description": "Observation", "lang": "en", "description_type": "Methods"},
        {"description": "目次", "lang": "ja", "description_type": "TableOfContents"},
        {"description": "CSV", "description_type": "TechnicalInfo"},
        {"description": "その他", "lang": "ja-Kana", "description_type": "Other"},
    ]
    xml_path = generate_jalc(project, entry)
    # 言語は2文字のコードにする
    assert [(e.attrib, e.text) for e in descriptions_of(xml_path)] == [
        ({"type": "Abstract", "lang": "ja"}, "気候データ"),
        ({"type": "Methods", "lang": "en"}, "Observation"),
        ({"type": "TableOfContents", "lang": "ja"}, "目次"),
        ({"type": "TechnicalInfo"}, "CSV"),
        ({"type": "Other", "lang": "ja"}, "その他"),
    ]
    # 研究データのXSDスキーマには abstract_list がない
    assert ET.parse(xml_path).find("body/content/abstract_list") is None
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize("description_type", [None, "Unknown"])
def test_generate_description_type_other(project, description_type):
    """種別がない、またはJaLCにない種別は、必須の type に Other を出力する"""
    entry = load_sample("07_dataset")
    description = {"description": "説明", "lang": "ja"}
    if description_type is not None:
        description["description_type"] = description_type
    entry["description"] = [description]
    xml_path = generate_jalc(project, entry)
    assert [e.get("type") for e in descriptions_of(xml_path)] == ["Other"]
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize(
    "description",
    [None, [], [{"description": "", "description_type": "Abstract"}]],
)
def test_generate_dataset_without_description(project, description):
    """出力する内容記述がなければ description_list を出力しない"""
    entry = load_sample("07_dataset")
    if description is None:
        entry.pop("description", None)
    else:
        entry["description"] = description
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find("body/content/description_list") is None
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize(
    "name", ["01_departmental_bulletin_paper_oa", "05_doctoral_thesis_oa"]
)
def test_generate_description_list_not_allowed(project, name):
    """XSDスキーマに description_list がない論文・学位論文には出力しない"""
    entry = load_sample(name)
    entry["description"] = [
        {"description": "抄録", "lang": "ja", "description_type": "Abstract"}
    ]
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find("body/content/description_list") is None
    validate_with_schema_if_available(xml_path)


# --- 文字数の上限 ---


def article_with_abstract(text: str, lang: str | None = "ja") -> dict:
    entry = load_sample("01_departmental_bulletin_paper_oa")
    description = {"description": text, "description_type": "Abstract"}
    if lang:
        description["lang"] = lang
    entry["description"] = [description]
    return entry


def dataset_with_description(text: str) -> dict:
    entry = load_sample("07_dataset")
    entry["description"] = [
        {"description": text, "lang": "ja", "description_type": "Methods"}
    ]
    return entry


def test_generate_abstract_max_length(project):
    """4000文字の抄録は出力できる"""
    xml_path = generate_jalc(project, article_with_abstract("あ" * 4000))
    assert len(abstracts_of(xml_path)[0].text) == 4000
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize(("lang", "target"), [("ja", "抄録（ja）"), (None, "抄録")])
def test_generate_abstract_too_long(project, lang, target):
    """4000文字を超える抄録はエラーにする"""
    with pytest.raises(jalc.JalcError) as e:
        generate_jalc(project, article_with_abstract("あ" * 4001, lang))
    assert str(e.value) == (
        f"{target}が4001文字あります。JaLCでは4000文字以内で記述してください。"
    )


def test_generate_description_max_length(project):
    """5000文字の内容記述は出力できる"""
    xml_path = generate_jalc(project, dataset_with_description("あ" * 5000))
    assert len(descriptions_of(xml_path)[0].text) == 5000
    validate_with_schema_if_available(xml_path)


def test_generate_description_too_long(project):
    """5000文字を超える内容記述はエラーにする"""
    with pytest.raises(jalc.JalcError, match="内容記述（ja）が5001文字あります"):
        generate_jalc(project, dataset_with_description("あ" * 5001))


def test_generate_dataset_abstract_uses_description_limit(project):
    """研究データの抄録は description_list に出力するため、上限は5000文字"""
    entry = dataset_with_description("あ" * 4500)
    entry["description"][0]["description_type"] = "Abstract"
    xml_path = generate_jalc(project, entry)
    assert len(descriptions_of(xml_path)[0].text) == 4500
    validate_with_schema_if_available(xml_path)


def test_generate_too_long_abstract_without_doi(project):
    """ID登録がなければJaLC XMLを出力しないため、文字数は確認しない"""
    entry = article_with_abstract("あ" * 4001)
    del entry["identifier_registration"]
    assert not generate_jalc(project, entry).exists()


# --- 関連情報 ---


def relation(identifier, identifier_type, relation_type="isPartOf"):
    related_identifier = {"identifier": identifier}
    if identifier_type:
        related_identifier["identifier_type"] = identifier_type
    return {"relation_type": relation_type, "related_identifier": related_identifier}


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        # 研究データ以外は DOI・ISBN・URL のみ
        (
            "12_digital_archive",
            [
                ("DOI", "10.5555/a"),
                ("ISBN", "9784000000000"),
                ("URL", "https://example.com/a"),
            ],
        ),
        # 研究データは HDL を Handle、PISSN を ISSN として出力する
        (
            "07_dataset",
            [
                ("DOI", "10.5555/a"),
                ("ISBN", "9784000000000"),
                ("URL", "https://example.com/a"),
                ("Handle", "2115/64495"),
                ("ISSN", "1234-5678"),
            ],
        ),
    ],
)
def test_generate_relation_list(project, name, expected):
    """関連識別子のタイプをJaLCの type に変換し、使用できないタイプは出力しない"""
    entry = load_sample(name)
    entry["relation"] = [
        relation("10.5555/a", "DOI"),
        relation("9784000000000", "ISBN"),
        relation("https://example.com/a", "URI"),
        relation("2115/64495", "HDL"),
        relation("1234-5678", "PISSN"),
        relation("AA12345678", "NCID"),
        # タイプのない関連識別子は出力しない
        relation("https://example.com/b", None),
    ]
    xml_path = generate_jalc(project, entry)
    related = ET.parse(xml_path).findall("body/content/relation_list/related_content")
    assert [(e.get("type"), e.text) for e in related] == expected
    assert {e.get("relation") for e in related} == {"isPartOf"}
    validate_with_schema_if_available(xml_path)


def test_generate_without_relation_list(project):
    """出力できる関連情報がなければ relation_list を出力しない"""
    entry = load_sample("12_digital_archive")
    entry["relation"] = [relation("AA12345678", "NCID")]
    xml_path = generate_jalc(project, entry)
    assert ET.parse(xml_path).find("body/content/relation_list") is None
    validate_with_schema_if_available(xml_path)


# --- 資源タイプとJaLCのコンテンツ分類・書籍分類 ---


@pytest.mark.parametrize(
    ("resource_type", "expected"),
    [
        ("journal article", ("01", "article", None)),
        ("departmental bulletin paper", ("01", "article", None)),
        ("book", ("02", None, "01")),
        ("report", ("02", None, "02")),
        ("research report", ("02", None, "02")),
        ("technical report", ("02", None, "02")),
        ("policy report", ("02", None, "02")),
        ("working paper", ("02", None, "02")),
        ("data management plan", ("02", None, "02")),
        ("doctoral thesis", ("02", None, "03")),
        ("conference output", ("02", None, "04")),
        ("conference presentation", ("02", None, "04")),
        ("conference poster", ("02", None, "04")),
        ("dataset", ("03", None, None)),
        ("learning material", ("04", None, None)),
        ("conference proceedings", ("02", None, "01")),
        ("image", None),
    ],
)
def test_jalc_classification(resource_type, expected):
    assert jalc.jalc_classification({"type": resource_type}) == expected


def test_jalc_classification_conference_paper():
    """会議発表論文は、収録物識別子があれば論文、なければ書籍分類の会議発表論文とする"""
    entry = {"type": "conference paper"}
    assert jalc.jalc_classification(entry) == ("02", None, "04")
    entry["source_identifier"] = [
        {"identifier_type": "PISSN", "identifier": "0917-1436"}
    ]
    assert jalc.jalc_classification(entry) == ("01", "article", None)


def test_book_classification_types_are_valid():
    """書籍分類の変換表の資源タイプは、すべてToguraのスキーマで使用できる"""
    schema = json.loads(
        (Path(__file__).parent / "../src/togura/schema/jpcoar.json").read_text(
            encoding="utf-8"
        )
    )
    resource_types = set(schema["properties"]["type"]["enum"])
    assert set(jalc.BOOK_CLASSIFICATIONS) <= resource_types
    assert set(jalc.BOOK_CLASSIFICATIONS.values()) <= {"01", "02", "03", "04", "05"}


@pytest.mark.parametrize(
    ("resource_type", "book_classification"),
    [
        ("conference proceedings", "01"),
        ("report", "02"),
        ("technical report", "02"),
        ("conference presentation", "04"),
        ("conference poster", "04"),
    ],
)
def test_generate_report_and_conference(project, resource_type, book_classification):
    """報告書・会議発表論文を、書籍・報告書として出力する"""
    entry = load_sample("12_digital_archive")
    entry["type"] = resource_type
    xml_path = generate_jalc(project, entry)
    root = ET.parse(xml_path).getroot()
    assert root.findtext("head/content_classification") == "02"
    assert root.findtext("body/content/book_classification") == book_classification
    validate_with_schema_if_available(xml_path)


def test_generate_conference_paper_without_journal(project):
    """雑誌に収録されていない会議発表論文は、書籍分類の会議発表論文として出力する"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["type"] = "conference paper"
    del entry["source_identifier"]
    xml_path = generate_jalc(project, entry)
    root = ET.parse(xml_path).getroot()
    assert root.findtext("head/content_classification") == "02"
    assert root.findtext("body/content/book_classification") == "04"
    # 書籍には論文の date と journal_id_list は出力しない
    assert root.find("body/content/date") is None
    assert root.find("body/content/journal_id_list") is None
    validate_with_schema_if_available(xml_path)


def test_generate_conference_paper_in_journal(project):
    """雑誌に収録された会議発表論文は、これまでどおり論文として出力する"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["type"] = "conference paper"
    xml_path = generate_jalc(project, entry)
    root = ET.parse(xml_path).getroot()
    assert root.findtext("head/content_classification") == "01"
    assert find_element(root, "body/content").get("classification") == "article"
    validate_with_schema_if_available(xml_path)


# --- 権利情報・アクセス権 ---


def rights_of(xml_path: Path) -> list:
    return [
        (e.text, e.get("uri"))
        for e in ET.parse(xml_path).findall("body/content/rights_list/rights")
    ]


@pytest.mark.parametrize("name", ["01_departmental_bulletin_paper_oa", "07_dataset"])
def test_generate_rights(project, name):
    """論文・研究データの権利情報を rights_list、アクセス権を access_rights に出力する"""
    xml_path = generate_jalc(project, load_sample(name))
    assert rights_of(xml_path) == [
        (
            "Creative Commons Attribution 4.0 International",
            "https://creativecommons.org/licenses/by/4.0/deed.en",
        )
    ]
    access_rights = find_element(ET.parse(xml_path), "body/content/access_rights")
    assert access_rights.text == "open access"
    assert access_rights.attrib == {}
    validate_with_schema_if_available(xml_path)


def test_generate_rights_items(project):
    """URIのない権利情報、URIのみの権利情報を出力し、同じ内容は1回だけ出力する"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["rights"] = [
        {"rights": "CC BY 4.0", "rights_uri": "https://example.com/by", "lang": "en"},
        {"rights": "CC BY 4.0", "rights_uri": "https://example.com/by", "lang": "ja"},
        {"rights": "本文の二次利用には許諾が必要です", "lang": "ja"},
        {"rights_uri": "https://creativecommons.org/publicdomain/zero/1.0/"},
        {"rights": "", "lang": "ja"},
    ]
    xml_path = generate_jalc(project, entry)
    assert rights_of(xml_path) == [
        ("CC BY 4.0", "https://example.com/by"),
        ("本文の二次利用には許諾が必要です", None),
        (
            "https://creativecommons.org/publicdomain/zero/1.0/",
            "https://creativecommons.org/publicdomain/zero/1.0/",
        ),
    ]
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize(
    ("dates", "expected"),
    [
        # 利用可能日を date（YYYYMMDD）とする。複数あれば最も遅い日
        (
            [
                {"date": "2015-10-01", "date_type": "Issued"},
                {"date": "2016-04-01", "date_type": "Available"},
                {"date": "2016-03-01", "date_type": "Available"},
            ],
            {"date": "20160401"},
        ),
        # 年月日がわからない利用可能日は出力しない
        (
            [
                {"date": "2015-10-01", "date_type": "Issued"},
                {"date": "2016-04", "date_type": "Available"},
            ],
            {},
        ),
        ([{"date": "2015-10-01", "date_type": "Issued"}], {}),
    ],
)
def test_generate_embargoed_access(project, dates, expected):
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["access_rights"] = "embargoed access"
    entry["date"] = dates
    xml_path = generate_jalc(project, entry)
    access_rights = find_element(ET.parse(xml_path), "body/content/access_rights")
    assert access_rights.text == "embargoed access"
    assert access_rights.attrib == expected
    validate_with_schema_if_available(xml_path)


def test_generate_without_rights(project):
    """権利情報・アクセス権がなければ出力しない"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    del entry["rights"]
    del entry["access_rights"]
    xml_path = generate_jalc(project, entry)
    content = find_element(ET.parse(xml_path), "body/content")
    assert content.find("rights_list") is None
    assert content.find("access_rights") is None
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize("name", ["05_doctoral_thesis_oa", "12_digital_archive"])
def test_generate_rights_not_allowed(project, name):
    """XSDスキーマに rights_list・access_rights がない書籍・学位論文には出力しない"""
    entry = load_sample(name)
    entry["rights"] = [{"rights": "CC BY 4.0", "rights_uri": "https://example.com/by"}]
    entry["access_rights"] = "open access"
    xml_path = generate_jalc(project, entry)
    content = find_element(ET.parse(xml_path), "body/content")
    assert content.find("rights_list") is None
    assert content.find("access_rights") is None
    validate_with_schema_if_available(xml_path)


def test_generate_rights_too_long(project):
    """2000文字を超える権利情報はエラーにする"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["rights"] = [{"rights": "あ" * 2001}]
    with pytest.raises(jalc.JalcError, match="権利情報が2001文字あります"):
        generate_jalc(project, entry)


# --- 主題の文字数の上限 ---


def dataset_with_subject(text, lang="ja"):
    entry = load_sample("07_dataset")
    subject = {"subject": text, "subject_scheme": "Other"}
    if lang:
        subject["lang"] = lang
    entry["subject"] = [subject]
    return entry


def test_generate_subject_max_length(project):
    """2000文字の主題は出力できる"""
    xml_path = generate_jalc(project, dataset_with_subject("あ" * 2000))
    assert len(subjects_of(xml_path)[0].text) == 2000
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize(("lang", "target"), [("ja", "主題（ja）"), (None, "主題")])
def test_generate_subject_too_long(project, lang, target):
    """2000文字を超える研究データの主題はエラーにする"""
    with pytest.raises(jalc.JalcError) as e:
        generate_jalc(project, dataset_with_subject("あ" * 2001, lang))
    assert str(e.value) == (
        f"{target}が2001文字あります。JaLCでは2000文字以内で記述してください。"
    )


def test_generate_long_classification_subject_for_article(project):
    """論文の分類記号の主題は keyword_list に出力しないため、文字数を確認しない"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["subject"] = [{"subject": "あ" * 2001, "subject_scheme": "NDC"}]
    assert generate_jalc(project, entry).exists()


@pytest.mark.parametrize("resource_type", ["journal article", "learning material"])
def test_generate_keyword_max_length(project, resource_type):
    """論文・教材の主題（keyword）は1000文字まで出力できる"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["type"] = resource_type
    entry["subject"] = [
        {"subject": "あ" * 1000, "subject_scheme": "Other", "lang": "ja"}
    ]
    xml_path = generate_jalc(project, entry)
    assert len(keywords_of(xml_path)[0].text) == 1000
    validate_with_schema_if_available(xml_path)


@pytest.mark.parametrize("resource_type", ["journal article", "learning material"])
def test_generate_keyword_too_long(project, resource_type):
    """1000文字を超える論文・教材の主題はエラーにする"""
    entry = load_sample("01_departmental_bulletin_paper_oa")
    entry["type"] = resource_type
    entry["subject"] = [
        {"subject": "あ" * 1001, "subject_scheme": "Other", "lang": "ja"}
    ]
    with pytest.raises(jalc.JalcError) as e:
        generate_jalc(project, entry)
    assert str(e.value) == (
        "主題（ja）が1001文字あります。JaLCでは1000文字以内で記述してください。"
    )


def test_generate_long_keyword_for_dataset(project):
    """研究データの主題の上限は2000文字（keyword_list ではなく subject_list のため）"""
    xml_path = generate_jalc(project, dataset_with_subject("あ" * 1500))
    assert len(subjects_of(xml_path)[0].text) == 1500
    validate_with_schema_if_available(xml_path)
