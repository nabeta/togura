"""togura verify コマンドのテスト"""

import functools
import http.server
import os
import shutil
import threading
from pathlib import Path

import pytest
from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura.cli import app, create_project_files

runner = CliRunner()
SAMPLE_YAML = (
    Path(__file__).resolve().parent.parent
    / "src/togura/samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
)


def write_config(project: Path, base_url: str) -> None:
    with open(project / "config.yaml", "w", encoding="utf-8") as f:
        YAML().dump(
            {
                "organization": "鳥座大学",
                "site_name": "鳥座大学機関リポジトリ",
                "base_url": base_url,
                "email": "",
                "jalc_site_id": "SI/togura.dummy",
                "logo_filename": "logo.png",
            },
            f,
        )


def add_work(project: Path, dir_name: str, files: dict[str, bytes]) -> Path:
    work = project / "work" / dir_name
    work.mkdir()
    shutil.copy(SAMPLE_YAML, work / "jpcoar20.yaml")
    for name, data in files.items():
        (work / name).write_bytes(data)
    return work


def corrupt(path: Path, data: bytes) -> None:
    """更新日時を変えずに、ファイルの内容を変える（ディスクの破損などを再現する）"""
    mtime_ns = path.stat().st_mtime_ns
    path.write_bytes(data)
    os.utime(path, ns=(mtime_ns, mtime_ns))


@pytest.fixture
def project(tmp_path, monkeypatch):
    """資料2件を登録し、generate を実行したToguraのフォルダ"""
    project = tmp_path / "togura"
    project.mkdir()
    monkeypatch.chdir(project)
    create_project_files(project)
    write_config(project, "https://togura.example.jp")
    add_work(
        project, "1_bulletin", {"fulltext.pdf": b"%PDF 1", "研究 データ.csv": b"a,b"}
    )
    add_work(project, "2_bulletin", {"fulltext.pdf": b"%PDF 2"})
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    return project


def verify(*args):
    return runner.invoke(app, ["verify", *args])


def snapshot(directory: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(directory)): p.read_bytes()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


def test_verify_ok(project):
    result = verify()
    assert result.exit_code == 0, result.output
    assert "エラー: 0件、警告: 0件" in result.output


def test_verify_does_not_change_anything(project):
    """ファイルが置き換えられていても、記録やファイルは変更しない"""
    path = project / "work" / "1_bulletin" / "fulltext.pdf"
    path.write_bytes(b"%PDF 1 v2")
    os.utime(path, ns=(path.stat().st_mtime_ns + 10**9,) * 2)
    (project / "work" / "2_bulletin" / "new.pdf").write_bytes(b"new")
    before = snapshot(project)
    verify()
    assert snapshot(project) == before


def test_verify_corrupted_work_file(project):
    corrupt(project / "work" / "1_bulletin" / "fulltext.pdf", b"%PDF X")
    result = verify()
    assert result.exit_code == 1
    assert (
        "エラー: 資料 work/1_bulletin のファイル fulltext.pdf の内容が、記録したチェックサムと一致しません"
        in result.output
    )
    assert "エラー: 1件" in result.output


def test_verify_missing_work_file(project):
    (project / "work" / "1_bulletin" / "研究 データ.csv").unlink()
    result = verify()
    assert result.exit_code == 1
    assert (
        "資料 work/1_bulletin のファイル 研究 データ.csv が見つかりません"
        in result.output
    )


def test_verify_replaced_and_added_files_are_warnings(project, caplog):
    path = project / "work" / "1_bulletin" / "fulltext.pdf"
    path.write_bytes(b"%PDF 1 v2")
    os.utime(path, ns=(path.stat().st_mtime_ns + 10**9,) * 2)
    (project / "work" / "2_bulletin" / "new.pdf").write_bytes(b"new")
    result = verify()
    assert result.exit_code == 0, result.output
    assert (
        "資料 work/1_bulletin のファイル fulltext.pdf は、チェックサムを記録したあとに置き換えられています"
        in caplog.text
    )
    assert (
        "資料 work/2_bulletin のファイル new.pdf のチェックサムが記録されていません"
        in caplog.text
    )


def test_verify_entry_without_record(project, caplog):
    add_work(project, "3_new", {"a.pdf": b"a"})
    result = verify()
    assert result.exit_code == 0, result.output
    assert "資料 work/3_new のチェックサムが記録されていません" in caplog.text


def test_verify_entry_without_files(project, caplog):
    """メタデータのみの資料は、チェックサムを記録するファイルがないため警告しない"""
    add_work(project, "3_metadata_only", {})
    assert runner.invoke(app, ["generate"]).exit_code == 0
    caplog.clear()
    result = verify()
    assert result.exit_code == 0, result.output
    assert "エラー: 0件、警告: 0件" in result.output
    assert "チェックサムが記録されていません" not in caplog.text


