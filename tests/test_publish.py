"""togura publish コマンドのテスト"""

import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura.cli import app

runner = CliRunner()
RCLONE = "/usr/bin/rclone"
DESTINATION = "myserver:/var/www/html"
CONNECTION_STRINGS = [
    ":sftp,host=www.example.jp,user=togura,pass=himitsu:/var/www/html",
    ":webdav,url='https://www.example.jp/dav',pass=himitsu:html",
    "myserver,pass=himitsu,key_file=/home/togura/key:/var/www/html",
    "myserver,pass=himitsu,ssh='a\nb':/var/www/html",
]
SAMPLE_YAML = (
    Path(__file__).resolve().parent.parent
    / "src/togura/samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text(
        f"publish_destination: {DESTINATION}\n", encoding="utf-8"
    )
    (tmp_path / "work").mkdir()
    (tmp_path / "public").mkdir()
    (tmp_path / "public" / "index.html").write_text("", encoding="utf-8")
    return tmp_path


def publish(*args, rclone: str | None = RCLONE, returncode=0):
    """rcloneを実行せずに publish を実行し、結果とrcloneの引数を返す

    rcloneが呼び出されなかった場合、引数はNoneとする
    """
    with (
        patch("togura.cli.shutil.which", return_value=rclone),
        patch(
            "togura.cli.subprocess.run",
            return_value=subprocess.CompletedProcess([], returncode),
        ) as run,
    ):
        result = runner.invoke(app, ["publish", *args])
    return result, run.call_args.args[0] if run.called else None


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ([], ["copy", "--exclude", ".DS_Store", "--verbose"]),
        (
            ["--delete"],
            ["sync", "--filter", "- .DS_Store", "--filter", "- .htaccess", "--verbose"],
        ),
        (["--dry-run"], ["copy", "--exclude", ".DS_Store", "--dry-run", "--verbose"]),
        (
            ["--delete", "--dry-run"],
            [
                "sync",
                "--filter",
                "- .DS_Store",
                "--filter",
                "- .htaccess",
                "--dry-run",
                "--verbose",
            ],
        ),
    ],
)
def test_publish_command(project, args, expected):
    """--delete を指定した場合のみ、アップロード先のファイルを削除する sync を使用する"""
    result, command = publish(*args)
    assert result.exit_code == 0, result.output
    assert command == [RCLONE, *expected, "--", str(project / "public"), DESTINATION]
    message = "変更していません" if "--dry-run" in args else "完了しました"
    assert message in result.output


def test_publish_delete_uploads_local_htaccess(project):
    """public フォルダにある .htaccess は、--delete を指定した場合もアップロードする"""
    (project / "public" / ".htaccess").write_text("", encoding="utf-8")
    (project / "public" / "a[1]").mkdir()
    (project / "public" / "a[1]" / ".htaccess").write_text("", encoding="utf-8")
    result, command = publish("--delete")
    assert result.exit_code == 0, result.output
    assert command is not None
    filters = [command[i + 1] for i, value in enumerate(command) if value == "--filter"]
    # 先に一致した条件が優先されるため、.htaccess の除外は最後に指定する
    assert filters == [
        "- .DS_Store",
        "+ /.htaccess",
        r"+ /a\[1\]/.htaccess",
        "- .htaccess",
    ]


@pytest.mark.parametrize(
    "destination",
    [
        "other:/srv/www",
        "/mnt/webserver/html",
        "/mnt/a,b:c/html",
        *CONNECTION_STRINGS,
    ],
)
def test_publish_destination_option(project, destination):
    """--destination は設定ファイルの値よりも優先する"""
    result, command = publish("--destination", destination)
    assert result.exit_code == 0, result.output
    assert command is not None
    assert command[-1] == destination
    assert "himitsu" not in result.output


@pytest.mark.parametrize("destination", CONNECTION_STRINGS)
def test_publish_connection_string_in_config(project, destination):
    """設定ファイルの接続文字列は、値を表示せずにエラーにする"""
    with open(project / "config.yaml", "w", encoding="utf-8") as f:
        YAML().dump({"publish_destination": destination}, f)
    result, command = publish()
    assert result.exit_code == 1
    assert "接続文字列" in result.output
    assert "himitsu" not in result.output
    assert command is None


def add_embargoed_entry(project, available, access_rights="embargoed access"):
    work = project / "work" / "_collection" / "1_article"
    work.mkdir(parents=True)
    shutil.copy(SAMPLE_YAML, work / "jpcoar20.yaml")
    yaml = YAML()
    entry = yaml.load((work / "jpcoar20.yaml").read_text(encoding="utf-8"))
    entry["access_rights"] = access_rights
    entry["date"] = [{"date_type": "Available", "date": available.isoformat()}]
    with open(work / "jpcoar20.yaml", "w", encoding="utf-8") as f:
        yaml.dump(entry, f)
    (project / "public" / "1" / "data").mkdir(parents=True)


