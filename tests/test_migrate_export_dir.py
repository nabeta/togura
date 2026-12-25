"""migrate の --export-dir（資料の保存先）のテスト"""

import os
from unittest.mock import MagicMock, patch

import pytest
from lxml import etree

from togura import migrate


def run_migrate(export_dir, identifier="1"):
    record = MagicMock()
    record.xml = etree.fromstring(
        f"""<record xmlns="http://www.openarchives.org/OAI/2.0/"><header>
        <identifier>oai:repo.example.jp:{identifier}</identifier></header><metadata>
        <j:jpcoar xmlns:j="https://github.com/JPCOAR/schema/blob/master/2.0/"
            xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Title</dc:title></j:jpcoar>
        </metadata></record>"""
    )
    with patch.object(migrate, "Scythe") as scythe_cls:
        scythe_cls.return_value.list_records.return_value = iter([record])
        migrate.migrate(
            "https://repo.example.jp/oai",
            "jpcoar_2.0",
            "2000-01-01",
            "2100-01-01",
            export_dir,
            False,
        )


@pytest.fixture
def current_dir(tmp_path, monkeypatch):
    path = tmp_path / "current"
    path.mkdir()
    monkeypatch.chdir(path)
    return path


def test_absolute_export_dir(tmp_path, current_dir):
    """絶対パスの場合は、現在のフォルダの中ではなく、指定したフォルダに保存する"""
    run_migrate(str(tmp_path / "export"))
    assert (tmp_path / "export" / "1_Title" / "jpcoar20.yaml").is_file()
    assert os.listdir(current_dir) == []


@pytest.mark.parametrize("export_dir", ["export", "./export", "../current/export"])
def test_relative_export_dir(current_dir, export_dir):
    run_migrate(export_dir)
    assert (current_dir / "export" / "1_Title" / "jpcoar20.yaml").is_file()


def test_identifier_starting_with_slash(tmp_path, current_dir):
    """識別子が / で始まる場合も、export_dir の中に保存する"""
    run_migrate(str(tmp_path / "export"), identifier="/1")
    assert (tmp_path / "export" / "1_Title" / "jpcoar20.yaml").is_file()
