"""コレクション（名前が _ で始まるフォルダ）のテスト"""

import shutil
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

import pandas as pd
import pytest
from lxml import html as lxml_html
from resync import ChangeList, ResourceList
from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura import collection, html, importer, verify
from togura.cli import app, create_project_files, public_metadata_files

runner = CliRunner()
SAMPLE_YAML = (
    Path(__file__).resolve().parent.parent
    / "src/togura/samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
)
BASE_URL = "https://togura.example.jp"
ENTRY_PATHS = ["1", "kiyo/2", "kiyo/vol1/3"]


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


def test_generate_collections(project):
    result = generate()
    assert result.exit_code == 0, result.output
    assert "警告" not in result.output
    public = project / "public"
    assert collection.public_entry_paths(public) == ENTRY_PATHS
    for path in ENTRY_PATHS:
        assert (public / path / "data" / "fulltext.pdf").is_file()
        xml = (public / path / "jpcoar20.xml").read_text(encoding="utf-8")
        assert f"{BASE_URL}/{path}/ro-crate-preview.html" in xml
        assert f"{BASE_URL}/{path}/data/fulltext.pdf" in xml
        show = (public / path / "ro-crate-preview.html").read_text(encoding="utf-8")
        assert f"{BASE_URL}/{path}/data/fulltext.pdf" in show
    # コレクションの外には出力しない
    assert not (public / "2").exists()
    assert not (public / "_kiyo").exists()


def test_html_links(project):
    """トップページ・一覧ページ・詳細画面の相対リンクが、存在するファイルを指す"""
    (project / "work" / "_kiyo").rename(project / "work" / "_紀要 A")
    result = generate()
    assert result.exit_code == 0, result.output
    pages = list((project / "public").rglob("*.html"))
    assert len(pages) == 7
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


def test_collection_url_is_quoted(project):
    (project / "work" / "_kiyo").rename(project / "work" / "_紀要")
    assert generate().exit_code == 0
    xml = (project / "public/紀要/2/jpcoar20.xml").read_text(encoding="utf-8")
    assert f"{BASE_URL}/%E7%B4%80%E8%A6%81/2/ro-crate-preview.html" in xml


def test_generate_iiif_manifest(project):
    from PIL import Image

    Image.new("RGB", (10, 20)).save(project / "work/_kiyo/2_article/page1.png")
    assert generate().exit_code == 0
    manifest = (project / "public/kiyo/2/manifest.json").read_text(encoding="utf-8")
    assert f"{BASE_URL}/kiyo/2/manifest.json" in manifest


def test_only_first_underscore_is_removed(empty_project):
    add_entry(empty_project, "work/__my_collection/1_article")
    assert generate().exit_code == 0
    assert (empty_project / "public/_my_collection/1/jpcoar20.xml").is_file()


def test_empty_collection(empty_project):
    (empty_project / "work/_kiyo/_vol1").mkdir(parents=True)
    result = generate()
    assert result.exit_code == 0, result.output
    assert (empty_project / "public/kiyo/vol1").is_dir()


@pytest.mark.parametrize("path", ["work/kiyo", "work/_kiyo/vol1", "work/１_article"])
def test_invalid_directory_name(project, path):
    add_entry(project, path)
    result = generate()
    assert result.exit_code == 1
    assert "の名前の書式が正しくありません" in result.output
    assert str(project / path) in result.output
    assert not (project / "public" / "1").exists()


@pytest.mark.parametrize("name", ["_", "_.hidden", "_images", "_1"])
def test_invalid_collection_name(project, name):
    (project / "work" / name).mkdir()
    result = generate()
    assert result.exit_code == 1
    assert f"エラー: コレクションのフォルダ {name} の" in result.output
    assert not (project / "public" / "1").exists()


def test_numeric_collection_name(empty_project):
    """同じ番号の資料がなければ、年などの数字のコレクション名も使用できる"""
    add_entry(empty_project, "work/_2024/1_article")
    result = generate()
    assert result.exit_code == 0, result.output
    assert (empty_project / "public/2024/1/jpcoar20.xml").is_file()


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
    assert [r.uri for r in rl] == [f"{BASE_URL}/{p}/jpcoar20.xml" for p in ENTRY_PATHS]
    cl = ChangeList()
    cl.parse(str_data=(public / "changelist.xml").read_text(encoding="utf-8"))
    assert {(r.uri, r.change) for r in cl} == {
        *((f"{BASE_URL}/{p}/jpcoar20.xml", "updated") for p in ENTRY_PATHS),
        (f"{BASE_URL}/kiyo/4/jpcoar20.xml", "deleted"),
    }


