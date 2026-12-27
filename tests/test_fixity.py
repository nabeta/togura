"""src/togura/fixity.py のテスト"""

import hashlib
import os
import shutil
import subprocess

import pytest

from togura import fixity


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def set_mtime(path, mtime_ns):
    os.utime(path, ns=(mtime_ns, mtime_ns))


def corrupt(path):
    """更新日時を変えずに、ファイルの内容を変える（ディスクの破損などを再現する）"""
    mtime_ns = path.stat().st_mtime_ns
    path.write_bytes(path.read_bytes() + b" corrupted")
    set_mtime(path, mtime_ns)


# fixity.py


def test_data_files_excludes_metadata_hidden_files_and_dirs(tmp_path):
    (tmp_path / "jpcoar20.yaml").write_text("title: []")
    (tmp_path / ".DS_Store").write_bytes(b"x")
    (tmp_path / "subdir").mkdir()
    (tmp_path / "b.pdf").write_bytes(b"b")
    (tmp_path / "a.csv").write_bytes(b"a")
    assert [p.name for p in fixity.data_files(tmp_path)] == ["a.csv", "b.pdf"]


def test_sha256_of_reads_in_chunks(tmp_path):
    path = tmp_path / "data.bin"
    data = bytes(range(256)) * 100
    path.write_bytes(data)
    assert fixity.sha256_of(path, chunk_size=1000) == sha256(data)


def test_write_and_read_checksums(tmp_path):
    path = tmp_path / "checksums" / "1.sha256"
    records = {
        "b file.pdf": fixity.FileRecord("b" * 64, 2),
        "a.csv": fixity.FileRecord("a" * 64, 1),
        "論文.pdf": fixity.FileRecord("c" * 64, 1734770000123456789),
    }
    fixity.write_checksums(path, records)
    # sha256sum と同じ形式で、ファイル名の順に、改行コードLFで書き込む。
    # 更新日時は # で始まるコメント行に書き込む
    assert path.read_bytes().decode("utf-8") == (
        "# mtime 1  a.csv\n"
        f"{'a' * 64}  a.csv\n"
        "# mtime 2  b file.pdf\n"
        f"{'b' * 64}  b file.pdf\n"
        "# mtime 1734770000123456789  論文.pdf\n"
        f"{'c' * 64}  論文.pdf\n"
    )
    assert fixity.read_checksums(path) == records


def test_read_checksums_without_mtime(tmp_path):
    """更新日時のない記録ファイル（sha256sum で作成したものなど）も読み込める"""
    path = tmp_path / "1.sha256"
    path.write_text(f"# コメント\n{'A' * 64}  a.pdf\n", encoding="utf-8")
    assert fixity.read_checksums(path) == {"a.pdf": fixity.FileRecord("a" * 64, None)}


def test_read_checksums_missing_file(tmp_path):
    assert fixity.read_checksums(tmp_path / "none.sha256") == {}


@pytest.mark.parametrize(
    "line", ["not a checksum line", "# mtime abc  a.pdf", "# mtime 123"]
)
def test_read_checksums_invalid_line(tmp_path, line):
    path = tmp_path / "1.sha256"
    path.write_text(f"\n{line}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="2 行目"):
        fixity.read_checksums(path)


@pytest.mark.skipif(shutil.which("sha256sum") is None, reason="sha256sum がない")
def test_checksums_file_works_with_sha256sum(tmp_path):
    entry_dir = tmp_path / "1_entry"
    entry_dir.mkdir()
    (entry_dir / "fulltext.pdf").write_bytes(b"%PDF-1.7")
    (entry_dir / "data file.csv").write_bytes(b"a,b\n1,2\n")
    checksums_dir = tmp_path / "checksums"
    fixity.record(fixity.check_entry(entry_dir, "1", checksums_dir), checksums_dir)
    result = subprocess.run(
        ["sha256sum", "-c", str(checksums_dir / "1.sha256")],
        cwd=entry_dir,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def later_mtime(checksum):
    """記録されている更新日時の1秒後"""
    assert checksum.mtime_ns is not None
    return checksum.mtime_ns + 10**9


def test_check_entry(tmp_path):
    entry_dir = tmp_path / "1_entry"
    entry_dir.mkdir()
    checksums_dir = tmp_path / "checksums"
    files = {
        "same.pdf": b"same",
        "touched.pdf": b"touched",
        "replaced.pdf": b"original",
        "corrupted.pdf": b"original",
        "no_mtime.pdf": b"original",
        "deleted.pdf": b"deleted",
    }
    for name, data in files.items():
        (entry_dir / name).write_bytes(data)
    fixity.record(fixity.check_entry(entry_dir, "1", checksums_dir), checksums_dir)
    # 以前の形式の記録（更新日時なし）を再現する
    records = fixity.read_checksums(fixity.checksums_path(checksums_dir, "1"))
    records["no_mtime.pdf"] = records["no_mtime.pdf"]._replace(mtime_ns=None)
    fixity.write_checksums(fixity.checksums_path(checksums_dir, "1"), records)

    # 内容は同じで、更新日時のみ変わった
    set_mtime(entry_dir / "touched.pdf", later_mtime(records["touched.pdf"]))
    # 内容と更新日時が変わった（置き換え）
    (entry_dir / "replaced.pdf").write_bytes(b"new version")
    set_mtime(entry_dir / "replaced.pdf", later_mtime(records["replaced.pdf"]))
    # 内容のみ変わり、更新日時は変わっていない（破損）
    corrupt(entry_dir / "corrupted.pdf")
    # 内容が変わり、記録に更新日時がない
    (entry_dir / "no_mtime.pdf").write_bytes(b"new version")
    (entry_dir / "deleted.pdf").unlink()
    (entry_dir / "new.pdf").write_bytes(b"new")

    check = fixity.check_entry(entry_dir, "1", checksums_dir)
    assert check.added == ["new.pdf"]
    assert check.replaced == ["replaced.pdf"]
    assert check.corrupted == ["corrupted.pdf", "no_mtime.pdf"]
    assert check.missing == ["deleted.pdf"]
    assert check.has_problems
    assert check.outdated


def test_check_entry_unchanged(tmp_path):
    entry_dir = tmp_path / "1_entry"
    entry_dir.mkdir()
    (entry_dir / "a.pdf").write_bytes(b"a")
    checksums_dir = tmp_path / "checksums"
    fixity.record(fixity.check_entry(entry_dir, "1", checksums_dir), checksums_dir)
    check = fixity.check_entry(entry_dir, "1", checksums_dir)
    assert not check.has_problems
    assert not check.outdated


def test_check_entry_only_mtime_changed(tmp_path):
    """内容が同じで更新日時のみ変わったファイルは、問題とせず、記録の更新のみ行う"""
    entry_dir = tmp_path / "1_entry"
    entry_dir.mkdir()
    path = entry_dir / "a.pdf"
    path.write_bytes(b"a")
    checksums_dir = tmp_path / "checksums"
    fixity.record(fixity.check_entry(entry_dir, "1", checksums_dir), checksums_dir)
    set_mtime(path, path.stat().st_mtime_ns + 10**9)
    check = fixity.check_entry(entry_dir, "1", checksums_dir)
    assert not check.has_problems
    assert check.replaced == []
    assert check.outdated
