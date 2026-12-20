import shutil
from pathlib import Path

import pytest
from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura.cli import app, create_project_files, warn_leading_zero_dirs

runner = CliRunner()
SAMPLE_YAML = (
    Path(__file__).resolve().parent.parent
    / "src/togura/samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    """フォルダを作成済みで設定ファイルのあるToguraのフォルダ"""
    monkeypatch.chdir(tmp_path)
    create_project_files(tmp_path)
    with open(tmp_path / "config.yaml", "w", encoding="utf-8") as f:
        YAML().dump(
            {
                "organization": "鳥座大学",
                "site_name": "鳥座大学機関リポジトリ",
                "base_url": "https://togura.example.jp",
                "email": "",
                "jalc_site_id": "SI/togura.dummy",
                "logo_filename": "logo.png",
            },
            f,
        )
    return tmp_path


def add_work(project: Path, dir_name: str) -> Path:
    work = project / "work" / dir_name
    work.mkdir()
    shutil.copy(SAMPLE_YAML, work / "jpcoar20.yaml")
    return work


def test_generate(project):
    add_work(project, "1_bulletin")
    add_work(project, "20_bulletin")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert "構築処理が完了しました" in result.output
    for entry_id in ["1", "20"]:
        for name in [
            "jpcoar20.xml",
            "jalc.xml",
            "ro-crate-metadata.json",
            "ro-crate-preview.html",
        ]:
            assert (project / "public" / entry_id / name).is_file()
    for name in ["index.html", "resourcelist.xml", "changelist.xml"]:
        assert (project / "public" / name).is_file()
    # 画像ファイルのない資料には、IIIFマニフェストを出力しない
    assert not (project / "public" / "1" / "manifest.json").exists()


def test_generate_iiif_manifest(project):
    """画像ファイルのある資料には、jpcoar20.xml と同じフォルダにIIIFマニフェストを出力する"""
    from PIL import Image

    work = add_work(project, "1_image")
    Image.new("RGB", (10, 20)).save(work / "page1.png")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    entry_dir = project / "public" / "1"
    assert (entry_dir / "jpcoar20.xml").is_file()
    assert (entry_dir / "manifest.json").is_file()


def test_generate_copies_files_to_data_dir(project):
    """資料のファイルは data サブフォルダに出力し、メタデータのファイルは資料のフォルダに出力する"""
    work = add_work(project, "1_bulletin")
    (work / "fulltext.pdf").write_bytes(b"%PDF")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    entry_dir = project / "public" / "1"
    assert sorted(p.name for p in entry_dir.iterdir()) == [
        "data",
        "jalc.xml",
        "jpcoar20.xml",
        "ro-crate-metadata.json",
        "ro-crate-preview.html",
    ]
    assert [p.name for p in (entry_dir / "data").iterdir()] == ["fulltext.pdf"]
    # JPCOARスキーマのXMLと詳細画面のリンクは data サブフォルダのファイルを指す
    jpcoar_xml = (entry_dir / "jpcoar20.xml").read_text(encoding="utf-8")
    assert "https://togura.example.jp/1/data/fulltext.pdf" in jpcoar_xml
    show = (entry_dir / "ro-crate-preview.html").read_text(encoding="utf-8")
    assert 'href="./data/fulltext.pdf"' in show


@pytest.mark.parametrize("dir_name", ["abc_bulletin", "1a_bulletin", "１_bulletin"])
def test_generate_invalid_entry_id(project, dir_name):
    add_work(project, "1_bulletin")
    add_work(project, dir_name)
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert "の書式が正しくありません" in result.output
    # 登録番号の確認は出力の前に行う
    assert not (project / "public" / "1").exists()


def test_generate_duplicate_entry_id(project):
    add_work(project, "1_bulletin")
    add_work(project, "1_other")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert "登録番号 1 が重複しています" in result.output
    assert not (project / "public" / "1").exists()


def test_generate_missing_metadata(project):
    work = add_work(project, "1_bulletin")
    yaml = YAML()
    with open(work / "jpcoar20.yaml", encoding="utf-8") as f:
        entry = yaml.load(f)
    del entry["type"]
    with open(work / "jpcoar20.yaml", "w", encoding="utf-8") as f:
        yaml.dump(entry, f)
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert "'type'にエラーがあります" in result.output


def test_generate_too_long_abstract(project):
    """JaLCの文字数の上限を超える抄録があればエラーを表示して終了する"""
    work = add_work(project, "1_bulletin")
    yaml = YAML()
    with open(work / "jpcoar20.yaml", encoding="utf-8") as f:
        entry = yaml.load(f)
    entry["description"] = [
        {"description": "あ" * 4001, "lang": "ja", "description_type": "Abstract"}
    ]
    with open(work / "jpcoar20.yaml", "w", encoding="utf-8") as f:
        yaml.dump(entry, f)
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert (
        "エラー: 抄録（ja）が4001文字あります。JaLCでは4000文字以内で記述してください。"
        in result.output
    )
    assert str(work / "jpcoar20.yaml") in result.output


WARNING = "の名前が0で始まっています。登録番号は0で始めないでください。"


@pytest.mark.parametrize("dir_name", ["01_bulletin", "0_bulletin", "007_bulletin"])
def test_generate_warns_leading_zero_dir(project, dir_name):
    """名前が0で始まるフォルダがあれば警告を表示し、出力は続ける"""
    add_work(project, dir_name)
    add_work(project, "2_bulletin")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert f"警告: フォルダ {dir_name} {WARNING}" in result.output
    # 警告は0で始まるフォルダのみ
    assert result.output.count(WARNING) == 1
    assert "構築処理が完了しました" in result.output
    entry_id = dir_name.split("_")[0]
    assert (project / "public" / entry_id / "jpcoar20.xml").is_file()


def test_generate_no_warning_without_leading_zero(project):
    """0で始まるフォルダがなければ警告を表示しない"""
    add_work(project, "1_bulletin")
    add_work(project, "10_bulletin")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert WARNING not in result.output


def test_warn_leading_zero_dirs_ignores_files(tmp_path, capsys):
    """0で始まる名前でもフォルダでなければ警告しない"""
    (tmp_path / "01_bulletin").mkdir()
    (tmp_path / "0_memo.txt").write_text("memo", encoding="utf-8")
    warn_leading_zero_dirs(sorted(tmp_path.iterdir()))
    assert capsys.readouterr().err.splitlines() == [
        f"警告: フォルダ 01_bulletin {WARNING}"
    ]


FILE_ERROR = "資料のファイルは資料ごとのフォルダの中に保存してください。"


def test_generate_file_in_work(project):
    """work フォルダにファイルがあればエラーを表示して終了する"""
    add_work(project, "1_bulletin")
    (project / "work" / "memo.txt").write_text("memo", encoding="utf-8")
    (project / "work" / "2_paper.pdf").write_bytes(b"%PDF")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    # すべてのファイルを表示する
    assert f"エラー: work フォルダにファイル 2_paper.pdf があります。{FILE_ERROR}" in (
        result.output
    )
    assert f"エラー: work フォルダにファイル memo.txt があります。{FILE_ERROR}" in (
        result.output
    )
    # 確認は出力の前に行う
    assert not (project / "public" / "1").exists()


def test_generate_file_in_work_before_entry_id_check(project):
    """登録番号の書式のエラーより先に、ファイルのエラーを表示する"""
    add_work(project, "1_bulletin")
    (project / "work" / "memo.txt").write_text("memo", encoding="utf-8")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert FILE_ERROR in result.output
    assert "の書式が正しくありません" not in result.output


def test_generate_ignores_hidden_entries(project):
    """.DS_Store などの隠しファイル・フォルダは対象外とする"""
    add_work(project, "1_bulletin")
    (project / "work" / ".DS_Store").write_bytes(b"\x00")
    (project / "work" / ".hidden").mkdir()
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert FILE_ERROR not in result.output
    assert (project / "public" / "1" / "jpcoar20.xml").is_file()


# --- 出力前の確認 ---


def test_generate_without_config(project):
    """config.yaml がなければ、setup コマンドの実行を促して終了する"""
    (project / "config.yaml").unlink()
    add_work(project, "1_bulletin")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert (
        "エラー: 設定ファイル config.yaml がありません。uv run togura setup コマンドを実行してください。"
        in result.output
    )
    assert not (project / "public" / "1").exists()


def test_generate_without_work_dir(project):
    """work フォルダがなければ、エラーを表示して終了する"""
    shutil.rmtree(project / "work")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert f"エラー: フォルダ {project / 'work'} がありません。" in result.output


def test_generate_without_yaml(project):
    """jpcoar20.yaml のない資料のフォルダがあれば、出力の前にエラーにする"""
    add_work(project, "1_bulletin")
    (project / "work" / "2_empty").mkdir()
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert "エラー: 資料のフォルダ 2_empty に jpcoar20.yaml がありません。" in (
        result.output
    )
    # 1件目の資料も出力しない
    assert not (project / "public" / "1").exists()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("title: [\n", "メタデータのYAMLの書式が正しくありません。"),
        ("", "メタデータが空、または正しくありません。"),
        ("- title\n", "メタデータが空、または正しくありません。"),
    ],
)
def test_generate_invalid_yaml(project, content, message):
    """書式が正しくない、または空の jpcoar20.yaml があれば、出力の前にエラーにする"""
    add_work(project, "1_bulletin")
    work = add_work(project, "2_bulletin")
    (work / "jpcoar20.yaml").write_text(content, encoding="utf-8")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert f"エラー: {message}" in result.output
    assert str(work / "jpcoar20.yaml") in result.output
    assert not (project / "public" / "1").exists()


# 公開用のフォルダに出力したファイルの確認


def test_generate_stops_when_copy_is_corrupted(project, monkeypatch):
    """公開用のフォルダにコピーしたファイルが元のファイルと一致しなければ、エラーで終了する"""
    from togura import cli

    work = add_work(project, "1_bulletin")
    (work / "fulltext.pdf").write_bytes(b"%PDF original")
    original = cli.generate_entry_files

    def generate_and_corrupt(path, entry, output_dir, base_url):
        original(path, entry, output_dir, base_url)
        (output_dir / entry["id"] / "data" / "fulltext.pdf").write_bytes(
            b"%PDF corrupt!"
        )

    monkeypatch.setattr(cli, "generate_entry_files", generate_and_corrupt)
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert (
        "資料 1 の公開用のファイル data/fulltext.pdf の内容が、元のファイルと一致しません"
        in result.output
    )
    assert "Webサーバにアップロードしないでください" in result.output
    assert "構築処理が完了しました" not in result.output
    # 一覧ページやResourceSyncのファイルは出力しない
    assert not (project / "public" / "index.html").exists()
    assert not (project / "public" / "resourcelist.xml").exists()


def test_generate_warns_leftover_data_file(project):
    """work フォルダから削除したファイルが公開用のフォルダに残っていれば、警告を表示し、ファイルは削除しない"""
    work = add_work(project, "1_bulletin")
    (work / "fulltext.pdf").write_bytes(b"%PDF")
    (work / "old.pdf").write_bytes(b"old")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert "警告" not in result.output

    (work / "old.pdf").unlink()
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert (
        "警告: 公開用のフォルダに、work フォルダにないファイル public/1/data/old.pdf があります"
        in result.output
    )
    assert (project / "public" / "1" / "data" / "old.pdf").is_file()
    assert "構築処理が完了しました" in result.output


def test_generate_warns_leftover_entry_dir(project):
    """work フォルダにない資料のフォルダが公開用のフォルダに残っていれば、警告を表示し、フォルダは削除しない"""
    add_work(project, "1_bulletin")
    work2 = add_work(project, "2_withdrawn")
    assert runner.invoke(app, ["generate"]).exit_code == 0
    shutil.move(work2, project / "archive" / work2.name)

    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert (
        "警告: 公開用のフォルダに、work フォルダにない資料のフォルダ public/2 があります"
        in result.output
    )
    assert "public/1 " not in result.output
    assert (project / "public" / "2").is_dir()
