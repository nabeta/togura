import datetime
import os
import re
import xml.etree.ElementTree as ET
from logging import INFO, getLogger
from urllib.parse import urljoin

from ruamel.yaml import YAML

from togura.config import Config

logger = getLogger(__name__)
logger.setLevel(INFO)

# JaLCのXSDスキーマでの文字数の上限
ABSTRACT_MAX_LENGTH = 4000
DESCRIPTION_MAX_LENGTH = 5000
RIGHTS_MAX_LENGTH = 2000
SUBJECT_MAX_LENGTH = 2000
KEYWORD_MAX_LENGTH = 1000


class JalcError(ValueError):
    """メタデータがJaLCのXSDスキーマに適合しない場合のエラー"""


def check_length(text, max_length, label, lang=None):
    """文字数がJaLCのXSDスキーマの上限を超えていればエラーにする"""
    if len(text) > max_length:
        target = f"{label}（{lang}）" if lang else label
        raise JalcError(
            f"{target}が{len(text)}文字あります。JaLCでは{max_length}文字以内で記述してください。"
        )


def generate(data_dir, output_dir, base_url, entry=None, config=None):
    """JaLC XMLを出力する。ID登録が記述されていない資料では出力しない

    entry は読み込み済みのメタデータ、config は読み込み済みの設定。省略した場合は、
    data_dir の jpcoar20.yaml と、実行時のフォルダの設定ファイルを読み込む
    """
    entry_id = os.path.basename(data_dir).split("_")[0]
    if entry is None:
        with open(f"{data_dir}/jpcoar20.yaml", encoding="utf-8") as file:
            entry = YAML().load(file)

    # ID登録が記述されていなければ処理を終了する
    if entry.get("identifier_registration") is None:
        return

    conf = config if config is not None else Config()

    root = ET.Element("root")
    head = ET.SubElement(root, "head")

    error_process = ET.SubElement(head, "error_process")
    error_process.text = "0"

    result_method = ET.SubElement(head, "result_method")
    result_method.text = "0"

    classifications = jalc_classification(entry)
    if classifications is None:
        return
    content_classification = ET.SubElement(head, "content_classification")
    content_classification.text, classification, book_classification = classifications

    request_kind = ET.SubElement(head, "request_kind")
    request_kind.text = "01"

    body = ET.SubElement(root, "body")
    site_id = ET.SubElement(body, "site_id")
    site_id.text = conf.jalc_site_id

    content = ET.SubElement(body, "content", {"sequence": "0"})
    if classification:
        content.set("classification", classification)

    doi = ET.SubElement(content, "doi")
    doi.text = entry["identifier_registration"]["identifier"]

    url = ET.SubElement(content, "url")
    url.text = urljoin(base_url, f"{entry_id}/ro-crate-preview.html")

    if book_classification:
        book_c = ET.SubElement(content, "book_classification")
        book_c.text = book_classification

    if classification == "article":
        add_journal_id_list(entry, content)

    add_title_list(entry, content, content_classification)

    add_creator(entry, root, content)
    add_contributor(entry, root, content, content_classification)
    add_date(entry, root, content, content_classification, classification)

    add_relation_list(entry, content, content_classification)

    # 出版者は、書籍・報告書（02）、研究データ（03）、教材（04）で必須
    if content_classification.text in ["02", "03", "04"]:
        publisher = ET.SubElement(content, "publisher")
        publisher_name = ET.SubElement(publisher, "publisher_name")
        publisher_name.text = first_publisher_name(entry) or conf.organization

    # 巻号・ページは、JaLCのXSDスキーマでは論文のみ記述できる
    if classification == "article":
        for key, tag in [
            ("volume", "volume"),
            ("issue", "issue"),
            ("page_start", "first_page"),
            ("page_end", "last_page"),
        ]:
            if entry.get(key):
                ET.SubElement(content, tag).text = str(entry[key])

    add_funding_reference(entry, root, content, content_classification)
    add_keyword_list(entry, content, content_classification)
    add_subject_list(entry, content, content_classification)
    add_abstract_list(entry, content, content_classification)
    add_rights(entry, content, content_classification)
    add_description_list(entry, content, content_classification)

    # JaLC XMLを出力する
    with open(f"{output_dir}/{entry_id!s}/jalc.xml", "w", encoding="utf-8") as file:
        ET.indent(root, space="\t", level=0)
        file.write(ET.tostring(root, encoding="unicode", xml_declaration=True))