@pytest.mark.parametrize("access_rights", ["embargoed access", "restricted access"])
@pytest.mark.parametrize("args", [[], ["--delete"], ["--dry-run"]])
def test_publish_embargoed_file(project, args, access_rights):
    """エンバーゴ期間中の資料のファイルが残っていれば、アップロードしない"""
    add_embargoed_entry(project, date.today() + timedelta(days=2), access_rights)
    (project / "public/1/data/secret.pdf").write_bytes(b"secret")
    result, command = publish(*args)
    assert result.exit_code == 1
    assert "public/1/data/secret.pdf" in result.output
    assert command is None


def test_publish_restricted_file_after_available_date(project):
    """restricted access の資料のファイルは、利用可能日を過ぎていてもアップロードしない"""
    add_embargoed_entry(project, date.today() - timedelta(days=2), "restricted access")
    (project / "public/1/data/secret.pdf").write_bytes(b"secret")
    result, command = publish()
    assert result.exit_code == 1
    assert "public/1/data/secret.pdf" in result.output
    assert command is None


def test_publish_embargoed_entry_without_file(project):
    """エンバーゴ期間中の資料でも、メタデータのみであればアップロードする"""
    add_embargoed_entry(project, date.today() + timedelta(days=2))
    result, command = publish()
    assert result.exit_code == 0, result.output
    assert command is not None


def test_publish_expired_embargo(project):
    add_embargoed_entry(project, date.today() - timedelta(days=2))
    (project / "public/1/data/article.pdf").write_bytes(b"article")
    result, command = publish()
    assert result.exit_code == 0, result.output
    assert command is not None


@pytest.mark.parametrize("args", [[], ["--delete"], ["--dry-run"]])
def test_publish_leftover_entry_dir(project, args):
    """work フォルダにない資料のフォルダが残っていれば、アップロードしない"""
    add_embargoed_entry(project, date.today() - timedelta(days=2))
    (project / "public" / "2").mkdir()
    (project / "public" / "30").mkdir()
    result, command = publish(*args)
    assert result.exit_code == 1
    assert result.output.splitlines()[-2:] == ["public/2", "public/30"]
    assert command is None


def test_publish_other_dirs(project):
    """資料以外のフォルダ（Toguraが出力するものと、独自に作成したもの）はエラーにしない"""
    for name in [".well-known", "images", "collections", "css"]:
        (project / "public" / name).mkdir()
    result, command = publish()
    assert result.exit_code == 0, result.output
    assert command is not None


def test_publish_without_work(project):
    (project / "work").rmdir()
    result, command = publish()
    assert result.exit_code == 1
    assert "work" in result.output
    assert command is None


@pytest.mark.parametrize(
    ("destination", "message"),
    [
        ("", "アップロード先が指定されていません"),
        ("https://togura.example.jp/", "URL"),
        ("sftp://togura:himitsu@www.example.jp/var/www/html", "URL"),
        ("myserver/var/www/html", "接続先の名前が含まれていません"),
        ("html/a:b", "接続先の名前が含まれていません"),
    ],
)
def test_publish_invalid_destination(project, destination, message):
    result, command = publish("--destination", destination)
    assert result.exit_code == 1
    assert message in result.output
    assert "himitsu" not in result.output
    assert command is None


def test_publish_without_destination(project):
    (project / "config.yaml").write_text("site_name: テスト\n", encoding="utf-8")
    result, command = publish()
    assert result.exit_code == 1
    assert "publish_destination" in result.output
    assert command is None


def test_publish_without_config(project):
    (project / "config.yaml").unlink()
    result, command = publish("--destination", DESTINATION)
    assert result.exit_code == 1
    assert "togura setup" in result.output
    assert command is None


def test_publish_without_output(project):
    """公開用のファイルがなければ、アップロード先を空にしないようエラーにする"""
    (project / "public" / "index.html").unlink()
    result, command = publish("--delete")
    assert result.exit_code == 1
    assert "togura generate" in result.output
    assert command is None


def test_publish_without_rclone(project):
    result, command = publish(rclone=None)
    assert result.exit_code == 1
    assert "rclone がインストールされていません" in result.output
    assert command is None


def test_publish_rclone_failure(project):
    result, _ = publish(returncode=3)
    assert result.exit_code == 1
    assert "終了コード: 3" in result.output
    assert "完了しました" not in result.output
