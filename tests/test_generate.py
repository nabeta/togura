import datetime
import hashlib
import logging
import os
import shutil
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import pytest
from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura import fixity, ro_crate
from togura.cli import (
    app,
    create_project_files,
    load_entries,
    to_plain,
    warn_leading_zero_dirs,
)
from togura.progress import ProgressDisplay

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
    for name in [
        "index.html",
        "resourcelist.xml",
        "changelist.xml",
        "sitemap.xml",
        "robots.txt",
    ]:
        assert (project / "public" / name).is_file()
    # 画像ファイルのない資料には、IIIFマニフェストを出力しない
    assert not (project / "public" / "1" / "manifest.json").exists()


def container_types(value) -> set[type]:
    """値に含まれる、すべての階層の辞書・リスト・文字列の型"""
    types = {type(value)} if isinstance(value, dict | list | str) else set()
    if isinstance(value, dict):
        children = [*value.keys(), *value.values()]
    else:
        children = value if isinstance(value, list) else []
    return types.union(*(container_types(child) for child in children))


@pytest.mark.parametrize(
    "yaml_path",
    sorted(SAMPLE_YAML.parent.parent.glob("*/jpcoar20.yaml")),
    ids=lambda path: path.parent.name,
)
def test_to_plain_samples(yaml_path):
    entry = YAML().load(yaml_path.read_text(encoding="utf-8"))
    plain = to_plain(entry)
    assert plain == entry
    assert list(plain) == list(entry)
    assert container_types(plain) <= {dict, list, str}


def test_to_plain_values():
    """日付や数値などの値と、アンカー・マージキーで参照した値を保持する"""
    entry = YAML().load(
        "date: 2024-01-02\n"
        "integer: 10\n"
        "float: 1.50\n"
        "boolean: true\n"
        "empty:\n"
        "empty_list: []\n"
        "quoted: '010'\n"
        "folded: >-\n  a\n  b\n"
        "base: &base {lang: ja}\n"
        "alias: *base\n"
        "merged:\n  <<: *base\n  name: 名前\n"
    )
    plain = to_plain(entry)
    assert plain == {
        "date": datetime.date(2024, 1, 2),
        "integer": 10,
        "float": 1.5,
        "boolean": True,
        "empty": None,
        "empty_list": [],
        "quoted": "010",
        "folded": "a b",
        "base": {"lang": "ja"},
        "alias": {"lang": "ja"},
        "merged": {"lang": "ja", "name": "名前"},
    }
    assert container_types(plain) <= {dict, list, str}
    # XMLなどに出力する文字列も変わらない
    for key in ["date", "integer", "float", "boolean", "quoted", "folded"]:
        assert str(plain[key]) == str(entry[key])


def test_to_plain_shares_keys():
    """繰り返し使用するキーは、資料ごとに保持せず、同じ文字列を共有する"""
    text = "title:\n  - title: 紀要\n    lang: ja\n1: 数値のキー\n"
    first, second = (to_plain(YAML().load(text)) for _ in range(2))
    assert first == {"title": [{"title": "紀要", "lang": "ja"}], 1: "数値のキー"}
    for a, b in [(first, second), (first["title"][0], second["title"][0])]:
        assert all(x is y for x, y in zip(a, b, strict=True))


def test_load_entries_returns_plain_values(project):
    """YAMLに書き戻すための情報を保持せず、メモリの使用量を抑える"""
    path = add_work(project, "1_bulletin")
    with ProgressDisplay() as progress:
        [(loaded_path, entry)] = load_entries([path], progress)
    assert loaded_path == path
    assert entry["id"] == "1"
    assert container_types(entry) <= {dict, list, str}


