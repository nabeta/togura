import glob
import json
import os
import xml.etree.ElementTree as ET

import pytest
import xmlschema
from ruamel.yaml import YAML

from togura import jpcoar


def test_access_rights_uri():
    assert jpcoar.access_rights_uri("test") is None
    assert (
        jpcoar.access_rights_uri("embargoed access")
        == "http://purl.org/coar/access_right/c_f1cf"
    )


def test_resource_type_uri():
    assert jpcoar.resource_type_uri("test") is None
    assert (
        jpcoar.resource_type_uri("article")
        == "http://purl.org/coar/resource_type/c_6501"
    )


def test_text_version_uri():
    assert jpcoar.text_version_uri("test") is None
    assert (
        jpcoar.text_version_uri("AO")
        == "http://purl.org/coar/version/c_b1a7d7d4d402bcce"
    )


def test_jpcoar_identifier_type():
    assert jpcoar.jpcoar_identifier_type("https://doi.org/12345") == "DOI"
    assert jpcoar.jpcoar_identifier_type("http://dx.doi.org/12345") == "DOI"
    assert jpcoar.jpcoar_identifier_type("http://hdl.handle.net/12345") == "HDL"
    assert jpcoar.jpcoar_identifier_type("https://example.com/12345") == "URI"
    with pytest.raises(AttributeError):
        jpcoar.jpcoar_identifier_type("example.com/12345")


def build_creators(creators):
    """作成者のリストからjpcoar:creator要素を組み立て、再パースして返す"""
    root = ET.Element("root")
    jpcoar.add_creator({"creator": creators}, root)
    reparsed = ET.fromstring(ET.tostring(root, encoding="unicode"))
    return reparsed.findall(f"{{{jpcoar.ns['jpcoar']}}}creator")


def test_creator_type_uses_yaml_value():
    creators = build_creators([{"creator_type": "編"}])
    assert creators[0].get("creatorType") == "編"


@pytest.mark.parametrize("creator", [{}, {"creator_type": None}, {"creator_type": ""}])
def test_creator_type_omitted_when_empty(creator):
    creators = build_creators([creator])
    assert "creatorType" not in creators[0].attrib


def test_creator_type_is_per_creator():
    creators = build_creators([{"creator_type": "編"}, {"creator_type": "訳"}, {}])
    assert [c.get("creatorType") for c in creators] == ["編", "訳", None]


@pytest.mark.parametrize(
    "given_name", [{}, {"given_name": [{"name": "浩介", "lang": "ja"}]}]
)
def test_creator_alternative_lang(given_name):
    """別名の言語には、作成者名（given_name）ではなく別名の言語を使用する"""
    [creator] = build_creators(
        [
            given_name
            | {
                "creator_alternative": [
                    {"name": "Kosuke", "lang": "en"},
                    {"name": "コウスケ", "lang": "ja-Kana"},
                    {"name": "K"},
                ]
            }
        ]
    )
    alternatives = creator.findall(f"{{{jpcoar.ns['jpcoar']}}}creatorAlternative")
    lang = "{http://www.w3.org/XML/1998/namespace}lang"
    assert [(a.text, a.get(lang)) for a in alternatives] == [
        ("Kosuke", "en"),
        ("コウスケ", "ja-Kana"),
        ("K", None),
    ]


def test_generate():
    yaml = YAML()
    files = sorted(
        glob.glob(f"{os.path.dirname(__file__)}/../src/togura/samples/*/jpcoar20.yaml")
    )
    for file in files:
        with open(file, encoding="utf-8") as f:
            entry = yaml.load(f)
            entry["id"] = 1
            result = jpcoar.generate(entry, "https://togura.example.jp")
            assert type(result) is ET.Element


