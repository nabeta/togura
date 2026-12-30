"""setup コマンドのテスト"""

from pathlib import Path
from unittest.mock import patch

from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura.cli import app

runner = CliRunner()

DEFAULT_CONFIG = {
    "organization": "鳥座大学",
    "site_name": "鳥座大学機関リポジトリ",
    "base_url": "https://togura.example.jp",
    "email": "",
    "openalex_api_key": "",
    "cinii_api_key": "",
    "jalc_site_id": "SI/togura.dummy",
    "logo_filename": "logo.png",
    "mirador_url": "",
    "publish_destination": "",
}


def run_setup(lines=("",) * 7, api_keys=("", ""), args=()):
    """setup を実行する。api_keys はOpenAlexとCiNii ResearchのAPIキー（画面に表示しない入力）"""
    with patch("togura.cli.pwinput.pwinput", side_effect=list(api_keys)) as pwinput:
        result = runner.invoke(app, ["setup", *args], input="\n".join(lines) + "\n")
    assert result.exit_code == 0, result.output
    assert pwinput.call_count == 2
    return result


def load_config(path: Path):
    with open(path, encoding="utf-8") as f:
        return YAML(typ="safe").load(f)


def assert_project_files(dest: Path):
    for name in ["archive", "public/.well-known", "trash", "work"]:
        assert (dest / name).is_dir()
    assert (dest / "schema" / "jpcoar.json").is_file()
    assert (dest / ".vscode" / "settings.json").is_file()
    assert (dest / "templates" / "index.j2").is_file()
    assert (
        dest / "samples" / "01_departmental_bulletin_paper_oa" / "jpcoar20.yaml"
    ).is_file()
    assert (dest / "templates" / "head_custom.html").read_text(encoding="utf-8") == (
        dest / "templates" / "bootstrap.html"
    ).read_text(encoding="utf-8")


def snapshot(dest: Path) -> dict:
    """フォルダの中のすべてのファイルの内容"""
    return {
        str(p.relative_to(dest)): p.read_bytes() for p in dest.rglob("*") if p.is_file()
    }


# --- フォルダとファイルの作成 ---


def test_setup_current_dir(tmp_path, monkeypatch):
    """フォルダを省略すると、現在のフォルダにフォルダとファイル、設定ファイルを作成する"""
    monkeypatch.chdir(tmp_path)
    result = run_setup()
    assert_project_files(tmp_path)
    assert load_config(tmp_path / "config.yaml") == DEFAULT_CONFIG
    assert "Toguraの初期設定が完了しました。" in result.output


def test_setup_dir(tmp_path, monkeypatch):
    """指定したフォルダに、フォルダとファイル、設定ファイルを作成する"""
    monkeypatch.chdir(tmp_path)
    run_setup(args=["repo"])
    assert_project_files(tmp_path / "repo")
    assert load_config(tmp_path / "repo" / "config.yaml") == DEFAULT_CONFIG
    assert not (tmp_path / "config.yaml").exists()


def test_setup_creates_head_custom_in_target_dir(tmp_path, monkeypatch):
    """現在のフォルダに head_custom.html があっても、指定したフォルダには作成する"""
    monkeypatch.chdir(tmp_path)
    run_setup()
    run_setup(args=["repo"])
    assert (tmp_path / "repo" / "templates" / "head_custom.html").is_file()


# --- 設定ファイル ---