# JaLCの journal_id の type に使用できる値
JALC_JOURNAL_ID_TYPES = {
    "DOI",
    "ISSN",
    "ISBN",
    "CODEN",
    "JID",
    "JSTNO",
    "NCID",
    "MATID",
}

# JPCOARのISSNの識別子タイプとJaLCの issn_type の対応
JALC_ISSN_TYPES = {"PISSN": "print", "EISSN": "online"}


def add_journal_id_list(entry, content):
    """収録物識別子を journal_id_list として追加する（論文のみ）"""
    journal_id_list = ET.SubElement(content, "journal_id_list")
    for source_identifier in entry.get("source_identifier") or []:
        identifier_type = source_identifier.get("identifier_type")
        if identifier_type in ("PISSN", "EISSN", "ISSN"):
            attrib = {"type": "ISSN"}
            # 冊子体（PISSN）と電子版（EISSN）を issn_type で区別する
            if identifier_type in JALC_ISSN_TYPES:
                attrib["issn_type"] = JALC_ISSN_TYPES[identifier_type]
        elif identifier_type in JALC_JOURNAL_ID_TYPES:
            attrib = {"type": identifier_type}
        else:
            # JaLCにない識別子タイプは出力しない
            continue
        journal_id = ET.SubElement(journal_id_list, "journal_id", attrib)
        journal_id.text = str(source_identifier["identifier"])


def add_title_list(entry, content, content_classification):
    """タイトルを title_list として追加する

    図書・学位論文（content_classification が 02）では、
    同じ言語の収録物名をシリーズ名（series_title）として出力する
    """
    series_titles = {}
    if content_classification.text == "02":
        for source_title in entry.get("source_title") or []:
            if source_title.get("source_title"):
                series_titles.setdefault(
                    source_title.get("lang"), source_title["source_title"]
                )

    title_list = ET.SubElement(content, "title_list")
    for t in entry["title"]:
        titles = ET.SubElement(title_list, "titles")
        if t.get("lang"):
            titles.set("lang", iso_639_1(t["lang"]))
        if t.get("lang") in series_titles:
            series_title = ET.SubElement(titles, "series_title")
            series_title.text = series_titles[t["lang"]]
        title = ET.SubElement(titles, "title")
        title.text = t["title"]


# JaLCの affiliation_identifier の type に使用できる値
JALC_AFFILIATION_IDENTIFIER_TYPES = {
    "FundRef",
    "GRID",
    "ISNI",
    "ROR",
    "NID",
    "WIKIDATA",
    "RINGGOLD",
}


def affiliation_identifier_type(scheme):
    """JPCOARの所属機関識別子のスキームをJaLCの type に変換する"""
    scheme = (scheme or "").upper()
    if scheme in JALC_AFFILIATION_IDENTIFIER_TYPES:
        return scheme
    # kakenhi などJaLCにないスキームは Other とする
    return "Other"


