"""コレクションのフォルダの処理

work フォルダなどにある、名前が _ で始まるフォルダをコレクションとして扱う。コレクションの中には、
資料のフォルダ（<登録番号>_<任意の文字列>）と、別のコレクションのフォルダを作成できる。
公開用のフォルダには、名前の先頭の _ を1つ取り除いた名前のフォルダを、同じ階層で作成する。

    work/_kiyo/_vol1/1001_my_article → public/kiyo/vol1/1001
"""

from pathlib import Path
from urllib.parse import quote, urljoin

COLLECTION_PREFIX = "_"
# 公開用のフォルダの直下のうち、資料・コレクションのフォルダではないもの
NON_ENTRY_DIRS = {".keep", ".well-known", "images"}
# 公開用の資料のフォルダに出力するメタデータのファイル。コレクションのフォルダにはない
ENTRY_METADATA_FILES = ("jpcoar20.xml", "ro-crate-metadata.json", "jalc.xml")


def is_collection(path: Path) -> bool:
    """名前が _ で始まるフォルダ（コレクション）か"""
    return path.name.startswith(COLLECTION_PREFIX) and path.is_dir()


def entry_id_of(path: Path) -> str:
    """資料のフォルダ名から登録番号を取り出す。フォルダ名は「登録番号_任意の文字列」"""
    return path.name.split("_")[0]


def walk(root: Path) -> list[Path]:
    """フォルダの中のコレクション・資料のフォルダ・ファイルの一覧

    コレクションの中もたどるが、資料のフォルダの中はたどらない。名前が . で始まるものは除く
    """
    paths = []
    for path in sorted(root.iterdir()):
        if path.name.startswith("."):
            continue
        paths.append(path)
        if is_collection(path):
            paths += walk(path)
    return paths


def entry_dirs(root: Path) -> list[Path]:
    """フォルダとその中のコレクションにある、資料のフォルダの一覧"""
    return [path for path in walk(root) if path.is_dir() and not is_collection(path)]


def public_name(path: Path) -> str:
    """公開用のフォルダでの名前。コレクションは先頭の _ を1つ取り除き、資料は登録番号とする"""
    if path.name.startswith(COLLECTION_PREFIX):
        return path.name.removeprefix(COLLECTION_PREFIX)
    return entry_id_of(path)


def public_path(path: Path, root: Path) -> str:
    """資料・コレクションのフォルダの、公開用のフォルダからの相対パス（"kiyo/vol1/1001" など）"""
    parents = [root / parent for parent in path.relative_to(root).parents][:-1]
    return "/".join(public_name(p) for p in [*reversed(parents), path])


def parent_path(path: str) -> str:
    """public_path の親のコレクションのパス。コレクションの中でなければ空の文字列"""
    return path.rpartition("/")[0]


def collection_url(base_url: str, path: str) -> str:
    """コレクションのURL。資料のURLは、このURLに登録番号を続けたものになる

    path が空の場合（コレクションの中でない場合）は、base_url をそのまま返す
    """
    return urljoin(base_url, f"{quote(path)}/") if path else base_url


def public_entry_paths(output_dir: Path, parent: str = "") -> list[str]:
    """公開用のフォルダとその中のコレクションにある、資料のフォルダの相対パスの一覧"""
    paths = []
    for path in sorted((output_dir / parent).iterdir()):
        if not path.is_dir() or path.name.startswith("."):
            continue
        if not parent and path.name in NON_ENTRY_DIRS:
            continue
        relative = f"{parent}/{path.name}" if parent else path.name
        if any((path / name).is_file() for name in ENTRY_METADATA_FILES):
            paths.append(relative)
        else:
            paths += public_entry_paths(output_dir, relative)
    return paths