def test_setup_custom_values(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run_setup(
        [
            " 例示大学 ",
            "",
            "https://repo.example.ac.jp",
            "repo@example.ac.jp",
            "SI/example",
            " https://cdn.example.jp/mirador.min.js ",
            " myserver:/var/www/html ",
        ],
        api_keys=(" secret ", " cinii-secret "),
    )
    assert load_config(tmp_path / "config.yaml") == {
        "organization": "例示大学",
        # 名称の初期値は組織名から作られる
        "site_name": "例示大学機関リポジトリ",
        "base_url": "https://repo.example.ac.jp",
        "email": "repo@example.ac.jp",
        "openalex_api_key": "secret",
        "cinii_api_key": "cinii-secret",
        "jalc_site_id": "SI/example",
        "logo_filename": "logo.png",
        "mirador_url": "https://cdn.example.jp/mirador.min.js",
        "publish_destination": "myserver:/var/www/html",
    }


# --- 冪等性 ---


def test_setup_is_idempotent(tmp_path, monkeypatch):
    """空欄のまま再実行しても、フォルダ・ファイル・設定ファイルは変わらない"""
    monkeypatch.chdir(tmp_path)
    run_setup(
        [
            "例示大学",
            "例示大学リポジトリ",
            "https://repo.example.ac.jp",
            "a@example.ac.jp",
            "SI/example",
            "https://cdn.example.jp/mirador.min.js",
            "myserver:/var/www/html",
        ],
        api_keys=("secret", "cinii-secret"),
    )
    before = snapshot(tmp_path)
    run_setup()
    assert snapshot(tmp_path) == before


def test_setup_uses_current_config_as_defaults(tmp_path, monkeypatch):
    """設定済みの値を初期値として表示し、空欄なら設定済みの値を使用する"""
    monkeypatch.chdir(tmp_path)
    run_setup(
        [
            "例示大学",
            "例示大学リポジトリ",
            "https://repo.example.ac.jp",
            "a@example.ac.jp",
            "SI/example",
            "https://cdn.example.jp/mirador.min.js",
            "myserver:/var/www/html",
        ],
        api_keys=("secret", "cinii-secret"),
    )
    # 組織名とメールアドレスのみ変更する
    result = run_setup(["鳥座大学", "", "", "b@example.ac.jp", "", "", ""])
    config = load_config(tmp_path / "config.yaml")
    assert config["organization"] == "鳥座大学"
    # 設定済みの名称は組織名から作り直さない
    assert config["site_name"] == "例示大学リポジトリ"
    assert config["base_url"] == "https://repo.example.ac.jp"
    assert config["email"] == "b@example.ac.jp"
    assert config["openalex_api_key"] == "secret"
    assert config["cinii_api_key"] == "cinii-secret"
    assert config["jalc_site_id"] == "SI/example"
    assert config["mirador_url"] == "https://cdn.example.jp/mirador.min.js"
    assert config["publish_destination"] == "myserver:/var/www/html"
    assert "初期値: 例示大学リポジトリ" in result.output
    assert "初期値: https://repo.example.ac.jp" in result.output


def test_setup_does_not_show_api_keys(tmp_path, monkeypatch):
    """設定済みのAPIキーは画面に表示しない"""
    monkeypatch.chdir(tmp_path)
    run_setup(api_keys=("secret", "cinii-secret"))
    with patch("togura.cli.pwinput.pwinput", side_effect=["", ""]) as pwinput:
        result = runner.invoke(app, ["setup"], input="\n" * 7)
    prompts = " ".join(call.args[0] for call in pwinput.call_args_list)
    assert "設定済み" in prompts
    assert "secret" not in prompts
    assert "secret" not in result.output


def test_setup_does_not_show_destination_password(tmp_path, monkeypatch):
    """アップロード先にパスワードが含まれている可能性がある場合は、画面に表示しない"""
    monkeypatch.chdir(tmp_path)
    for destination in [
        ":sftp,host=www.example.jp,pass=himitsu:/html",
        "sftp://togura:himitsu@www.example.jp/html",
    ]:
        run_setup(["", "", "", "", "", "", destination])
        result = run_setup()
        assert "himitsu" not in result.output
        config = load_config(tmp_path / "config.yaml")
        assert config["publish_destination"] == destination


def test_setup_keeps_other_config(tmp_path, monkeypatch):
    """質問していない設定（logo_filename など）と、編集したファイルは変更しない"""
    monkeypatch.chdir(tmp_path)
    run_setup()
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        config_path.read_text(encoding="utf-8").replace("logo.png", "my_logo.svg")
        + "custom_key: value\n",
        encoding="utf-8",
    )
    for path, text in [
        (tmp_path / "templates" / "index.j2", "カスタムのトップページ"),
        (tmp_path / "templates" / "head_custom.html", "カスタムのヘッダー"),
        (
            tmp_path
            / "samples"
            / "01_departmental_bulletin_paper_oa"
            / "jpcoar20.yaml",
            "title: 編集済み\n",
        ),
    ]:
        path.write_text(text, encoding="utf-8")

    run_setup()

    config = load_config(config_path)
    assert config["logo_filename"] == "my_logo.svg"
    assert config["custom_key"] == "value"
    assert (tmp_path / "templates" / "index.j2").read_text(encoding="utf-8") == (
        "カスタムのトップページ"
    )
    assert (tmp_path / "templates" / "head_custom.html").read_text(
        encoding="utf-8"
    ) == "カスタムのヘッダー"
    assert (
        tmp_path / "samples" / "01_departmental_bulletin_paper_oa" / "jpcoar20.yaml"
    ).read_text(encoding="utf-8") == "title: 編集済み\n"