def add_person(parent, tag, sequence, person, name_key):
    """作成者・寄与者の要素を追加する

    JaLCのXSDスキーマでは names、affiliations、researcher_id の順に出力する
    """
    elem_person = ET.SubElement(parent, tag, {"sequence": str(sequence)})
    for name in person.get(name_key) or []:
        names = ET.SubElement(elem_person, "names")
        if name.get("lang"):
            names.set("lang", iso_639_1(name["lang"]))
        first_name = ET.SubElement(names, "first_name")
        first_name.text = name["name"]

    if person.get("affiliation"):
        affiliations = ET.SubElement(elem_person, "affiliations")
        for i, affiliation in enumerate(person["affiliation"]):
            elem_affiliation = ET.SubElement(
                affiliations, "affiliation", {"sequence": str(i)}
            )
            for affiliation_name in affiliation.get("affiliation_name") or []:
                elem_affiliation_name = ET.SubElement(
                    elem_affiliation, "affiliation_name"
                )
                elem_affiliation_name.text = affiliation_name["name"]
                if affiliation_name.get("lang"):
                    elem_affiliation_name.set(
                        "lang", iso_639_1(affiliation_name["lang"])
                    )
            for affiliation_identifier in affiliation.get("name_identifier") or []:
                elem_affiliation_identifier = ET.SubElement(
                    elem_affiliation,
                    "affiliation_identifier",
                    {
                        "type": affiliation_identifier_type(
                            affiliation_identifier.get("identifier_scheme")
                        )
                    },
                )
                elem_affiliation_identifier.text = affiliation_identifier["identifier"]

    if person.get("name_identifier"):
        researcher_id = ET.SubElement(elem_person, "researcher_id")
        for identifier in person["name_identifier"]:
            id_code = ET.SubElement(
                researcher_id,
                "id_code",
                {"type": identifier.get("identifier_scheme", "")},
            )
            id_code.text = identifier["identifier"]

    return elem_person


# JaLCのコンテンツ分類が論文（01）の資源タイプ
ARTICLE_TYPES = {
    "conference paper",
    "departmental bulletin paper",
    "journal article",
    "periodical",
    "review article",
    "data paper",
    "editorial",
    "article",
    "other",
    "newspaper",
    "software paper",
}

# JaLCのコンテンツ分類が書籍・報告書（02）の資源タイプと、書籍分類（book_classification）
# 01: 書籍、02: 報告書、03: 学位論文、04: 会議発表論文、05: 課題
# https://japanlinkcenter.org/manual/book_report/book_classification.html
BOOK_CLASSIFICATIONS = {
    "book": "01",
    # 会議録（1冊の書籍）
    "conference proceedings": "01",
    "report": "02",
    "research report": "02",
    "technical report": "02",
    "policy report": "02",
    "working paper": "02",
    "data management plan": "02",
    "thesis": "03",
    "bachelor thesis": "03",
    "master thesis": "03",
    "doctoral thesis": "03",
    "conference output": "04",
    "conference presentation": "04",
    "conference poster": "04",
}

# JaLCのコンテンツ分類が研究データ（03）・教材（04）の資源タイプ
RESEARCH_DATA_TYPES = {"dataset", "software"}
E_LEARNING_TYPES = {"learning material", "learning object"}


def jalc_classification(entry):
    """資源タイプから、JaLCの (コンテンツ分類, 論文の分類, 書籍分類) を決める

    JaLCのコンテンツ分類に対応しない資源タイプの場合は None を返す
    """
    resource_type = entry.get("type")
    # 会議発表論文は、雑誌に収録されていれば（収録物識別子があれば）論文、
    # なければ書籍・報告書の会議発表論文とする（論文には雑誌の識別子が必須のため）
    if resource_type == "conference paper" and not entry.get("source_identifier"):
        return "02", None, "04"
    if resource_type in ARTICLE_TYPES:
        return "01", "article", None
    if resource_type in BOOK_CLASSIFICATIONS:
        return "02", None, BOOK_CLASSIFICATIONS[resource_type]
    if resource_type in RESEARCH_DATA_TYPES:
        return "03", None, None
    if resource_type in E_LEARNING_TYPES:
        return "04", None, None
    return None


def add_creator(entry, root, content):
    if entry.get("creator"):
        creator_list = ET.SubElement(content, "creator_list")
        for i, creator in enumerate(entry["creator"]):
            add_person(creator_list, "creator", i, creator, "creator_name")

    return root


