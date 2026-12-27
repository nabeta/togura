"""学位授与機関の識別子の変換のテスト"""

import json

from test_migrate_rights_holder import migrate_entry

from togura import jpcoar

DEGREE_GRANTOR_XML = """
<jpcoar:degreeGrantor>
  <jpcoar:nameIdentifier nameIdentifierScheme="kakenhi">12601</jpcoar:nameIdentifier>
  <jpcoar:nameIdentifier nameIdentifierScheme="ISNI"
    nameIdentifierURI="https://isni.org/isni/1">1</jpcoar:nameIdentifier>
  <jpcoar:nameIdentifier nameIdentifierScheme="ROR"
    nameIdentifierURI="https://ror.org/1"/>
</jpcoar:degreeGrantor>
"""


def test_degree_grantor_identifiers_round_trip(tmp_path, monkeypatch):
    """識別子の値とURIを、YAMLとJPCOARスキーマのXMLの両方で保持する"""
    entry = migrate_entry(tmp_path, monkeypatch, DEGREE_GRANTOR_XML)
    [grantor] = entry["degree_grantor"]
    assert grantor["name_identifier"] == [
        {"identifier": "12601", "name_identifier_scheme": "kakenhi"},
        {
            "identifier": "1",
            "name_identifier_scheme": "ISNI",
            "name_identifier_uri": "https://isni.org/isni/1",
        },
        # 値が空の場合は、URIを識別子の値として使用する
        {
            "identifier": "https://ror.org/1",
            "name_identifier_scheme": "ROR",
            "name_identifier_uri": "https://ror.org/1",
        },
    ]

    root = jpcoar.generate({**entry, "id": 1}, "https://example.com/")
    elements = root.findall("jpcoar:degreeGrantor/jpcoar:nameIdentifier", jpcoar.ns)
    assert [(e.text, dict(e.attrib)) for e in elements] == [
        ("12601", {"nameIdentifierScheme": "kakenhi"}),
        (
            "1",
            {
                "nameIdentifierScheme": "ISNI",
                "nameIdentifierURI": "https://isni.org/isni/1",
            },
        ),
        (
            "https://ror.org/1",
            {"nameIdentifierScheme": "ROR", "nameIdentifierURI": "https://ror.org/1"},
        ),
    ]


def test_schema_degree_grantor_identifier():
    """学位授与機関の識別子の種類が必須で、権利者の識別子と同じ値を使用できる"""
    with open("src/togura/schema/jpcoar.json", encoding="utf-8") as f:
        properties = json.load(f)["properties"]
    identifier, rights_holder = (
        properties[key]["items"]["properties"]["name_identifier"]["items"]
        for key in ("degree_grantor", "rights_holder")
    )
    assert set(identifier["required"]) == {"identifier", "name_identifier_scheme"}
    # XSDスキーマでは、どちらも nameIdentifierType 型
    assert (
        identifier["properties"]["name_identifier_scheme"]["enum"]
        == rights_holder["properties"]["identifier_scheme"]["enum"]
    )
    assert "name_identifier_uri" in identifier["properties"]