def test_generate_rights_holder():
    """権利者情報が識別子と権利者名とともに出力される"""
    yaml = YAML()
    path = f"{os.path.dirname(__file__)}/../src/togura/samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
    with open(path, encoding="utf-8") as f:
        entry = yaml.load(f)
    entry["id"] = 1
    entry["rights_holder"] = [
        {
            "name_identifier": [
                {"identifier_scheme": "ROR", "identifier": "https://ror.org/057zh3y96"}
            ],
            "rights_holder_name": [
                {"name": "東京大学", "lang": "ja"},
                {"name": "The University of Tokyo", "lang": "en"},
            ],
        },
        # 識別子のない権利者
        {"rights_holder_name": [{"name": "鳥座大学", "lang": "ja"}]},
    ]
    root = jpcoar.generate(entry, "https://togura.example.jp")

    ns = {"jpcoar": jpcoar.ns["jpcoar"]}
    rights_holders = root.findall("jpcoar:rightsHolder", ns)
    assert len(rights_holders) == 2

    [name_identifier] = rights_holders[0].findall("jpcoar:nameIdentifier", ns)
    assert name_identifier.attrib == {
        "nameIdentifierScheme": "ROR",
        "nameIdentifierURI": "https://ror.org/057zh3y96",
    }
    assert name_identifier.text == "https://ror.org/057zh3y96"
    assert [
        (e.get("xml:lang"), e.text)
        for e in rights_holders[0].findall("jpcoar:rightsHolderName", ns)
    ] == [("ja", "東京大学"), ("en", "The University of Tokyo")]

    assert rights_holders[1].findall("jpcoar:nameIdentifier", ns) == []
    assert [
        e.text for e in rights_holders[1].findall("jpcoar:rightsHolderName", ns)
    ] == ["鳥座大学"]


SCHEMA_DIR = f"{os.path.dirname(__file__)}/../src/togura/schema"
JPCOAR_XSD = f"{os.path.dirname(__file__)}/jpcoar/schema/2.0/jpcoar_scm.xsd"


def test_schema_yaml_and_json_are_in_sync():
    """jpcoar.yaml と jpcoar.json の内容が一致する"""
    with open(f"{SCHEMA_DIR}/jpcoar.yaml", encoding="utf-8") as f:
        schema_yaml = YAML(typ="safe").load(f)
    with open(f"{SCHEMA_DIR}/jpcoar.json", encoding="utf-8") as f:
        schema_json = json.load(f)
    assert schema_yaml == schema_json


def test_schema_rights_holder():
    """権利者情報の定義が jpcoar.py で読み込むキーと一致する"""
    with open(f"{SCHEMA_DIR}/jpcoar.json", encoding="utf-8") as f:
        rights_holder = json.load(f)["properties"]["rights_holder"]["items"]
    assert "required" not in rights_holder
    properties = rights_holder["properties"]
    assert set(properties) == {"name_identifier", "rights_holder_name"}

    name_identifier = properties["name_identifier"]["items"]
    assert set(name_identifier["properties"]) == {"identifier", "identifier_scheme"}
    # nameIdentifierScheme はXSDスキーマで必須
    assert set(name_identifier["required"]) == {"identifier", "identifier_scheme"}
    assert name_identifier["properties"]["identifier_scheme"]["enum"] == [
        "e-Rad_Researcher",
        "NRID",
        "ORCID",
        "ISNI",
        "VIAF",
        "AID",
        "kakenhi",
        "Ringgold",
        "GRID",
        "ROR",
    ]

    rights_holder_name = properties["rights_holder_name"]["items"]
    assert set(rights_holder_name["properties"]) == {"name", "lang"}
    assert rights_holder_name["required"] == ["name"]


# JPCOARスキーマのXSDはリポジトリに含めていないため、tests/jpcoar に置いた場合のみ検証する
@pytest.mark.skipif(
    not os.path.isfile(JPCOAR_XSD),
    reason="JPCOARスキーマのXSDが tests/jpcoar/schema/2.0 にありません",
)
def test_generate_rights_holder_valid_against_xsd():
    """権利者情報を出力したXMLがJPCOARスキーマのXSDに適合する"""
    path = f"{os.path.dirname(__file__)}/../src/togura/samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
    with open(path, encoding="utf-8") as f:
        entry = YAML().load(f)
    entry["id"] = 1
    entry["rights_holder"] = [
        {
            "name_identifier": [
                {"identifier_scheme": "ROR", "identifier": "https://ror.org/057zh3y96"}
            ],
            "rights_holder_name": [
                {"name": "東京大学", "lang": "ja"},
                {"name": "The University of Tokyo", "lang": "en"},
            ],
        },
        {"rights_holder_name": [{"name": "鳥座大学", "lang": "ja"}]},
    ]
    root = jpcoar.generate(entry, "https://togura.example.jp")
    xmlschema.XMLSchema(JPCOAR_XSD).validate(ET.tostring(root, encoding="unicode"))