def add_contributor(entry, root, content, content_classification):
    """寄与者を追加する

    JaLCのXSDスキーマで寄与者（contributor_list）を記述できるのは研究データのみ
    """
    if entry.get("contributor") and content_classification.text == "03":
        contributor_list = ET.SubElement(content, "contributor_list")
        for i, contributor in enumerate(entry["contributor"]):
            elem_contributor = add_person(
                contributor_list, "contributor", i, contributor, "contributor_name"
            )
            # contributor_type は必須のため、記述がなければ Other とする
            elem_contributor.set(
                "contributor_type", contributor.get("contributor_type") or "Other"
            )

    return root


def add_date(entry, root, content, content_classification, classification):
    if entry.get("date"):
        pub_date_str = None
        date_granted = entry.get("date_granted")

        for date in entry["date"]:
            if date["date_type"] == "Issued":
                pub_date_str = date["date"]
            elif date_granted:
                pub_date_str = date_granted
            elif date["date_type"] == "Created" or date["date_type"] == "Updated":
                pub_date_str = date["date"]

        if pub_date_str:
            year, month, day = parse_date(pub_date_str)
            if year is None:
                logger.warning(f"日付 {pub_date_str} を読み込めませんでした")
            else:
                # 発行年は必須、月・日はわかる場合のみ出力する
                publication_date = ET.SubElement(content, "publication_date")
                ET.SubElement(publication_date, "year").text = f"{year:04d}"
                if month is not None:
                    ET.SubElement(publication_date, "month").text = f"{month:02d}"
                    if day is not None:
                        ET.SubElement(publication_date, "day").text = f"{day:02d}"

                # 論文の date（YYYYMMDD）は、年月日がすべてわかる場合のみ出力する
                if classification == "article" and day is not None:
                    elem_date = ET.SubElement(content, "date")
                    elem_date.text = f"{year:04d}{month:02d}{day:02d}"

    if entry.get("date") and content_classification.text == "03":
        date_list = ET.SubElement(content, "date_list")
        for date in entry["date"]:
            elem_date = ET.SubElement(date_list, "date")
            elem_date.set("type", date["date_type"])
            elem_date.text = str(date["date"])

    return root


# JPCOARの助成機関識別子のタイプとJaLCの funder_identifier の type の対応
JALC_FUNDER_IDENTIFIER_TYPES = {
    "Crossref Funder": "FundRef",
    "GRID": "GRID",
    "ISNI": "ISNI",
    "ROR": "ROR",
}


def funder_identifier_type(identifier_type):
    """JPCOARの助成機関識別子のタイプをJaLCの type に変換する"""
    # e-Rad_funder などJaLCにないタイプは Other とする
    return JALC_FUNDER_IDENTIFIER_TYPES.get(identifier_type, "Other")


def first_value(items, key):
    """言語ごとに記述された値のうち、最初の値と言語を返す"""
    for item in items or []:
        if item.get(key):
            return item[key], item.get("lang")
    return None, None


# JPCOARの関連識別子のタイプと、JaLCの related_content の type の対応
# 研究データ以外（論文・書籍・教材など）で使用できる type
JALC_RELATED_CONTENT_TYPES = {
    "DOI": "DOI",
    "ISBN": "ISBN",
    "URI": "URL",
}
# 研究データで使用できる type
JALC_RESEARCH_RELATED_CONTENT_TYPES = {
    **JALC_RELATED_CONTENT_TYPES,
    "ARK": "ARK",
    "arXiv": "arXiv",
    "HDL": "Handle",
    "PISSN": "ISSN",
    "ISSN": "ISSN",
    "EISSN": "EISSN",
    "PMID": "PMID",
    "PURL": "PURL",
}


