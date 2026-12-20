"""公開用のフォルダ（public）に出力したファイルの確認

generate コマンドで資料のファイルを公開用のフォルダにコピーしたあと、コピーしたファイルが
RO-Crateのメタデータ（ro-crate-metadata.json）に記録した大きさ・SHA-256と一致することを確認する。
RO-Crateのメタデータの値は、work フォルダのファイルから計算している。

また、work フォルダから削除したあとも公開用のフォルダに残っているファイル・資料のフォルダを探す
"""

import json
from pathlib import Path
from urllib.parse import unquote

from togura.jpcoar import DATA_DIR
from togura.resourcesync import NON_ENTRY_DIRS
from togura.ro_crate import sha256_of

RO_CRATE_METADATA = "ro-crate-metadata.json"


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
        if sha256_of(path) != entity["sha256"]:
            errors.append(
                f"資料 {entry_id} の公開用のファイル {relative_path} の内容が、元のファイルと一致しません。"
            )
    return errors


def leftover_data_files(output_dir: Path, entry_id: str) -> list[str]:
    """公開用のフォルダの data サブフォルダにあるのに、RO-Crateのメタデータにないファイル

    work フォルダの資料のフォルダから削除したファイルが残っているもの。名前が . で始まる
    隠しファイルは対象外とする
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
