import datetime
import shutil
from dataclasses import dataclass
from logging import INFO, getLogger
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse

from jinja2 import ChoiceLoader, Environment, FileSystemLoader
from more_itertools import chunked
from ruamel.yaml import YAML

from togura import collection, embargo, iiif, signposting, sitemap
from togura.config import Config

logger = getLogger(__name__)
logger.setLevel(INFO)

# Toguraに含まれるテンプレート
PACKAGE_TEMPLATES = Path(__file__).parent / "templates"
# トップページ（index.html）に表示する最近の登録の件数
RECENT_ENTRIES = 10


def filename(url):
    """URLのパスの最後の部分（ファイル名）"""
    return Path(urlparse(url).path).name


def template_dir() -> Path:
    """テンプレートのフォルダ

    実行時のフォルダに templates フォルダがあればそれを、なければToguraに含まれる
    テンプレートを使用する
    """
    custom_dir = Path.cwd() / "templates"
    if custom_dir.is_dir():
        return custom_dir
    return PACKAGE_TEMPLATES


def create_environment(templates: Path) -> Environment:
    """テンプレートを読み込むJinjaの環境を作成する"""
    # 資料のメタデータに含まれる "<" や "&" などの文字をエスケープする
    # 以前のバージョンで作成した templates フォルダには新しいテンプレートがないため、
    # フォルダにないテンプレートは、Toguraに含まれるものを使用する
    loader = ChoiceLoader(
        [
            FileSystemLoader(templates, encoding="utf8"),
            FileSystemLoader(PACKAGE_TEMPLATES, encoding="utf8"),
        ]
    )
    env = Environment(loader=loader, autoescape=True)
    env.filters["filename"] = filename
    # javascript: などのURLをリンクにしないための判定
    env.tests["http_url"] = signposting.is_http_url
    # 最終更新日として表示する日時
    # Jinja2はenv.globalsの型を既定の値から推論するため、任意の値を入れられるようにする
    env_globals = cast(dict[str, Any], env.globals)
    env_globals["now"] = datetime.datetime.now(datetime.UTC)
    return env


def entry_sort_key(path: Path):
    """資料のフォルダを登録番号の数値の順に並べるためのキー

    登録番号が数字でないフォルダは、登録番号のあるフォルダのあとに並べる
    """
    entry_id = collection.entry_id_of(path)
    if entry_id.isdigit():
        return (1, int(entry_id), path.name)
    return (0, 0, path.name)


def entry_files(path: Path) -> list[str]:
    """資料のフォルダのファイル名の一覧。メタデータのファイルと隠しファイルは除く"""
    return sorted(
        file.name
        for file in path.iterdir()
        if file.is_file()
        and file.name != "jpcoar20.yaml"
        and not file.name.startswith(".")
    )


@dataclass(frozen=True)
class Page:
    """一覧ページ（index1.html など）の1ページ"""

    number: int
    entries: list
    total_pages: int

    @property
    def previous_page(self) -> int | None:
        """前のページの番号。最初のページでは None"""
        return self.number - 1 if self.number > 1 else None

    @property
    def next_page(self) -> int | None:
        """次のページの番号。最後のページでは None"""
        return self.number + 1 if self.number < self.total_pages else None


def paginate(entries: list, per_page: int) -> list[Page]:
    """資料を per_page 件ずつのページに分ける。資料がなければ空のリストを返す"""
    if per_page < 1:
        raise ValueError(f"1ページあたりの件数は1以上にしてください: {per_page}")
    chunks = list(chunked(entries, per_page))
    return [
        Page(number, chunk, len(chunks)) for number, chunk in enumerate(chunks, start=1)
    ]


def write_html(path: Path, html: str) -> None:
    path.write_text(html, encoding="utf-8")
    logger.debug(path)


def remove_stale_pages(directory: Path, last_page: int) -> None:
    """以前に出力した一覧ページのうち、last_page より後のページ（index3.html など）を削除する

    資料が減ってページ数が少なくなったときに、取り下げた資料が載った古い一覧ページを公開し続けないようにする。
    index03.html など、Toguraが出力しない形式の名前のファイルは削除しない
    """
    for name in sitemap.index_pages(directory):
        number = int(name.removeprefix("index").removesuffix(".html"))
        if number > last_page and name == f"index{number}.html":
            path = directory / name
            path.unlink()
            logger.warning(
                f"不要になった一覧ページ {path} を削除しました。"
                "Webサーバにアップロード済みの場合は、Webサーバからも削除してください。"
            )