@pytest.mark.parametrize(
    "jpcoar_publisher",
    [
        {"publisher_name": [{"publisher_name": "須原屋, 茂兵衞", "lang": "ja"}]},
        {"location": [{"location": "江戸", "lang": "ja"}]},
        {"publication_place": [{"publication_place": "JPN"}]},
        {},
    ],
)
def test_generate_jpcoar_publisher_optional_items(jpcoar_publisher):
    """出版者情報の項目は任意のため、記述されていない項目があってもエラーにならない"""
    entry = {
        "id": 1,
        "title": [{"title": "出版者情報のテスト", "lang": "ja"}],
        "type": "book",
        "jpcoar_publisher": [jpcoar_publisher],
    }
    root = jpcoar.generate(entry, "https://togura.example.jp")
    [publisher] = root.findall("jpcoar:publisher", {"jpcoar": jpcoar.ns["jpcoar"]})
    assert len(publisher) == sum(len(v) for v in jpcoar_publisher.values())


def test_generate_degree_grantors():
    """学位授与機関ごとに要素を作成し、識別子と名称を重複せずに出力する"""
    entry = {
        "id": 1,
        "title": [{"title": "題名"}],
        "type": "doctoral thesis",
        "degree_grantor": [
            {
                "name_identifier": [
                    {"name_identifier_scheme": "kakenhi", "identifier": "12345"},
                    {
                        "name_identifier_scheme": "ROR",
                        "identifier": "https://ror.org/1",
                    },
                ],
                "degree_grantor_name": [
                    {"name": "鳥座大学", "lang": "ja"},
                    {"name": "Togura University", "lang": "en"},
                ],
            },
            {"degree_grantor_name": [{"name": "別の大学"}]},
        ],
    }
    root = jpcoar.generate(entry, "https://example.com/")
    grantors = root.findall("jpcoar:degreeGrantor", jpcoar.ns)
    identifiers = [g.findall("jpcoar:nameIdentifier", jpcoar.ns) for g in grantors]
    assert [
        [(e.get("nameIdentifierScheme"), e.text) for e in elements]
        for elements in identifiers
    ] == [[("kakenhi", "12345"), ("ROR", "https://ror.org/1")], []]
    names = [g.findall("jpcoar:degreeGrantorName", jpcoar.ns) for g in grantors]
    assert [[(e.get("xml:lang"), e.text) for e in elements] for elements in names] == [
        [("ja", "鳥座大学"), ("en", "Togura University")],
        [(None, "別の大学")],
    ]


def test_generate_geo_location_point():
    """位置情報（点）の数値の経度・緯度が出力される"""
    entry = {
        "id": 1,
        "title": [{"title": "位置情報のテスト", "lang": "ja"}],
        "type": "dataset",
        "geo_location": [
            {"geo_location_point": {"point_longitude": 139.7, "point_latitude": 35.6}}
        ],
    }
    root = jpcoar.generate(entry, "https://togura.example.jp")
    ET.tostring(root, encoding="unicode")

    ns = {"datacite": jpcoar.ns["datacite"]}
    point = root.find("datacite:geoLocation/datacite:geoLocationPoint", ns)
    assert point.findtext("datacite:pointLongitude", namespaces=ns) == "139.7"
    assert point.findtext("datacite:pointLatitude", namespaces=ns) == "35.6"