def test_setup_restores_missing_files(tmp_path, monkeypatch):
    """削除したファイルは、再実行で作成し直す"""
    monkeypatch.chdir(tmp_path)
    run_setup()
    (tmp_path / "templates" / "show.j2").unlink()
    (tmp_path / "schema" / "jpcoar.json").unlink()
    run_setup()
    assert (tmp_path / "templates" / "show.j2").is_file()
    assert (tmp_path / "schema" / "jpcoar.json").is_file()


def test_init_command_is_removed():
    """init コマンドは setup コマンドに統合した"""
    result = runner.invoke(app, ["init"])
    assert result.exit_code == 2


# --- --skip-config ---


def test_setup_skip_config(tmp_path, monkeypatch):
    """--skip-config では、質問をせずフォルダとファイルのみを作成する"""
    monkeypatch.chdir(tmp_path)
    with patch("togura.cli.pwinput.pwinput") as pwinput:
        result = runner.invoke(app, ["setup", "--skip-config"])
    assert result.exit_code == 0, result.output
    assert_project_files(tmp_path)
    assert not (tmp_path / "config.yaml").exists()
    assert pwinput.call_count == 0
    assert "入力してください" not in result.output
    assert "Toguraのフォルダを作成しました" in result.output


def test_setup_skip_config_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["setup", "repo", "--skip-config"])
    assert result.exit_code == 0, result.output
    assert_project_files(tmp_path / "repo")
    assert not (tmp_path / "repo" / "config.yaml").exists()


def test_setup_skip_config_keeps_existing_config(tmp_path, monkeypatch):
    """--skip-config では、設定済みの設定ファイルを変更しない"""
    monkeypatch.chdir(tmp_path)
    run_setup(["例示大学", "", "", "", "", "", ""], api_keys=("secret", ""))
    before = snapshot(tmp_path)
    result = runner.invoke(app, ["setup", "--skip-config"])
    assert result.exit_code == 0, result.output
    assert snapshot(tmp_path) == before


# --- --update-templates ---


def test_setup_update_templates(tmp_path, monkeypatch):
    """内容の異なるテンプレートのみを、バックアップしてから更新する"""
    monkeypatch.chdir(tmp_path)
    run_setup()
    before = snapshot(tmp_path)
    templates = tmp_path / "templates"
    edited = {
        "index.j2": b"old index",
        "style.css": b"old style",
        # 画像ファイルとパッケージにないファイルは更新しない
        "images/logo.png": b"my logo",
        "head_custom.html": b"my head",
        "my_template.j2": b"mine",
    }
    for name, content in edited.items():
        (templates / name).write_bytes(content)
    (templates / "show.j2").unlink()

    with patch("builtins.input", side_effect=AssertionError):
        result = runner.invoke(app, ["setup", "--update-templates"])
    assert result.exit_code == 0, result.output
    assert "2件のテンプレートを更新しました" in result.output

    [backup_dir] = (tmp_path / "templates_backup").iterdir()
    assert snapshot(backup_dir) == {
        "index.j2": b"old index",
        "style.css": b"old style",
    }
    after = snapshot(tmp_path)
    expected = before | {
        f"templates/{name}": edited[name]
        for name in ["images/logo.png", "head_custom.html", "my_template.j2"]
    }
    assert {
        name: content
        for name, content in after.items()
        if not name.startswith("templates_backup/")
    } == expected