def root_path(path: str) -> str:
    """公開用のフォルダの中の path のフォルダから、トップページのフォルダへの相対パス"""
    return "/".join([".."] * len(Path(path).parts))


def collection_page_filename(number: int) -> str:
    """コレクションの一覧ページのファイル名。1ページ目は index.html、2ページ目以降は index2.html など"""
    return "index.html" if number == 1 else f"index{number}.html"


def write_collection_pages(
    env: Environment,
    output_dir: Path,
    collections: dict[str, collection.CollectionInfo],
    collection_entries: dict[str, list],
    site_name: str,
    per_page: int,
) -> None:
    """コレクションごとの一覧ページ（collections/<コレクション名>/index.html、index2.html など）を出力する

    コレクションのタイトルと説明、直下のコレクションへのリンク、直下の資料の一覧を表示する。
    資料は per_page 件ずつのページに分け、資料がなくても1ページ目は出力する。
    collections は、コレクションのパスごとの、タイトルと説明。collection_entries は、コレクションのパスごとの、直下の資料の一覧
    """
    for path, info in collections.items():
        parent = collection.parent_path(path)
        collection_dir = output_dir / path
        collection_dir.mkdir(parents=True, exist_ok=True)
        root = root_path(path)
        # 資料は公開用のフォルダの直下にあるため、一覧ページからの相対パスをリンクにする
        entries = [
            {**entry, "path": f"{root}/{entry['id']}"}
            for entry in collection_entries.get(path, [])
        ]
        pages = paginate(entries, per_page) or [Page(1, [], 1)]
        for page in pages:
            write_html(
                collection_dir / collection_page_filename(page.number),
                env.get_template("collection.j2").render(
                    name=Path(path).name,
                    titles=list(info.titles.items()),
                    descriptions=list(info.descriptions.items()),
                    # 最上位のコレクションでは、collections/index.html へのリンクにする
                    parent_name=(
                        collections[parent].display_title(parent)
                        if parent != collection.COLLECTIONS_DIR
                        else "コレクションの一覧"
                    ),
                    collections=child_collections(collections, path),
                    entries=page.entries,
                    total_entries=len(entries),
                    page=page.number,
                    per_page=per_page,
                    total_pages=page.total_pages,
                    previous_page=page.previous_page
                    and collection_page_filename(page.previous_page),
                    next_page=page.next_page
                    and collection_page_filename(page.next_page),
                    root=root,
                    site_name=site_name,
                ),
            )
        remove_stale_pages(collection_dir, len(pages))


def write_collections_index(
    env: Environment,
    output_dir: Path,
    collections: dict[str, collection.CollectionInfo],
    site_name: str,
) -> None:
    """最上位のコレクションの一覧ページ（collections/index.html）を出力する

    コレクションがなければ出力しない。ただし、以前に出力した collections フォルダが残っている場合は、
    削除したコレクションへのリンクが残らないように出力し直す
    """
    collections_dir = output_dir / collection.COLLECTIONS_DIR
    if not collections and not collections_dir.is_dir():
        return
    collections_dir.mkdir(parents=True, exist_ok=True)
    write_html(
        collections_dir / "index.html",
        env.get_template("collections.j2").render(
            collections=child_collections(collections, collection.COLLECTIONS_DIR),
            root=root_path(collection.COLLECTIONS_DIR),
            site_name=site_name,
        ),
    )


def child_collections(
    collections: dict[str, collection.CollectionInfo], parent: str
) -> list[dict[str, str]]:
    """parent のフォルダの直下のコレクションの、フォルダ名（name）と表示するタイトル（title）"""
    return [
        {"name": Path(path).name, "title": info.display_title(path)}
        for path, info in collections.items()
        if collection.parent_path(path) == parent
    ]


