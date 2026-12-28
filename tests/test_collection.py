"""コレクション（名前が _ で始まるフォルダ）のテスト"""

import shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

import pandas as pd
import pytest
from lxml import html as lxml_html
from resync import ChangeList, ResourceList
from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura import collection, html, importer, sitemap, verify
from togura.cli import app, create_project_files

runner = CliRunner()
SAMPLE_YAML = (
    Path(__file__).resolve().parent.parent
    / "src/togura/samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
)
BASE_URL = "https://togura.example.jp"
ENTRY_IDS = ["1", "2", "3"]


def add_entry(project: Path, path: str) -> Path:
    entry_dir = project / path
    entry_dir.mkdir(parents=True)
    shutil.copy(SAMPLE_YAML, entry_dir / "jpcoar20.yaml")
    (entry_dir / "fulltext.pdf").write_bytes(b"%PDF")
    return entry_dir


@pytest.fixture
def empty_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    create_project_files(tmp_path)
    with open(tmp_path / "config.yaml", "w", encoding="utf-8") as f:
        YAML().dump(
            {
                "organization": "鳥座大学",
                "site_name": "鳥座大学機関リポジトリ",
                "base_url": BASE_URL,
                "email": "",
                "jalc_site_id": "SI/togura.dummy",
                "logo_filename": "logo.png",
            },
            f,
        )
    return tmp_path


@pytest.fixture
def project(empty_project):
    add_entry(empty_project, "work/1_article")
    add_entry(empty_project, "work/_kiyo/2_article")
    add_entry(empty_project, "work/_kiyo/_vol1/3_article")
    return empty_project


def generate():
    return runner.invoke(app, ["generate"])


def test_generate_collections(project, caplog):
    result = generate()
    assert result.exit_code == 0, result.output
    assert "があります" not in caplog.text
    public = project / "public"
    # 資料はすべて、公開用のフォルダの直下に出力する
    for path in ENTRY_IDS:
        assert (public / path / "data" / "fulltext.pdf").is_file()
        xml = (public / path / "jpcoar20.xml").read_text(encoding="utf-8")
        assert f"{BASE_URL}/{path}/ro-crate-preview.html" in xml
        assert f"{BASE_URL}/{path}/data/fulltext.pdf" in xml
        show = (public / path / "ro-crate-preview.html").read_text(encoding="utf-8")
        assert f"{BASE_URL}/{path}/data/fulltext.pdf" in show
    assert sorted(p.name for p in public.iterdir() if p.is_dir()) == [
        ".well-known",
        *ENTRY_IDS,
        "collections",
        "images",
    ]
    # コレクションのフォルダには、一覧ページのみを出力する
    collections_dir = public / "collections"
    assert sorted(
        p.relative_to(collections_dir).as_posix()
        for p in collections_dir.rglob("*")
        if p.is_file()
    ) == ["index.html", "kiyo/index.html", "kiyo/vol1/index.html"]


def test_html_links(project):
    """トップページ・一覧ページ・詳細画面の相対リンクが、存在するファイルを指す"""
    (project / "work" / "_kiyo").rename(project / "work" / "_紀要 A")
    result = generate()
    assert result.exit_code == 0, result.output
    pages = list((project / "public").rglob("*.html"))
    assert len(pages) == 8
    entry_links = set()
    for page in pages:
        tree = lxml_html.parse(str(page))
        for link in tree.xpath("//a/@href | //img/@src"):
            if "://" in link:
                continue
            target = (page.parent / unquote(link)).resolve()
            assert target.is_file(), (page, link)
            if page.parent.name == "public" and link.endswith("ro-crate-preview.html"):
                entry_links.add(link)
    assert len(entry_links) == 3


def test_generate_iiif_manifest(project):
    from PIL import Image

    Image.new("RGB", (10, 20)).save(project / "work/_kiyo/2_article/page1.png")
    assert generate().exit_code == 0
    manifest = (project / "public/2/manifest.json").read_text(encoding="utf-8")
    assert f"{BASE_URL}/2/manifest.json" in manifest


def test_only_first_underscore_is_removed(empty_project):
    add_entry(empty_project, "work/__my_collection/1_article")
    assert generate().exit_code == 0
    assert (empty_project / "public/collections/_my_collection/index.html").is_file()


def test_empty_collection(empty_project):
    (empty_project / "work/_kiyo/_vol1").mkdir(parents=True)
    result = generate()
    assert result.exit_code == 0, result.output
    assert (empty_project / "public/collections/kiyo/vol1").is_dir()


