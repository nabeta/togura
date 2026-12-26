"""進捗状況の表示（src/togura/progress.py）のテスト"""

import io
import logging
import re
import sys

import pytest
import typer
from rich.console import Console
from typer.testing import CliRunner

from togura.cli import app
from togura.progress import ProgressDisplay


class Terminal(io.TextIOWrapper):
    def __init__(self):
        super().__init__(io.BytesIO(), encoding="utf-8", write_through=True)

    def isatty(self):
        return True


@pytest.fixture
def use_terminal(monkeypatch):
    """標準エラー出力を端末の代わりにし、basicConfig() と同じログのハンドラを追加する関数

    pytestがテストの開始時に sys.stderr を置き換えるため、テストの中で呼び出す
    """
    handlers = []

    def use():
        stream = Terminal()
        monkeypatch.setattr(sys, "stderr", stream)
        monkeypatch.setenv("TERM", "xterm")
        for name in ["TTY_COMPATIBLE", "TTY_INTERACTIVE", "NO_COLOR", "FORCE_COLOR"]:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("COLUMNS", "100")
        handler = logging.StreamHandler()
        logging.getLogger().addHandler(handler)
        handlers.append(handler)
        return stream, handler

    yield use
    for handler in handlers:
        logging.getLogger().removeHandler(handler)


def plain(stream):
    """エスケープシーケンスを取り除いた出力"""
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", stream.buffer.getvalue().decode())


def test_shows_nothing_without_terminal(monkeypatch):
    stream = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stream)
    # 色の表示を強制する設定があっても、端末以外には表示しない
    monkeypatch.setenv("FORCE_COLOR", "1")
    with ProgressDisplay() as progress:
        assert list(progress.track([1, 2, 3], "処理", str)) == [1, 2, 3]
        with progress.step("出力"):
            pass
    assert stream.getvalue() == ""


def test_shows_count_and_name(use_terminal):
    terminal, _ = use_terminal()
    with ProgressDisplay() as progress:
        for item in progress.track(["1_a", "2_[red]b"], "処理", lambda item: item):
            progress._progress.refresh()
            assert item in plain(terminal)
        with progress.step("出力"):
            pass
    lines = plain(terminal).splitlines()
    assert any("処理" in line and "2/2" in line for line in lines)
    # 件数のない処理では件数を表示しない
    [last] = [line for line in lines[-2:] if "出力" in line]
    assert "/" not in last


def test_shortens_long_name():
    console = Console(file=io.StringIO(), force_terminal=True, width=80)
    progress = ProgressDisplay(console)
    assert progress._shorten("1_short") == "1_short"
    assert progress._shorten("1_" + "長" * 30).endswith("…")
    console.width = 40
    assert progress._shorten("1_short") == ""


def test_log_and_messages_are_not_broken(use_terminal, monkeypatch):
    terminal, handler = use_terminal()
    message = "警告" * 100
    monkeypatch.setattr(sys, "stdout", terminal)
    with ProgressDisplay() as progress:
        for _ in progress.track([1], "処理"):
            logging.getLogger("togura.test").warning(message)
            typer.echo("メッセージ1")
            typer.echo("x" * 300, err=True)
    assert message in plain(terminal)
    # メッセージは、進捗状況の表示と同じ行に出力されない
    lines = plain(terminal).splitlines()
    assert {"メッセージ1", "x" * 300} <= {line.strip() for line in lines}
    assert handler.stream is terminal
    assert sys.stderr is terminal


def test_restores_streams_after_error(use_terminal):
    terminal, handler = use_terminal()
    with pytest.raises(ValueError), ProgressDisplay() as progress:
        for _ in progress.track([1, 2], "処理"):
            raise ValueError
    assert handler.stream is terminal
    assert sys.stderr is terminal


def test_redirected_stdout_is_not_shown_on_terminal(use_terminal, monkeypatch):
    """標準出力をファイルに保存している場合、メッセージはファイルに出力する"""
    terminal, _ = use_terminal()
    stdout = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stdout)
    with ProgressDisplay() as progress:
        for _ in progress.track([1], "処理"):
            typer.echo("メッセージ")
    assert stdout.getvalue() == "メッセージ\n"
    assert "処理" in plain(terminal)
    assert "メッセージ" not in plain(terminal)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text(
        "organization: 大学\nsite_name: リポジトリ\nbase_url: https://example.jp\n"
        "email: a@example.jp\n",
        encoding="utf-8",
    )
    entry_dir = tmp_path / "work" / "1_a"
    entry_dir.mkdir(parents=True)
    return entry_dir / "jpcoar20.yaml"


def test_generate_output_without_terminal(project):
    """端末ではない場合、進捗状況を表示しない"""
    project.write_text(
        "title:\n  - title: タイトル\n    lang: ja\ntype: article\n", encoding="utf-8"
    )
    result = CliRunner().invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert result.output == "Toguraによるリポジトリの構築処理が完了しました。\n"


def test_generate_error_without_terminal(project):
    project.write_text("title: [", encoding="utf-8")
    result = CliRunner().invoke(app, ["generate"])
    assert result.exit_code == 1
    assert "メタデータのYAMLの書式が正しくありません" in result.output
    assert "メタデータの読み込み" not in result.output
