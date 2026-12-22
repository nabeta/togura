"""コレクションのフォルダの処理

work フォルダなどにある、名前が _ で始まるフォルダをコレクションとして扱う。コレクションの中には、
資料のフォルダ（<登録番号>_<任意の文字列>）と、別のコレクションのフォルダを作成できる。

資料は、コレクションの中にある場合も、公開用のフォルダの直下の登録番号のフォルダに出力する。
公開用の collections フォルダには、名前の先頭の _ を1つ取り除いた名前のコレクションのフォルダを
同じ階層で作成し、資料へのリンクを表示する一覧ページのみを出力する。

    work/_kiyo/_vol1/1001_my_article → public/1001、public/collections/kiyo/vol1/index.html
"""

from pathlib import Path

COLLECTION_PREFIX = "_"
# 公開用のフォルダの、コレクションのフォルダを保存するフォルダ
COLLECTIONS_DIR = "collections"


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
    """コレクションの公開用の名前。フォルダ名の先頭の _ を1つ取り除く"""
    return path.name.removeprefix(COLLECTION_PREFIX)


def public_path(path: Path, root: Path) -> str:
    """コレクションのフォルダの、公開用のフォルダからの相対パス（"collections/kiyo/vol1" など）

    path が root と同じ場合は COLLECTIONS_DIR を返す
    """
    if path == root:
        return COLLECTIONS_DIR
    return f"{public_path(path.parent, root)}/{public_name(path)}"


def public_paths(root: Path) -> list[str]:
    """フォルダの中のすべてのコレクションの、公開用のフォルダからの相対パス"""
    return [public_path(path, root) for path in walk(root) if is_collection(path)]


def parent_path(path: str) -> str:
    """public_path の親のフォルダのパス。最上位のコレクションでは COLLECTIONS_DIR になる"""
    return path.rpartition("/")[0]