def generate(
    data_dir, output_dir, base_url, per_page=100, loaded_entries=None, track=None
):
    """HTMLを作成する

    資料ごとの詳細画面（<登録番号>/ro-crate-preview.html）、一覧ページ
    （index1.html など）、トップページ（index.html）を出力し、画像ファイルをコピーする。
    コレクションごとの一覧ページは collections フォルダに出力する

    loaded_entries は、資料のフォルダのパスと読み込み済みのメタデータの辞書。含まれていない
    資料は、jpcoar20.yaml を読み込む

    track は、資料のフォルダのパスの一覧を受け取り、進捗状況を表示しながら順に返す関数
    """
    data_dir = Path(data_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    conf = Config()
    templates = template_dir()
    env = create_environment(templates)
    yaml = YAML()

    # コレクションのパスと、そのタイトル・説明
    collections = {
        path: collection.load_info(directory)
        for path, directory in collection.collection_dirs(data_dir).items()
    }

    # 詳細画面を出力する。一覧は新しい順（登録番号の降順）とする
    entries = []
    # コレクションのパスと、その直下の資料の一覧
    collection_entries: dict[str, list] = {}
    paths = sorted(
        collection.entry_dirs(data_dir),
        key=entry_sort_key,
        reverse=True,
    )
    for path in track(paths) if track else paths:
        entry = (loaded_entries or {}).get(path)
        if entry is None:
            with open(path / "jpcoar20.yaml", encoding="utf-8") as file:
                entry = yaml.load(file)

        # タイトルがなければスキップ
        if not entry.get("title"):
            logger.warning(f"{path}の資料はタイトルがないため、スキップしました")
            continue

        entry["id"] = collection.entry_id_of(path)
        entries.append(entry)
        # 資料は、コレクションの中にある場合も、公開用のフォルダの直下に出力する
        (output_dir / entry["id"]).mkdir(parents=True, exist_ok=True)
        # 資料が直接入っているコレクション。コレクションの中でなければ空の文字列
        collection_path = (
            collection.public_path(path.parent, data_dir)
            if path.parent != data_dir
            else ""
        )
        if collection_path:
            collection_entries.setdefault(collection_path, []).append(entry)
        # generate コマンドで出力したIIIFマニフェスト（画像ファイルのある資料のみ）
        iiif_manifest = (
            iiif.manifest_url(base_url, entry["id"])
            if (output_dir / entry["id"] / iiif.MANIFEST_FILENAME).is_file()
            else None
        )
        # エンバーゴ期間中の資料のファイルは公開しないため、リンクも表示しない
        files = [] if embargo.is_under_embargo(entry) else entry_files(path)
        write_html(
            output_dir / entry["id"] / "ro-crate-preview.html",
            env.get_template("show.j2").render(
                entry=entry,
                files=files,
                signposting_links=signposting.links(entry, files, base_url),
                base_url=base_url,
                collection_path=collection_path,
                collection_title=(
                    collections[collection_path].display_title(collection_path)
                    if collection_path
                    else ""
                ),
                site_name=conf.site_name,
                mirador_url=conf.mirador_url,
                iiif_manifest=iiif_manifest,
            ),
        )

    # コレクションごとの一覧ページを出力する
    write_collections_index(env, output_dir, collections, conf.site_name)
    write_collection_pages(
        env, output_dir, collections, collection_entries, conf.site_name, per_page
    )

    # 一覧ページ（index1.html など）を出力する
    pages = paginate(entries, per_page)
    for page in pages:
        write_html(
            output_dir / f"index{page.number}.html",
            env.get_template("index_page.j2").render(
                entries=page.entries,
                page=page.number,
                per_page=per_page,
                previous_page=page.previous_page,
                next_page=page.next_page,
                site_name=conf.site_name,
            ),
        )

    remove_stale_pages(output_dir, len(pages))

    # トップページ（index.html）を出力する。資料がなくても出力する
    write_html(
        output_dir / "index.html",
        env.get_template("index.j2").render(
            entries=entries[:RECENT_ENTRIES],
            total_pages=len(pages),
            collections=child_collections(collections, collection.COLLECTIONS_DIR),
            site_name=conf.site_name,
        ),
    )

    # 画像ファイルをコピーする
    shutil.copytree(templates / "images", output_dir / "images", dirs_exist_ok=True)