def add_relation_list(entry, content, content_classification):
    """関連情報を relation_list として追加する

    関連識別子のタイプはJaLCの type に変換する。JaLCで使用できないタイプの関連情報と、
    関連識別子のない関連情報は出力しない
    """
    if content_classification.text == "03":
        related_content_types = JALC_RESEARCH_RELATED_CONTENT_TYPES
    else:
        related_content_types = JALC_RELATED_CONTENT_TYPES

    related_contents = []
    for relation in entry.get("relation") or []:
        related_identifier = relation.get("related_identifier") or {}
        identifier = related_identifier.get("identifier")
        identifier_type = related_identifier.get("identifier_type")
        if not identifier or not relation.get("relation_type"):
            continue
        if identifier_type not in related_content_types:
            logger.warning(
                f"関連識別子 {identifier} のタイプ {identifier_type} はJaLCで使用できないため、出力しませんでした"
            )
            continue
        related_content = ET.Element(
            "related_content",
            {
                "type": related_content_types[identifier_type],
                "relation": relation["relation_type"],
            },
        )
        related_content.text = identifier
        related_contents.append(related_content)

    # relation_list には related_content が1件以上必要
    if related_contents:
        relation_list = ET.SubElement(content, "relation_list")
        relation_list.extend(related_contents)


def parse_date(value):
    """日付を (年, 月, 日) にする。わからない部分は None とする

    YYYY、YYYY-MM、YYYY-MM-DD、年の数値、日付の範囲（1777/1830 など。開始日を使用する）
    に対応する。読み込めない場合は (None, None, None) を返す
    """
    if isinstance(value, datetime.datetime):
        value = value.date()
    if isinstance(value, datetime.date):
        return value.year, value.month, value.day
    text = str(value).strip().split("/")[0].strip()
    match = re.fullmatch(r"([0-9]{4})(?:-([0-9]{2})(?:-([0-9]{2}))?)?", text)
    if not match:
        return None, None, None
    year = int(match[1])
    month = int(match[2]) if match[2] else None
    day = int(match[3]) if match[3] else None
    try:
        # 存在しない日付（2021-02-30 など）は読み込まない
        datetime.date(year, month or 1, day or 1)
    except ValueError:
        return None, None, None
    return year, month, day


def first_publisher_name(entry):
    """出版者（publisher）、なければ出版者情報（jpcoar_publisher）の最初の出版者名"""
    for publisher in entry.get("publisher") or []:
        if publisher.get("publisher"):
            return publisher["publisher"]
    for jpcoar_publisher in entry.get("jpcoar_publisher") or []:
        for name in jpcoar_publisher.get("publisher_name") or []:
            if name.get("publisher_name"):
                return name["publisher_name"]
    return None


def add_funding_reference(entry, root, content, content_classification=None):
    """助成情報を fund_list として追加する

    研究データ（content_classification が 03）では、プログラム情報識別子、
    プログラム情報、研究課題名も award_number_group に出力する
    """
    funds = []
    for funding_reference in entry.get("funding_reference") or []:
        # funder_name は必須で、1件のみ記述できる
        funder_name_text, funder_name_lang = first_value(
            funding_reference.get("funder_name"), "funder_name"
        )
        if funder_name_text is None:
            continue

        fund = ET.Element("fund")
        funder_name = ET.SubElement(fund, "funder_name")
        funder_name.text = funder_name_text
        if funder_name_lang:
            funder_name.set("lang", iso_639_1(funder_name_lang))

        identifier = funding_reference.get("funder_identifier") or {}
        if identifier.get("funder_identifier"):
            funder_identifier = ET.SubElement(
                fund,
                "funder_identifier",
                {
                    "type": funder_identifier_type(
                        identifier.get("funder_identifier_type")
                    )
                },
            )
            funder_identifier.text = str(identifier["funder_identifier"])

        # award_number_group には award_number が必須
        award = funding_reference.get("award_number") or {}
        if award.get("award_number"):
            award_number_group = ET.SubElement(fund, "award_number_group")
            if content_classification is not None and (
                content_classification.text == "03"
            ):
                add_research_data_program(award_number_group, funding_reference)
            award_number = ET.SubElement(award_number_group, "award_number")
            award_number.text = str(award["award_number"])
            if award.get("award_number_type"):
                award_number.set("type", award["award_number_type"])

        funds.append(fund)

    # fund_list には fund が1件以上必要
    if funds:
        fund_list = ET.SubElement(content, "fund_list")
        fund_list.extend(funds)

    return root