def test_generate_reads_each_yaml_once(project, monkeypatch):
    """YAMLの読み込みには時間がかかるため、メタデータは1回だけ、設定ファイルは資料ごとに読み込まない"""
    yaml = YAML()
    for number in [1, 2]:
        yaml_path = add_work(project, f"{number}_bulletin") / "jpcoar20.yaml"
        with open(yaml_path, encoding="utf-8") as f:
            entry = yaml.load(f)
        # JaLC XMLを出力する資料では、設定ファイルのサイトIDも使用する
        entry["identifier_registration"] = {
            "identifier": f"10.5555/{number}",
            "identifier_type": "JaLC",
        }
        with open(yaml_path, "w", encoding="utf-8") as f:
            yaml.dump(entry, f)

    loaded = Counter()
    original = YAML.load

    def load(self, stream):
        loaded[Path(stream.name).relative_to(project).as_posix()] += 1
        return original(self, stream)

    monkeypatch.setattr(YAML, "load", load)
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert (project / "public" / "2" / "jalc.xml").is_file()
    assert loaded == {
        "work/1_bulletin/jpcoar20.yaml": 1,
        "work/2_bulletin/jpcoar20.yaml": 1,
        # 設定ファイルは、generate コマンドと html.generate で読み込む
        "config.yaml": 2,
    }


def test_generate_hashes_each_file_once(project, monkeypatch):
    """資料のファイルのチェックサムは1回だけ計算し、公開用のフォルダのコピーは別に計算して確認する"""
    work = add_work(project, "1_bulletin")
    (work / "fulltext.pdf").write_bytes(b"%PDF")
    hashed = Counter()
    original = fixity.sha256_of

    def sha256_of(path, *args):
        hashed[str(path)] += 1
        return original(path, *args)

    monkeypatch.setattr(fixity, "sha256_of", sha256_of)
    monkeypatch.setattr(ro_crate, "sha256_of", sha256_of)
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert hashed[str(work / "fulltext.pdf")] == 1
    assert hashed[str(project / "public" / "1" / "data" / "fulltext.pdf")] == 1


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


def set_title(work: Path, title_yaml: str) -> Path:
    """メタデータのタイトルを、YAMLで記述した title_yaml に置き換える（空の場合は項目を削除する）"""
    yaml = YAML()
    yaml_path = work / "jpcoar20.yaml"
    entry = yaml.load(yaml_path.read_text(encoding="utf-8"))
    del entry["title"]
    entry.update(yaml.load(title_yaml) or {})
    with open(yaml_path, "w", encoding="utf-8") as f:
        yaml.dump(entry, f)
    return yaml_path


@pytest.mark.parametrize(
    "title_yaml",
    [
        "",
        "title:",
        "title: []",
        "title: タイトル",
        "title: [タイトル]",
        "title: [{lang: ja}]",
        "title: [{title: , lang: ja}]",
        "title: [{title: ' ', lang: ja}]",
        "title: [{title: 2024, lang: ja}]",
        "title: [{title: タイトル, lang: ja}, {title: '', lang: en}]",
    ],
)
def test_generate_invalid_title(project, title_yaml):
    """タイトルがない場合は、ファイルを出力する前にエラーを表示して終了する"""
    yaml_path = set_title(add_work(project, "1_bulletin"), title_yaml)
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "タイトル（title）がないか、書式が正しくありません" in result.output
    assert str(yaml_path) in result.output
    assert not (project / "public" / "1").exists()
    assert list((project / "checksums").iterdir()) == []


def test_generate_control_characters(project):
    """制御文字がある場合は、ファイルを出力する前に、すべての場所を表示して終了する"""
    title = set_title(
        add_work(project, "1_bulletin"),
        'title: [{title: タイトル, lang: ja}, {title: "a\\x01b", lang: en}]',
    )
    nested = set_title(
        add_work(project, "2_bulletin"),
        "title: [{title: タイトル, lang: ja}]\n"
        'creator: [{creator_name: [{name: "\\e[31m著者", lang: ja}]}]\n'
        '"key\\x02": 値',
    )
    file = add_work(project, "3_bulletin") / "a\x03.txt"
    try:
        file.write_text("本文", encoding="utf-8")
    except OSError:
        pytest.skip("ファイル名に制御文字を使用できない環境")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "使用できない文字（制御文字など）が含まれています" in result.output
    assert f"{title}: title[1].title (U+0001)" in result.output
    assert f"{nested}: creator[0].creator_name[0].name (U+001B)" in result.output
    assert f"{nested}: key<U+0002> (U+0002)" in result.output
    assert "a<U+0003>.txt: ファイル名 (U+0003)" in result.output
    # 制御文字をそのままターミナルに出力しない
    assert not any(character in result.output for character in "\x01\x02\x03")
    assert "\x1b[31m著者" not in result.output
    assert not any((project / "public" / id).exists() for id in ["1", "2", "3"])
    assert list((project / "checksums").iterdir()) == []


