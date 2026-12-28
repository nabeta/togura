import datetime
import re
import shutil
from pathlib import Path

import pytest

from togura import html


def test_filename():
    assert html.filename("https://example.jp/12345") == "12345"


# --- html.generate ---

BASE_URL = "https://repository.example.jp"
SITE_NAME = "テストリポジトリ"
MIRADOR_URL = "https://mirador.example.jp/mirador.min.js"


class StubConfig:
    site_name = SITE_NAME
    base_url = "https://config.example.jp"
    mirador_url = MIRADOR_URL


@pytest.fixture
def site(tmp_path, monkeypatch):
    """資料のフォルダと出力先のフォルダ"""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(html, "Config", StubConfig)
    data_dir = tmp_path / "work"
    data_dir.mkdir()
    return data_dir, tmp_path / "public"


def add_entry(data_dir: Path, name: str, title: str | None = "タイトル") -> Path:
    path = data_dir / name
    path.mkdir()
    content = f"title:\n- title: {title}\n  lang: ja\n" if title else ""
    (path / "jpcoar20.yaml").write_text(content + "type: other\n", encoding="utf-8")
    return path


def entry_links(index_html: str) -> list[str]:
    return re.findall(r'href="([^"]+)/ro-crate-preview.html"', index_html)


def test_generate_orders_by_entry_id(site):
    """一覧は登録番号の数値の降順（9 は 10・100 より後）"""
    data_dir, output_dir = site
    for name in ["9_a", "100_b", "10_c", "2_d"]:
        add_entry(data_dir, name)
    html.generate(data_dir, output_dir, BASE_URL, per_page=2)
    index1 = (output_dir / "index1.html").read_text(encoding="utf-8")
    index2 = (output_dir / "index2.html").read_text(encoding="utf-8")
    assert entry_links(index1) == ["100", "10"]
    assert entry_links(index2) == ["9", "2"]
    top = (output_dir / "index.html").read_text(encoding="utf-8")
    assert entry_links(top) == ["100", "10", "9", "2"]


def test_generate_recent_entries(site):
    """トップページには最近の登録10件を表示する"""
    data_dir, output_dir = site
    for i in range(1, 13):
        add_entry(data_dir, f"{i}_entry")
    html.generate(data_dir, output_dir, BASE_URL, per_page=5)
    top = (output_dir / "index.html").read_text(encoding="utf-8")
    assert entry_links(top) == [str(i) for i in range(12, 2, -1)]
    assert sorted(p.name for p in output_dir.glob("index*.html")) == [
        "index.html",
        "index1.html",
        "index2.html",
        "index3.html",
    ]


def test_generate_removes_stale_index_pages(site, caplog):
    """資料が減ってページ数が少なくなったら、残った一覧ページを削除する"""
    data_dir, output_dir = site
    for i in range(1, 6):
        add_entry(data_dir, f"{i}_entry")
    html.generate(data_dir, output_dir, BASE_URL, per_page=2)
    assert (output_dir / "index3.html").is_file()
    assert "削除しました" not in caplog.text
    # Toguraが出力しない名前のファイルは削除しない
    others = ["index03.html", "index-old.html", "about.html"]
    for name in others:
        (output_dir / name).write_text("")

    for i in range(1, 4):
        shutil.rmtree(data_dir / f"{i}_entry")
    html.generate(data_dir, output_dir, BASE_URL, per_page=2)
    assert sorted(p.name for p in output_dir.glob("*.html")) == sorted(
        ["index.html", "index1.html", *others]
    )
    for name in ["index2.html", "index3.html"]:
        assert f"{output_dir / name} を削除しました" in caplog.text

    # 資料がなくなったら、1ページ目も削除する
    for i in range(4, 6):
        shutil.rmtree(data_dir / f"{i}_entry")
    html.generate(data_dir, output_dir, BASE_URL, per_page=2)
    assert not (output_dir / "index1.html").exists()
    assert (output_dir / "index.html").is_file()


def test_generate_without_entries(site):
    """資料がなくても、トップページと画像ファイルを出力する"""
    data_dir, output_dir = site
    html.generate(data_dir, output_dir, BASE_URL)
    assert (output_dir / "index.html").is_file()
    assert (output_dir / "images" / "logo.png").is_file()
    assert not (output_dir / "index1.html").exists()