def add_research_data_program(award_number_group, funding_reference):
    """研究データの award_number_group にプログラム情報と研究課題名を追加する

    XSDスキーマの順序（program_id、program_name、project_name）で出力する
    """
    stream_identifier = funding_reference.get("funding_stream_identifier") or {}
    if stream_identifier.get("funding_stream_identifier"):
        program_id = ET.SubElement(award_number_group, "program_id")
        program_id.text = str(stream_identifier["funding_stream_identifier"])

    program_name_text, _ = first_value(
        funding_reference.get("funding_stream"), "funding_stream"
    )
    if program_name_text:
        program_name = ET.SubElement(award_number_group, "program_name")
        program_name.text = program_name_text

    project_name_text, _ = first_value(
        funding_reference.get("award_title"), "award_title"
    )
    if project_name_text:
        project_name = ET.SubElement(award_number_group, "project_name")
        project_name.text = project_name_text


# 分類記号を値とする主題のスキーム。キーワードではないため keyword_list に出力しない
CLASSIFICATION_SUBJECT_SCHEMES = {"NDC", "NDLC", "DDC", "UDC", "LCC"}


def add_keyword_list(entry, content, content_classification):
    """主題を keyword_list として追加する

    JaLCのXSDスキーマで keyword_list を記述できるのは論文（01）と教材（04）のみ
    """
    if content_classification.text not in ("01", "04"):
        return

    subjects = [
        d
        for d in entry.get("subject") or []
        if d.get("subject")
        and d.get("subject_scheme") not in CLASSIFICATION_SUBJECT_SCHEMES
    ]
    if not subjects:
        return

    keyword_list = ET.SubElement(content, "keyword_list")
    for i, d in enumerate(subjects):
        check_length(str(d["subject"]), KEYWORD_MAX_LENGTH, "主題", d.get("lang"))
        keyword = ET.SubElement(keyword_list, "keyword", {"sequence": str(i)})
        if d.get("lang"):
            keyword.set("lang", iso_639_1(d["lang"]))
        keyword.text = str(d["subject"])


def add_subject_list(entry, content, content_classification):
    """主題を subject_list として追加する（研究データのみ）

    研究データでは subject_scheme で主題のスキームを記述できるため、
    keyword_list と異なり分類記号の主題も出力する
    """
    if content_classification.text != "03":
        return

    subjects = [d for d in entry.get("subject") or [] if d.get("subject")]
    if not subjects:
        return

    subject_list = ET.SubElement(content, "subject_list")
    for d in subjects:
        check_length(str(d["subject"]), SUBJECT_MAX_LENGTH, "主題", d.get("lang"))
        subject = ET.SubElement(subject_list, "subject")
        if d.get("lang"):
            subject.set("lang", iso_639_1(d["lang"]))
        # subject_uri は主題の値のURIで、スキームのURI（scheme_uri）ではないため出力しない
        if d.get("subject_scheme"):
            subject.set("subject_scheme", d["subject_scheme"])
        subject.text = str(d["subject"])


# JaLCで使用できるアクセス権（Toguraのアクセス権と同じ値）
JALC_ACCESS_RIGHTS = {
    "open access",
    "restricted access",
    "metadata only access",
    "embargoed access",
}


