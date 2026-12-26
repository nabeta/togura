import datetime
import shutil
from dataclasses import dataclass
from logging import INFO, getLogger
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse

from jinja2 import Environment, FileSystemLoader
from more_itertools import chunked
from ruamel.yaml import YAML

from togura import iiif, signposting
from togura.config import Config

logger = getLogger(__name__)
logger.setLevel(INFO)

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
    return Path(__file__).parent / "templates"


def create_environment(templates: Path) -> Environment:
    """テンプレートを読み込むJinjaの環境を作成する"""
    # 資料のメタデータに含まれる "<" や "&" などの文字をエスケープする
    env = Environment(
        loader=FileSystemLoader(templates, encoding="utf8"), autoescape=True
    )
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
    entry_id = path.name.split("_")[0]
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


def generate(
    data_dir, output_dir, base_url, per_page=100, loaded_entries=None, track=None
):
    """HTMLを作成する

    資料ごとの詳細画面（<登録番号>/ro-crate-preview.html）、一覧ページ
    （index1.html など）、トップページ（index.html）を出力し、画像ファイルをコピーする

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

    # 詳細画面を出力する。一覧は新しい順（登録番号の降順）とする
    entries = []
    paths = sorted(
        (
            path
            for path in data_dir.iterdir()
            if path.is_dir() and not path.name.startswith(".")
        ),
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

        entry["id"] = path.name.split("_")[0]
        entries.append(entry)
        (output_dir / entry["id"]).mkdir(parents=True, exist_ok=True)
        # generate コマンドで出力したIIIFマニフェスト（画像ファイルのある資料のみ）
        iiif_manifest = (
            iiif.manifest_url(base_url, entry["id"])
            if (output_dir / entry["id"] / iiif.MANIFEST_FILENAME).is_file()
            else None
        )
        files = entry_files(path)
        write_html(
            output_dir / entry["id"] / "ro-crate-preview.html",
            env.get_template("show.j2").render(
                entry=entry,
                files=files,
                signposting_links=signposting.links(entry, files, base_url),
                base_url=base_url,
                site_name=conf.site_name,
                mirador_url=conf.mirador_url,
                iiif_manifest=iiif_manifest,
            ),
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
            site_name=conf.site_name,
        ),
    )

    # 画像ファイルをコピーする
    shutil.copytree(templates / "images", output_dir / "images", dirs_exist_ok=True)