@pytest.mark.parametrize("path", ["work/kiyo", "work/_kiyo/vol1", "work/１_article"])
def test_invalid_directory_name(project, path):
    add_entry(project, path)
    result = generate()
    assert result.exit_code == 1
    assert "の名前の書式が正しくありません" in result.output
    assert str(project / path) in result.output
    assert not (project / "public" / "1").exists()


@pytest.mark.parametrize("name", ["_", "_.hidden", "_kiyo/_"])
def test_invalid_collection_name(project, name):
    (project / "work" / name).mkdir()
    result = generate()
    assert result.exit_code == 1
    assert f"エラー: コレクションのフォルダ {Path(name).name} の" in result.output
    assert not (project / "public" / "1").exists()


def test_numeric_collection_name(empty_project):
    """年などの数字のコレクション名も使用できる。コレクションの外の登録番号とは重複しない"""
    add_entry(empty_project, "work/_2024/1_article")
    add_entry(empty_project, "work/2024_article")
    result = generate()
    assert result.exit_code == 0, result.output
    assert (empty_project / "public/collections/2024/index.html").is_file()


def test_duplicate_entry_id_in_collections(project):
    add_entry(project, "work/_other/2_article")
    result = generate()
    assert result.exit_code == 1
    assert "登録番号 2 が重複しています" in result.output


def test_file_in_collection(project):
    (project / "work/_kiyo/memo.txt").write_text("memo")
    result = generate()
    assert result.exit_code == 1
    assert "work フォルダにファイル _kiyo/memo.txt があります" in result.output


def test_resourcesync(project):
    add_entry(project, "trash/_kiyo/4_article")
    assert generate().exit_code == 0
    public = project / "public"
    rl = ResourceList()
    rl.parse(str_data=(public / "resourcelist.xml").read_text(encoding="utf-8"))
    assert [r.uri for r in rl] == [f"{BASE_URL}/{p}/jpcoar20.xml" for p in ENTRY_IDS]
    cl = ChangeList()
    cl.parse(str_data=(public / "changelist.xml").read_text(encoding="utf-8"))
    assert {(r.uri, r.change) for r in cl} == {
        *((f"{BASE_URL}/{p}/jpcoar20.xml", "updated") for p in ENTRY_IDS),
        (f"{BASE_URL}/4/jpcoar20.xml", "deleted"),
    }


def test_move_between_collections(project, caplog):
    """資料を移動してもURLは変わらない。work フォルダにないコレクションのフォルダは警告する"""
    assert generate().exit_code == 0
    shutil.move(project / "work/_kiyo/2_article", project / "work/2_article")
    shutil.move(project / "work/_kiyo/_vol1", project / "archive/_vol1")
    result = generate()
    assert result.exit_code == 0, result.output
    message = "コレクションのフォルダ public/collections/kiyo/vol1 があります"
    assert message in caplog.text
    # 取り下げた資料は、これまでと同じく警告する
    assert "資料のフォルダ public/3 があります" in caplog.text
    assert "public/2 があります" not in caplog.text
    caplog.clear()
    runner.invoke(app, ["verify"])
    assert message in caplog.text
    caplog.clear()
    runner.invoke(app, ["verify", "--entry", "1"])
    assert message not in caplog.text


def test_verify(project):
    assert generate().exit_code == 0
    assert runner.invoke(app, ["verify"]).exit_code == 0
    (project / "public/2/data/fulltext.pdf").write_bytes(b"%PDX")
    (project / "work/_kiyo/_vol1/3_article/fulltext.pdf").unlink()
    result = runner.invoke(app, ["verify"])
    assert result.exit_code == 1
    assert "資料 2 の公開用のファイル data/fulltext.pdf" in result.output
    assert "資料 work/_kiyo/_vol1/3_article のファイル fulltext.pdf" in result.output
    # --entry では登録番号で指定する
    assert runner.invoke(app, ["verify", "--entry", "1"]).exit_code == 0
    files = verify.public_files(project / "public", {"2"})
    assert files
    assert all(file.is_relative_to(project / "public/2") for file in files)


