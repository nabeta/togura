"""資料識別子一覧・著者識別子一覧のExcelファイルの処理（work-file コマンド）"""

import math
import re
import zipfile
from logging import INFO, getLogger
from pathlib import Path
from urllib.parse import urlparse

from ruamel.yaml import YAML

from togura import cinii, collection, openalex, researchmap
from togura.config import Config
from togura.webapi import normalize_doi_url

logger = getLogger(__name__)
logger.setLevel(INFO)


# jpcoar20.yaml の先頭に記述する、VSCodeでのメタデータのチェックのための記述
YAML_SCHEMA_HEADER = "# yaml-language-server: $schema=../../schema/jpcoar.json\n\n"


class WorkIdFileError(ValueError):
    """資料識別子一覧のExcelファイルの書式が正しくない場合のエラー"""


class ImportStoppedError(Exception):
    """メタデータの作成を途中で終了した場合のエラー

    created は、それまでに作成したメタデータファイルのパスの一覧
    """

    def __init__(self, message, created):
        super().__init__(message)
        self.created = created


def read_excel(file, error_class, **options):
    """Excelファイルを読み込む。読み込めなければ error_class の例外を送出する"""
    # pandasは多くのメモリを使用するため、Excelファイルを読み書きするときのみ読み込む
    import pandas as pd

    try:
        return pd.read_excel(file, **options)
    # Excelの形式でない場合の例外は、ファイルの内容や拡張子によって異なる
    except (OSError, ValueError, KeyError, ImportError, zipfile.BadZipFile) as e:
        raise error_class(
            f"{file} を読み込めませんでした。Excelブック（.xlsx）形式のファイルであることと、"
            "ほかのソフトウェアで開いていないことを確認してください。"
        ) from e


def import_from_work_id(file):
    """資料識別子一覧のExcelファイルから、資料ごとのメタデータファイルを作成する

    作成したメタデータファイルのパスの一覧を返す。OpenAlexに接続できないなど、残りの資料の
    書誌情報も取得できない場合は、ImportStoppedError を送出する
    """
    rows = read_work_ids(file)
    openalex.configure()
    work_dir = Path.cwd() / "work"
    existing = existing_entries(work_dir)
    created = []
    for entry_id, url in rows:
        reason = skip_reason(entry_id, url, existing)
        if reason:
            logger.warning(f"登録番号 {entry_id} {reason}、スキップしました")
            continue
        try:
            entry = fetch_entry(url)
        except openalex.OpenAlexUnavailableError as e:
            raise ImportStoppedError(str(e), created) from e
        if entry is not None:
            path = write_entry(work_dir, entry_id, entry)
            created.append(path)
            # 一覧に同じ登録番号の行がほかにもあれば、スキップする
            existing[entry_id] = path.parent

    return created


def read_work_ids(file):
    """資料識別子一覧のExcelファイルから、登録番号とURLの組の一覧を読み込む

    登録番号を記入していない行は対象外とする
    """
    # 登録番号は数値ではなくそのままの値で読み込む（空欄があると 1001.0 のようになるため）
    df = read_excel(file, WorkIdFileError, dtype={"id": object})
    missing_columns = {"id", "url"} - set(df.columns)
    if missing_columns:
        raise WorkIdFileError(
            f"{file} に {'、'.join(sorted(missing_columns))} 列がありません。"
        )
    rows = [
        (normalize_entry_id(entry_id), url)
        for entry_id, url in zip(df["id"], df["url"], strict=True)
    ]
    return [(entry_id, url) for entry_id, url in rows if entry_id is not None]


def existing_entries(work_dir):
    """作成済みの資料の、登録番号とフォルダの対応"""
    entries = {}
    if work_dir.is_dir():
        for path in collection.entry_dirs(work_dir):
            entries.setdefault(collection.entry_id_of(path), path)
    return entries


def skip_reason(entry_id, url, existing):
    """メタデータを作成しない行であれば、その理由を返す。作成する行であれば None を返す"""
    if not re.fullmatch(r"[0-9]+", entry_id):
        return "は半角の数字ではないため"
    if doi_url_from_cell(url) is None and not cinii.is_cinii_url(url):
        return f"の {url} はDOIでもCiNii ResearchのURLでもないため"
    # 作成済みのメタデータを上書きしない
    if entry_id in existing:
        return f"の資料はすでに {existing[entry_id]} にあるため"
    return None