@pytest.mark.parametrize("character", ["\\0", "\\x0b", "\\ud800", "\\uffff"])
def test_generate_invalid_xml_characters(project, character):
    set_title(
        add_work(project, "1_bulletin"),
        f'title: [{{title: "a{character}b", lang: ja}}]',
    )
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert "title[0].title (U+" in result.output


def test_generate_allowed_characters(project):
    """タブ、改行、絵文字などはエラーにしない"""
    title = "タブ\t改行\n絵文字😀𠮷 é"
    set_title(
        add_work(project, "1_bulletin"),
        'title: [{title: "タブ\\t改行\\n絵文字😀𠮷 é", lang: ja}]',
    )
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    root = ET.parse(project / "public" / "1" / "jpcoar20.xml").getroot()
    assert title in [element.text for element in root.iter()]


@pytest.mark.parametrize("encoding", ["cp932", "euc_jp", "utf-16"])
def test_generate_not_utf8(project, encoding):
    """メタデータの文字コードがUTF-8でない場合は、ファイルを出力する前にエラーを表示して終了する"""
    add_work(project, "1_bulletin")
    yaml_path = add_work(project, "2_bulletin") / "jpcoar20.yaml"
    yaml_path.write_text("title:\n- title: 紀要\n  lang: ja\n", encoding=encoding)
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "エラー: メタデータの文字コードがUTF-8ではありません。" in result.output
    assert str(yaml_path) in result.output
    assert not (project / "public" / "1").exists()


def test_generate_lists_all_entries_without_title(project):
    invalid = [
        set_title(add_work(project, name), "title: []")
        for name in ["1_bulletin", "3_bulletin"]
    ]
    valid = add_work(project, "2_bulletin") / "jpcoar20.yaml"
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert result.output.splitlines()[1:] == [str(path) for path in invalid]
    assert str(valid) not in result.output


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


WARNING = "の名前が0で始まっています。登録番号は0で始めないことをお勧めします。"


@pytest.mark.parametrize("dir_name", ["01_bulletin", "0_bulletin", "007_bulletin"])
def test_generate_warns_leading_zero_dir(project, dir_name, caplog):
    """名前が0で始まるフォルダがあれば警告を表示し、出力は続ける"""
    add_work(project, dir_name)
    add_work(project, "2_bulletin")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert f"フォルダ {dir_name} {WARNING}" in caplog.messages
    # 警告は0で始まるフォルダのみ
    assert caplog.text.count(WARNING) == 1
    assert "構築処理が完了しました" in result.output
    entry_id = dir_name.split("_")[0]
    assert (project / "public" / entry_id / "jpcoar20.xml").is_file()


def test_generate_no_warning_without_leading_zero(project, caplog):
    """0で始まるフォルダがなければ警告を表示しない"""
    add_work(project, "1_bulletin")
    add_work(project, "10_bulletin")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert WARNING not in caplog.text


def test_warn_leading_zero_dirs_ignores_files(tmp_path, caplog):
    """0で始まる名前でもフォルダでなければ警告しない"""
    (tmp_path / "01_bulletin").mkdir()
    (tmp_path / "0_memo.txt").write_text("memo", encoding="utf-8")
    warn_leading_zero_dirs(sorted(tmp_path.iterdir()))
    assert caplog.record_tuples == [
        ("togura.cli", logging.WARNING, f"フォルダ 01_bulletin {WARNING}")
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
        "エラー: 設定ファイル config.yaml がありません。togura setup コマンドを実行してください。"
        in result.output
    )
    assert not (project / "public" / "1").exists()


def test_generate_without_work_dir(project):
    """work フォルダがなければ、エラーを表示して終了する"""
    shutil.rmtree(project / "work")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert f"エラー: フォルダ {project / 'work'} がありません。" in result.output


