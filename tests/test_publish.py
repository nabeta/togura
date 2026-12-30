"""togura publish コマンドのテスト"""

import subprocess
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from togura.cli import app

runner = CliRunner()
RCLONE = "/usr/bin/rclone"
DESTINATION = "myserver:/var/www/html"


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text(
        f"publish_destination: {DESTINATION}\n", encoding="utf-8"
    )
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
        (["--delete"], ["sync", "--exclude", ".DS_Store", "--verbose"]),
        (["--dry-run"], ["copy", "--exclude", ".DS_Store", "--dry-run", "--verbose"]),
        (
            ["--delete", "--dry-run"],
            ["sync", "--exclude", ".DS_Store", "--dry-run", "--verbose"],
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


@pytest.mark.parametrize(
    "destination",
    [
        "other:/srv/www",
        "/mnt/webserver/html",
        ":sftp,host=www.example.jp,user=togura:/var/www/html",
        ":webdav,url='https://www.example.jp/dav':html",
    ],
)
def test_publish_destination_option(project, destination):
    """--destination は設定ファイルの値よりも優先する"""
    result, command = publish("--destination", destination)
    assert result.exit_code == 0, result.output
    assert command is not None
    assert command[-1] == destination


@pytest.mark.parametrize(
    ("destination", "message"),
    [
        ("", "アップロード先が指定されていません"),
        ("https://togura.example.jp/", "URL"),
        ("sftp://togura@www.example.jp/var/www/html", "URL"),
        ("myserver/var/www/html", "接続先の名前が含まれていません"),
    ],
)
def test_publish_invalid_destination(project, destination, message):
    result, command = publish("--destination", destination)
    assert result.exit_code == 1
    assert message in result.output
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
