import math
import re
from logging import INFO, getLogger
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import iso639
import pyalex
import requests
from pyalex import Works
from requests import HTTPError
from ruamel.yaml import YAML

from togura import cinii, collection
from togura.config import Config

logger = getLogger(__name__)
logger.setLevel(INFO)


# jpcoar20.yaml の先頭に記述する、VSCodeでのメタデータのチェックのための記述
YAML_SCHEMA_HEADER = "# yaml-language-server: $schema=../../schema/jpcoar.json\n\n"


class WorkIdFileError(ValueError):
    """資料識別子一覧のExcelファイルの書式が正しくない場合のエラー"""


def import_from_work_id(file):
    """資料識別子一覧のExcelファイルから、資料ごとのメタデータファイルを作成する

    作成したメタデータファイルのパスの一覧を返す
    """
    # pandasは多くのメモリを使用するため、Excelファイルを読み書きするときのみ読み込む
    import pandas as pd

    # 登録番号は数値ではなくそのままの値で読み込む（空欄があると 1001.0 のようになるため）
    df = pd.read_excel(file, dtype={"id": object})
    missing_columns = {"id", "url"} - set(df.columns)
    if missing_columns:
        raise WorkIdFileError(
            f"{file} に {'、'.join(sorted(missing_columns))} 列がありません。"
        )

    configure_openalex()
    work_dir = Path.cwd() / "work"
    created = []
    for entry_id, url in zip(df["id"], df["url"], strict=True):
        entry_id = normalize_entry_id(entry_id)
        if entry_id is None:
            # 登録番号を記入していない行は対象外
            continue
        if not re.fullmatch(r"[0-9]+", entry_id):
            logger.warning(
                f"登録番号 {entry_id} は半角の数字ではないため、スキップしました"
            )
            continue

        doi_url = doi_url_from_cell(url)
        if doi_url is None and not cinii.is_cinii_url(url):
            logger.warning(
                f"登録番号 {entry_id} の {url} はDOIでもCiNii ResearchのURLでもないため、スキップしました"
            )
            continue

        # 作成済みのメタデータを上書きしない
        existing = [
            path
            for path in (collection.entry_dirs(work_dir) if work_dir.is_dir() else [])
            if collection.entry_id_of(path) == entry_id
        ]
        if existing:
            logger.warning(
                f"登録番号 {entry_id} の資料はすでに {existing[0]} にあるため、スキップしました"
            )
            continue

        if doi_url is not None:
            entry = entry_from_openalex(doi_url)
        else:
            entry = entry_from_cinii(url.strip())
        if entry is not None:
            created.append(write_entry(work_dir, entry_id, entry))

    return created


def entry_from_openalex(doi_url):
    """OpenAlexからメタデータを取得する。見つからなければ None を返す"""
    try:
        work = Works()[doi_url]
    except HTTPError:
        logger.error(f"{doi_url}は見つかりませんでした")
        return None
    return generate_entry(work)


def entry_from_cinii(url):
    """CiNii Researchからメタデータを取得する。取得できなければ None を返す"""
    try:
        record = cinii.fetch_record(url, Config().cinii_api_key)
    except cinii.CiNiiAccessError as e:
        logger.warning(f"{e}。スキップしました")
        return None
    return cinii.generate_entry(record)


def normalize_entry_id(value):
    """Excelのセルの値から登録番号の文字列を取り出す。空欄なら None を返す"""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    return text or None