def test_generate_symlinks(project):
    """資料のフォルダにシンボリックリンクがあれば、出力の前にすべてのリンクを表示して終了する"""
    secret = project / "secret.txt"
    secret.write_text("非公開", encoding="utf-8")
    first = add_work(project, "1_bulletin")
    (first / "paper.txt").symlink_to(secret)
    # フォルダ、リンク先のないリンク、相対パスのリンクも対象とする
    (first / "folder").symlink_to(project, target_is_directory=True)
    (first / "broken.txt").symlink_to("missing.txt")
    collection_dir = project / "work" / "_kiyo"
    collection_dir.mkdir()
    second = add_work(project, "_kiyo/2_bulletin")
    (second / "jpcoar20.yaml").unlink()
    (second / "jpcoar20.yaml").symlink_to("../../1_bulletin/jpcoar20.yaml")

    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "資料のフォルダにシンボリックリンクがあります" in result.output
    for link, target in [
        (first / "paper.txt", secret),
        (first / "folder", project),
        (first / "broken.txt", "missing.txt"),
        (second / "jpcoar20.yaml", "../../1_bulletin/jpcoar20.yaml"),
    ]:
        assert f"{link} → {target}" in result.output
    assert not (project / "public" / "1").exists()
    assert not (project / "public" / "2").exists()
    assert list((project / "checksums").iterdir()) == []


def test_generate_allows_hidden_symlink_and_linked_folder(project, tmp_path):
    """コピーされない隠しファイルのリンクと、資料のフォルダ自体のリンクはエラーにしない"""
    work = add_work(project, "1_bulletin")
    # Emacsが編集中に作成するロックファイル
    (work / ".#jpcoar20.yaml").symlink_to("user@host.1234")
    shutil.move(work, tmp_path / "storage")
    work.symlink_to(tmp_path / "storage", target_is_directory=True)
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert (project / "public" / "1" / "jpcoar20.xml").is_file()
    assert not (project / "public" / "1" / "data" / ".#jpcoar20.yaml").is_symlink()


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


def test_generate_lists_all_folder_errors(project):
    """フォルダの問題は、種類が異なる場合もすべて表示する"""
    for name in ["1_a", "1_b", "2_a", "2_b", "abc", "3x_a"]:
        add_work(project, name)
    (project / "work" / "memo.txt").write_text("memo", encoding="utf-8")
    for name in ["_kiyo", "_report"]:
        (project / "work" / name).mkdir()
        (project / "work" / name / "collection.yaml").write_text("x", encoding="utf-8")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert result.output.count("エラー: ") == 7
    for message in [
        "ファイル memo.txt があります",
        "登録番号 1 が重複しています",
        "登録番号 2 が重複しています",
        "フォルダ abc の名前の書式が正しくありません",
        "登録番号 3x の書式が正しくありません",
        str(project / "work" / "1_b"),
        str(project / "work" / "_kiyo" / "collection.yaml"),
        str(project / "work" / "_report" / "collection.yaml"),
    ]:
        assert message in result.output


def test_generate_lists_all_metadata_file_errors(project):
    """読み込めないメタデータは、問題の種類が異なる場合もすべて表示する"""
    add_work(project, "1_valid")
    contents = {
        "2_yaml": b"title: [\n",
        "3_yaml": b"title: {\n",
        "4_empty": b"",
        "5_encoding": "title: 紀要".encode("cp932"),
        "6_title": b"title: []\n",
        "7_character": b'title: [{title: "a\\x01"}]\n',
    }
    for name, content in contents.items():
        (add_work(project, name) / "jpcoar20.yaml").write_bytes(content)
    (project / "work" / "8_missing").mkdir()
    add_work(project, "9_valid")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert result.output.count("エラー: ") == 7
    for name in contents:
        assert str(project / "work" / name / "jpcoar20.yaml") in result.output
    assert "8_missing に jpcoar20.yaml がありません" in result.output
    assert "_valid" not in result.output
    assert not (project / "public" / "1").exists()