def test_check_expired_embargo(project):
    path = project / "work/_kiyo/2_article/jpcoar20.yaml"
    yaml = YAML()
    with open(path, encoding="utf-8") as f:
        entry = yaml.load(f)
    entry["access_rights"] = "embargoed access"
    entry["date"] = [{"date": "2020-01-01", "date_type": "Available"}]
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(entry, f)
    result = runner.invoke(app, ["check-expired-embargo"])
    assert "_kiyo/2_article/jpcoar20.yaml" in result.output
    # --update で、コレクションの中の資料も更新する
    result = runner.invoke(app, ["check-expired-embargo", "--update"])
    assert result.exit_code == 0, result.output
    assert runner.invoke(app, ["check-expired-embargo"]).output == ""


def test_import_skips_entry_in_collection(project):
    """コレクションに同じ登録番号の資料があれば、メタデータを作成しない"""
    pd.DataFrame({"id": [3], "url": ["https://doi.org/10.1234/a"]}).to_excel(
        "work_id.xlsx", index=False
    )
    with patch.object(importer, "entry_from_openalex") as fetch:
        assert importer.import_from_work_id("work_id.xlsx") == []
    fetch.assert_not_called()


def page_links(path: Path) -> dict[str, str]:
    """HTMLファイルの相対リンクのURLとテキスト"""
    tree = lxml_html.parse(str(path))
    return {
        a.get("href"): " ".join(a.text_content().split())
        for a in tree.xpath("//a[@href]")
        if "://" not in a.get("href")
    }


def test_collection_index_pages(project):
    assert generate().exit_code == 0
    public = project / "public"

    top = page_links(public / "index.html")
    assert top["collections/kiyo/index.html"] == "kiyo"
    # トップページには最上位のコレクションのみを表示する
    assert "collections/kiyo/vol1/index.html" not in top

    # 直下のコレクションと資料のみを表示する
    kiyo = page_links(public / "collections/kiyo/index.html")
    assert kiyo["vol1/index.html"] == "vol1"
    assert [link for link in kiyo if link.endswith("preview.html")] == [
        "../../2/ro-crate-preview.html"
    ]
    assert kiyo["../../index.html"] == "トップページ"
    assert kiyo["../index.html"] == "コレクションの一覧"

    # 最上位のコレクションの一覧ページ
    collections = page_links(public / "collections/index.html")
    assert collections["kiyo/index.html"] == "kiyo"
    assert "kiyo/vol1/index.html" not in collections
    assert collections["../index.html"] == "トップページ"

    vol1 = page_links(public / "collections/kiyo/vol1/index.html")
    assert [link for link in vol1 if link.endswith("preview.html")] == [
        "../../../3/ro-crate-preview.html"
    ]
    assert vol1["../index.html"] == "kiyo"
    assert vol1["../../../index.html"] == "トップページ"

    # 詳細画面からコレクションの一覧ページへのリンク
    show = page_links(public / "3/ro-crate-preview.html")
    assert show["../collections/kiyo/vol1/index.html"] == "vol1"
    assert show["../index.html"] == "トップページ"


def test_empty_collection_index_page(empty_project):
    (empty_project / "work/_kiyo").mkdir()
    assert generate().exit_code == 0
    page = (empty_project / "public/collections/kiyo/index.html").read_text(
        encoding="utf-8"
    )
    assert "このコレクションに直接登録されている資料はありません" in page


def test_no_collections(empty_project):
    add_entry(empty_project, "work/1_article")
    assert generate().exit_code == 0
    page = (empty_project / "public/index.html").read_text(encoding="utf-8")
    assert "コレクション" not in page
    assert not (empty_project / "public/collections").exists()


def test_templates_without_collection_page(project):
    """templates フォルダに collection.j2 がなければ、Toguraに含まれるものを使用する"""
    (project / "templates" / "collection.j2").unlink()
    (project / "templates" / "collections.j2").unlink()
    result = generate()
    assert result.exit_code == 0, result.output
    assert (project / "public/collections/index.html").is_file()
    assert (project / "public/collections/kiyo/index.html").is_file()