@pytest.mark.parametrize(
    "given_name", [None, [{"name": "浩介", "lang": "ja"}]], ids=["none", "ja"]
)
def test_generate_contributor_alternative_lang(given_name):
    """寄与者別名の言語は、寄与者名ではなく寄与者別名の言語が出力される"""
    contributor = {"contributor_alternative": [{"name": "Tanabe", "lang": "en"}]}
    if given_name is not None:
        contributor["given_name"] = given_name
    entry = {
        "id": 1,
        "title": [{"title": "寄与者のテスト", "lang": "ja"}],
        "type": "dataset",
        "contributor": [contributor],
    }
    root = jpcoar.generate(entry, "https://togura.example.jp")

    [alternative] = root.findall(
        "jpcoar:contributor/jpcoar:contributorAlternative",
        {"jpcoar": jpcoar.ns["jpcoar"]},
    )
    assert (alternative.get("xml:lang"), alternative.text) == ("en", "Tanabe")


SAMPLE_CAO = f"{os.path.dirname(__file__)}/../src/togura/samples/14_common_metadata_elements_cao/jpcoar20.yaml"


def generate_sample_cao():
    with open(SAMPLE_CAO, encoding="utf-8") as f:
        entry = YAML().load(f)
    entry["id"] = 1
    return jpcoar.generate(entry, "https://togura.example.jp")


def test_generate_name_type():
    """寄与者名・作成者名の name_type が nameType 属性として出力される"""
    root = generate_sample_cao()
    ns = {"jpcoar": jpcoar.ns["jpcoar"]}
    names = root.findall("jpcoar:contributor/jpcoar:contributorName", ns)
    assert len(names) == 4
    assert {e.get("nameType") for e in names} == {"Organizational"}

    entry = {
        "id": 1,
        "title": [{"title": "テスト"}],
        "type": "dataset",
        "creator": [
            {"creator_name": [{"name": "情報, 太郎", "name_type": "Personal"}]},
            {"creator_name": [{"name": "情報, 花子"}]},
        ],
    }
    root = jpcoar.generate(entry, "https://togura.example.jp")
    names = root.findall("jpcoar:creator/jpcoar:creatorName", ns)
    assert [e.get("nameType") for e in names] == ["Personal", None]


def test_generate_file_without_uri():
    """URIのないファイル情報も、URI要素なしで出力される"""
    root = generate_sample_cao()
    ns = {"jpcoar": jpcoar.ns["jpcoar"]}
    [file] = root.findall("jpcoar:file", ns)
    assert file.find("jpcoar:URI", ns) is None
    assert [e.text for e in file.findall("jpcoar:extent", ns)] == ["852.95 KB"]


def test_schema_file_uri_optional_and_name_type():
    """ファイルのURIは任意で、作成者名・寄与者名に name_type を指定できる"""
    with open(f"{SCHEMA_DIR}/jpcoar.json", encoding="utf-8") as f:
        properties = json.load(f)["properties"]
    assert "uri" not in properties["file"]["items"].get("required", [])
    for key, name in [("creator", "creator_name"), ("contributor", "contributor_name")]:
        name_props = properties[key]["items"]["properties"][name]["items"]["properties"]
        assert name_props["name_type"]["enum"] == ["Organizational", "Personal"]


@pytest.mark.skipif(
    not os.path.isfile(JPCOAR_XSD),
    reason="JPCOARスキーマのXSDが tests/jpcoar/schema/2.0 にありません",
)
def test_generate_sample_cao_valid_against_xsd():
    """nameType とURIのないファイル情報を含むXMLがJPCOARスキーマのXSDに適合する"""
    root = generate_sample_cao()
    xmlschema.XMLSchema(JPCOAR_XSD).validate(ET.tostring(root, encoding="unicode"))


