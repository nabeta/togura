"""sitemap.py のテスト"""

import datetime
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from togura import sitemap

BASE_URL = "https://togura.example.jp"
NS = {"sm": sitemap.SITEMAP_NS}


def utc(*args):
    return datetime.datetime(*args, tzinfo=datetime.UTC)


def add_entry(work: Path, public: Path, name: str, modified, page=True):
    """work フォルダの資料と、公開用のフォルダの詳細画面を作成する"""
    entry_dir = work / name
    entry_dir.mkdir(parents=True)
    yaml_path = entry_dir / "jpcoar20.yaml"
    yaml_path.write_text("title:\n- title: テスト\n", encoding="utf-8")
    os.utime(yaml_path, (modified.timestamp(), modified.timestamp()))
    if page:
        entry_id = name.split("_")[0]
        (public / entry_id).mkdir(parents=True)
        (public / entry_id / "ro-crate-preview.html").write_text("", encoding="utf-8")


@pytest.fixture
def dirs(tmp_path):
    work, public = tmp_path / "work", tmp_path / "public"
    work.mkdir()
    public.mkdir()
    for name in ["index.html", "index1.html", "index2.html", "index10.html"]:
        (public / name).write_text("", encoding="utf-8")
    add_entry(work, public, "10_newest", utc(2025, 4, 1))
    add_entry(work, public, "2_new", utc(2025, 3, 1))
    add_entry(work, public, "1_old", utc(2024, 1, 10))
    # 詳細画面を出力していない資料（タイトルがないなど）
    add_entry(work, public, "3_untitled", utc(2025, 5, 1), page=False)
    # 隠しフォルダ
    (work / ".git").mkdir()
    return work, public


def urls(public: Path) -> list[tuple[str, str | None]]:
    root = ET.parse(public / "sitemap.xml").getroot()
    return [
        (
            url.findtext("sm:loc", default="", namespaces=NS),
            url.findtext("sm:lastmod", namespaces=NS),
        )
        for url in root.findall("sm:url", NS)
    ]


def test_sitemap(dirs):
    work, public = dirs
    assert sitemap.generate(work, public, BASE_URL) == []
    latest = "2025-04-01T00:00:00+00:00"
    assert urls(public) == [
        (f"{BASE_URL}/", latest),
        (f"{BASE_URL}/index1.html", latest),
        (f"{BASE_URL}/index2.html", latest),
        (f"{BASE_URL}/index10.html", latest),
        (f"{BASE_URL}/1/ro-crate-preview.html", "2024-01-10T00:00:00+00:00"),
        (f"{BASE_URL}/2/ro-crate-preview.html", "2025-03-01T00:00:00+00:00"),
        (f"{BASE_URL}/10/ro-crate-preview.html", latest),
    ]
    assert (
        (public / "sitemap.xml")
        .read_text(encoding="utf-8")
        .startswith("<?xml version='1.0' encoding='utf-8'?>")
    )


def test_sitemap_trailing_slash(dirs):
    work, public = dirs
    sitemap.generate(work, public, f"{BASE_URL}/")
    assert urls(public)[0][0] == f"{BASE_URL}/"
    assert (f"{BASE_URL}/1/ro-crate-preview.html") in [loc for loc, _ in urls(public)]


def test_sitemap_without_entries(tmp_path):
    work, public = tmp_path / "work", tmp_path / "public"
    work.mkdir()
    sitemap.generate(work, public, BASE_URL)
    assert urls(public) == [(f"{BASE_URL}/", None)]


def test_robots_txt(dirs):
    work, public = dirs
    sitemap.generate(work, public, BASE_URL)
    robots = (public / "robots.txt").read_text(encoding="utf-8")
    assert "User-agent: *" in robots
    assert f"Sitemap: {BASE_URL}/sitemap.xml" in robots
    # Toguraが作成した robots.txt は、次回以降も上書きする
    assert sitemap.generate(work, public, "https://repo.example.jp") == []
    robots = (public / "robots.txt").read_text(encoding="utf-8")
    assert "Sitemap: https://repo.example.jp/sitemap.xml" in robots


def test_robots_txt_not_overwritten(dirs):
    work, public = dirs
    (public / "robots.txt").write_text("User-agent: *\nDisallow:\n", encoding="utf-8")
    warnings = sitemap.generate(work, public, BASE_URL)
    assert (public / "robots.txt").read_text(encoding="utf-8") == (
        "User-agent: *\nDisallow:\n"
    )
    assert len(warnings) == 1
    assert f"Sitemap: {BASE_URL}/sitemap.xml" in warnings[0]


def test_warns_non_root_base_url(dirs):
    work, public = dirs
    warnings = sitemap.generate(work, public, "https://example.jp/repo")
    assert len(warnings) == 1
    assert "サイトのルートではない" in warnings[0]
    robots = (public / "robots.txt").read_text(encoding="utf-8")
    assert "Sitemap: https://example.jp/repo/sitemap.xml" in robots
    assert urls(public)[0][0] == "https://example.jp/repo/"