def test_collection_index_pagination(empty_project):
    for number in range(1, 6):
        add_entry(empty_project, f"work/_kiyo/{number}_article")
    # ほかのコレクションの資料は件数に含めない
    add_entry(empty_project, "work/_kiyo/_vol1/6_article")
    public = empty_project / "public"
    html.generate(empty_project / "work", public, BASE_URL, per_page=2)

    names = ["index.html", "index2.html", "index3.html"]
    assert sorted(p.name for p in (public / "collections/kiyo").glob("*.html")) == names
    pages = [page_links(public / "collections/kiyo" / name) for name in names]
    entry_ids = [
        [link.split("/")[-2] for link in page if link.endswith("preview.html")]
        for page in pages
    ]
    assert entry_ids == [["5", "4"], ["3", "2"], ["1"]]

    def navigation(page):
        links = {text: link for link, text in page.items()}
        return links.get("前のページ"), links.get("次のページ")

    assert [navigation(page) for page in pages] == [
        (None, "index2.html"),
        ("index.html", "index3.html"),
        ("index2.html", None),
    ]
    second = (public / "collections/kiyo/index2.html").read_text(encoding="utf-8")
    assert "5件中3件目から4件目までの登録を表示しています。" in second
    # 1ページに収まる場合は分けない
    assert [p.name for p in (public / "collections/kiyo/vol1").glob("*.html")] == [
        "index.html"
    ]


def test_remove_stale_collection_pages(empty_project):
    """コレクションの資料が減ってページ数が少なくなったら、残った一覧ページを削除する"""
    for number in range(1, 6):
        add_entry(empty_project, f"work/_kiyo/{number}_article")
    public = empty_project / "public"
    collection_dir = public / "collections/kiyo"

    def page_names():
        html.generate(empty_project / "work", public, BASE_URL, per_page=2)
        return sorted(p.name for p in collection_dir.glob("*.html"))

    assert page_names() == ["index.html", "index2.html", "index3.html"]
    for number in range(1, 4):
        shutil.rmtree(empty_project / f"work/_kiyo/{number}_article")
    assert page_names() == ["index.html"]
    # 資料がなくなっても、1ページ目は残す
    for number in range(4, 6):
        shutil.rmtree(empty_project / f"work/_kiyo/{number}_article")
    assert page_names() == ["index.html"]


def test_leftover_removed_collection(project, caplog):
    """最上位のコレクションを work フォルダから削除すると、公開用のフォルダに残ったフォルダを警告する"""
    assert generate().exit_code == 0
    shutil.move(project / "work/_kiyo", project / "archive/_kiyo")
    result = generate()
    assert result.exit_code == 0, result.output
    assert "コレクションのフォルダ public/collections/kiyo があります" in caplog.text
    assert "public/collections があります" not in caplog.text
    # 一覧ページには、削除したコレクションへのリンクを残さない
    links = page_links(project / "public/collections/index.html")
    assert "kiyo/index.html" not in links


def test_sitemap(project):
    """サイトマップに、コレクションの一覧ページとコレクションの中の資料を含める"""
    (project / "work/_kiyo/_vol1").rename(project / "work/_kiyo/_第1巻")
    assert generate().exit_code == 0
    # 2ページ目の一覧ページ。generate コマンドは不要な一覧ページを削除するため、出力後に作成する
    (project / "public/collections/kiyo/index2.html").write_text("")
    sitemap.generate(project / "work", project / "public", BASE_URL)
    root = ET.parse(project / "public/sitemap.xml").getroot()
    locs = []
    for loc in root.iter(f"{{{sitemap.SITEMAP_NS}}}loc"):
        assert loc.text is not None
        locs.append(loc.text.removeprefix(f"{BASE_URL}/"))
    assert locs == [
        "",
        "index1.html",
        "collections/index.html",
        "collections/kiyo/index.html",
        "collections/kiyo/index2.html",
        "collections/kiyo/%E7%AC%AC1%E5%B7%BB/index.html",
        *(f"{entry_id}/ro-crate-preview.html" for entry_id in ENTRY_IDS),
    ]


def write_collection_file(directory: Path, text: str, encoding="utf-8") -> Path:
    path = directory / "collection.yaml"
    path.write_text(text, encoding=encoding)
    return path


def collection_page(project: Path, path: str):
    return lxml_html.parse(str(project / "public/collections" / path)).getroot()


def texts(page, xpath):
    return [(e.get("lang"), e.text) for e in page.xpath(xpath)]


def test_collection_sample(empty_project):
    """サンプルの collection.yaml のタイトルと説明を、コレクションの一覧ページに表示する"""
    shutil.copytree(
        empty_project / "samples/_test_collection",
        empty_project / "work/_test_collection",
    )
    result = generate()
    assert result.exit_code == 0, result.output
    page = collection_page(empty_project, "test_collection/index.html")
    assert page.findtext(".//title") == ("テストコレクション | 鳥座大学機関リポジトリ")
    assert texts(page, "//h1") == [("ja", "テストコレクション")]
    assert texts(page, "//p[@lang]") == [
        ("en", "Test collection"),
        ("ja", "テスト用のコレクションです。"),
        ("en", "This is a test collection."),
    ]


