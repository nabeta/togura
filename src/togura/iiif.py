"""IIIF Presentation API 3.0 のマニフェストを出力する"""

import json
import logging
import mimetypes
from pathlib import Path
from urllib.parse import urljoin

from PIL import Image, UnidentifiedImageError

from togura import embargo
from togura.jpcoar import DATA_DIR

logger = logging.getLogger(__name__)

# 公開用のフォルダ（public/<登録番号>）に出力するマニフェストのファイル名
MANIFEST_FILENAME = "manifest.json"
PRESENTATION_CONTEXT = "http://iiif.io/api/presentation/3/context.json"


def image_files(data_dir: Path) -> list[tuple[Path, str, int, int]]:
    """資料のフォルダの画像ファイルの一覧。(パス, MIMEタイプ, 幅, 高さ) をファイル名の順に返す

    MIMEタイプが image/ で始まり、Pillowで大きさを読み取れるファイルのみを対象とする
    """
    images = []
    for path in sorted(Path(data_dir).iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        mime_type = mimetypes.guess_type(path.name)[0]
        if not mime_type or not mime_type.startswith("image/"):
            continue
        try:
            with Image.open(path) as image:
                width, height = image.size
        except (UnidentifiedImageError, OSError) as e:
            logger.warning(
                f"画像の大きさを読み取れないため、IIIFマニフェストに含めません: {path} ({e})"
            )
            continue
        images.append((path, mime_type, width, height))
    return images


def language_map(values: list[dict] | None) -> dict[str, list[str]]:
    """JPCOARの {title, lang} などの一覧を、IIIFの言語マップに変換する"""
    result: dict[str, list[str]] = {}
    for value in values or []:
        text = value.get("title")
        if not text:
            continue
        result.setdefault(value.get("lang") or "none", []).append(str(text))
    return result


def manifest_url(base_url: str, entry_id) -> str:
    """資料のマニフェストのURL"""
    return urljoin(base_url, f"{entry_id}/{MANIFEST_FILENAME}")


def build_manifest(entry: dict, images: list, base_url: str) -> dict:
    """資料のメタデータと画像ファイルの一覧から、マニフェストを作成する"""
    entry_url = urljoin(base_url, f"{entry['id']}/")
    manifest_id = manifest_url(base_url, entry["id"])

    canvases = []
    for number, (path, mime_type, width, height) in enumerate(images, start=1):
        canvas_id = f"{manifest_id}/canvas/{number}"
        canvases.append(
            {
                "id": canvas_id,
                "type": "Canvas",
                "label": {"none": [path.name]},
                "width": width,
                "height": height,
                "items": [
                    {
                        "id": f"{canvas_id}/page",
                        "type": "AnnotationPage",
                        "items": [
                            {
                                "id": f"{canvas_id}/page/annotation",
                                "type": "Annotation",
                                "motivation": "painting",
                                "target": canvas_id,
                                "body": {
                                    "id": urljoin(entry_url, f"{DATA_DIR}/{path.name}"),
                                    "type": "Image",
                                    "format": mime_type,
                                    "width": width,
                                    "height": height,
                                },
                            }
                        ],
                    }
                ],
            }
        )

    manifest = {
        "@context": PRESENTATION_CONTEXT,
        "id": manifest_id,
        "type": "Manifest",
        "label": language_map(entry.get("title")) or {"none": [str(entry["id"])]},
        "items": canvases,
        # 資料のページ（ro-crate-preview.html）へのリンク
        "homepage": [
            {
                "id": urljoin(entry_url, "ro-crate-preview.html"),
                "type": "Text",
                "format": "text/html",
                "label": {"none": [str(entry["id"])]},
            }
        ],
        "seeAlso": [
            {
                "id": urljoin(entry_url, "jpcoar20.xml"),
                "type": "Dataset",
                "format": "application/xml",
                "profile": "https://github.com/JPCOAR/schema/blob/master/2.0/",
            }
        ],
    }
    return manifest


def generate(data_dir, output_dir, entry: dict, base_url: str) -> Path | None:
    """資料のフォルダに画像ファイルがあれば、マニフェストを jpcoar20.xml と同じフォルダに出力する

    画像ファイルがない場合と、資料がエンバーゴ期間中の場合は出力せず、以前に出力したマニフェストがあれば削除する。
    出力したマニフェストのパスを返す（出力しなかった場合は None）
    """
    manifest_path = Path(output_dir) / str(entry["id"]) / MANIFEST_FILENAME
    images = [] if embargo.is_under_embargo(entry) else image_files(Path(data_dir))
    if not images:
        manifest_path.unlink(missing_ok=True)
        return None

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8") as file:
        json.dump(
            build_manifest(entry, images, base_url), file, ensure_ascii=False, indent=2
        )
    return manifest_path
