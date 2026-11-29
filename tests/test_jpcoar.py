import glob
import os
import xml.etree.ElementTree as ET

import pytest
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