def test_collection_title_and_description(project):
    write_collection_file(
        project / "work/_kiyo",
        "title:\n  en: Bulletin <A&B>\n"
        "description:\n  ja: |\n    紀要の説明です。\n    <b>年1回</b>発行しています。\n",
    )
    result = generate()
    assert result.exit_code == 0, result.output

    # HTMLのタグはエスケープし、改行は保持する
    page = collection_page(project, "kiyo/index.html")
    assert texts(page, "//h1") == [("en", "Bulletin <A&B>")]
    assert texts(page, "//p[@lang]") == [
        ("ja", "紀要の説明です。\n<b>年1回</b>発行しています。")
    ]

    # collection.yaml のないコレクションでは、フォルダ名を表示する
    page = collection_page(project, "kiyo/vol1/index.html")
    assert texts(page, "//h1") == [(None, "vol1")]
    assert texts(page, "//p[@lang]") == []
    # collection.yaml は公開用のフォルダにコピーしない
    assert list((project / "public").rglob("collection.yaml")) == []


def test_collection_title_in_links(project):
    """コレクションへのリンクには最初の言語のタイトルを表示し、URLにはフォルダ名を使用する"""
    write_collection_file(
        project / "work/_kiyo", "title:\n  ja: 紀要 <A&B>\n  en: Bulletin\n"
    )
    write_collection_file(project / "work/_kiyo/_vol1", "title:\n  ja: 第1巻\n")
    result = generate()
    assert result.exit_code == 0, result.output

    public = project / "public"
    assert page_links(public / "index.html")["collections/kiyo/index.html"] == (
        "紀要 <A&B>"
    )
    collections = page_links(public / "collections/index.html")
    assert collections["kiyo/index.html"] == "紀要 <A&B>"
    kiyo = page_links(public / "collections/kiyo/index.html")
    assert kiyo["vol1/index.html"] == "第1巻"
    assert kiyo["../index.html"] == "コレクションの一覧"
    vol1 = page_links(public / "collections/kiyo/vol1/index.html")
    assert vol1["../index.html"] == "紀要 <A&B>"
    show = page_links(public / "3/ro-crate-preview.html")
    assert show["../collections/kiyo/vol1/index.html"] == "第1巻"


@pytest.mark.parametrize(
    ("text", "titles", "descriptions"),
    [
        ("", {}, {}),
        ("title:\ndescription:\n", {}, {}),
        ("title:\n  ja: 紀要\n  en:\n", {"ja": "紀要"}, {}),
        ("description:\n  ja: 説明\n", {}, {"ja": "説明"}),
        ('title:\n  ja: "2024"\n', {"ja": "2024"}, {}),
    ],
)
def test_load_collection_info(tmp_path, text, titles, descriptions):
    directory = tmp_path / "_kiyo"
    directory.mkdir()
    write_collection_file(directory, text)
    assert collection.load_info(directory) == collection.CollectionInfo(
        titles, descriptions
    )


@pytest.mark.parametrize(
    ("text", "encoding", "message"),
    [
        ("title: [\n", "utf-8", "YAMLの書式が正しくありません"),
        ("紀要\n", "utf-8", "書式が正しくありません"),
        ("title: 紀要\n", "utf-8", "title の書式が正しくありません"),
        ("title:\n  ja: 2024\n", "utf-8", "title の ja が文字列ではありません"),
        ("description: [説明]\n", "utf-8", "description の書式が正しくありません"),
        ("title:\n  ja: 紀要\n", "cp932", "文字コードがUTF-8ではありません"),
    ],
)
def test_invalid_collection_file(project, text, encoding, message):
    """collection.yaml が正しくなければ、ファイルを出力する前にエラーを表示して終了する"""
    path = write_collection_file(project / "work/_kiyo/_vol1", text, encoding)
    result = generate()
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "エラー: コレクションの collection.yaml の" in result.output
    assert message in result.output
    assert str(path) in result.output
    assert not (project / "public/1").exists()


def test_collection_file_outside_collection(project):
    """コレクションではない work フォルダの直下の collection.yaml は、ほかのファイルと同じくエラーにする"""
    write_collection_file(project / "work", "title: 紀要\n")
    result = generate()
    assert result.exit_code == 1
    assert "work フォルダにファイル collection.yaml があります" in result.output