def test_generate_skips_entry_without_title(site):
    """タイトルのない資料は、エラーにせずスキップする"""
    data_dir, output_dir = site
    add_entry(data_dir, "1_a")
    add_entry(data_dir, "2_no_title", title=None)
    html.generate(data_dir, output_dir, BASE_URL)
    assert (output_dir / "1" / "ro-crate-preview.html").is_file()
    assert not (output_dir / "2").exists()


def test_generate_files_and_base_url(site):
    """詳細画面のファイルは名前順で、隠しファイルとフォルダは除く。引数の base_url を使用する"""
    data_dir, output_dir = site
    path = add_entry(data_dir, "1_a")
    (path / "b.pdf").write_bytes(b"%PDF")
    (path / "a.csv").write_text("x", encoding="utf-8")
    (path / ".DS_Store").write_bytes(b"\x00")
    (path / "subdir").mkdir()
    html.generate(data_dir, output_dir, BASE_URL)
    show = (output_dir / "1" / "ro-crate-preview.html").read_text(encoding="utf-8")
    assert re.findall(r'href="\./data/([^"]+)"', show) == ["a.csv", "b.pdf"]
    assert f"{BASE_URL}/1/ro-crate-preview.html" in show
    assert "config.example.jp" not in show


def test_generate_mirador_url(site):
    """IIIFマニフェストがあれば、設定の mirador_url からMiradorを読み込む"""
    data_dir, output_dir = site
    path = add_entry(data_dir, "1_a")
    with open(path / "jpcoar20.yaml", "a", encoding="utf-8") as f:
        f.write("file:\n- object_type: iiif\n  uri: https://example.jp/iiif/manifest\n")
    html.generate(data_dir, output_dir, BASE_URL)
    show = (output_dir / "1" / "ro-crate-preview.html").read_text(encoding="utf-8")
    assert f'<script src="{MIRADOR_URL}"></script>' in show


def test_generate_iiif_manifest(site):
    """出力したIIIFマニフェストがあれば、IIIFビューアで表示する"""
    data_dir, output_dir = site
    add_entry(data_dir, "1_a")
    add_entry(data_dir, "2_b")
    (output_dir / "1").mkdir(parents=True)
    (output_dir / "1" / "manifest.json").write_text("{}", encoding="utf-8")
    html.generate(data_dir, output_dir, BASE_URL)
    show1 = (output_dir / "1" / "ro-crate-preview.html").read_text(encoding="utf-8")
    show2 = (output_dir / "2" / "ro-crate-preview.html").read_text(encoding="utf-8")
    assert f'{{ manifestId: "{BASE_URL}/1/manifest.json" }}' in show1
    assert "iiif-viewer" not in show2
    # JaLC XMLなどと並べて、マニフェストへのリンクを表示する
    assert '<a href="manifest.json" rel="nofollow">IIIF Manifest</a>' in show1
    assert 'href="manifest.json"' not in show2


def test_template_dir(tmp_path, monkeypatch):
    """実行時のフォルダに templates があれば使用し、なければToguraのテンプレートを使用する"""
    monkeypatch.chdir(tmp_path)
    assert html.template_dir() == Path(html.__file__).parent / "templates"
    (tmp_path / "templates").mkdir()
    assert html.template_dir() == tmp_path / "templates"


def test_generate_uses_custom_templates(site):
    """テンプレートは、インポート時ではなく generate の実行時のフォルダから読み込む"""
    data_dir, output_dir = site
    shutil.copytree(
        Path(html.__file__).parent / "templates", data_dir.parent / "templates"
    )
    (data_dir.parent / "templates" / "index.j2").write_text(
        "カスタムのトップページ", encoding="utf-8"
    )
    html.generate(data_dir, output_dir, BASE_URL)
    assert (output_dir / "index.html").read_text(encoding="utf-8") == (
        "カスタムのトップページ"
    )


def test_now_is_set_when_generating():
    """最終更新日は、インポート時ではなく環境を作成した時の日時"""
    before = datetime.datetime.now(datetime.UTC)
    env = html.create_environment(Path(html.__file__).parent / "templates")
    now = env.globals["now"]
    assert isinstance(now, datetime.datetime)
    assert before <= now <= datetime.datetime.now(datetime.UTC)
