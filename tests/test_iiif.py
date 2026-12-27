"""iiif.py のテスト"""

import json

from PIL import Image

from togura import iiif

BASE_URL = "https://togura.example.jp"
ENTRY = {"id": "1", "title": [{"title": "画像の資料", "lang": "ja"}]}


def make_image(path, size, fmt):
    Image.new("RGB", size).save(path, fmt)


def test_generate_image_files_only(tmp_path):
    """画像ファイルのみをキャンバスとし、jpcoar20.xml と同じフォルダに出力する"""
    data_dir = tmp_path / "work" / "1_image"
    data_dir.mkdir(parents=True)
    output_dir = tmp_path / "public"
    (data_dir / "jpcoar20.yaml").write_text("title: []\n", encoding="utf-8")
    (data_dir / "article.pdf").write_bytes(b"%PDF-1.4")
    make_image(data_dir / "b.png", (30, 40), "PNG")
    make_image(data_dir / "a.jpg", (100, 200), "JPEG")

    path = iiif.generate(data_dir, output_dir, ENTRY, BASE_URL)

    assert path is not None
    assert path == output_dir / "1" / iiif.MANIFEST_FILENAME
    manifest = json.loads(path.read_text(encoding="utf-8"))
    assert manifest["@context"] == iiif.PRESENTATION_CONTEXT
    assert manifest["type"] == "Manifest"
    assert manifest["id"] == f"{BASE_URL}/1/{iiif.MANIFEST_FILENAME}"
    assert manifest["label"] == {"ja": ["画像の資料"]}
    canvases = manifest["items"]
    assert [c["label"] for c in canvases] == [{"none": ["a.jpg"]}, {"none": ["b.png"]}]
    assert (canvases[0]["width"], canvases[0]["height"]) == (100, 200)
    body = canvases[0]["items"][0]["items"][0]["body"]
    assert body == {
        "id": f"{BASE_URL}/1/data/a.jpg",
        "type": "Image",
        "format": "image/jpeg",
        "width": 100,
        "height": 200,
    }
    assert canvases[1]["items"][0]["items"][0]["body"]["format"] == "image/png"


def test_generate_without_images(tmp_path):
    """画像ファイルがなければ出力せず、以前のマニフェストを削除する"""
    data_dir = tmp_path / "work" / "1_pdf"
    data_dir.mkdir(parents=True)
    (data_dir / "article.pdf").write_bytes(b"%PDF-1.4")
    stale = tmp_path / "public" / "1" / iiif.MANIFEST_FILENAME
    stale.parent.mkdir(parents=True)
    stale.write_text("{}", encoding="utf-8")

    assert iiif.generate(data_dir, tmp_path / "public", ENTRY, BASE_URL) is None
    assert not stale.exists()


def test_generate_skips_broken_image(tmp_path):
    """画像として読み込めないファイルは含めない"""
    data_dir = tmp_path / "work" / "1_broken"
    data_dir.mkdir(parents=True)
    (data_dir / "broken.png").write_bytes(b"not an image")

    assert iiif.generate(data_dir, tmp_path / "public", ENTRY, BASE_URL) is None