def fetch_entry(url):
    """DOIまたはCiNii ResearchのURLから、メタデータを取得する。取得できなければ None を返す"""
    doi_url = doi_url_from_cell(url)
    if doi_url is not None:
        return entry_from_openalex(doi_url)
    return entry_from_cinii(url.strip())


def entry_from_openalex(doi_url):
    """OpenAlexからメタデータを取得する。取得できなければ None を返す

    ほかの資料のメタデータも取得できない場合は、OpenAlexUnavailableError を送出する
    """
    try:
        work = openalex.find_work(doi_url)
    except openalex.OpenAlexUnavailableError:
        raise
    except openalex.OpenAlexError as e:
        logger.error(f"{e}。スキップしました")
        return None
    return openalex.generate_entry(work) if work is not None else None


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


class AuthorIdFileError(ValueError):
    """著者識別子一覧のExcelファイルの書式が正しくない場合のエラー"""


def generate_work_id_from_author_id(author_id_file, work_id_file):
    """著者識別子一覧のExcelファイルから、資料識別子一覧のExcelファイルを作成する

    著者の論文の一覧をOpenAlexから取得できない場合と、OpenAlexのAPIキーが正しくない場合は、
    ファイルを作成せずに OpenAlexError を送出する
    """
    openalex.configure()

    # Excelファイルを読み込み
    author_df = read_excel(author_id_file, AuthorIdFileError)
    if "url" not in author_df.columns:
        raise AuthorIdFileError(
            f"{author_id_file} に url 列がありません。著者のORCIDやresearchmapのURLを url 列に記入してください。"
        )
    author_urls = [str(url).strip() for url in author_df["url"].dropna()]

    works = [fetch_work(work_id) for work_id in works_from_author_id(author_urls)]
    write_work_ids(work_id_file, works)


def write_work_ids(file, works):
    """資料識別子一覧のExcelファイルを、出版年の順に書き出す

    タイトルなどは外部のWebAPIから取得した値のため、= で始まる場合も数式ではなく文字列として書き出す。
    Excelファイルに書き出せない制御文字は取り除く
    """
    # pandasは多くのメモリを使用するため、Excelファイルを読み書きするときのみ読み込む
    import pandas as pd
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    rows = [
        {
            key: ILLEGAL_CHARACTERS_RE.sub("", value)
            if isinstance(value, str)
            else value
            for key, value in work.items()
        }
        for work in works
    ]
    df = pd.DataFrame(rows, columns=WORK_ID_COLUMNS).sort_values("publication_year")
    with pd.ExcelWriter(file, engine="openpyxl") as writer:
        df.to_excel(writer, index=False)
        for row in writer.book.active.iter_rows():
            for cell in row:
                if not isinstance(cell.value, str):
                    continue
                cell.data_type = "s"
                # Excelでセルを編集して確定したときにも、数式に変換されないようにする
                if cell.value.startswith(("=", "+", "-", "@")):
                    cell.quotePrefix = True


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
    """OpenAlexから書誌情報とオープンアクセスの情報を取得する

    取得できなければURLのみを記入した行を返す。ただし、APIキーが正しくない場合は
    OpenAlexApiKeyError を送出する
    """
    try:
        work = openalex.find_work(doi_url)
    except openalex.OpenAlexApiKeyError:
        raise
    except openalex.OpenAlexError as e:
        logger.error(f"{e}（{doi_url}はURLのみを記入しました）")
        return work_row(doi_url)
    if work is None:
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
    """CiNii Researchから書誌情報を取得する。取得できなければURLのみを記入した行を返す"""
    try:
        work = cinii.fetch_record(url, Config().cinii_api_key)
    except cinii.CiNiiAccessError as e:
        logger.error(f"{e}。URLのみを記入しました")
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


def works_from_author_id(author_urls):
    """著者のURLから、資料識別子（DOI・CiNii ResearchのURL）の一覧を作成する

    重複を除き、並べ替えた一覧を返す
    """
    work_ids = set()
    for url in author_urls:
        hostname = urlparse(url).hostname
        if hostname == "orcid.org":
            work_ids.update(openalex.orcid_works(url))
        elif hostname == "researchmap.jp":
            work_ids.update(researchmap.researchmap_works(url))
        else:
            # ORCID・researchmap以外のURLは対象外
            logger.warning(f"{url}はORCIDまたはresearchmapのURLではありません")

    return sorted(work_ids)
