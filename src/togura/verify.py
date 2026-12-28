"""公開用のフォルダ（public）に出力したファイルの確認

generate コマンドで資料のファイルを公開用のフォルダにコピーしたあと、コピーしたファイルが
RO-Crateのメタデータ（ro-crate-metadata.json）に記録した大きさ・SHA-256と一致することを確認する。
RO-Crateのメタデータの値は、work フォルダのファイルから計算している。

また、work フォルダから削除したあとも公開用のフォルダに残っているファイル・資料のフォルダを探す。

togura verify コマンドでは、上記に加えて以下を確認する（ファイルや記録は変更しない）
- work・archive・trash フォルダの資料のファイルと、checksums フォルダの記録
- 公開用のフォルダのファイルと、Webサーバ上のファイル（--remote）
"""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, unquote

import requests

from togura import collection, fixity
from togura.collection import entry_id_of
from togura.jpcoar import DATA_DIR
from togura.resourcesync import NON_ENTRY_DIRS

RO_CRATE_METADATA = "ro-crate-metadata.json"
# Webサーバ上のファイルを取得する際のタイムアウト（秒）。接続まで、およびデータの受信の間隔の上限
REMOTE_TIMEOUT = (10, 60)


def crate_files(entry_output_dir: Path) -> dict[str, dict]:
    """RO-Crateのメタデータに記録したファイルの、資料のフォルダからの相対パスとエンティティの辞書

    RO-Crateの @id はURLエンコードされている（"data/a%20b.pdf" など）ため、デコードする
    """
    metadata_path = entry_output_dir / RO_CRATE_METADATA
    graph = json.loads(metadata_path.read_text(encoding="utf-8"))["@graph"]
    return {
        unquote(entity["@id"]): entity
        for entity in graph
        if isinstance(entity, dict) and "sha256" in entity
    }


def check_entry_output(output_dir: Path, entry_id: str) -> list[str]:
    """公開用のフォルダの資料のファイルを、RO-Crateのメタデータの大きさ・SHA-256と比べる

    一致しないファイルについて、エラーメッセージの一覧を返す
    """
    entry_output_dir = output_dir / entry_id
    errors = []
    for relative_path, entity in crate_files(entry_output_dir).items():
        path = entry_output_dir / relative_path
        if not path.is_file():
            errors.append(
                f"資料 {entry_id} の公開用のファイル {relative_path} が見つかりません。"
            )
            continue
        size = entity.get("contentSize")
        if size is not None and str(path.stat().st_size) != str(size):
            errors.append(
                f"資料 {entry_id} の公開用のファイル {relative_path} の大きさ（{path.stat().st_size}バイト）が、"
                f"元のファイル（{size}バイト）と一致しません。"
            )
            continue
        if fixity.sha256_of(path) != entity["sha256"]:
            errors.append(
                f"資料 {entry_id} の公開用のファイル {relative_path} の内容が、元のファイルと一致しません。"
            )
    return errors


def leftover_data_files(output_dir: Path, entry_id: str) -> list[str]:
    """公開用のフォルダの data サブフォルダにあるのに、RO-Crateのメタデータにないファイル

    work フォルダの資料のフォルダから削除したファイルや、エンバーゴ期間中の資料のファイルが
    残っているもの。名前が . で始まる隠しファイルは対象外とする
    """
    entry_output_dir = output_dir / entry_id
    data_dir = entry_output_dir / DATA_DIR
    if not data_dir.is_dir():
        return []
    recorded = crate_files(entry_output_dir)
    return sorted(
        f"{DATA_DIR}/{path.name}"
        for path in data_dir.iterdir()
        if not path.name.startswith(".") and f"{DATA_DIR}/{path.name}" not in recorded
    )


def leftover_entry_dirs(output_dir: Path, entry_ids: set[str]) -> list[str]:
    """公開用のフォルダにあるのに、work フォルダにない資料のフォルダ（登録番号）

    取り下げた資料などで、公開用のフォルダを削除していないもの
    """
    return sorted(
        path.name
        for path in output_dir.iterdir()
        if path.is_dir()
        and not path.name.startswith(".")
        and path.name not in NON_ENTRY_DIRS
        and path.name not in entry_ids
    )


