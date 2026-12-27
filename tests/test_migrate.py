import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from lxml import etree
from ruamel.yaml import YAML

from togura import migrate

ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = ROOT / "src" / "togura" / "samples"
XML_DIR = ROOT / "tests" / "jpcoar" / "schema" / "2.0" / "samples"

# 変換元のXMLのファイル名（拡張子なし）は、サンプルYAMLのディレクトリ名と同じ
CASES = sorted(
    path.stem
    for path in XML_DIR.glob("*.xml")
    if (SAMPLES_DIR / path.stem / "jpcoar20.yaml").exists()
)
SOURCE_XML = XML_DIR / f"{CASES[0]}.xml"
OAI_IDENTIFIER = "oai:example.com:00000001"


def build_oai_record(jpcoar_xml_path: Path):
    """JPCOARのXMLをOAI-PMHのrecord要素で包み、Scytheのレコード風オブジェクトを返す"""
    jpcoar = etree.parse(str(jpcoar_xml_path)).getroot()
    oai = "http://www.openarchives.org/OAI/2.0/"
    record_el = etree.Element(f"{{{oai}}}record", nsmap={None: oai})
    header = etree.SubElement(record_el, f"{{{oai}}}header")
    etree.SubElement(header, f"{{{oai}}}identifier").text = OAI_IDENTIFIER
    metadata = etree.SubElement(record_el, f"{{{oai}}}metadata")
    metadata.append(jpcoar)

    record = MagicMock()
    record.xml = record_el
    return record


def run_migrate(tmp_path, monkeypatch, xml_path, metadata_only=True):
    monkeypatch.chdir(tmp_path)
    record = build_oai_record(xml_path)
    with patch.object(migrate, "Scythe") as scythe_cls:
        scythe_cls.return_value.list_records.return_value = iter([record])
        migrate.migrate(
            "https://example.com/oai",
            "jpcoar_2.0",
            "2000-01-01",
            "2100-01-01",
            "export",
            metadata_only,
        )
    dirs = list((tmp_path / "export").iterdir())
    assert len(dirs) == 1
    return dirs[0]


def normalize(value):
    """YAML上の表現の違いを吸収する

    - 引用符なしの日付は datetime.date として読み込まれるため文字列に揃える
    - 空のリストはキーが存在しないものとして扱う
    """
    if isinstance(value, dict):
        return {k: normalize(v) for k, v in value.items() if v is not None and v != []}
    if isinstance(value, list):
        return [normalize(v) for v in value]
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    return value


def load_yaml(path: Path):
    with open(path, encoding="utf-8") as f:
        return normalize(YAML(typ="safe").load(f))


@pytest.fixture(params=CASES, ids=CASES)
def case(request):
    return request.param


@pytest.fixture
def migrated(tmp_path, monkeypatch, case):
    out_dir = run_migrate(tmp_path, monkeypatch, XML_DIR / f"{case}.xml")
    return out_dir, load_yaml(out_dir / "jpcoar20.yaml")


@pytest.fixture
def expected(case):
    return load_yaml(SAMPLES_DIR / case / "jpcoar20.yaml")


def test_output_directory_name(migrated, expected):
    # ディレクトリ名は「登録ID_タイトルの先頭50文字」
    out_dir, _ = migrated
    title = expected["title"][0]["title"][:50].strip()
    assert out_dir.name == f"00000001_{title}"


def test_output_has_schema_header(migrated):
    out_dir, _ = migrated
    first_line = (out_dir / "jpcoar20.yaml").read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "# yaml-language-server: $schema=../../schema/jpcoar.json"


def test_no_extra_or_missing_keys(migrated, expected):
    _, actual = migrated
    assert sorted(actual.keys()) == sorted(expected.keys())


@pytest.mark.parametrize(
    "key",
    [
        "title",
        "creator",
        "access_rights",
        "rights",
        "subject",
        "publisher",
        "date",
        "language",
        "type",
        "text_version",
        "identifier",
        "identifier_registration",
        "funding_reference",
        "source_identifier",
        "source_title",
        "volume",
        "issue",
        "num_pages",
        "page_start",
        "page_end",
        "file",
        "jpcoar_publisher",
        "geo_location",
        "conference",
        "holding_agent",
        "dataset_series",
        "catalog",
    ],
)
def test_field_matches_sample(migrated, expected, key):
    _, actual = migrated
    assert actual.get(key) == expected.get(key)


def test_whole_document_matches_sample(migrated, expected):
    _, actual = migrated
    assert actual == expected


def test_metadata_only_skips_download(tmp_path, monkeypatch):
    with patch.object(migrate.httpx2.Client, "send") as send:
        run_migrate(tmp_path, monkeypatch, SOURCE_XML, metadata_only=True)
    send.assert_not_called()


def test_non_numeric_coordinates_are_kept_as_is(tmp_path, monkeypatch):
    # 緯度・経度が数値ではない場合は、エラーにせず元の文字列を記録する
    ns = {
        "jpcoar": "https://github.com/JPCOAR/schema/blob/master/2.0/",
        "datacite": "https://schema.datacite.org/meta/kernel-4/",
    }
    tree = etree.parse(str(SOURCE_XML))
    root = tree.getroot()
    for element in root.findall("datacite:geoLocation", ns):
        root.remove(element)
    root.append(
        etree.fromstring(
            f"""<datacite:geoLocation xmlns:datacite="{ns["datacite"]}">
              <datacite:geoLocationPoint>
                <datacite:pointLongitude>東経139度41分</datacite:pointLongitude>
                <datacite:pointLatitude>35.6</datacite:pointLatitude>
              </datacite:geoLocationPoint>
              <datacite:geoLocationBox>
                <datacite:westBoundLongitude>E139.5</datacite:westBoundLongitude>
                <datacite:eastBoundLongitude>140</datacite:eastBoundLongitude>
                <datacite:southBoundLatitude>nan</datacite:southBoundLatitude>
                <datacite:northBoundLatitude>36.5</datacite:northBoundLatitude>
              </datacite:geoLocationBox>
            </datacite:geoLocation>"""
        )
    )
    xml_path = tmp_path / "source.xml"
    tree.write(str(xml_path), encoding="utf-8")

    out_dir = run_migrate(tmp_path, monkeypatch, xml_path)
    assert load_yaml(out_dir / "jpcoar20.yaml")["geo_location"] == [
        {
            "geo_location_point": {
                "point_longitude": "東経139度41分",
                "point_latitude": 35.6,
            },
            "geo_location_box": {
                "west_bound_longitude": "E139.5",
                "east_bound_longitude": 140.0,
                "south_bound_latitude": "nan",
                "north_bound_latitude": 36.5,
            },
        }
    ]
