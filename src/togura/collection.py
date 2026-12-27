"""コレクションのフォルダの処理

work フォルダなどにある、名前が _ で始まるフォルダをコレクションとして扱う。コレクションの中には、
資料のフォルダ（<登録番号>_<任意の文字列>）と、別のコレクションのフォルダを作成できる。

資料は、コレクションの中にある場合も、公開用のフォルダの直下の登録番号のフォルダに出力する。
公開用の collections フォルダには、名前の先頭の _ を1つ取り除いた名前のコレクションのフォルダを
同じ階層で作成し、資料へのリンクを表示する一覧ページのみを出力する。

    work/_kiyo/_vol1/1001_my_article → public/1001、public/collections/kiyo/vol1/index.html
"""

from dataclasses import dataclass
from pathlib import Path

from ruamel.yaml import YAML, YAMLError

COLLECTION_PREFIX = "_"
# コレクションのフォルダに保存する、コレクションのタイトルと説明のファイル
COLLECTION_FILENAME = "collection.yaml"
# 公開用のフォルダの、コレクションのフォルダを保存するフォルダ
COLLECTIONS_DIR = "collections"


class CollectionFileError(ValueError):
    """collection.yaml の内容が正しくない場合のエラー"""


@dataclass(frozen=True)
class CollectionInfo:
    """一覧ページに表示する、コレクションのタイトルと説明。いずれも言語コードごとの文字列"""

    titles: dict[str, str]
    descriptions: dict[str, str]

    def display_title(self, path: str) -> str:
        """最初の言語のタイトル。タイトルがなければ、コレクションの公開用のパス path のフォルダ名"""
        return next(iter(self.titles.values()), Path(path).name)


def is_collection(path: Path) -> bool:
    """名前が _ で始まるフォルダ（コレクション）か"""
    return path.name.startswith(COLLECTION_PREFIX) and path.is_dir()


def entry_id_of(path: Path) -> str:
    """資料のフォルダ名から登録番号を取り出す。フォルダ名は「登録番号_任意の文字列」"""
    return path.name.split("_")[0]


def walk(root: Path) -> list[Path]:
    """フォルダの中のコレクション・資料のフォルダ・ファイルの一覧

    コレクションの中もたどるが、資料のフォルダの中はたどらない。名前が . で始まるものと、
    コレクションの collection.yaml は除く
    """
    paths = []
    for path in sorted(root.iterdir()):
        if path.name.startswith("."):
            continue
        if path.name == COLLECTION_FILENAME and is_collection(root):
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


def load_info(path: Path) -> CollectionInfo:
    """コレクションのフォルダの collection.yaml から、タイトル（title）と説明（description）を読み込む

    ファイルや項目がない場合は、空の辞書とする
    """
    file = path / COLLECTION_FILENAME
    if not file.is_file():
        return CollectionInfo({}, {})
    try:
        info = YAML(typ="safe").load(file.read_text(encoding="utf-8")) or {}
    except UnicodeDecodeError as e:
        raise CollectionFileError(
            "文字コードがUTF-8ではありません。文字コードをUTF-8にして保存し直してください。"
        ) from e
    except YAMLError as e:
        raise CollectionFileError(f"YAMLの書式が正しくありません。\n{e}") from e
    if not isinstance(info, dict):
        raise CollectionFileError(
            "書式が正しくありません。title と description を入力してください。"
        )
    return CollectionInfo(
        language_values(info, "title"), language_values(info, "description")
    )


def language_values(info: dict, key: str) -> dict[str, str]:
    """言語コードごとの文字列の項目を読み込む。値が空の言語は除く"""
    values = info.get(key) or {}
    if not isinstance(values, dict) or not all(isinstance(k, str) for k in values):
        raise CollectionFileError(
            f"{key} の書式が正しくありません。「ja: 文字列」のように、言語コードごとに入力してください。"
        )
    for lang, value in values.items():
        if value is not None and not isinstance(value, str):
            raise CollectionFileError(
                f"{key} の {lang} が文字列ではありません。数字や日付のみの場合は、引用符で囲んでください。"
            )
    return {
        lang: value.strip() for lang, value in values.items() if value and value.strip()
    }


def public_path(path: Path, root: Path) -> str:
    """コレクションのフォルダの、公開用のフォルダからの相対パス（"collections/kiyo/vol1" など）

    path が root と同じ場合は COLLECTIONS_DIR を返す
    """
    if path == root:
        return COLLECTIONS_DIR
    return f"{public_path(path.parent, root)}/{public_name(path)}"


def public_paths(root: Path) -> list[str]:
    """フォルダの中のすべてのコレクションの、公開用のフォルダからの相対パス"""
    return list(collection_dirs(root))


def collection_dirs(root: Path) -> dict[str, Path]:
    """フォルダの中のすべてのコレクションの、公開用のフォルダからの相対パスと、コレクションのフォルダ"""
    return {public_path(path, root): path for path in walk(root) if is_collection(path)}


def parent_path(path: str) -> str:
    """public_path の親のフォルダのパス。最上位のコレクションでは COLLECTIONS_DIR になる"""
    return path.rpartition("/")[0]