def leftover_collection_dirs(
    output_dir: Path, collection_paths: list[str]
) -> list[str]:
    """公開用の collections フォルダにあるのに、work フォルダにないコレクションのフォルダ

    引数と戻り値は、いずれも公開用のフォルダからの相対パス。親のフォルダが戻り値に含まれる場合、
    その中のフォルダは含めない
    """
    leftovers = []
    for parent in [collection.COLLECTIONS_DIR, *collection_paths]:
        parent_dir = output_dir / parent
        if not parent_dir.is_dir():
            continue
        for path in parent_dir.iterdir():
            relative = f"{parent}/{path.name}"
            if (
                path.is_dir()
                and not path.name.startswith(".")
                and relative not in collection_paths
            ):
                leftovers.append(relative)
    return sorted(leftovers)


# togura verify コマンド


@dataclass
class Report:
    """確認の結果"""

    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # 確認したファイルの数
    checked: int = 0


# チェックサムの記録と比べる資料のフォルダ
ENTRY_PARENT_DIRS = ["work", "archive", "trash"]


def entry_dirs(root: Path, parent: str) -> list[Path]:
    """work・archive・trash フォルダの資料のフォルダ。コレクションの中の資料も含む"""
    parent_dir = root / parent
    if not parent_dir.is_dir():
        return []
    return collection.entry_dirs(parent_dir)


def check_entry_files(root: Path, entry_ids: set[str] | None, report: Report) -> None:
    """work・archive・trash フォルダの資料のファイルを、checksums フォルダの記録と比べる

    記録は変更しない。entry_ids を指定した場合は、その登録番号の資料のみを確認する
    """
    checksums_dir = root / fixity.CHECKSUMS_DIR
    found_ids = set()
    for parent in ENTRY_PARENT_DIRS:
        for entry_dir in entry_dirs(root, parent):
            entry_id = entry_id_of(entry_dir)
            found_ids.add(entry_id)
            if entry_ids is not None and entry_id not in entry_ids:
                continue
            label = entry_dir.relative_to(root).as_posix()
            if not fixity.checksums_path(checksums_dir, entry_id).is_file():
                # archive・trash の資料は、チェックサムを記録する前に移動したものがあるため警告しない。
                # メタデータのみの資料は、記録するファイルがないため警告しない
                if parent == "work" and fixity.data_files(entry_dir):
                    report.warnings.append(
                        f"資料 {label} のチェックサムが記録されていません。generate コマンドを実行すると記録されます。"
                    )
                continue
            check = fixity.check_entry(entry_dir, entry_id, checksums_dir)
            report.checked += len(check.current)
            for name in check.corrupted:
                report.errors.append(
                    f"資料 {label} のファイル {name} の内容が、記録したチェックサムと一致しません。ファイルの更新日時は変わっていません。"
                )
            for name in check.missing:
                report.errors.append(
                    f"資料 {label} のファイル {name} が見つかりません。"
                )
            for name in check.replaced:
                report.warnings.append(
                    f"資料 {label} のファイル {name} は、チェックサムを記録したあとに置き換えられています。"
                    "意図した置き換えであれば、generate コマンドを実行すると記録が更新されます。"
                )
            for name in check.added:
                report.warnings.append(
                    f"資料 {label} のファイル {name} のチェックサムが記録されていません。generate コマンドを実行すると記録されます。"
                )

    # 記録があるのに、資料のフォルダがない（バックアップで資料のフォルダが欠けている場合など）
    if checksums_dir.is_dir():
        for path in sorted(checksums_dir.glob("*.sha256")):
            entry_id = path.stem
            if entry_ids is not None and entry_id not in entry_ids:
                continue
            if entry_id not in found_ids:
                report.warnings.append(
                    f"チェックサムの記録 {fixity.CHECKSUMS_DIR}/{path.name} の資料のフォルダが、"
                    + "・".join(ENTRY_PARENT_DIRS)
                    + " のいずれのフォルダにもありません。"
                )


