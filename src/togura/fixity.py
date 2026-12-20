"""資料のファイルのチェックサム（SHA-256）の記録と確認

資料のフォルダ（work/<登録番号>_<任意の文字列>）のファイルのチェックサムを、
Toguraのフォルダの checksums/<登録番号>.sha256 に記録する。
記録したチェックサムと現在のファイルを比べることで、ファイルの破損や意図しない変更・削除を検出する。

記録ファイルは sha256sum コマンドと同じ「<チェックサム>  <ファイル名>」の形式で、
資料のフォルダで sha256sum -c を実行して確認することもできる。
"""

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

# Toguraのフォルダの中で、チェックサムの記録ファイルを保存するフォルダの名前
CHECKSUMS_DIR = "checksums"
# 資料のフォルダのうち、資料のファイルとして扱わないファイル
METADATA_FILENAME = "jpcoar20.yaml"


def sha256_of(path, chunk_size=1024 * 1024) -> str:
    """ファイルのSHA-256のハッシュ値（16進数の小文字）

    大きな研究データファイルでもメモリを使いすぎないよう、chunk_size ずつ読み込む
    """
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def data_files(entry_dir: Path) -> list[Path]:
    """資料のフォルダの資料のファイル

    RO-CrateやJPCOARスキーマのXMLの出力（glob.glob）と同じく、名前が . で始まる
    隠しファイルと、メタデータのファイル jpcoar20.yaml は対象外とする
    """
    return sorted(
        path
        for path in entry_dir.iterdir()
        if path.is_file()
        and not path.name.startswith(".")
        and path.name != METADATA_FILENAME
    )


def checksums_path(checksums_dir: Path, entry_id: str) -> Path:
    """資料のチェックサムの記録ファイルのパス"""
    return checksums_dir / f"{entry_id}.sha256"


def read_checksums(path: Path) -> dict[str, str]:
    """記録ファイルを読み込み、ファイル名とチェックサムの辞書を返す。ファイルがなければ空の辞書"""
    if not path.is_file():
        return {}
    checksums = {}
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        digest, separator, name = line.partition("  ")
        if not separator or len(digest) != 64 or not name:
            raise ValueError(
                f"チェックサムの記録ファイル {path} の {line_number} 行目の書式が正しくありません。"
            )
        checksums[name] = digest.lower()
    return checksums


def write_checksums(path: Path, checksums: dict[str, str]) -> None:
    """ファイル名とチェックサムの辞書を、ファイル名の順に記録ファイルに書き込む"""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{checksums[name]}  {name}\n" for name in sorted(checksums)]
    # Windowsでも sha256sum の形式に合わせるため、改行コードは LF とする
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.writelines(lines)


@dataclass
class EntryCheck:
    """資料のフォルダのファイルと、記録したチェックサムの比較の結果"""

    entry_id: str
    entry_dir: Path
    # 現在のファイルのチェックサム
    current: dict[str, str]
    # 記録がなく、新しく記録するファイル
    added: list[str] = field(default_factory=list)
    # 記録とチェックサムが異なるファイル
    changed: list[str] = field(default_factory=list)
    # 記録があるのに、資料のフォルダにないファイル
    missing: list[str] = field(default_factory=list)

    @property
    def has_problems(self) -> bool:
        return bool(self.changed or self.missing)


def check_entry(entry_dir: Path, entry_id: str, checksums_dir: Path) -> EntryCheck:
    """資料のフォルダのファイルを、記録したチェックサムと比べる"""
    recorded = read_checksums(checksums_path(checksums_dir, entry_id))
    current = {path.name: sha256_of(path) for path in data_files(entry_dir)}
    result = EntryCheck(entry_id, entry_dir, current)
    for name, digest in current.items():
        if name not in recorded:
            result.added.append(name)
        elif recorded[name] != digest:
            result.changed.append(name)
    result.missing = sorted(name for name in recorded if name not in current)
    return result


def record(check: EntryCheck, checksums_dir: Path) -> None:
    """現在のファイルのチェックサムを記録する。記録済みの内容は置き換える"""
    write_checksums(checksums_path(checksums_dir, check.entry_id), check.current)
