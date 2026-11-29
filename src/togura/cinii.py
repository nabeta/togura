"""CiNii ResearchのJSON-LDから jpcoar20.yaml の内容を作成する

JSONの形式: https://support.nii.ac.jp/ja/cir/r_json
"""

import html
import json
import re
from logging import DEBUG, getLogger
from pathlib import Path
from urllib.parse import urlparse

import iso639
import requests

logger = getLogger(__name__)
logger.setLevel(DEBUG)

# 外部のWebAPIへのリクエストのタイムアウト（秒）
REQUEST_TIMEOUT = 30

# Toguraのスキーマ（jpcoar20.yaml のJSON Schema）
SCHEMA = json.loads(
    (Path(__file__).parent / "schema" / "jpcoar.json").read_text(encoding="utf-8")
)

# ToguraのスキーマでJPCOARの資源タイプとして使用できる値
RESOURCE_TYPES = set(SCHEMA["properties"]["type"]["enum"])

# resourceType から資源タイプがわからない場合の、レコードの種類（@type）と資源タイプの対応
RECORD_TYPES = {
    "Article": "article",
    "Book": "book",
    "Dissertation": "thesis",
    "Dataset": "dataset",
}

# アクセス権のCOARのURIと、Toguraのアクセス権の対応
ACCESS_RIGHTS = {
    "http://purl.org/coar/access_right/c_abf2": "open access",
    "http://purl.org/coar/access_right/c_f1cf": "embargoed access",
    "http://purl.org/coar/access_right/c_16ec": "restricted access",
    "http://purl.org/coar/access_right/c_14cb": "metadata only access",
}

# 内容記述の種類（type）と、Toguraの内容記述の種類の対応
DESCRIPTION_TYPES = {
    "abstract": "Abstract",
    "methods": "Methods",
    "tableofcontents": "TableOfContents",
    "technicalinfo": "TechnicalInfo",
}

# ToguraのスキーマでJPCOARの関連の種類として使用できる値
RELATION_TYPES = SCHEMA["properties"]["relation"]["items"]["properties"][
    "relation_type"
]["enum"]

# 収録物識別子のうち、Toguraで使用できるもの
SOURCE_IDENTIFIER_TYPES = ["PISSN", "EISSN", "ISSN", "NCID"]


class CiNiiAccessError(Exception):
    """CiNii ResearchからJSONを取得できなかった場合のエラー"""


def is_cinii_url(url):
    """CiNii Research（cir.nii.ac.jp/crid）またはCiNii Articles（ci.nii.ac.jp/naid）のURLか"""
    if not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    return (
        parsed.hostname == "cir.nii.ac.jp" and parsed.path.startswith("/crid/")
    ) or (parsed.hostname == "ci.nii.ac.jp" and parsed.path.startswith("/naid/"))


