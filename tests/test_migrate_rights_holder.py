"""migrate.py の権利者情報（rightsHolder）の変換のテスト"""

from unittest.mock import MagicMock, patch

from lxml import etree
from ruamel.yaml import YAML

from togura import migrate

OAI = "http://www.openarchives.org/OAI/2.0/"
JPCOAR = "https://github.com/JPCOAR/schema/blob/master/2.0/"


def build_record(rights_holders_xml: str):
    """権利者情報を含むJPCOARのXMLをOAI-PMHのrecord要素で包む"""
    jpcoar = etree.fromstring(
        f"""<jpcoar:jpcoar xmlns:jpcoar="{JPCOAR}"
            xmlns:dc="http://purl.org/dc/elements/1.1/"
            xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
          <dc:title xml:lang="ja">権利者情報のテスト</dc:title>
          {rights_holders_xml}
          <dc:type rdf:resource="http://purl.org/coar/resource_type/c_6501">journal article</dc:type>
        </jpcoar:jpcoar>"""
    )
    record_el = etree.Element(f"{{{OAI}}}record", nsmap={None: OAI})
    header = etree.SubElement(record_el, f"{{{OAI}}}header")
    etree.SubElement(header, f"{{{OAI}}}identifier").text = "oai:example.com:00000001"
    etree.SubElement(record_el, f"{{{OAI}}}metadata").append(jpcoar)
    record = MagicMock()
    record.xml = record_el
    return record


def migrate_entry(tmp_path, monkeypatch, rights_holders_xml: str) -> dict:
    monkeypatch.chdir(tmp_path)
    with patch.object(migrate, "Scythe") as scythe:
        scythe.return_value.list_records.return_value = iter(
            [build_record(rights_holders_xml)]
        )
        migrate.migrate(
            "https://example.com/oai",
            "jpcoar_2.0",
            "2000-01-01",
            "2100-01-01",
            "export",
            True,
        )
    [yaml_path] = (tmp_path / "export").glob("*/jpcoar20.yaml")
    with open(yaml_path, encoding="utf-8") as f:
        return YAML(typ="safe").load(f)


def test_migrate_rights_holders(tmp_path, monkeypatch):
    """識別子のみ・権利者名のみの権利者も含め、権利者ごとに変換する"""
    entry = migrate_entry(
        tmp_path,
        monkeypatch,
        """
        <jpcoar:rightsHolder>
          <jpcoar:nameIdentifier nameIdentifierScheme="ROR"
            nameIdentifierURI="https://ror.org/057zh3y96">057zh3y96</jpcoar:nameIdentifier>
          <jpcoar:rightsHolderName xml:lang="ja">東京大学</jpcoar:rightsHolderName>
          <jpcoar:rightsHolderName xml:lang="en">The University of Tokyo</jpcoar:rightsHolderName>
        </jpcoar:rightsHolder>
        <jpcoar:rightsHolder>
          <jpcoar:rightsHolderName xml:lang="ja">鳥座大学</jpcoar:rightsHolderName>
        </jpcoar:rightsHolder>
        <jpcoar:rightsHolder>
          <jpcoar:nameIdentifier nameIdentifierScheme="e-Rad">12345678</jpcoar:nameIdentifier>
        </jpcoar:rightsHolder>
        """,
    )
    assert entry["rights_holder"] == [
        {
            # nameIdentifierURI があればURIを識別子とする
            "name_identifier": [
                {"identifier_scheme": "ROR", "identifier": "https://ror.org/057zh3y96"}
            ],
            "rights_holder_name": [
                {"name": "東京大学", "lang": "ja"},
                {"name": "The University of Tokyo", "lang": "en"},
            ],
        },
        # 前の権利者の識別子を引き継がない
        {"rights_holder_name": [{"name": "鳥座大学", "lang": "ja"}]},
        # 権利者名のない権利者も変換する。e-Rad は e-Rad_Researcher とする
        {
            "name_identifier": [
                {"identifier_scheme": "e-Rad_Researcher", "identifier": "12345678"}
            ]
        },
    ]


def test_migrate_rights_holder_does_not_change_dir_name(tmp_path, monkeypatch):
    """権利者識別子ではなく、資料の識別子をフォルダ名に使用する"""
    migrate_entry(
        tmp_path,
        monkeypatch,
        """
        <jpcoar:rightsHolder>
          <jpcoar:nameIdentifier nameIdentifierScheme="ROR"
            nameIdentifierURI="../../outside">057zh3y96</jpcoar:nameIdentifier>
        </jpcoar:rightsHolder>
        """,
    )
    [path] = (tmp_path / "export").iterdir()
    assert path.name == "00000001_権利者情報のテスト"


def test_migrate_first_rights_holder_without_identifier(tmp_path, monkeypatch):
    """最初の権利者に識別子がなくてもエラーにならない"""
    entry = migrate_entry(
        tmp_path,
        monkeypatch,
        """
        <jpcoar:rightsHolder>
          <jpcoar:rightsHolderName xml:lang="ja">鳥座大学</jpcoar:rightsHolderName>
        </jpcoar:rightsHolder>
        """,
    )
    assert entry["rights_holder"] == [
        {"rights_holder_name": [{"name": "鳥座大学", "lang": "ja"}]}
    ]


def test_migrate_without_rights_holder(tmp_path, monkeypatch):
    """権利者情報がなければ rights_holder を出力しない"""
    entry = migrate_entry(tmp_path, monkeypatch, "")
    assert "rights_holder" not in entry


def test_migrate_empty_rights_holder(tmp_path, monkeypatch):
    """識別子も権利者名もない権利者は出力しない"""
    entry = migrate_entry(
        tmp_path,
        monkeypatch,
        """
        <jpcoar:rightsHolder>
          <jpcoar:nameIdentifier nameIdentifierScheme="ROR"></jpcoar:nameIdentifier>
        </jpcoar:rightsHolder>
        """,
    )
    assert "rights_holder" not in entry
