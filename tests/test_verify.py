"""src/togura/verify.py のテスト"""

import shutil
from pathlib import Path

import pytest
from ruamel.yaml import YAML

from togura import jpcoar, ro_crate, verify

SAMPLE_YAML = (
    Path(__file__).resolve().parent.parent
    / "src/togura/samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
)
BASE_URL = "https://togura.example.jp"
# URLエンコードが必要なファイル名（空白・日本語）を含める
FILES = {"fulltext.pdf": b"%PDF-1.7 fulltext", "研究 データ.csv": b"a,b\n1,2\n"}


@pytest.fixture
def output_dir(tmp_path):
    """資料 1 のファイルを、generate コマンドと同じ方法で公開用のフォルダに出力する"""
    work = tmp_path / "work" / "1_bulletin"
    work.mkdir(parents=True)
    shutil.copy(SAMPLE_YAML, work / "jpcoar20.yaml")
    for name, data in FILES.items():
        (work / name).write_bytes(data)
    entry = YAML().load(SAMPLE_YAML.read_text(encoding="utf-8"))
    entry["id"] = "1"
    root = jpcoar.generate(entry, BASE_URL)
    jpcoar.add_directory_file(work, entry, root, BASE_URL)
    output_dir = tmp_path / "public"
    ro_crate.generate(work, output_dir, root)
    return output_dir


def test_crate_files(output_dir):
    assert sorted(verify.crate_files(output_dir / "1")) == [
        "data/fulltext.pdf",
        "data/研究 データ.csv",
        "jpcoar20.xml",
    ]


def test_check_entry_output(output_dir):
    assert verify.check_entry_output(output_dir, "1") == []


def test_check_entry_output_corrupted_content(output_dir):
    """大きさが同じで内容が異なるファイル"""
    (output_dir / "1" / "data" / "研究 データ.csv").write_bytes(b"a,b\n1,X\n")
    assert verify.check_entry_output(output_dir, "1") == [
        "資料 1 の公開用のファイル data/研究 データ.csv の内容が、元のファイルと一致しません。"
    ]


def test_check_entry_output_truncated(output_dir):
    (output_dir / "1" / "data" / "fulltext.pdf").write_bytes(b"%PDF")
    expected = len(FILES["fulltext.pdf"])
    assert verify.check_entry_output(output_dir, "1") == [
        f"資料 1 の公開用のファイル data/fulltext.pdf の大きさ（4バイト）が、元のファイル（{expected}バイト）と一致しません。"
    ]


def test_check_entry_output_missing(output_dir):
    (output_dir / "1" / "data" / "fulltext.pdf").unlink()
    assert verify.check_entry_output(output_dir, "1") == [
        "資料 1 の公開用のファイル data/fulltext.pdf が見つかりません。"
    ]


def test_check_entry_output_checks_jpcoar_xml(output_dir):
    xml = output_dir / "1" / "jpcoar20.xml"
    data = xml.read_bytes()
    xml.write_bytes(data[:-1] + b"X")
    assert verify.check_entry_output(output_dir, "1") == [
        "資料 1 の公開用のファイル jpcoar20.xml の内容が、元のファイルと一致しません。"
    ]


def test_leftover_data_files(output_dir):
    assert verify.leftover_data_files(output_dir, "1") == []
    (output_dir / "1" / "data" / "old.pdf").write_bytes(b"old")
    (output_dir / "1" / "data" / ".DS_Store").write_bytes(b"x")
    assert verify.leftover_data_files(output_dir, "1") == ["data/old.pdf"]


def test_leftover_data_files_without_data_dir(output_dir):
    shutil.rmtree(output_dir / "1" / "data")
    assert verify.leftover_data_files(output_dir, "1") == []


def test_leftover_entry_dirs(tmp_path):
    for name in ["1", "2", "30", "images", ".well-known"]:
        (tmp_path / name).mkdir()
    (tmp_path / "index.html").write_text("")
    assert verify.leftover_entry_dirs(tmp_path, {"1", "2"}) == ["30"]