def fetch_record(url, api_key=""):
    """CiNii ResearchのレコードのJSONを取得する

    APIキーがあれば、URLのパラメータ appid として送信する。
    CiNii Researchがアクセスを制限している場合や、JSONを取得できない場合は
    CiNiiAccessError を送出する
    """
    url = url.strip().removesuffix("/")
    parsed = urlparse(url)
    if parsed.hostname == "cir.nii.ac.jp":
        # https://cir.nii.ac.jp/crid/<CRID>.json
        request_url = url if url.endswith(".json") else f"{url}.json"
    else:
        # CiNii ArticlesのURLは、CiNii Researchのレコードに転送される
        request_url = url

    try:
        response = requests.get(
            request_url,
            params=api_key_params(api_key),
            headers={"Accept": "application/ld+json"},
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException as e:
        # 例外のメッセージにはAPIキーを含むURLが含まれるため、表示しない
        raise CiNiiAccessError(
            f"{url}に接続できませんでした（{type(e).__name__}）"
        ) from None

    # AWS WAFによるアクセスの制限（202、空の応答）
    if response.headers.get("x-amzn-waf-action"):
        raise CiNiiAccessError(
            f"CiNii Researchがアクセスを制限しているため、{url}のメタデータを取得できませんでした"
        )
    if response.status_code != requests.codes.ok:
        raise CiNiiAccessError(
            f"{url}のメタデータを取得できませんでした（HTTP {response.status_code}）"
        )
    try:
        return response.json()
    except ValueError as e:
        raise CiNiiAccessError(f"{url}のメタデータがJSONではありませんでした") from e


def api_key_params(api_key):
    """APIキーをURLのパラメータ appid にする。APIキーがなければパラメータは付けない"""
    api_key = (api_key or "").strip()
    return {"appid": api_key} if api_key else None


def record_url(record):
    """レコードのCiNii ResearchのURL（末尾の .json を除く）"""
    record_id = record.get("@id")
    if not record_id:
        return None
    return record_id.removesuffix(".json")


def language_values(items, key="@value"):
    """{"@language": ..., "@value": ...} の一覧から、(値, 言語) の一覧を作成する

    同じ言語・値の組は1回だけ含める
    """
    values = []
    for item in items or []:
        value = item.get(key) if isinstance(item, dict) else item
        if not value:
            continue
        lang = item.get("@language") if isinstance(item, dict) else None
        if (value, lang) not in values:
            values.append((value, lang))
    return values


def with_lang(data, lang):
    """言語があれば lang を追加する"""
    if lang:
        data["lang"] = lang
    return data


def resource_type(record):
    """resourceType（例: 学術雑誌論文(journal article)）からJPCOARの資源タイプを取り出す"""
    match = re.search(r"[(（]([^()（）]+)[)）]\s*$", record.get("resourceType") or "")
    if match and match[1].strip() in RESOURCE_TYPES:
        return match[1].strip()
    if record.get("@type") in RECORD_TYPES:
        return RECORD_TYPES[record["@type"]]
    logger.warning(
        f"{record_url(record)}の資源タイプ {record.get('resourceType')} に対応する資源タイプがないため、other としました"
    )
    return "other"


def name_identifiers(person):
    """研究者の識別子のうち、Toguraで使用できるものをURIの形式で返す"""
    identifiers = []
    for identifier in person.get("personIdentifier") or []:
        value = str(identifier.get("@value") or "").strip()
        if not value:
            continue
        match identifier.get("@type"):
            case "ORCID":
                identifiers.append(
                    {
                        "identifier_scheme": "ORCID",
                        "identifier": f"https://orcid.org/{value.removeprefix('https://orcid.org/')}",
                    }
                )
            case "KAKEN_RESEARCHERS":
                # 科研費の研究者番号（e-Radの研究者番号）
                # NRIDは 1000 + 9桁にした研究者番号（例: 70409788 → 1000070409788）
                identifiers.append(
                    {
                        "identifier_scheme": "e-Rad_Researcher",
                        "identifier": f"https://nrid.nii.ac.jp/nrid/1000{value.zfill(9)}",
                    }
                )
    return identifiers


def person(item, name_key):
    """作成者・寄与者を作成する"""
    data = {
        name_key: [
            with_lang({"name": name}, lang)
            for name, lang in language_values(item.get("foaf:name"))
        ]
    }
    identifiers = name_identifiers(item)
    if identifiers:
        data["name_identifier"] = identifiers
    affiliation_names = language_values(item.get("jpcoar:affiliationName"))
    if affiliation_names:
        data["affiliation"] = [
            {
                "affiliation_name": [
                    with_lang({"name": name}, lang) for name, lang in affiliation_names
                ]
            }
        ]
    return data


def plain_text(value):
    """内容記述のHTMLを、改行を残したテキストにする"""
    text = re.sub(r"<br\s*/?>|</p>", "\n", value, flags=re.IGNORECASE)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def language_code(value):
    """言語コード（ja、jpn など）をISO 639-3の言語コードにする"""
    try:
        if len(value) == 2:
            return iso639.Language.from_part1(value).part3
        return iso639.Language.from_part3(value).part3
    except iso639.LanguageNotFoundError:
        return None


def format_issn(value):
    """ハイフンのないISSN（09171436）をハイフン付きにする"""
    value = value.strip()
    if re.fullmatch(r"[0-9]{7}[0-9Xx]", value):
        return f"{value[:4]}-{value[4:].upper()}"
    return value


def identifiers(record):
    """資料の識別子（DOI、HDL、CiNii ResearchのURL）を作成する"""
    result = []
    for item in record.get("productIdentifier") or []:
        identifier = item.get("identifier") or item
        value = str(identifier.get("@value") or "").strip()
        if not value:
            continue
        match identifier.get("@type"):
            case "DOI":
                doi = re.sub(
                    r"^https?://(dx\.)?doi\.org/", "", value, flags=re.IGNORECASE
                )
                result.append(f"https://doi.org/{doi}")
            case "HDL":
                hdl = re.sub(
                    r"^https?://hdl\.handle\.net/", "", value, flags=re.IGNORECASE
                )
                result.append(f"https://hdl.handle.net/{hdl}")
    url = record_url(record)
    if url:
        result.append(url)
    return list(dict.fromkeys(result))


def relations(record):
    """関連する資料を関連情報にする。Toguraで使用できる関連の種類のみ"""
    relation_types = {t.lower(): t for t in RELATION_TYPES}
    result = []
    for product in record.get("relatedProduct") or []:
        if not product.get("@id"):
            continue
        for relation_type in product.get("relationType") or []:
            if relation_type.lower() not in relation_types:
                continue
            relation = {
                "relation_type": relation_types[relation_type.lower()],
                "related_identifier": {
                    "identifier": product["@id"].removesuffix(".json"),
                    "identifier_type": "URI",
                },
            }
            related_titles = language_values(product.get("jpcoar:relatedTitle"))
            if related_titles:
                relation["related_title"] = [
                    with_lang({"related_title": title}, lang)
                    for title, lang in related_titles
                ]
            result.append(relation)
    return result


def generate_entry(record):
    """CiNii ResearchのレコードのJSONから jpcoar20.yaml の内容を作成する"""
    entry = {
        "title": [
            with_lang({"title": title}, lang)
            for title, lang in language_values(record.get("dc:title"))
        ],
        "type": resource_type(record),
        "identifier": identifiers(record),
    }

    alternatives = language_values(record.get("dcterms:alternative"))
    if alternatives:
        entry["alternative"] = [
            with_lang({"title": title}, lang) for title, lang in alternatives
        ]

    # 作成者・寄与者
    creators = [person(c, "creator_name") for c in record.get("creator") or []]
    entry["creator"] = [c for c in creators if c["creator_name"]]
    contributors = [
        person(c, "contributor_name") for c in record.get("contributor") or []
    ]
    contributors = [c for c in contributors if c["contributor_name"]]
    if contributors:
        entry["contributor"] = contributors

    # アクセス権
    access_rights = ACCESS_RIGHTS.get(record.get("dcterms:accessRights"))
    if access_rights:
        entry["access_rights"] = access_rights

    # 主題（CiNii Researchのキーワード）
    subjects = []
    for topic in record.get("foaf:topic") or []:
        title = topic.get("dc:title")
        if isinstance(title, list):
            title = title[0] if title else None
        if title and title not in subjects:
            subjects.append(title)
    if subjects:
        entry["subject"] = [
            {"subject": subject, "subject_scheme": "Other"} for subject in subjects
        ]

    # 内容記述
    descriptions = []
    for description in record.get("description") or []:
        description_type = DESCRIPTION_TYPES.get(
            (description.get("type") or "").lower(), "Other"
        )
        for value, lang in language_values(description.get("notation")):
            text = plain_text(value)
            if text:
                descriptions.append(
                    with_lang(
                        {"description": text, "description_type": description_type},
                        lang,
                    )
                )
    if descriptions:
        entry["description"] = descriptions

    publication = record.get("publication") or {}

    # 出版者
    publishers = language_values(publication.get("dc:publisher"))
    if publishers:
        entry["publisher"] = [
            with_lang({"publisher": publisher}, lang) for publisher, lang in publishers
        ]

    # 日付
    publication_date = publication.get("prism:publicationDate")
    if publication_date:
        entry["date"] = [{"date": publication_date, "date_type": "Issued"}]

    # 言語
    if record.get("dc:language"):
        code = language_code(record["dc:language"])
        if code:
            entry["language"] = [code]
        else:
            logger.warning(
                f"{record_url(record)}の言語 {record['dc:language']} を変換できませんでした"
            )

    # 関連情報
    related = relations(record)
    if related:
        entry["relation"] = related

    # 収録物識別子
    source_identifiers = []
    for identifier in publication.get("publicationIdentifier") or []:
        identifier_type = identifier.get("@type")
        value = str(identifier.get("@value") or "").strip()
        if identifier_type not in SOURCE_IDENTIFIER_TYPES or not value:
            continue
        if identifier_type != "NCID":
            value = format_issn(value)
        source_identifier = {"identifier_type": identifier_type, "identifier": value}
        if source_identifier not in source_identifiers:
            source_identifiers.append(source_identifier)
    # 冊子体・電子版のISSNと同じ値のISSNは除く
    typed_issns = {
        s["identifier"]
        for s in source_identifiers
        if s["identifier_type"] in ("PISSN", "EISSN")
    }
    source_identifiers = [
        s
        for s in source_identifiers
        if not (s["identifier_type"] == "ISSN" and s["identifier"] in typed_issns)
    ]
    if source_identifiers:
        entry["source_identifier"] = source_identifiers

    # 収録物名
    source_titles = language_values(publication.get("prism:publicationName"))
    if source_titles:
        entry["source_title"] = [
            with_lang({"source_title": title}, lang) for title, lang in source_titles
        ]

    # 巻号・ページ
    for key, cinii_key in [
        ("volume", "prism:volume"),
        ("issue", "prism:number"),
        ("page_start", "prism:startingPage"),
        ("page_end", "prism:endingPage"),
    ]:
        if publication.get(cinii_key):
            entry[key] = str(publication[cinii_key])

    return entry
