"""resourcesync.py のテスト"""

import datetime
import hashlib
import os
import re
import shutil
from pathlib import Path

import pytest
from resync import ChangeList, ResourceList
from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura import resourcesync
from togura.cli import app, create_project_files

runner = CliRunner()
BASE_URL = "https://togura.example.jp"
SAMPLE_YAML = (
    Path(__file__).resolve().parent.parent
    / "src/togura/samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
)


def strip_ansi(text):
    """文字の色などの制御文字（ANSIエスケープシーケンス）を除く"""
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def utc(*args):
    return datetime.datetime(*args, tzinfo=datetime.UTC)


def add_entry(parent: Path, name: str, modified: datetime.datetime) -> Path:
    """資料のフォルダを作成し、jpcoar20.yaml の更新日時を設定する"""
    entry_dir = parent / name
    entry_dir.mkdir(parents=True)
    yaml_path = entry_dir / "jpcoar20.yaml"
    yaml_path.write_text("title:\n- title: テスト\n", encoding="utf-8")
    os.utime(yaml_path, (modified.timestamp(), modified.timestamp()))
    return entry_dir


def add_output(output_dir: Path, entry_id: str):
    """公開用のフォルダに資料のJPCOARスキーマのXMLファイルを作成する"""
    (output_dir / entry_id).mkdir(parents=True)
    (output_dir / entry_id / "jpcoar20.xml").write_text(
        f"<jpcoar>{entry_id}</jpcoar>", encoding="utf-8"
    )


@pytest.fixture
def dirs(tmp_path):
    """work・trash・public フォルダと、資料の例"""
    work, trash, public = tmp_path / "work", tmp_path / "trash", tmp_path / "public"
    trash.mkdir()
    add_entry(work, "1_old", utc(2024, 1, 10))
    add_entry(work, "2_new", utc(2025, 3, 1))
    add_entry(work, "3_newest", utc(2025, 4, 1))
    # 削除した資料（YAMLの更新日時は古い）
    add_entry(trash, "9_deleted", utc(2023, 5, 1))
    for entry_id in ["1", "2", "3"]:
        add_output(public, entry_id)
    (public / "images").mkdir()
    return work, trash, public


def read_change_list(public: Path) -> ChangeList:
    cl = ChangeList()
    cl.parse(str_data=(public / "changelist.xml").read_text(encoding="utf-8"))
    return cl


def md_from(cl):
    return datetime.datetime.fromisoformat(cl.md_from)


def changes(cl):
    return [(r.uri.removeprefix(BASE_URL + "/"), r.change, r.lastmod) for r in cl]


def test_change_list_all(dirs):
    """開始日を指定しなければ、すべての資料を含める"""
    work, trash, public = dirs
    resourcesync.generate(public, trash, BASE_URL, data_dir=work)
    cl = read_change_list(public)
    # 変更は日時の古い順。work の資料は updated、trash の資料は deleted
    assert changes(cl) == [
        ("9/jpcoar20.xml", "deleted", "2023-05-01T00:00:00Z"),
        ("1/jpcoar20.xml", "updated", "2024-01-10T00:00:00Z"),
        ("2/jpcoar20.xml", "updated", "2025-03-01T00:00:00Z"),
        ("3/jpcoar20.xml", "updated", "2025-04-01T00:00:00Z"),
    ]
    # 対象期間の開始日時は、最も古い変更の日時
    assert md_from(cl) == utc(2023, 5, 1)
    assert cl.md_until is not None


def test_change_list_date_from(dirs):
    """work の jpcoar20.yaml の更新日時が開始日以降の資料のみを含める

    trash の資料は、開始日に関わらずすべて含める
    """
    work, trash, public = dirs
    resourcesync.generate(
        public, trash, BASE_URL, data_dir=work, date_from=utc(2025, 3, 1)
    )
    cl = read_change_list(public)
    assert changes(cl) == [
        ("9/jpcoar20.xml", "deleted", "2023-05-01T00:00:00Z"),
        # 開始日と同じ日時の変更は含める
        ("2/jpcoar20.xml", "updated", "2025-03-01T00:00:00Z"),
        ("3/jpcoar20.xml", "updated", "2025-04-01T00:00:00Z"),
    ]
    # 削除した資料の日時が開始日より古いため、対象期間の開始日時はその日時になる
    assert md_from(cl) == utc(2023, 5, 1)


def test_change_list_date_from_without_deleted(dirs):
    """開始日以降の変更のみを含め、対象期間の開始日時は指定した開始日"""
    work, trash, public = dirs
    shutil.rmtree(trash / "9_deleted")
    resourcesync.generate(
        public, trash, BASE_URL, data_dir=work, date_from=utc(2025, 3, 15)
    )
    cl = read_change_list(public)
    assert [c[0] for c in changes(cl)] == ["3/jpcoar20.xml"]
    assert md_from(cl) == utc(2025, 3, 15)


def test_change_list_without_changes(dirs):
    """変更がなければ、空の変更リストを出力する"""
    work, trash, public = dirs
    shutil.rmtree(trash / "9_deleted")
    resourcesync.generate(
        public, trash, BASE_URL, data_dir=work, date_from=utc(2026, 1, 1)
    )
    cl = read_change_list(public)
    assert changes(cl) == []
    assert md_from(cl) == utc(2026, 1, 1)