@pytest.mark.parametrize("key", ["creator", "contributor"])
@pytest.mark.parametrize(
    "affiliation",
    [
        {},
        {"name_identifier": []},
        {
            "name_identifier": [
                {"identifier_scheme": "ROR", "identifier": "https://ror.org/1"},
                {"identifier_scheme": "ISNI", "identifier": "https://isni.org/2"},
            ]
        },
    ],
    ids=["none", "empty", "two"],
)
def test_affiliation_identifiers(key, affiliation):
    """所属の識別子がない場合は所属の名称のみを、複数ある場合はすべての識別子の値を出力する"""
    person = {
        f"{key}_name": [{"name": "鳥座 太郎", "lang": "ja"}],
        "affiliation": [
            {**affiliation, "affiliation_name": [{"name": "鳥座大学", "lang": "ja"}]}
        ],
    }
    root = ET.Element("root")
    add = {"creator": jpcoar.add_creator, "contributor": jpcoar.add_contributor}[key]
    add({key: [person]}, root)

    element = root.find(f"jpcoar:{key}/jpcoar:affiliation", jpcoar.ns)
    assert element is not None
    assert [e.text for e in element.findall("jpcoar:affiliationName", jpcoar.ns)] == [
        "鳥座大学"
    ]
    identifiers = [i["identifier"] for i in affiliation.get("name_identifier", [])]
    elements = element.findall("jpcoar:nameIdentifier", jpcoar.ns)
    assert [e.text for e in elements] == identifiers
    assert [e.get("nameIdentifierURI") for e in elements] == identifiers


@pytest.mark.parametrize("key", ["creator", "contributor"])
def test_affiliation_without_name(key):
    """所属の名称は任意の項目のため、記述されていない場合は識別子のみを出力する"""
    identifier = {"identifier_scheme": "ROR", "identifier": "https://ror.org/1"}
    root = ET.Element("root")
    add = {"creator": jpcoar.add_creator, "contributor": jpcoar.add_contributor}[key]
    add({key: [{"affiliation": [{"name_identifier": [identifier]}]}]}, root)

    element = root.find(f"jpcoar:{key}/jpcoar:affiliation", jpcoar.ns)
    assert element is not None
    assert [e.tag for e in element] == [jpcoar.qname("jpcoar", "nameIdentifier")]


@pytest.mark.parametrize(
    ("holding_agent", "expected"),
    [
        (
            {"holding_agent_name": [{"holding_agent_name": "鳥座大学"}]},
            ["holdingAgentName"],
        ),
        (
            {
                "holding_agent_name_identifier": {
                    "identifier": "https://ror.org/1",
                    "name_identifier_scheme": "ROR",
                }
            },
            ["holdingAgentNameIdentifier"],
        ),
    ],
    ids=["name_only", "identifier_only"],
)
def test_generate_holding_agent_optional_items(holding_agent, expected):
    """所蔵機関の識別子と名称は任意の項目のため、記述された項目のみを出力する"""
    entry = {
        "id": 1,
        "title": [{"title": "題名"}],
        "type": "other",
        "holding_agent": holding_agent,
    }
    root = jpcoar.generate(entry, "https://example.com/")
    element = root.find("jpcoar:holdingAgent", jpcoar.ns)
    assert element is not None
    assert [e.tag for e in element] == [jpcoar.qname("jpcoar", n) for n in expected]


def test_schema_requires_keys_read_by_converter():
    """jpcoar.py が必ず読み込むキーが、JSON Schemaで定義され必須になっている"""
    with open(f"{SCHEMA_DIR}/jpcoar.json", encoding="utf-8") as f:
        properties = json.load(f)["properties"]
    contributor = properties["contributor"]["items"]["properties"]
    affiliation = contributor["affiliation"]["items"]["properties"]
    creator = properties["creator"]["items"]["properties"]
    creator_affiliation = creator["affiliation"]["items"]["properties"]
    catalog = properties["catalog"]["properties"]
    assert catalog["contributor"] == {"$ref": "#/properties/contributor"}

    for schema, required in [
        (contributor["name_identifier"]["items"], {"identifier", "identifier_scheme"}),
        (creator["name_identifier"]["items"], {"identifier", "identifier_scheme"}),
        (affiliation["name_identifier"]["items"], {"identifier", "identifier_scheme"}),
        (
            creator_affiliation["name_identifier"]["items"],
            {"identifier", "identifier_scheme"},
        ),
        (affiliation["affiliation_name"]["items"], {"name"}),
        (
            properties["holding_agent"]["properties"]["holding_agent_name_identifier"],
            {"identifier", "name_identifier_scheme"},
        ),
        (catalog["description"]["items"], {"description", "description_type"}),
        (catalog["subject"]["items"], {"subject", "subject_scheme"}),
    ]:
        assert set(schema["required"]) == required
        assert required <= set(schema["properties"])
        assert schema["additionalProperties"] is False