def add_rights(entry, content, content_classification):
    """権利情報を rights_list、アクセス権を access_rights として追加する

    JaLCのXSDスキーマで rights_list・access_rights を記述できるのは、
    論文（01）と研究データ（03）のみ
    """
    if content_classification.text not in ("01", "03"):
        return

    # 権利情報。言語は記述できないため、同じ内容の権利情報は1回だけ出力する
    rights_values = []
    for data in entry.get("rights") or []:
        uri = str(data.get("rights_uri") or "").strip()
        text = str(data.get("rights") or "").strip() or uri
        if text and (text, uri) not in rights_values:
            rights_values.append((text, uri))
    if rights_values:
        rights_list = ET.SubElement(content, "rights_list")
        for text, uri in rights_values:
            check_length(text, RIGHTS_MAX_LENGTH, "権利情報")
            rights = ET.SubElement(rights_list, "rights")
            rights.text = text
            if uri:
                rights.set("uri", uri)

    # アクセス権。エンバーゴ期間中の資料は、利用可能日を date（YYYYMMDD）とする
    access_rights = entry.get("access_rights")
    if access_rights in JALC_ACCESS_RIGHTS:
        elem_access_rights = ET.SubElement(content, "access_rights")
        elem_access_rights.text = access_rights
        if access_rights == "embargoed access":
            available_date = embargo_end_date(entry)
            if available_date:
                elem_access_rights.set("date", available_date)


def embargo_end_date(entry):
    """利用可能日（date_type が Available の日付）を YYYYMMDD の形式で返す

    年月日がすべてわかる利用可能日のうち、最も遅いものを返す。なければ None を返す
    """
    dates = []
    for date in entry.get("date") or []:
        if date.get("date_type") != "Available":
            continue
        year, month, day = parse_date(date.get("date"))
        if day is not None:
            dates.append(f"{year:04d}{month:02d}{day:02d}")
    return max(dates, default=None)


def add_abstract_list(entry, content, content_classification):
    """内容記述のうち抄録を abstract_list として追加する（論文のみ）

    JaLCのXSDスキーマで abstract_list を記述できるのは論文のみ。
    内容記述の種別が Abstract のものだけを出力する
    """
    if content_classification.text != "01":
        return

    abstracts = [
        d
        for d in entry.get("description") or []
        if d.get("description") and d.get("description_type") == "Abstract"
    ]
    if not abstracts:
        return

    abstract_list = ET.SubElement(content, "abstract_list")
    for d in abstracts:
        check_length(str(d["description"]), ABSTRACT_MAX_LENGTH, "抄録", d.get("lang"))
        abstract = ET.SubElement(abstract_list, "abstract")
        if d.get("lang"):
            abstract.set("lang", iso_639_1(d["lang"]))
        abstract.text = str(d["description"])


# JaLCの description の type に使用できる値
JALC_DESCRIPTION_TYPES = {
    "Abstract",
    "Methods",
    "SeriesInformation",
    "TableOfContents",
    "TechnicalInfo",
    "Other",
}


def add_description_list(entry, content, content_classification):
    """内容記述を description_list として追加する（研究データのみ）

    研究データでは内容記述の種別を type で記述できるため、抄録以外も出力する
    """
    if content_classification.text != "03":
        return

    descriptions = [d for d in entry.get("description") or [] if d.get("description")]
    if not descriptions:
        return

    description_list = ET.SubElement(content, "description_list")
    for d in descriptions:
        check_length(
            str(d["description"]), DESCRIPTION_MAX_LENGTH, "内容記述", d.get("lang")
        )
        # type は必須のため、種別がない、またはJaLCにない種別の場合は Other とする
        description_type = d.get("description_type")
        if description_type not in JALC_DESCRIPTION_TYPES:
            description_type = "Other"
        description = ET.SubElement(
            description_list, "description", {"type": description_type}
        )
        if d.get("lang"):
            description.set("lang", iso_639_1(d["lang"]))
        description.text = str(d["description"])


def iso_639_1(lang):
    if len(lang) > 2:
        if lang != "und":
            return lang[:2]
        else:
            return "unk"
    else:
        return lang