def test_resource_list(dirs):
    """リソースリストには公開用のフォルダの資料をすべて含める"""
    work, trash, public = dirs
    resourcesync.generate(public, trash, BASE_URL, data_dir=work)
    rl = ResourceList()
    rl.parse(str_data=(public / "resourcelist.xml").read_text(encoding="utf-8"))
    assert [r.uri for r in rl] == [f"{BASE_URL}/{i}/jpcoar20.xml" for i in "123"]
    # 能力リストとソースの説明も出力する
    capability_list = (public / "capabilitylist.xml").read_text(encoding="utf-8")
    assert f"{BASE_URL}/changelist.xml" in capability_list
    assert f"{BASE_URL}/resourcelist.xml" in capability_list
    assert (public / ".well-known" / "resourcesync").is_file()


def expected_metadata(public: Path, entry_id: str):
    data = (public / entry_id / "jpcoar20.xml").read_bytes()
    return len(data), hashlib.sha256(data).hexdigest()


def test_resource_list_hashes(dirs):
    """リソースリストには、各ファイルの大きさとSHA-256のハッシュ値を出力する"""
    work, trash, public = dirs
    resourcesync.generate(public, trash, BASE_URL, data_dir=work)
    xml = (public / "resourcelist.xml").read_text(encoding="utf-8")
    length, digest = expected_metadata(public, "1")
    assert f'<rs:md hash="sha-256:{digest}" length="{length}" />' in xml

    # ハーベスタが読み込めること
    rl = ResourceList()
    rl.parse(str_data=xml)
    assert [(r.length, r.sha256) for r in rl] == [
        expected_metadata(public, i) for i in "123"
    ]


def test_change_list_hashes(dirs):
    """変更リストの updated には変更後のファイルの大きさとハッシュ値を出力し、deleted には出力しない"""
    work, trash, public = dirs
    # 公開用のファイルをまだ出力していない資料
    add_entry(work, "4_not_generated", utc(2025, 5, 1))
    resourcesync.generate(public, trash, BASE_URL, data_dir=work)
    cl = read_change_list(public)
    metadata = {
        r.uri.removeprefix(BASE_URL + "/"): (r.change, r.length, r.sha256) for r in cl
    }
    assert metadata == {
        "9/jpcoar20.xml": ("deleted", None, None),
        "1/jpcoar20.xml": ("updated", *expected_metadata(public, "1")),
        "2/jpcoar20.xml": ("updated", *expected_metadata(public, "2")),
        "3/jpcoar20.xml": ("updated", *expected_metadata(public, "3")),
        "4/jpcoar20.xml": ("updated", None, None),
    }


def test_output_dirs(dirs, tmp_path, monkeypatch):
    """実行時のフォルダではなく、指定したフォルダを使用する"""
    work, trash, public = dirs
    monkeypatch.chdir(tmp_path / "work")
    resourcesync.generate(public, trash, BASE_URL, data_dir=work)
    assert (public / "changelist.xml").is_file()
    assert not (tmp_path / "work" / "public").exists()


# --- generate コマンド ---


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    create_project_files(tmp_path)
    with open(tmp_path / "config.yaml", "w", encoding="utf-8") as f:
        YAML().dump(
            {
                "organization": "鳥座大学",
                "site_name": "鳥座大学機関リポジトリ",
                "base_url": BASE_URL,
                "email": "",
                "jalc_site_id": "SI/togura.dummy",
                "logo_filename": "logo.png",
            },
            f,
        )
    for name, modified in [("1_old", utc(2024, 1, 10)), ("2_new", utc(2025, 4, 1))]:
        (tmp_path / "work" / name).mkdir()
        shutil.copy(SAMPLE_YAML, tmp_path / "work" / name / "jpcoar20.yaml")
        os.utime(
            tmp_path / "work" / name / "jpcoar20.yaml",
            (modified.timestamp(), modified.timestamp()),
        )
    return tmp_path


def test_generate_date_from(project):
    result = runner.invoke(app, ["generate", "--date-from", "2025-01-01"])
    assert result.exit_code == 0, result.output
    cl = read_change_list(project / "public")
    assert [(c[0], c[1]) for c in changes(cl)] == [("2/jpcoar20.xml", "updated")]
    # 開始日は実行しているパソコンのタイムゾーンの0時
    expected = datetime.datetime(2025, 1, 1).astimezone()
    assert md_from(cl) == expected


def test_generate_without_date_from(project):
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    cl = read_change_list(project / "public")
    assert [c[0] for c in changes(cl)] == ["1/jpcoar20.xml", "2/jpcoar20.xml"]


@pytest.mark.parametrize(
    "value",
    [
        "2025/01/01",
        "2025-13-01",
        "2025-1-1",
        "20250101",
        "2025-01-01T00:00:00Z",
        "２０２５-０１-０１",
        "yesterday",
        "",
    ],
)
def test_generate_invalid_date_from(project, value):
    result = runner.invoke(app, ["generate", "--date-from", value])
    assert result.exit_code == 2
    # GitHub Actionsなどではエラーメッセージに色の制御文字が含まれるため、除いて確認する
    assert "--date-from" in strip_ansi(result.output)


def test_generate_hashes_match_published_files(project):
    """generate コマンドで出力したリソースリスト・変更リストのハッシュ値が、公開用のファイルと一致する"""
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    public = project / "public"
    rl = ResourceList()
    rl.parse(str_data=(public / "resourcelist.xml").read_text(encoding="utf-8"))
    cl = read_change_list(public)
    for resources in [rl, cl]:
        assert [(r.uri, r.length, r.sha256) for r in resources] == [
            (f"{BASE_URL}/{i}/jpcoar20.xml", *expected_metadata(public, i))
            for i in ["1", "2"]
        ]