def test_generate_lists_all_output_errors(project):
    """出力できない資料は、残りの資料の処理を続けて、すべて表示する"""
    yaml = YAML()
    changes = {
        "1_type": {"type": None},
        "3_abstract": {
            "description": [
                {
                    "description": "あ" * 4001,
                    "lang": "ja",
                    "description_type": "Abstract",
                }
            ]
        },
        "4_creator": {"creator": "著者"},
    }
    add_work(project, "2_valid")
    for name, change in changes.items():
        path = add_work(project, name) / "jpcoar20.yaml"
        entry = yaml.load(path.read_text(encoding="utf-8")) | change
        if name == "1_type":
            del entry["type"]
        with open(path, "w", encoding="utf-8") as f:
            yaml.dump(entry, f)
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "'type'にエラーがあります" in result.output
    assert "抄録（ja）が4001文字あります" in result.output
    # メタデータの構造が正しくない場合は、例外の内容も表示する
    assert "書式が正しくない可能性があります（AttributeError: " in result.output
    for name in changes:
        assert str(project / "work" / name / "jpcoar20.yaml") in result.output
    assert "3件の資料のメタデータに誤りがある" in result.output
    assert "2_valid" not in result.output
    assert not (project / "public" / "index.html").exists()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# チェックサムの記録と確認


def checksums_of(project, entry_id):
    """記録したファイル名とチェックサムの辞書"""
    records = fixity.read_checksums(project / "checksums" / f"{entry_id}.sha256")
    return {name: record.sha256 for name, record in records.items()}


def replace_file(path, data: bytes):
    """ファイルを置き換える。更新日時が確実に変わるよう、1秒進める"""
    mtime_ns = path.stat().st_mtime_ns if path.exists() else 0
    path.write_bytes(data)
    os.utime(path, ns=(mtime_ns + 10**9, mtime_ns + 10**9))


def corrupt_file(path, data: bytes):
    """更新日時を変えずに、ファイルの内容を変える（ディスクの破損などを再現する）"""
    mtime_ns = path.stat().st_mtime_ns
    path.write_bytes(data)
    os.utime(path, ns=(mtime_ns, mtime_ns))


def test_generate_records_checksums(project):
    work = add_work(project, "1_bulletin")
    (work / "fulltext.pdf").write_bytes(b"%PDF")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert "1件のファイルのチェックサムを新しく記録しました" in result.output
    # メタデータのファイル jpcoar20.yaml は記録しない。更新日時も記録する
    records = fixity.read_checksums(project / "checksums" / "1.sha256")
    assert records == {
        "fulltext.pdf": fixity.FileRecord(
            sha256(b"%PDF"), (work / "fulltext.pdf").stat().st_mtime_ns
        )
    }

    # 変更がなければ、再度実行しても成功し、記録は変わらない
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert "新しく記録しました" not in result.output
    assert fixity.read_checksums(project / "checksums" / "1.sha256") == records


def test_generate_records_added_file(project):
    work = add_work(project, "1_bulletin")
    (work / "fulltext.pdf").write_bytes(b"%PDF")
    assert runner.invoke(app, ["generate"]).exit_code == 0
    (work / "data.csv").write_bytes(b"a,b")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert checksums_of(project, "1") == {
        "data.csv": sha256(b"a,b"),
        "fulltext.pdf": sha256(b"%PDF"),
    }


def test_generate_creates_checksums_dir_for_existing_project(project):
    """checksums フォルダのない、以前のバージョンで作成したToguraのフォルダでも動作する"""
    (project / "checksums").rmdir()
    work = add_work(project, "1_bulletin")
    (work / "fulltext.pdf").write_bytes(b"%PDF")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert checksums_of(project, "1") == {"fulltext.pdf": sha256(b"%PDF")}


def test_generate_accepts_replaced_file(project):
    """内容と更新日時が変わったファイルは、意図して置き換えたものとみなし、記録を更新する"""
    work = add_work(project, "1_bulletin")
    (work / "fulltext.pdf").write_bytes(b"%PDF v1")
    assert runner.invoke(app, ["generate"]).exit_code == 0
    replace_file(work / "fulltext.pdf", b"%PDF v2")

    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert (
        "資料 1_bulletin のファイル fulltext.pdf が置き換えられたため、チェックサムの記録を更新しました"
        in result.output
    )
    assert checksums_of(project, "1") == {"fulltext.pdf": sha256(b"%PDF v2")}
    assert (project / "public" / "1" / "data" / "fulltext.pdf").read_bytes() == (
        b"%PDF v2"
    )


