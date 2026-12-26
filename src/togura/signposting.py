"""資料の詳細画面に出力する、FAIR SignpostingプロファイルのLevel 1のリンク

https://signposting.org/FAIR/

詳細画面（ro-crate-preview.html）をランディングページとし、永続的識別子・著者・ライセンス・
メタデータ・本文ファイルなどへのリンクを、head要素の中のlink要素で出力する。Level 1で推奨されている、
本文ファイルとメタデータのファイルからのリンクは、WebサーバのHTTPヘッダの設定が必要なため対象外とする
"""

import mimetypes
import re
from urllib.parse import quote

from togura.jpcoar import DATA_DIR

ABOUT_PAGE = "https://schema.org/AboutPage"
JPCOAR_PROFILE = "https://github.com/JPCOAR/schema/blob/master/2.0/"
RO_CRATE_PROFILE = "https://w3id.org/ro/crate"
# 本文ファイルとして扱わない、ファイル情報の object_type
NON_CONTENT_OBJECT_TYPES = {"iiif", "thumbnail"}

# schema.orgの型と、対応するJPCOARスキーマの資源タイプ。ここにない資源タイプは CreativeWork とする
SCHEMA_ORG_TYPES = {
    "ScholarlyArticle": [
        "article",
        "conference paper",
        "data paper",
        "departmental bulletin paper",
        "editorial",
        "journal article",
        "review article",
        "software paper",
        "working paper",
    ],
    "Periodical": ["journal", "other periodical"],
    "Newspaper": ["newspaper"],
    "Book": ["book"],
    "Chapter": ["book part"],
    "Map": ["cartographic material", "map"],
    "Dataset": [
        "aggregated data",
        "clinical trial data",
        "compiled data",
        "dataset",
        "encoded data",
        "experimental data",
        "genomic data",
        "geospatial data",
        "measurement and test data",
        "observational data",
        "recorded data",
        "simulation data",
        "survey data",
    ],
    "ImageObject": ["image", "still image"],
    "VideoObject": ["moving image", "video"],
    "AudioObject": ["sound"],
    "Report": ["policy report", "report", "research report", "technical report"],
    "Thesis": ["bachelor thesis", "doctoral thesis", "master thesis", "thesis"],
    "LearningResource": ["learning object"],
    "Manuscript": ["manuscript"],
    "SheetMusic": ["musical notation"],
    "Review": ["peer review"],
    "SoftwareApplication": ["software"],
    "SoftwareSourceCode": ["source code"],
}
SCHEMA_ORG_TYPE_OF = {
    resource_type: schema_type
    for schema_type, resource_types in SCHEMA_ORG_TYPES.items()
    for resource_type in resource_types
}

ORCID_PATTERN = re.compile(r"[0-9]{4}-[0-9]{4}-[0-9]{4}-[0-9]{3}[0-9X]")
CC_LICENSE_PATTERN = re.compile(
    r"https?://(?:www\.)?creativecommons\.org/"
    r"(?:licenses/(?P<code>by|by-nc|by-nc-nd|by-nc-sa|by-nd|by-sa)/(?P<version>[1-4]\.[05])"
    r"|publicdomain/zero/1\.0)"
    # 国・地域ごとのライセンス（by/2.1/jp など）は、対応するSPDXの識別子がないことがあるため対象外とする
    r"/?(?:(?:deed|legalcode)[^/]*)?"
)


def is_http_url(value) -> bool:
    return str(value or "").strip().lower().startswith(("http://", "https://"))


def persistent_url(entry, landing_page: str) -> str:
    """資料の永続的識別子のURL

    cite-as のリンク先は、この詳細画面に転送される識別子でなければならない。そのため、
    このリポジトリで登録したDOI（identifier_registration）のみを使用し、なければ詳細画面のURLとする
    """
    registration = entry.get("identifier_registration") or {}
    doi = str(registration.get("identifier") or "").strip()
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", "", doi, flags=re.IGNORECASE)
    return f"https://doi.org/{quote(doi)}" if doi else landing_page


def author_url(creator) -> str | None:
    """作成者の永続的識別子のURL。ORCIDを優先し、なければURLの形式の識別子とする"""
    identifiers = creator.get("name_identifier") or []
    for data in identifiers:
        orcid = ORCID_PATTERN.search(str(data.get("identifier") or "").upper())
        if data.get("identifier_scheme") == "ORCID" and orcid:
            return f"https://orcid.org/{orcid[0]}"
    for data in identifiers:
        if data.get("identifier_scheme") != "ORCID" and is_http_url(
            data.get("identifier")
        ):
            return str(data["identifier"]).strip()
    return None


def license_url(rights) -> str | None:
    """ライセンスのURL。出力できるのは1件のみのため、クリエイティブ・コモンズ・ライセンスを優先する

    クリエイティブ・コモンズ・ライセンスは、プロファイルで推奨されているSPDXの識別子のURLとする
    """
    urls = [
        str(data["rights_uri"]).strip()
        for data in rights or []
        if is_http_url(data.get("rights_uri"))
    ]
    for url in urls:
        if match := CC_LICENSE_PATTERN.fullmatch(url):
            if match["code"] is None:
                return "https://spdx.org/licenses/CC0-1.0"
            return f"https://spdx.org/licenses/CC-{match['code'].upper()}-{match['version']}"
    return next((url for url in urls if "creativecommons.org/" in url), None) or next(
        iter(urls), None
    )


def item_links(entry, files, entry_url: str) -> list[dict]:
    """本文ファイル・研究データファイルへのリンク"""
    items = [
        (f"{entry_url}/{DATA_DIR}/{quote(name)}", mimetypes.guess_type(name)[0])
        for name in files
    ]
    for file in entry.get("file") or []:
        url = str(file.get("uri") or "").strip()
        if is_http_url(url) and file.get("object_type") not in NON_CONTENT_OBJECT_TYPES:
            items.append((url, file.get("mime_type") or mimetypes.guess_type(url)[0]))
    # 同じURLのファイルは、最初のものだけを出力する
    types: dict[str, str | None] = {}
    for url, mime_type in items:
        types.setdefault(url, mime_type)
    return [{"rel": "item", "href": url, "type": types[url]} for url in types]


def links(entry, files, base_url: str) -> list[dict]:
    """詳細画面のlink要素の属性（rel・href と、必要に応じて type・profile）の一覧

    files は、資料のフォルダにあるファイル名の一覧
    """
    entry_url = f"{base_url.rstrip('/')}/{entry['id']}"
    landing_page = f"{entry_url}/ro-crate-preview.html"
    schema_type = SCHEMA_ORG_TYPE_OF.get(entry.get("type"), "CreativeWork")
    result = [
        {"rel": "cite-as", "href": persistent_url(entry, landing_page)},
        {"rel": "type", "href": f"https://schema.org/{schema_type}"},
        {"rel": "type", "href": ABOUT_PAGE},
    ]
    authors = [author_url(creator) for creator in entry.get("creator") or []]
    result += [{"rel": "author", "href": url} for url in dict.fromkeys(authors) if url]
    if url := license_url(entry.get("rights")):
        result.append({"rel": "license", "href": url})
    result += [
        {
            "rel": "describedby",
            "href": f"{entry_url}/jpcoar20.xml",
            "type": "application/xml",
            "profile": JPCOAR_PROFILE,
        },
        {
            "rel": "describedby",
            "href": f"{entry_url}/ro-crate-metadata.json",
            "type": "application/ld+json",
            "profile": RO_CRATE_PROFILE,
        },
    ]
    return result + item_links(entry, files, entry_url)