def check_public(root: Path, entry_ids: set[str] | None, report: Report) -> None:
    """公開用のフォルダの資料のファイルを、RO-Crateのメタデータの大きさ・SHA-256と比べる"""
    output_dir = root / "public"
    if not output_dir.is_dir():
        return
    work_ids = {entry_id_of(path) for path in entry_dirs(root, "work")}
    for entry_output_dir in sorted(output_dir.iterdir()):
        entry_id = entry_output_dir.name
        if not (entry_output_dir / RO_CRATE_METADATA).is_file():
            continue
        if entry_ids is not None and entry_id not in entry_ids:
            continue
        report.checked += len(crate_files(entry_output_dir))
        report.errors.extend(check_entry_output(output_dir, entry_id))
        for name in leftover_data_files(output_dir, entry_id):
            report.warnings.append(
                f"公開用のフォルダに、work フォルダにないか、エンバーゴ期間中のファイル public/{entry_id}/{name} があります。"
            )
    for entry_id in leftover_entry_dirs(output_dir, work_ids):
        if entry_ids is None or entry_id in entry_ids:
            report.warnings.append(
                f"公開用のフォルダに、work フォルダにない資料のフォルダ public/{entry_id} があります。"
            )
    if entry_ids is None:
        work_dir = root / "work"
        collection_paths = (
            collection.public_paths(work_dir) if work_dir.is_dir() else []
        )
        for path in leftover_collection_dirs(output_dir, collection_paths):
            report.warnings.append(
                f"公開用のフォルダに、work フォルダにないコレクションのフォルダ public/{path} があります。"
            )


def public_files(output_dir: Path, entry_ids: set[str] | None) -> list[Path]:
    """Webサーバにアップロードした（はずの）公開用のフォルダのファイル

    名前が . で始まるファイル・フォルダは、ResourceSyncの .well-known フォルダを除いて対象外とする。
    entry_ids を指定した場合は、その登録番号の資料のフォルダのファイルのみとする
    """
    if entry_ids is not None:
        dirs = [output_dir / entry_id for entry_id in sorted(entry_ids)]
        roots = [d for d in dirs if d.is_dir()]
    else:
        roots = [output_dir]
    files = []
    for base in roots:
        for path in sorted(base.rglob("*")):
            parts = path.relative_to(output_dir).parts
            if not path.is_file():
                continue
            if any(p.startswith(".") and p != ".well-known" for p in parts):
                continue
            files.append(path)
    return files


def remote_url(base_url: str, output_dir: Path, path: Path) -> str:
    """公開用のフォルダのファイルの、Webサーバ上のURL"""
    relative = path.relative_to(output_dir).as_posix()
    return f"{base_url.rstrip('/')}/{quote(relative)}"


def remote_digest(url: str) -> tuple[int, str]:
    """Webサーバ上のファイルをダウンロードし、大きさとSHA-256のハッシュ値を返す（ファイルは保存しない）"""
    with requests.get(url, stream=True, timeout=REMOTE_TIMEOUT) as response:
        if response.status_code != requests.codes.ok:
            raise RemoteError(f"HTTPのステータスコードが {response.status_code} です")
        digest = hashlib.sha256()
        size = 0
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


class RemoteError(Exception):
    """Webサーバ上のファイルを取得できなかった"""


def check_remote(
    root: Path, base_url: str, entry_ids: set[str] | None, report: Report
) -> None:
    """公開用のフォルダのファイルと、Webサーバ上のファイルを比べる

    アップロードの失敗（途中で切れた・FTPのアスキーモードで転送した・アップロードし忘れた）を検出する
    """
    output_dir = root / "public"
    if not output_dir.is_dir():
        report.errors.append(f"公開用のフォルダ {output_dir} がありません。")
        return
    for path in public_files(output_dir, entry_ids):
        relative = path.relative_to(output_dir).as_posix()
        url = remote_url(base_url, output_dir, path)
        report.checked += 1
        try:
            size, digest = remote_digest(url)
        except (RemoteError, requests.RequestException) as e:
            report.errors.append(
                f"Webサーバ上のファイル {url} を取得できませんでした（{e}）。"
            )
            continue
        if size != path.stat().st_size or digest != fixity.sha256_of(path):
            report.errors.append(
                f"Webサーバ上のファイル {url} が、公開用のフォルダのファイル public/{relative} と一致しません"
                f"（Webサーバ: {size}バイト、公開用のフォルダ: {path.stat().st_size}バイト）。"
            )