def test_generate_updates_mtime_of_unchanged_file(project):
    """内容が同じで更新日時のみ変わったファイルは、メッセージを表示せず、更新日時の記録のみ更新する"""
    work = add_work(project, "1_bulletin")
    path = work / "fulltext.pdf"
    path.write_bytes(b"%PDF")
    assert runner.invoke(app, ["generate"]).exit_code == 0
    replace_file(path, b"%PDF")

    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert "チェックサム" not in result.output
    records = fixity.read_checksums(project / "checksums" / "1.sha256")
    assert records["fulltext.pdf"].mtime_ns == path.stat().st_mtime_ns

    # 更新日時の記録を更新したので、その後の破損も検出できる
    corrupt_file(path, b"%PDX")
    assert runner.invoke(app, ["generate"]).exit_code == 1


@pytest.mark.parametrize("problem", ["corrupted", "missing", "no_mtime"])
def test_generate_stops_on_corrupted_or_missing_file(project, problem):
    work = add_work(project, "1_bulletin")
    (work / "fulltext.pdf").write_bytes(b"%PDF original")
    assert runner.invoke(app, ["generate"]).exit_code == 0
    shutil.rmtree(project / "public" / "1")
    checksums_file = project / "checksums" / "1.sha256"

    if problem == "corrupted":
        corrupt_file(work / "fulltext.pdf", b"%PDF corrupted")
        message = "ファイル fulltext.pdf の内容が、記録したチェックサムと一致しません。ファイルの更新日時は変わっていません"
    elif problem == "missing":
        (work / "fulltext.pdf").unlink()
        message = "ファイル fulltext.pdf が見つかりません"
    else:
        # 更新日時を記録していない場合は、置き換えたかどうか判断できないため、エラーとする
        checksums_file.write_text(
            f"{sha256(b'%PDF original')}  fulltext.pdf\n", encoding="utf-8"
        )
        replace_file(work / "fulltext.pdf", b"%PDF v2")
        message = "ファイル fulltext.pdf の内容が、記録したチェックサムと一致しません"
    (work / "new.pdf").write_bytes(b"new")
    recorded = checksums_file.read_text(encoding="utf-8")

    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert message in result.output
    assert "togura generate --accept-changes 1" in result.output
    # 記録は変更せず、公開用のファイルも出力しない
    assert checksums_file.read_text(encoding="utf-8") == recorded
    assert not (project / "public" / "1").exists()


def test_generate_stops_before_output_when_any_entry_has_problems(project):
    """問題のある資料が1件でもあれば、ほかの資料のファイルも出力しない"""
    work1 = add_work(project, "1_bulletin")
    (work1 / "fulltext.pdf").write_bytes(b"%PDF original")
    assert runner.invoke(app, ["generate"]).exit_code == 0
    corrupt_file(work1 / "fulltext.pdf", b"%PDF corrupted")
    work2 = add_work(project, "2_bulletin")
    (work2 / "fulltext.pdf").write_bytes(b"%PDF 2")

    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert not (project / "public" / "2").exists()
    assert checksums_of(project, "2") == {}


def test_generate_accept_changes(project):
    work1 = add_work(project, "1_bulletin")
    (work1 / "fulltext.pdf").write_bytes(b"%PDF 1")
    (work1 / "old.pdf").write_bytes(b"old")
    work2 = add_work(project, "2_bulletin")
    (work2 / "fulltext.pdf").write_bytes(b"%PDF 2")
    assert runner.invoke(app, ["generate"]).exit_code == 0

    (work1 / "old.pdf").unlink()
    corrupt_file(work2 / "fulltext.pdf", b"%PDF 2 fixed")

    result = runner.invoke(
        app, ["generate", "--accept-changes", "1", "--accept-changes", "2"]
    )
    assert result.exit_code == 0, result.output
    assert "資料 1_bulletin のチェックサムの記録を更新しました" in result.output
    assert "資料 2_bulletin のチェックサムの記録を更新しました" in result.output
    assert checksums_of(project, "1") == {"fulltext.pdf": sha256(b"%PDF 1")}
    assert checksums_of(project, "2") == {"fulltext.pdf": sha256(b"%PDF 2 fixed")}

    # 記録を更新したあとは、--accept-changes なしで成功する
    assert runner.invoke(app, ["generate"]).exit_code == 0