@pytest.mark.parametrize(
    ("path", "keys"),
    [
        ("contributor.[].contributor_name.[]", ["name"]),
        ("subject.[]", ["subject"]),
        ("description.[]", ["description"]),
        ("publisher.[]", ["publisher"]),
        ("jpcoar_publisher.[].publisher_name.[]", ["publisher_name"]),
        ("jpcoar_publisher.[].publisher_description.[]", ["publisher_description"]),
        ("jpcoar_publisher.[].location.[]", ["location"]),
        ("jpcoar_publisher.[].publication_place.[]", ["publication_place"]),
        ("date.[]", ["date", "date_type"]),
        ("dcterms_date.[]", ["date"]),
        ("identifier_registration", ["identifier_type"]),
        ("geo_location.[].geo_location_point", ["point_longitude", "point_latitude"]),
        ("funding_reference.[]", ["funder_name"]),
        (
            "funding_reference.[].funder_identifier",
            ["funder_identifier", "funder_identifier_type"],
        ),
        ("funding_reference.[].award_number", ["award_number"]),
        ("source_identifier.[]", ["identifier_type"]),
        ("source_title.[]", ["source_title"]),
        ("catalog.license.[]", ["license", "license_type"]),
    ],
)
def test_schema_requires_keys_by_path(path, keys):
    """jpcoar.py が必ず読み込むキーが必須になっている（path の [] は配列の要素を表す）"""
    with open(f"{SCHEMA_DIR}/jpcoar.json", encoding="utf-8") as f:
        schema = json.load(f)
    for part in path.split("."):
        schema = schema["items"] if part == "[]" else schema["properties"][part]
    assert set(keys) <= set(schema["required"])
    assert set(keys) <= set(schema["properties"])


def test_generate_conference_without_name():
    """会議名は任意の項目のため、記述されていない場合は出力しない"""
    entry = {
        "id": 1,
        "title": [{"title": "題名"}],
        "type": "conference paper",
        "conference": [{"conference_sequence": 3}],
    }
    root = jpcoar.generate(entry, "https://example.com/")
    conference = root.find("jpcoar:conference", jpcoar.ns)
    assert conference is not None
    assert [e.tag for e in conference] == [jpcoar.qname("jpcoar", "conferenceSequence")]


def test_generate_multiple_conferences():
    """会議が複数ある場合は、会議ごとに要素を作成する"""
    conferences = [
        {
            "conference_name": [{"conference_name": "鳥座会議"}],
            "conference_sequence": 1,
            "conference_country": {"conference_country": "JPN"},
        },
        {
            "conference_name": [{"conference_name": "Togura Conference"}],
            "conference_sequence": 2,
        },
    ]
    root = ET.Element("root")
    jpcoar.add_conference({"conference": conferences}, root)

    elements = root.findall("jpcoar:conference", jpcoar.ns)
    assert [
        [(e.tag.partition("}")[2], e.text) for e in element] for element in elements
    ] == [
        [
            ("conferenceName", "鳥座会議"),
            ("conferenceSequence", "1"),
            ("conferenceCountry", "JPN"),
        ],
        [("conferenceName", "Togura Conference"), ("conferenceSequence", "2")],
    ]


def test_generate_conference_names():
    """会議名が複数ある場合は、言語ごとにすべての会議名を出力する"""
    names = [("鳥座会議", "ja"), ("Togura Conference", "en"), ("TC", None)]
    conference_name = [
        {"conference_name": name} | ({"lang": lang} if lang else {})
        for name, lang in names
    ]
    root = ET.Element("root")
    jpcoar.add_conference({"conference": [{"conference_name": conference_name}]}, root)

    reparsed = ET.fromstring(ET.tostring(root, encoding="unicode"))
    elements = reparsed.findall("jpcoar:conference/jpcoar:conferenceName", jpcoar.ns)
    xml_lang = "{http://www.w3.org/XML/1998/namespace}lang"
    assert [(e.text, e.get(xml_lang)) for e in elements] == names
