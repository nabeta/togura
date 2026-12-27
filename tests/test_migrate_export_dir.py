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


@pytest.mark.parametrize(
    ("identifier", "dir_name"),
    [
        ("00000001", "00000001_Title"),
        ("../../outside", "outside_Title"),
        ("1/../../../outside", "1-..-..-..-outside_Title"),
        # Windowsではバックスラッシュもフォルダの区切りになる
        ("..\\..\\outside", "outside_Title"),
        ("2115/123", "2115-123_Title"),
        # 隠しフォルダやコレクションのフォルダにしない
        (".hidden", "hidden_Title"),
        ("_1", "1_Title"),
        ("..", "unknown_Title"),
        ("", "unknown_Title"),
    ],
)
def test_unsafe_identifier(tmp_path, current_dir, identifier, dir_name):
    """識別子に / や .. が含まれる場合も、export_dir の直下に保存する"""
    run_migrate(str(tmp_path / "export"), identifier=identifier)
    assert sorted(os.listdir(tmp_path)) == ["current", "export"]
    assert os.listdir(tmp_path / "export") == [dir_name]
    assert (tmp_path / "export" / dir_name / "jpcoar20.yaml").is_file()
    assert os.listdir(current_dir) == []
