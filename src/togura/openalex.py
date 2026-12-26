"""OpenAlexの書誌情報の取得と、jpcoar20.yaml の内容の作成"""

from contextlib import contextmanager
from logging import INFO, getLogger
from typing import Any

import iso639
import pyalex
import requests
from pyalex.api import QueryError
from requests.adapters import HTTPAdapter

from togura.config import Config
from togura.webapi import REQUEST_TIMEOUT, normalize_doi_url

logger = getLogger(__name__)
logger.setLevel(INFO)


class OpenAlexError(Exception):
    """OpenAlexから書誌情報を取得できなかった場合のエラー"""


class OpenAlexUnavailableError(OpenAlexError):
    """接続できない、アクセスが制限されているなど、ほかの資料の書誌情報も取得できない場合のエラー"""


class OpenAlexApiKeyError(OpenAlexUnavailableError):
    """OpenAlexのAPIキーが正しくない場合のエラー"""


class TimeoutAdapter(HTTPAdapter):
    """タイムアウトの指定がないリクエストに、REQUEST_TIMEOUT を指定する"""

    def send(self, request, *args, timeout=None, **kwargs):
        return super().send(
            request, *args, timeout=timeout or REQUEST_TIMEOUT, **kwargs
        )


class Works(pyalex.Works):
    """タイムアウトを指定してOpenAlexに接続する pyalex.Works

    pyalexにはタイムアウトの設定がなく、応答がない場合に待ち続けてしまう。
    pyalexがクラス名をURLに使用するため、クラス名は Works とする
    """

    def _get_from_url(self, url, session=None):
        session = session or requests.Session()
        session.mount("https://", TimeoutAdapter())
        return super()._get_from_url(url, session)


@contextmanager
def convert_errors(target):
    """OpenAlexへの接続で発生した例外を OpenAlexError にする。target は取得する資料・著者のURL"""
    try:
        yield
    except requests.ConnectionError as e:
        raise OpenAlexUnavailableError(
            f"OpenAlexに接続できませんでした（{type(e).__name__}）。ネットワークの接続を確認してください。"
        ) from e
    except (requests.RequestException, ValueError) as e:
        response = getattr(e, "response", None)
        status_code = response.status_code if response is not None else None
        # pyalexは、APIキーが正しくない場合に QueryError を送出する
        if status_code == 401 or (isinstance(e, QueryError) and "API key" in str(e)):
            raise OpenAlexApiKeyError(
                "OpenAlexのAPIキーが正しくありません。togura setup コマンドでAPIキーを設定し直してください。"
            ) from e
        if status_code == 429:
            raise OpenAlexUnavailableError(
                "OpenAlexへのアクセスが多すぎるため、書誌情報を取得できませんでした（HTTP 429）。時間をおいてください。"
            ) from e
        reason = f"HTTP {status_code}" if status_code else type(e).__name__
        raise OpenAlexError(
            f"{target}の書誌情報をOpenAlexから取得できませんでした（{reason}）"
        ) from e


def find_work(doi_url):
    """OpenAlexから書誌情報を取得する。OpenAlexに登録されていなければ None を返す

    そのほかの理由で取得できない場合は OpenAlexError を送出する
    """
    with convert_errors(doi_url):
        try:
            return Works()[doi_url]
        except requests.HTTPError as e:
            if e.response is None or e.response.status_code != requests.codes.not_found:
                raise
    logger.error(f"{doi_url}はOpenAlexで見つかりませんでした")
    return None


def configure():
    """OpenAlexのAPIキーを設定する"""
    api_key = Config().openalex_api_key
    if api_key != "":
        pyalex.config.api_key = api_key


def orcid_works(orcid_url):
    """OpenAlexから、ORCIDの著者の論文のDOIの一覧を取得する"""
    work_ids = []
    query = Works().filter(authorships={"author": {"orcid": orcid_url}})
    with convert_errors(orcid_url):
        # 1ページ目だけでなく、すべての論文を取得する
        for page in query.paginate(per_page=200, n_max=None):
            for work in page:
                if work.get("doi"):
                    work_ids.append(normalize_doi_url(work["doi"]))

    return work_ids


# OpenAlexの資料のタイプと、JPCOARの資源タイプの対応
# https://docs.openalex.org/api-entities/works/work-object#type
RESOURCE_TYPES = {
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


def resource_type(work):
    """OpenAlexの資料のタイプを、JPCOARの資源タイプに変換する"""
    openalex_type = work.get("type")
    if openalex_type not in RESOURCE_TYPES:
        logger.warning(
            f"{work.get('doi')}のタイプ {openalex_type} に対応する資源タイプがないため、other としました"
        )
        return "other"

    # 会議録に収録された論文は会議発表論文とする
    source = (work.get("primary_location") or {}).get("source") or {}
    if openalex_type == "article" and source.get("type") == "conference":
        return "conference paper"

    return RESOURCE_TYPES[openalex_type]


def generate_entry(work):
    """OpenAlexの書誌情報から jpcoar20.yaml の内容を作成する"""
    entry: dict[str, Any] = {
        "title": [{"title": work["title"]}] if work.get("title") else [],
        "type": resource_type(work),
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
