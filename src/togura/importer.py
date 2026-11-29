import math
import os
import re
from logging import DEBUG, getLogger
from pathlib import Path
from urllib.parse import urlparse

import iso639
import pandas as pd
import pyalex
import requests
from pyalex import Works
from requests import HTTPError
from ruamel.yaml import YAML

from togura.config import Config

logger = getLogger(__name__)
logger.setLevel(DEBUG)


def import_from_work_id(file):
    yaml = YAML()

    # Excelファイルを読み込み
    df = pd.read_excel(file, index_col=0)

    # OpenAlexのAPIキーを設定
    api_key = Config().openalex_api_key
    if api_key != "":
        pyalex.config.api_key = api_key

    for row in df.iterrows():
        if row[0] is None:
            continue
        if math.isnan(row[0]):
            continue

        # DOI以外のURLをスキップ
        hostname = urlparse(row[1]["url"]).hostname
        if hostname != "doi.org":
            continue

        # OpenAlexからメタデータを取得
        try:
            work = Works()[row[1]["url"]]
        except HTTPError:
            logger.error(f"{row[1]['url']}は見つかりませんでした")
            continue

        title = re.sub(
            r'[<>:"/\\|?*]', "_", " ".join(work["title"].splitlines())[:50]
        ).strip()
        dir_name = f"{Path.cwd()}/work/{row[0]}_{title}"
        os.makedirs(dir_name, exist_ok=True)

        entry = generate_entry(row, work, dir_name)

        # メタデータの作成
        with open(f"{dir_name}/jpcoar20.yaml", "w", encoding="utf-8") as file:
            yaml.dump(entry, file)

        with open(f"{dir_name}/jpcoar20.yaml", "r+", encoding="utf-8") as file:
            content = file.read()
            file.seek(0, 0)
            file.write(
                "# yaml-language-server: $schema=../../schema/jpcoar.json\n\n" + content
            )

        logger.debug(f"created {dir_name}/jpcoar20.yaml")


# 資料識別子一覧のExcelファイルの列。work-file import でもこの列を読み込む
WORK_ID_COLUMNS = [
    "id",
    "url",
    "publication_year",
    "oa_status",
    "oa_url",
    "license",
    "version",
    "title",
    "openalex_url",
]

# 外部のWebAPIへのリクエストのタイムアウト（秒）
REQUEST_TIMEOUT = 30


class AuthorIdFileError(ValueError):
    """著者識別子一覧のExcelファイルの書式が正しくない場合のエラー"""


def generate_work_id_from_author_id(author_id_file, work_id_file):
    """著者識別子一覧のExcelファイルから、資料識別子一覧のExcelファイルを作成する"""
    configure_openalex()

    # Excelファイルを読み込み
    author_df = pd.read_excel(author_id_file)
    if "url" not in author_df.columns:
        raise AuthorIdFileError(
            f"{author_id_file} に url 列がありません。著者のORCIDやresearchmapのURLを url 列に記入してください。"
        )
    author_urls = [str(url).strip() for url in author_df["url"].dropna()]

    works = [fetch_work(work_id) for work_id in works_from_author_id(author_urls)]
    df = pd.DataFrame(works, columns=WORK_ID_COLUMNS)
    df.sort_values("publication_year").to_excel(work_id_file, index=False)


def configure_openalex():
    """OpenAlexのAPIキーを設定する"""
    api_key = Config().openalex_api_key
    if api_key != "":
        pyalex.config.api_key = api_key


def normalize_doi_url(doi):
    """DOIを https://doi.org/ で始まる小文字のURLにする（DOIは大文字・小文字を区別しない）"""
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi.strip(), flags=re.IGNORECASE)
    return f"https://doi.org/{doi.lower()}"


def work_row(url, **fields):
    """資料識別子一覧の1行分の値を作成する。登録番号（id）は空欄とする"""
    row = dict.fromkeys(WORK_ID_COLUMNS)
    row["url"] = url
    row.update(fields)
    return row


def fetch_work(work_id):
    """資料識別子に対応する書誌情報を取得し、資料識別子一覧の1行分の値を返す

    書誌情報を取得できなかった場合は、URLのみを記入した行を返す
    """
    hostname = urlparse(work_id).hostname
    if hostname == "doi.org":
        return fetch_openalex_work(work_id)
    if hostname == "ci.nii.ac.jp":
        return fetch_cinii_work(work_id)
    return work_row(work_id)


def fetch_openalex_work(doi_url):
    """OpenAlexから書誌情報とオープンアクセスの情報を取得する"""
    try:
        work = Works()[doi_url]
    except HTTPError:
        # OpenAlexに検索結果がなかった場合
        logger.error(f"{doi_url}は見つかりませんでした")
        return work_row(doi_url)

    best_oa_location = work.get("best_oa_location") or {}
    open_access = work.get("open_access") or {}
    return work_row(
        work.get("doi") or doi_url,
        publication_year=work.get("publication_year"),
        oa_status=open_access.get("oa_status"),
        oa_url=open_access.get("oa_url"),
        license=best_oa_location.get("license"),
        version=best_oa_location.get("version"),
        title=work.get("title"),
        openalex_url=work.get("id"),
    )


