"""資料のファイルのチェックサム（SHA-256）の記録と確認

資料のフォルダ（work/<登録番号>_<任意の文字列>）のファイルのチェックサムと更新日時を、
Toguraのフォルダの checksums/<登録番号>.sha256 に記録する。
記録と現在のファイルを比べることで、ファイルの破損や削除を検出する。

- チェックサムが変わり、更新日時も変わったファイルは、意図して置き換えたものとみなす
- チェックサムが変わったのに、更新日時が変わっていないファイルは、破損したものとみなす

記録ファイルは sha256sum コマンドと同じ「<チェックサム>  <ファイル名>」の形式で、
資料のフォルダで sha256sum -c を実行して確認することもできる。更新日時（ナノ秒単位のUNIX時間）は、
sha256sum -c が無視する # で始まるコメント行に「# mtime <更新日時>  <ファイル名>」の形式で記録する。
"""

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

# Toguraのフォルダの中で、チェックサムの記録ファイルを保存するフォルダの名前
CHECKSUMS_DIR = "checksums"
# 資料のフォルダのうち、資料のファイルとして扱わないファイル
METADATA_FILENAME = "jpcoar20.yaml"
# 更新日時を記録するコメント行の接頭辞
MTIME_PREFIX = "# mtime "


class FileRecord(NamedTuple):
    """ファイルのチェックサムと更新日時（ナノ秒単位のUNIX時間）"""

    sha256: str
    # 更新日時を記録していない場合（以前の記録ファイル）は None
    mtime_ns: int | None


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


def read_checksums(path: Path) -> dict[str, FileRecord]:
    """記録ファイルを読み込み、ファイル名と記録の辞書を返す。ファイルがなければ空の辞書"""
    if not path.is_file():
        return {}
    digests: dict[str, str] = {}
    mtimes: dict[str, int] = {}
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            continue
        error = ValueError(
            f"チェックサムの記録ファイル {path} の {line_number} 行目の書式が正しくありません。"
        )
        if line.startswith(MTIME_PREFIX):
            mtime, separator, name = line.removeprefix(MTIME_PREFIX).partition("  ")
            if not separator or not mtime.isdigit() or not name:
                raise error
            mtimes[name] = int(mtime)
            continue
        if line.startswith("#"):
            continue
        digest, separator, name = line.partition("  ")
        if not separator or len(digest) != 64 or not name:
            raise error
        digests[name] = digest.lower()
    return {name: FileRecord(digests[name], mtimes.get(name)) for name in digests}


def write_checksums(path: Path, records: dict[str, FileRecord]) -> None:
    """ファイル名と記録の辞書を、ファイル名の順に記録ファイルに書き込む"""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for name in sorted(records):
        record = records[name]
        if record.mtime_ns is not None:
            lines.append(f"{MTIME_PREFIX}{record.mtime_ns}  {name}\n")
        lines.append(f"{record.sha256}  {name}\n")
    # Windowsでも sha256sum の形式に合わせるため、改行コードは LF とする
    with open(path, "w", encoding="utf-8", newline="\n") as file:
        file.writelines(lines)


def file_record(path: Path) -> FileRecord:
    """ファイルの現在のチェックサムと更新日時"""
    return FileRecord(sha256_of(path), path.stat().st_mtime_ns)


@dataclass
class EntryCheck:
    """資料のフォルダのファイルと、記録したチェックサムの比較の結果"""

    entry_id: str
    entry_dir: Path
    # 現在のファイルのチェックサムと更新日時
    current: dict[str, FileRecord]
    # 記録と現在のファイルが異なり、記録ファイルを書き直す必要がある
    outdated: bool = False
    # 記録がなく、新しく記録するファイル
    added: list[str] = field(default_factory=list)
    # チェックサムと更新日時が変わった（意図して置き換えた）ファイル
    replaced: list[str] = field(default_factory=list)
    # 更新日時が変わっていないのに、チェックサムが変わった（破損した可能性がある）ファイル
    corrupted: list[str] = field(default_factory=list)
    # 記録があるのに、資料のフォルダにないファイル
    missing: list[str] = field(default_factory=list)

    @property
    def has_problems(self) -> bool:
        return bool(self.corrupted or self.missing)


def check_entry(entry_dir: Path, entry_id: str, checksums_dir: Path) -> EntryCheck:
    """資料のフォルダのファイルを、記録したチェックサムと比べる"""
    recorded = read_checksums(checksums_path(checksums_dir, entry_id))
    current = {path.name: file_record(path) for path in data_files(entry_dir)}
    result = EntryCheck(entry_id, entry_dir, current)
    for name, now in current.items():
        before = recorded.get(name)
        if before is None:
            result.added.append(name)
        elif before.sha256 != now.sha256:
            # 更新日時を記録していない場合は、置き換えたかどうか判断できないため、破損とみなす
            if before.mtime_ns is None or before.mtime_ns == now.mtime_ns:
                result.corrupted.append(name)
            else:
                result.replaced.append(name)
        if before != now:
            result.outdated = True
    result.missing = sorted(name for name in recorded if name not in current)
    if result.missing:
        result.outdated = True
    return result


def record(check: EntryCheck, checksums_dir: Path) -> None:
    """現在のファイルのチェックサムと更新日時を記録する。記録済みの内容は置き換える"""
    write_checksums(checksums_path(checksums_dir, check.entry_id), check.current)
