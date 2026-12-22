import datetime
import shutil
from dataclasses import dataclass
from logging import DEBUG, getLogger
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse

from jinja2 import ChoiceLoader, Environment, FileSystemLoader
from more_itertools import chunked
from ruamel.yaml import YAML

from togura import collection, iiif
from togura.config import Config

logger = getLogger(__name__)
logger.setLevel(DEBUG)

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


def root_path(path: str) -> str:
    """公開用のフォルダの中の path のフォルダから、トップページのフォルダへの相対パス"""
    return "/".join([".."] * len(Path(path).parts))


def collection_page_filename(number: int) -> str:
    """コレクションの一覧ページのファイル名。1ページ目は index.html、2ページ目以降は index2.html など"""
    return "index.html" if number == 1 else f"index{number}.html"


def write_collection_pages(
    env: Environment,
    output_dir: Path,
    collection_paths: list[str],
    entries: list,
    site_name: str,
    per_page: int,
) -> None:
    """コレクションごとの一覧ページ（<コレクション名>/index.html、index2.html など）を出力する

    直下のコレクションへのリンクと、直下の資料の一覧を表示する。資料は per_page 件ずつの
    ページに分け、資料がなくても1ページ目は出力する
    """
    for path in collection_paths:
        collection_dir = output_dir / path
        collection_dir.mkdir(parents=True, exist_ok=True)
        # 資料へのリンクは、コレクションのフォルダからの相対パスにする
        collection_entries = [
            {**entry, "path": entry["id"]}
            for entry in entries
            if collection.parent_path(entry["path"]) == path
        ]
        for page in paginate(collection_entries, per_page) or [Page(1, [], 1)]:
            write_html(
                collection_dir / collection_page_filename(page.number),
                env.get_template("collection.j2").render(
                    name=Path(path).name,
                    parent_name=Path(collection.parent_path(path)).name,
                    collections=child_collections(collection_paths, path),
                    entries=page.entries,
                    total_entries=len(collection_entries),
                    page=page.number,
                    per_page=per_page,
                    total_pages=page.total_pages,
                    previous_page=page.previous_page
                    and collection_page_filename(page.previous_page),
                    next_page=page.next_page
                    and collection_page_filename(page.next_page),
                    root=root_path(path),
                    site_name=site_name,
                ),
            )


def child_collections(collection_paths: list[str], parent: str) -> list[str]:
    """parent の直下のコレクションの名前。parent が空の文字列の場合は、最上位のコレクション"""
    return [
        Path(path).name
        for path in collection_paths
        if collection.parent_path(path) == parent
    ]


def generate(data_dir, output_dir, base_url, per_page=100):
    """HTMLを作成する

    資料ごとの詳細画面（<登録番号>/ro-crate-preview.html）、一覧ページ
    （index1.html など）、トップページ（index.html）を出力し、画像ファイルをコピーする。
    コレクションの資料の詳細画面と、コレクションごとの一覧ページは、コレクションのフォルダに出力する
    """
    data_dir = Path(data_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    conf = Config()
    templates = template_dir()
    env = create_environment(templates)
    yaml = YAML()

    # 詳細画面を出力する。一覧は新しい順（登録番号の降順）とする
    entries = []
    paths = sorted(
        collection.entry_dirs(data_dir),
        key=entry_sort_key,
        reverse=True,
    )
    for path in paths:
        with open(path / "jpcoar20.yaml", encoding="utf-8") as file:
            entry = yaml.load(file)

        # タイトルがなければスキップ
        if not entry.get("title"):
            logger.warning(f"{path}の資料はタイトルがないため、スキップしました")
            continue

        entry["id"] = collection.entry_id_of(path)
        # トップページからの相対パス。コレクションの中でなければ、登録番号と同じ
        entry["path"] = collection.public_path(path, data_dir)
        entries.append(entry)
        entry_dir = output_dir / entry["path"]
        entry_dir.mkdir(parents=True, exist_ok=True)
        parent = collection.parent_path(entry["path"])
        parent_url = collection.collection_url(base_url, parent)
        # generate コマンドで出力したIIIFマニフェスト（画像ファイルのある資料のみ）
        iiif_manifest = (
            iiif.manifest_url(parent_url, entry["id"])
            if (entry_dir / iiif.MANIFEST_FILENAME).is_file()
            else None
        )
        write_html(
            entry_dir / "ro-crate-preview.html",
            env.get_template("show.j2").render(
                entry=entry,
                files=entry_files(path),
                # テンプレートでは、base_url のあとに / と登録番号を続けてURLとする
                base_url=parent_url.rstrip("/") if parent else base_url,
                # 詳細画面からトップページへの相対パス
                root=root_path(entry["path"]),
                collection_name=Path(parent).name,
                site_name=conf.site_name,
                mirador_url=conf.mirador_url,
                iiif_manifest=iiif_manifest,
            ),
        )

    # コレクションごとの一覧ページを出力する
    collection_paths = [
        collection.public_path(path, data_dir)
        for path in collection.walk(data_dir)
        if collection.is_collection(path)
    ]
    write_collection_pages(
        env, output_dir, collection_paths, entries, conf.site_name, per_page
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

    # トップページ（index.html）を出力する。資料がなくても出力する
    write_html(
        output_dir / "index.html",
        env.get_template("index.j2").render(
            entries=entries[:RECENT_ENTRIES],
            total_pages=len(pages),
            collections=child_collections(collection_paths, ""),
            site_name=conf.site_name,
        ),
    )

    # 画像ファイルをコピーする
    shutil.copytree(templates / "images", output_dir / "images", dirs_exist_ok=True)