def fetch_cinii_work(url):
    """CiNii Researchから書誌情報を取得する"""
    try:
        response = requests.get(f"{url}.json", timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        work = response.json()
    except (requests.RequestException, ValueError):
        # NAIDがリゾルブできなかった場合
        logger.error(f"{url}は見つかりませんでした")
        return work_row(url)

    publication_year = None
    try:
        publication_year = int(work["publication"]["prism:publicationDate"][0:4])
    except (KeyError, TypeError, ValueError):
        logger.warning(f"{url}の出版年を取得できませんでした")

    title = None
    try:
        title = work["dc:title"][0]["@value"]
    except (KeyError, IndexError, TypeError):
        logger.warning(f"{url}のタイトルを取得できませんでした")

    return work_row(url, publication_year=publication_year, title=title)


def generate_entry(row, work, dir_name):
    entry = {
        "title": [
            {
                "title": work["title"],
            },
        ],
        "type": work["type"],
        "identifier": [work["doi"]],
    }

    # 著者
    entry["creator"] = []
    for author in work["authorships"]:
        creator = {"creator_name": [{"name": author["author"]["display_name"]}]}
        if author["author"].get("orcid"):
            creator["name_identifier"] = [
                {
                    "identifier_scheme": "ORCID",
                    "identifier": author["author"]["orcid"],
                }
            ]
        entry["creator"].append(creator)

    # アクセス権
    if work["open_access"].get("is_oa"):
        entry["access_rights"] = "open access"
    else:
        entry["access_rights"] = "restricted access"

    # 権利情報
    if work["primary_location"].get("license_id"):
        entry["rights"] = [{"rights": work["primary_location"]["license"]}]

    # 出版者
    if work["primary_location"].get("source"):
        entry["publisher"] = [
            {"publisher": work["primary_location"]["source"]["host_organization_name"]}
        ]

    # 日付
    if work["publication_date"]:
        entry["date"] = [{"date": work["publication_date"], "date_type": "Issued"}]
    elif work["publication_year"]:
        entry["date"] = [{"date": work["publication_year"], "date_type": "Issued"}]

    # 言語
    if work["language"]:
        entry["language"] = [iso639.Language.from_part1(work["language"]).part3]

    # 収録物
    if work["primary_location"].get("source"):
        entry["source_title"] = [
            {"source_title": work["primary_location"]["source"]["display_name"]}
        ]

        if work["primary_location"]["source"].get("issn"):
            entry["source_identifier"] = []
            for issn in work["primary_location"]["source"]["issn"]:
                source_identifier = {"identifier_type": "ISSN", "identifier": issn}
                entry["source_identifier"].append(source_identifier)

    # 巻号
    if work["biblio"]:
        entry["volume"] = work["biblio"]["volume"]
        entry["issue"] = work["biblio"]["issue"]
        entry["page_start"] = work["biblio"]["first_page"]
        entry["page_end"] = work["biblio"]["last_page"]

    return entry


def works_from_author_id(author_urls):
    """著者のURLから、資料識別子（DOI・CiNii ResearchのURL）の一覧を作成する

    重複を除き、並べ替えた一覧を返す
    """
    work_ids = set()
    for url in author_urls:
        hostname = urlparse(url).hostname
        if hostname == "orcid.org":
            work_ids.update(orcid_works(url))
        elif hostname == "researchmap.jp":
            work_ids.update(researchmap_works(url))
        else:
            # ORCID・researchmap以外のURLは対象外
            logger.warning(f"{url}はORCIDまたはresearchmapのURLではありません")

    return sorted(work_ids)


def orcid_works(orcid_url):
    """OpenAlexから、ORCIDの著者の論文のDOIの一覧を取得する"""
    work_ids = []
    query = Works().filter(authorships={"author": {"orcid": orcid_url}})
    # 1ページ目だけでなく、すべての論文を取得する
    for page in query.paginate(per_page=200, n_max=None):
        for work in page:
            if work.get("doi"):
                work_ids.append(normalize_doi_url(work["doi"]))

    return work_ids


def researchmap_works(researchmap_url):
    """researchmapのWebAPIから、著者の論文のDOI・CiNii ResearchのURLの一覧を取得する"""
    try:
        response = requests.get(
            f"https://api.researchmap.jp{urlparse(researchmap_url).path}",
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        graphs = response.json()["@graph"]
    except (requests.RequestException, ValueError, KeyError):
        logger.error(f"{researchmap_url}の業績を取得できませんでした")
        return []

    work_ids = []
    for graph in graphs:
        if graph.get("@type") != "published_papers":
            continue
        for paper in graph.get("items", []):
            identifiers = paper.get("identifiers", {})
            if identifiers.get("doi"):
                work_ids.append(normalize_doi_url(identifiers["doi"][0]))
            elif identifiers.get("cinii_na_id"):
                work_ids.append(
                    f"https://ci.nii.ac.jp/naid/{identifiers['cinii_na_id'][0]}"
                )

    return work_ids