def test_verify_archived_entry(project):
    """取り下げて archive フォルダに移動した資料も確認する"""
    shutil.move(project / "work" / "2_bulletin", project / "archive" / "2_bulletin")
    shutil.rmtree(project / "public" / "2")
    assert verify().exit_code == 0
    corrupt(project / "archive" / "2_bulletin" / "fulltext.pdf", b"%PDF X")
    result = verify()
    assert result.exit_code == 1
    assert "資料 archive/2_bulletin のファイル fulltext.pdf の内容が" in result.output


def test_verify_record_without_entry_dir(project, caplog):
    """記録があるのに資料のフォルダがない（バックアップで資料のフォルダが欠けている場合など）"""
    shutil.rmtree(project / "work" / "2_bulletin")
    verify()
    assert (
        "チェックサムの記録 checksums/2.sha256 の資料のフォルダが、work・archive・trash のいずれのフォルダにもありません"
        in caplog.text
    )
    # 公開用のフォルダの資料のフォルダも残っている
    assert "work フォルダにない資料のフォルダ public/2 があります" in caplog.text


def test_verify_corrupted_public_file(project):
    (project / "public" / "1" / "data" / "fulltext.pdf").write_bytes(b"%PDF X")
    result = verify()
    assert result.exit_code == 1
    assert (
        "資料 1 の公開用のファイル data/fulltext.pdf の内容が、元のファイルと一致しません"
        in result.output
    )


def test_verify_entry_option(project):
    corrupt(project / "work" / "2_bulletin" / "fulltext.pdf", b"%PDF X")
    assert verify("--entry", "1").exit_code == 0
    assert verify("--entry", "1", "--entry", "2").exit_code == 1


def test_verify_backup_dir(project, tmp_path, monkeypatch):
    """--dir で指定したバックアップのコピーを、コピーに含まれる記録で確認する"""
    backup = tmp_path / "backup"
    # エクスプローラーなどでのコピーと同じく、更新日時を保持してコピーする
    shutil.copytree(project, backup)
    monkeypatch.chdir(tmp_path)
    result = verify("--dir", str(backup))
    assert result.exit_code == 0, result.output

    corrupt(backup / "work" / "1_bulletin" / "fulltext.pdf", b"%PDF X")
    result = verify("--dir", str(backup))
    assert result.exit_code == 1
    assert "資料 work/1_bulletin のファイル fulltext.pdf の内容が" in result.output
    # 元のToguraのフォルダは確認しない
    assert verify("--dir", str(project)).exit_code == 0


def test_verify_without_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = verify()
    assert result.exit_code == 1
    assert "config.yaml がありません" in result.output


def test_verify_invalid_checksums_file(project):
    (project / "checksums" / "1.sha256").write_text("broken\n", encoding="utf-8")
    result = verify()
    assert result.exit_code == 1
    assert "1.sha256 の 1 行目の書式が正しくありません" in result.output


# --remote


@pytest.fixture
def web_server(project, tmp_path):
    """公開用のフォルダのコピーを配信するWebサーバ。config.yaml の base_url をこのサーバにする"""
    document_root = tmp_path / "www"
    shutil.copytree(project / "public", document_root)

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), functools.partial(Handler, directory=str(document_root))
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    write_config(project, f"http://127.0.0.1:{server.server_port}")
    yield document_root, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_verify_remote_ok(web_server):
    result = verify("--remote")
    assert result.exit_code == 0, result.output
    assert "エラー: 0件" in result.output


def test_verify_remote_corrupted_upload(web_server):
    """FTPのアスキーモードでの転送などで、Webサーバ上のファイルが壊れている"""
    document_root, base_url = web_server
    path = document_root / "1" / "data" / "研究 データ.csv"
    path.write_bytes(path.read_bytes() + b"\r")
    result = verify("--remote")
    assert result.exit_code == 1
    assert (
        f"Webサーバ上のファイル {base_url}/1/data/%E7%A0%94%E7%A9%B6%20%E3%83%87%E3%83%BC%E3%82%BF.csv が、"
        "公開用のフォルダのファイル public/1/data/研究 データ.csv と一致しません"
        in result.output
    )


def test_verify_remote_missing_upload(web_server):
    document_root, base_url = web_server
    shutil.rmtree(document_root / "2")
    result = verify("--remote")
    assert result.exit_code == 1
    assert (
        f"{base_url}/2/data/fulltext.pdf を取得できませんでした（HTTPのステータスコードが 404 です）"
        in result.output
    )
    assert f"{base_url}/1/data/fulltext.pdf" not in result.output


def test_verify_remote_entry_option(web_server):
    document_root, _ = web_server
    shutil.rmtree(document_root / "2")
    assert verify("--remote", "--entry", "1").exit_code == 0


def test_verify_remote_includes_resourcesync_files(web_server):
    document_root, _ = web_server
    (document_root / ".well-known" / "resourcesync").unlink()
    result = verify("--remote")
    assert result.exit_code == 1
    assert ".well-known/resourcesync を取得できませんでした" in result.output
