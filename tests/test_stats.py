"""stats コマンドのテスト"""

import pytest
from typer.testing import CliRunner

from togura.cli import app, directory_usage, format_size

runner = CliRunner()


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        (0, "0 B"),
        (1023, "1023 B"),
        (1024, "1.0 KB"),
        (1536, "1.5 KB"),
        (5 * 1024**2, "5.0 MB"),
        (3 * 1024**3, "3.0 GB"),
        (2048 * 1024**4, "2048.0 TB"),
    ],
)
def test_format_size(size, expected):
    assert format_size(size) == expected


def test_directory_usage_counts_nested_files(tmp_path):
    (tmp_path / "1").mkdir()
    (tmp_path / "1" / "jpcoar20.yaml").write_bytes(b"a" * 10)
    (tmp_path / "1" / "sub").mkdir()
    (tmp_path / "1" / "sub" / "file.pdf").write_bytes(b"b" * 20)
    (tmp_path / "empty").mkdir()

    assert directory_usage(tmp_path) == (2, 30)


def test_directory_usage_ignores_symlinks(tmp_path):
    target = tmp_path / "target.bin"
    target.write_bytes(b"x" * 100)
    work = tmp_path / "work"
    work.mkdir()
    (work / "link.bin").symlink_to(target)
    (work / "real.bin").write_bytes(b"y" * 5)

    assert directory_usage(work) == (1, 5)


def test_stats_outputs_all_directories(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "work" / "1").mkdir(parents=True)
    (tmp_path / "work" / "1" / "jpcoar20.yaml").write_bytes(b"a" * 2048)
    (tmp_path / "public").mkdir()
    (tmp_path / "public" / "index.html").write_bytes(b"b" * 10)
    (tmp_path / "public" / "1").mkdir()
    (tmp_path / "public" / "1" / "index.html").write_bytes(b"c" * 10)
    (tmp_path / "archive").mkdir()
    (tmp_path / "trash").mkdir()
    (tmp_path / "trash" / "old.yaml").write_bytes(b"d" * 3)

    result = runner.invoke(app, ["stats"])

    assert result.exit_code == 0
    assert result.output.splitlines() == [
        "work: 1ファイル, 2.0 KB (2,048 バイト)",
        "public: 2ファイル, 20 B (20 バイト)",
        "archive: 0ファイル, 0 B (0 バイト)",
        "trash: 1ファイル, 3 B (3 バイト)",
    ]


def test_stats_reports_missing_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "work").mkdir()

    result = runner.invoke(app, ["stats"])

    assert result.exit_code == 0
    assert result.output.splitlines() == [
        "work: 0ファイル, 0 B (0 バイト)",
        "public: フォルダがありません。",
        "archive: フォルダがありません。",
        "trash: フォルダがありません。",
    ]