def test_generate_accept_changes_only_for_specified_entry(project):
    work1 = add_work(project, "1_bulletin")
    (work1 / "fulltext.pdf").write_bytes(b"%PDF 1")
    work2 = add_work(project, "2_bulletin")
    (work2 / "fulltext.pdf").write_bytes(b"%PDF 2")
    assert runner.invoke(app, ["generate"]).exit_code == 0
    corrupt_file(work1 / "fulltext.pdf", b"%PDF 1 corrupted")
    corrupt_file(work2 / "fulltext.pdf", b"%PDF 2 corrupted")

    result = runner.invoke(app, ["generate", "--accept-changes", "1"])
    assert result.exit_code == 1
    assert "資料 2_bulletin のファイル fulltext.pdf" in result.output
    assert "資料 1_bulletin" not in result.output
    assert checksums_of(project, "1") == {"fulltext.pdf": sha256(b"%PDF 1")}


def test_generate_accept_changes_unknown_entry(project):
    add_work(project, "1_bulletin")
    result = runner.invoke(app, ["generate", "--accept-changes", "999"])
    assert result.exit_code == 1
    assert "登録番号 999 の資料が work フォルダにありません" in result.output


def test_generate_invalid_checksums_file(project):
    add_work(project, "1_bulletin")
    (project / "checksums" / "1.sha256").write_text("broken\n", encoding="utf-8")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 1
    assert "1.sha256 の 1 行目の書式が正しくありません" in result.output


# 公開用のフォルダに出力したファイルの確認


def test_generate_stops_when_copy_is_corrupted(project, monkeypatch):
    """公開用のフォルダにコピーしたファイルが元のファイルと一致しなければ、エラーで終了する"""
    from togura import cli

    work = add_work(project, "1_bulletin")
    (work / "fulltext.pdf").write_bytes(b"%PDF original")
    original = cli.generate_entry_files

    def generate_and_corrupt(path, entry, output_dir, *args):
        original(path, entry, output_dir, *args)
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


def test_generate_warns_leftover_data_file(project, caplog):
    """work フォルダから削除したファイルが公開用のフォルダに残っていれば、警告を表示し、ファイルは削除しない"""
    work = add_work(project, "1_bulletin")
    (work / "fulltext.pdf").write_bytes(b"%PDF")
    (work / "old.pdf").write_bytes(b"old")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert "公開用のフォルダに" not in caplog.text

    # ファイルの削除は、チェックサムの記録を更新して受け入れる必要がある
    (work / "old.pdf").unlink()
    result = runner.invoke(app, ["generate", "--accept-changes", "1"])
    assert result.exit_code == 0, result.output
    assert (
        "公開用のフォルダに、work フォルダにないファイル public/1/data/old.pdf があります"
        in caplog.text
    )
    assert (project / "public" / "1" / "data" / "old.pdf").is_file()
    assert "構築処理が完了しました" in result.output


def test_generate_warns_existing_robots_txt(project, caplog):
    """自分で作成した robots.txt がある場合は、上書きせずに警告を表示する"""
    add_work(project, "1_bulletin")
    robots = project / "public" / "robots.txt"
    robots.write_text("User-agent: *\n", encoding="utf-8")
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert "public/robots.txt はToguraが作成したものではないため" in caplog.text
    assert robots.read_text(encoding="utf-8") == "User-agent: *\n"


def test_generate_warns_leftover_entry_dir(project, caplog):
    """work フォルダにない資料のフォルダが公開用のフォルダに残っていれば、警告を表示し、フォルダは削除しない"""
    add_work(project, "1_bulletin")
    work2 = add_work(project, "2_withdrawn")
    assert runner.invoke(app, ["generate"]).exit_code == 0
    shutil.move(work2, project / "archive" / work2.name)

    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert (
        "公開用のフォルダに、work フォルダにない資料のフォルダ public/2 があります"
        in caplog.text
    )
    assert "public/1 " not in caplog.text
    assert (project / "public" / "2").is_dir()
