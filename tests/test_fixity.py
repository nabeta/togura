"""src/togura/fixity.py のテスト"""

import hashlib
import shutil
import subprocess

import pytest

from togura import fixity


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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
    checksums = {"b file.pdf": "b" * 64, "a.csv": "a" * 64, "論文.pdf": "c" * 64}
    fixity.write_checksums(path, checksums)
    # sha256sum と同じ形式で、ファイル名の順に、改行コードLFで書き込む
    assert path.read_bytes().decode("utf-8") == (
        f"{'a' * 64}  a.csv\n{'b' * 64}  b file.pdf\n{'c' * 64}  論文.pdf\n"
    )
    assert fixity.read_checksums(path) == checksums


def test_read_checksums_missing_file(tmp_path):
    assert fixity.read_checksums(tmp_path / "none.sha256") == {}


def test_read_checksums_invalid_line(tmp_path):
    path = tmp_path / "1.sha256"
    path.write_text("not a checksum line\n", encoding="utf-8")
    with pytest.raises(ValueError, match="1 行目"):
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


def test_check_entry(tmp_path):
    entry_dir = tmp_path / "1_entry"
    entry_dir.mkdir()
    (entry_dir / "same.pdf").write_bytes(b"same")
    (entry_dir / "changed.pdf").write_bytes(b"corrupted")
    (entry_dir / "new.pdf").write_bytes(b"new")
    checksums_dir = tmp_path / "checksums"
    fixity.write_checksums(
        fixity.checksums_path(checksums_dir, "1"),
        {
            "same.pdf": sha256(b"same"),
            "changed.pdf": sha256(b"original"),
            "deleted.pdf": sha256(b"deleted"),
        },
    )
    check = fixity.check_entry(entry_dir, "1", checksums_dir)
    assert check.added == ["new.pdf"]
    assert check.changed == ["changed.pdf"]
    assert check.missing == ["deleted.pdf"]
    assert check.has_problems