def doi_url_from_cell(value):
    """ExcelのセルのURLがDOIであれば、https://doi.org/ で始まるURLを返す"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if urlparse(text).hostname in ("doi.org", "dx.doi.org") or text.startswith("10."):
        return normalize_doi_url(text)
    return None


def dir_title(title):
    """フォルダ名に使用するため、タイトルの改行と使用できない文字を置き換え、先頭50文字にする"""
    if not title:
        return "__title_is_blank__"
    return re.sub(r'[<>:"/\\|?*]', "_", " ".join(title.splitlines())[:50]).strip()


def write_entry(work_dir, entry_id, entry):
    """資料のフォルダを作成し、jpcoar20.yaml を書き出す。書き出したファイルのパスを返す"""
    title = entry["title"][0]["title"] if entry.get("title") else None
    dir_path = work_dir / f"{entry_id}_{dir_title(title)}"
    dir_path.mkdir(parents=True, exist_ok=True)
    path = dir_path / "jpcoar20.yaml"
    with open(path, "w", encoding="utf-8") as f:
        f.write(YAML_SCHEMA_HEADER)
        YAML().dump(entry, f)
    logger.info(f"created {path}")
    return path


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
    # pandasは多くのメモリを使用するため、Excelファイルを読み書きするときのみ読み込む
    import pandas as pd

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
    """CiNii Researchから書誌情報を取得する。APIキーは appid として送信する"""
    try:
        response = requests.get(
            f"{url}.json",
            params=cinii.api_key_params(Config().cinii_api_key),
            timeout=REQUEST_TIMEOUT,
        )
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


# OpenAlexの資料のタイプと、JPCOARの資源タイプの対応
# https://docs.openalex.org/api-entities/works/work-object#type
OPENALEX_RESOURCE_TYPES = {
    "article": "journal article",
    "book": "book",
    "book-chapter": "book part",
    "dataset": "dataset",
    # 学位の種類はOpenAlexの書誌情報からはわからない
    "dissertation": "thesis",
    "editorial": "editorial",
    "peer-review": "peer review",
    # JPCOARの資源タイプにはプレプリントがない
    "preprint": "article",
    "report": "report",
    "review": "review article",
    # 以下はJPCOARの資源タイプに対応するものがない
    "erratum": "other",
    "grant": "other",
    "letter": "other",
    "libguides": "other",
    "other": "other",
    "paratext": "other",
    "reference-entry": "other",
    "retraction": "other",
    "standard": "other",
    "supplementary-materials": "other",
}


def openalex_resource_type(work):
    """OpenAlexの資料のタイプを、JPCOARの資源タイプに変換する"""
    openalex_type = work.get("type")
    if openalex_type not in OPENALEX_RESOURCE_TYPES:
        logger.warning(
            f"{work.get('doi')}のタイプ {openalex_type} に対応する資源タイプがないため、other としました"
        )
        return "other"

    # 会議録に収録された論文は会議発表論文とする
    source = (work.get("primary_location") or {}).get("source") or {}
    if openalex_type == "article" and source.get("type") == "conference":
        return "conference paper"

    return OPENALEX_RESOURCE_TYPES[openalex_type]


def generate_entry(work):
    """OpenAlexの書誌情報から jpcoar20.yaml の内容を作成する"""
    entry: dict[str, Any] = {
        "title": [{"title": work["title"]}] if work.get("title") else [],
        "type": openalex_resource_type(work),
        "identifier": [work["doi"]] if work.get("doi") else [],
    }

    # 著者
    entry["creator"] = []
    for authorship in work.get("authorships") or []:
        author = authorship.get("author") or {}
        if not author.get("display_name"):
            continue
        creator: dict[str, Any] = {"creator_name": [{"name": author["display_name"]}]}
        if author.get("orcid"):
            creator["name_identifier"] = [
                {"identifier_scheme": "ORCID", "identifier": author["orcid"]}
            ]
        entry["creator"].append(creator)

    # アクセス権
    if (work.get("open_access") or {}).get("is_oa"):
        entry["access_rights"] = "open access"
    else:
        entry["access_rights"] = "restricted access"

    primary_location = work.get("primary_location") or {}
    source = primary_location.get("source") or {}

    # 権利情報
    if primary_location.get("license_id") and primary_location.get("license"):
        entry["rights"] = [{"rights": primary_location["license"]}]

    # 出版者
    if source.get("host_organization_name"):
        entry["publisher"] = [{"publisher": source["host_organization_name"]}]

    # 日付
    if work.get("publication_date"):
        entry["date"] = [{"date": work["publication_date"], "date_type": "Issued"}]
    elif work.get("publication_year"):
        entry["date"] = [{"date": work["publication_year"], "date_type": "Issued"}]

    # 言語
    if work.get("language"):
        try:
            entry["language"] = [iso639.Language.from_part1(work["language"]).part3]
        except iso639.LanguageNotFoundError:
            logger.warning(
                f"{work.get('doi')}の言語 {work['language']} を変換できませんでした"
            )

    # 収録物
    if source.get("display_name"):
        entry["source_title"] = [{"source_title": source["display_name"]}]
    if source.get("issn"):
        entry["source_identifier"] = [
            {"identifier_type": "ISSN", "identifier": issn} for issn in source["issn"]
        ]

    # 巻号・ページ。値がない項目は出力しない
    biblio = work.get("biblio") or {}
    for key, biblio_key in [
        ("volume", "volume"),
        ("issue", "issue"),
        ("page_start", "first_page"),
        ("page_end", "last_page"),
    ]:
        if biblio.get(biblio_key):
            entry[key] = str(biblio[biblio_key])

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
