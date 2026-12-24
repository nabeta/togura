"""公開用のフォルダに sitemap.xml と robots.txt を出力する"""

import datetime
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote, urlparse

from togura import collection

SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
SITEMAP_FILENAME = "sitemap.xml"
ROBOTS_FILENAME = "robots.txt"
# Toguraが作成した robots.txt の目印。この行がない robots.txt は上書きしない
ROBOTS_MARKER = "# このファイルはToguraが作成しました。"
# 一覧ページ（index1.html など）のファイル名
INDEX_PAGE_PATTERN = re.compile(r"^index(\d+)\.html$")
ENTRY_PAGE_FILENAME = "ro-crate-preview.html"


def page_url(base_url: str, path: str = "") -> str:
    """公開用のフォルダのファイルのURL。テンプレートと同じく base_url と / でつなぐ"""
    return f"{base_url.rstrip('/')}/{path}"


def mtime(path: Path) -> str:
    """ファイルの更新日時（UTC、W3C Datetime形式）"""
    return datetime.datetime.fromtimestamp(
        os.path.getmtime(path), datetime.UTC
    ).isoformat(timespec="seconds")


def entry_pages(data_dir: Path, output_dir: Path) -> list[tuple[str, Path]]:
    """詳細画面を出力した資料の (登録番号, jpcoar20.yaml のパス) の一覧。コレクションの中の資料も含む

    HTMLは generate のたびに作成し直すため、更新日時には work フォルダの
    jpcoar20.yaml の更新日時を使用する（ResourceSyncの変更リストと同じ）
    """
    pages = []
    for entry_dir in collection.entry_dirs(Path(data_dir)):
        yaml_path = entry_dir / "jpcoar20.yaml"
        if not yaml_path.is_file():
            continue
        entry_id = collection.entry_id_of(entry_dir)
        # タイトルがない資料などは詳細画面を出力しないため、含めない
        if (output_dir / entry_id / ENTRY_PAGE_FILENAME).is_file():
            pages.append((entry_id, yaml_path))
    return sorted(pages, key=lambda page: int(page[0]))


def index_pages(output_dir: Path) -> list[str]:
    """一覧ページ（index1.html など）のファイル名の一覧（ページ番号順）"""
    names = [
        path.name
        for path in output_dir.iterdir()
        if path.is_file() and INDEX_PAGE_PATTERN.match(path.name)
    ]
    return sorted(names, key=lambda name: int(INDEX_PAGE_PATTERN.match(name)[1]))


def collection_pages(data_dir: Path, output_dir: Path) -> list[str]:
    """work フォルダにあるコレクションの一覧ページの、公開用のフォルダからの相対パスの一覧

    最上位のコレクションの一覧ページ（collections/index.html）も含む。コレクションがなければ空のリスト
    """
    paths = collection.public_paths(data_dir)
    if not paths:
        return []
    pages = []
    for path in [collection.COLLECTIONS_DIR, *paths]:
        directory = output_dir / path
        if not directory.is_dir():
            continue
        # 1ページ目は index.html、2ページ目以降は index2.html など
        names = [n for n in ["index.html"] if (directory / n).is_file()]
        pages += [f"{path}/{name}" for name in [*names, *index_pages(directory)]]
    return pages


def build_sitemap(data_dir, output_dir, base_url) -> ET.ElementTree:
    """トップページ、一覧ページ、コレクションの一覧ページ、資料の詳細画面のURLを含むサイトマップ"""
    data_dir, output_dir = Path(data_dir), Path(output_dir)
    ET.register_namespace("", SITEMAP_NS)
    urlset = ET.Element(f"{{{SITEMAP_NS}}}urlset")

    def add_url(loc: str, lastmod: str | None = None):
        url = ET.SubElement(urlset, f"{{{SITEMAP_NS}}}url")
        ET.SubElement(url, f"{{{SITEMAP_NS}}}loc").text = loc
        if lastmod:
            ET.SubElement(url, f"{{{SITEMAP_NS}}}lastmod").text = lastmod

    entries = entry_pages(data_dir, output_dir)
    # トップページと一覧ページの更新日時は、最も新しく更新した資料の更新日時とする
    latest = max((mtime(path) for _, path in entries), default=None)
    add_url(page_url(base_url), latest)
    for name in index_pages(output_dir):
        add_url(page_url(base_url, name), latest)
    for path in collection_pages(data_dir, output_dir):
        add_url(page_url(base_url, quote(path)), latest)
    for entry_id, yaml_path in entries:
        add_url(
            page_url(base_url, f"{entry_id}/{ENTRY_PAGE_FILENAME}"), mtime(yaml_path)
        )

    tree = ET.ElementTree(urlset)
    ET.indent(tree)
    return tree


def robots_txt(base_url: str) -> str:
    """すべてのクローラにクロールを許可し、サイトマップの場所を示す robots.txt"""
    return (
        f"{ROBOTS_MARKER}\n"
        "User-agent: *\n"
        "Allow: /\n"
        "\n"
        f"Sitemap: {page_url(base_url, SITEMAP_FILENAME)}\n"
    )


def is_root_url(base_url: str) -> bool:
    """base_url がサイトのルート（パスなし）かどうか"""
    return urlparse(base_url).path.strip("/") == ""


def generate(data_dir, output_dir, base_url) -> list[str]:
    """sitemap.xml と robots.txt を出力し、警告のメッセージの一覧を返す

    robots.txt は、Toguraが作成したもの（目印の行があるもの）か、存在しない場合のみ出力する
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    warnings = []

    build_sitemap(data_dir, output_dir, base_url).write(
        output_dir / SITEMAP_FILENAME, encoding="utf-8", xml_declaration=True
    )

    robots_path = output_dir / ROBOTS_FILENAME
    if robots_path.is_file() and ROBOTS_MARKER not in robots_path.read_text(
        encoding="utf-8"
    ):
        warnings.append(
            f"public/{ROBOTS_FILENAME} はToguraが作成したものではないため、上書きしませんでした。"
            f"サイトマップを登録する場合は、「Sitemap: {page_url(base_url, SITEMAP_FILENAME)}」の行を追加してください。"
        )
    else:
        robots_path.write_text(robots_txt(base_url), encoding="utf-8")

    if not is_root_url(base_url):
        warnings.append(
            f"トップページのURL（{base_url}）がサイトのルートではないため、"
            f"public/{ROBOTS_FILENAME} はクローラに読み込まれません。"
            "必要に応じて、サイトのルートの robots.txt にサイトマップのURLを追加してください。"
        )
    return warnings