def test_setup_update_templates_up_to_date(tmp_path, monkeypatch):
    """すべて最新の場合は、バックアップを作成しない"""
    monkeypatch.chdir(tmp_path)
    runner.invoke(app, ["setup", "repo", "--skip-config"])
    before = snapshot(tmp_path)
    result = runner.invoke(app, ["setup", "repo", "--update-templates"])
    assert result.exit_code == 0, result.output
    assert "テンプレートはすべて最新です" in result.output
    assert snapshot(tmp_path) == before
    assert not (tmp_path / "repo" / "templates_backup").exists()


def test_setup_does_not_update_templates_by_default(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runner.invoke(app, ["setup", "--skip-config"])
    index = tmp_path / "templates" / "index.j2"
    index.write_text("edited", encoding="utf-8")
    result = runner.invoke(app, ["setup", "--skip-config"])
    assert result.exit_code == 0, result.output
    assert index.read_text(encoding="utf-8") == "edited"


# --- --update-schema ---


def test_setup_update_schema(tmp_path, monkeypatch):
    """古い定義ファイルをバックアップして更新し、ほかのファイルは変更しない"""
    monkeypatch.chdir(tmp_path)
    run_setup()
    schema = tmp_path / "schema" / "jpcoar.json"
    (tmp_path / "schema" / "article.xsd").write_bytes(b"xsd")
    (tmp_path / "templates" / "index.j2").write_bytes(b"my index")
    before = snapshot(tmp_path)

    # 繰り返し更新しても、以前のバックアップを上書きしない
    for content in [b"old1", b"old2"]:
        schema.write_bytes(content)
        with patch("builtins.input", side_effect=AssertionError):
            result = runner.invoke(app, ["setup", "--update-schema"])
        assert result.exit_code == 0, result.output
        assert "定義ファイル（schema/jpcoar.json）を更新しました" in result.output

    backups = sorted((tmp_path / "schema_backup").glob("*/jpcoar.json"))
    assert [p.read_bytes() for p in backups] == [b"old1", b"old2"]
    assert {
        name: content
        for name, content in snapshot(tmp_path).items()
        if not name.startswith("schema_backup/")
    } == before


def test_setup_update_schema_up_to_date(tmp_path, monkeypatch):
    """最新の場合は、バックアップを作成しない"""
    monkeypatch.chdir(tmp_path)
    runner.invoke(app, ["setup", "repo", "--skip-config"])
    before = snapshot(tmp_path)
    result = runner.invoke(app, ["setup", "repo", "--update-schema"])
    assert result.exit_code == 0, result.output
    assert "定義ファイルは最新です" in result.output
    assert snapshot(tmp_path) == before
    assert not (tmp_path / "repo" / "schema_backup").exists()


def test_setup_update_templates_and_schema(tmp_path, monkeypatch):
    """テンプレートと定義ファイルを同時に更新できる"""
    monkeypatch.chdir(tmp_path)
    runner.invoke(app, ["setup", "--skip-config"])
    before = snapshot(tmp_path)
    (tmp_path / "templates" / "index.j2").write_bytes(b"old")
    (tmp_path / "schema" / "jpcoar.json").write_bytes(b"old")
    result = runner.invoke(app, ["setup", "--update-templates", "--update-schema"])
    assert result.exit_code == 0, result.output
    after = snapshot(tmp_path)
    assert {name: after[name] for name in before} == before
    assert (tmp_path / "templates_backup").is_dir()
    assert (tmp_path / "schema_backup").is_dir()


def test_setup_does_not_update_schema_by_default(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runner.invoke(app, ["setup", "--skip-config"])
    schema = tmp_path / "schema" / "jpcoar.json"
    schema.write_text("edited", encoding="utf-8")
    for option in ["--skip-config", "--update-templates"]:
        result = runner.invoke(app, ["setup", option])
        assert result.exit_code == 0, result.output
        assert schema.read_text(encoding="utf-8") == "edited"