def test_leftover_after_move(project):
    """資料やコレクションを移動すると、公開用のフォルダに残った移動前のフォルダを警告する"""
    assert generate().exit_code == 0
    shutil.move(project / "work/_kiyo/2_article", project / "work/2_article")
    shutil.move(project / "work/_kiyo/_vol1", project / "archive/_vol1")
    result = generate()
    assert result.exit_code == 0, result.output
    assert "資料のフォルダ public/kiyo/2 があります" in result.output
    assert "資料のフォルダ public/kiyo/vol1 があります" in result.output
    result = runner.invoke(app, ["verify"])
    assert "public/kiyo/2 があります" in result.output


def test_verify(project):
    assert generate().exit_code == 0
    assert runner.invoke(app, ["verify"]).exit_code == 0
    (project / "public/kiyo/2/data/fulltext.pdf").write_bytes(b"%PDX")
    (project / "work/_kiyo/_vol1/3_article/fulltext.pdf").unlink()
    result = runner.invoke(app, ["verify"])
    assert result.exit_code == 1
    assert "資料 kiyo/2 の公開用のファイル data/fulltext.pdf" in result.output
    assert "資料 work/_kiyo/_vol1/3_article のファイル fulltext.pdf" in result.output
    # --entry では登録番号で指定する
    assert runner.invoke(app, ["verify", "--entry", "1"]).exit_code == 0
    files = verify.public_files(project / "public", {"2"})
    assert files
    assert all(file.is_relative_to(project / "public/kiyo/2") for file in files)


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


def test_public_metadata_files(project):
    """validate コマンドは、コレクションの資料のXMLファイルもチェックする"""
    assert generate().exit_code == 0
    public = project / "public"
    assert public_metadata_files(public, "jpcoar20.xml") == [
        public / path / "jpcoar20.xml" for path in ENTRY_PATHS
    ]
    # 資料のファイルの名前が同じでも対象としない
    (public / "1/jalc.xml").unlink(missing_ok=True)
    (public / "1/data/jalc.xml").write_text("<root/>")
    assert not any(
        file.is_relative_to(public / "1")
        for file in public_metadata_files(public, "jalc.xml")
    )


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
    assert top["kiyo/index.html"] == "kiyo"
    # トップページには最上位のコレクションのみを表示する
    assert "kiyo/vol1/index.html" not in top

    # 直下のコレクションと資料のみを表示する
    kiyo = page_links(public / "kiyo/index.html")
    assert kiyo["vol1/index.html"] == "vol1"
    assert [link for link in kiyo if link.endswith("preview.html")] == [
        "2/ro-crate-preview.html"
    ]
    assert "../index.html" in kiyo

    vol1 = page_links(public / "kiyo/vol1/index.html")
    assert [link for link in vol1 if link.endswith("preview.html")] == [
        "3/ro-crate-preview.html"
    ]
    assert vol1["../index.html"] == "kiyo"
    assert vol1["../../index.html"] == "トップページ"

    # 詳細画面からコレクションの一覧ページへのリンク
    show = page_links(public / "kiyo/vol1/3/ro-crate-preview.html")
    assert show["../index.html"] == "vol1"
    assert show["../../../index.html"] == "トップページ"


def test_empty_collection_index_page(empty_project):
    (empty_project / "work/_kiyo").mkdir()
    assert generate().exit_code == 0
    page = (empty_project / "public/kiyo/index.html").read_text(encoding="utf-8")
    assert "このコレクションに直接登録されている資料はありません" in page


def test_no_collections(empty_project):
    add_entry(empty_project, "work/1_article")
    assert generate().exit_code == 0
    page = (empty_project / "public/index.html").read_text(encoding="utf-8")
    assert "コレクション" not in page


def test_templates_without_collection_page(project):
    """templates フォルダに collection.j2 がなければ、Toguraに含まれるものを使用する"""
    (project / "templates" / "collection.j2").unlink()
    result = generate()
    assert result.exit_code == 0, result.output
    assert (project / "public/kiyo/index.html").is_file()


def test_collection_index_pagination(empty_project):
    for number in range(1, 6):
        add_entry(empty_project, f"work/_kiyo/{number}_article")
    # ほかのコレクションの資料は件数に含めない
    add_entry(empty_project, "work/_kiyo/_vol1/6_article")
    public = empty_project / "public"
    html.generate(empty_project / "work", public, BASE_URL, per_page=2)

    names = ["index.html", "index2.html", "index3.html"]
    assert sorted(p.name for p in (public / "kiyo").glob("*.html")) == names
    pages = [page_links(public / "kiyo" / name) for name in names]
    entry_ids = [
        [link.split("/")[0] for link in page if link.endswith("preview.html")]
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
    second = (public / "kiyo/index2.html").read_text(encoding="utf-8")
    assert "5件中3件目から4件目までの登録を表示しています。" in second
    # 1ページに収まる場合は分けない
    assert [p.name for p in (public / "kiyo/vol1").glob("*.html")] == ["index.html"]
