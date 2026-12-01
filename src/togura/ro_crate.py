import datetime
import glob
import hashlib
import mimetypes
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from importlib import metadata
from logging import DEBUG, getLogger

import iso639
from rocrate.model.contextentity import ContextEntity
from rocrate.model.person import Person
from rocrate.model.softwareapplication import SoftwareApplication
from rocrate.rocrate import ROCrate
from ruamel.yaml import YAML

logger = getLogger(__name__)
logger.setLevel(DEBUG)


def generate(data_dir, output_dir, root):
    """RO-Crateのディレクトリを出力する"""
    entry_id = os.path.basename(data_dir).split("_")[0]
    yaml = YAML()

    with open(f"{data_dir}/jpcoar20.yaml", encoding="utf-8") as file:
        entry = yaml.load(file)

    crate = ROCrate(gen_preview=False)
    crate.name = entry["title"][0]["title"]

    # ファイルを追加
    for file in glob.glob(f"{data_dir}/*"):
        filename = os.path.basename(file)
        if filename == "jpcoar20.yaml":
            continue

        crate.add_file(
            file,
            properties={
                "contentSize": str(os.path.getsize(file)),
                "encodingFormat": mimetypes.guess_type(file)[0],
                "sha256": sha256_of(file),
            },
        )

    # 作成者・寄与者を追加し、ルートデータセットの author・contributor から参照する
    add_people(crate, entry.get("creator"), "creator_name", "author")
    add_people(crate, entry.get("contributor"), "contributor_name", "contributor")

    # 権利情報を追加し、ルートデータセットの license から参照する
    add_rights(crate, entry.get("rights"))

    # 内容記述をルートデータセットの abstract・description に追加する
    add_descriptions(crate, entry.get("description"))

    # 出版者を追加し、ルートデータセットの publisher から参照する
    add_publishers(crate, entry.get("jpcoar_publisher"), entry.get("publisher"))

    # 作成日・更新日、言語、アクセス権を、ルートデータセットに追加する
    add_dates(crate, entry.get("date"))
    set_date_published(crate, entry.get("date"), entry.get("date_granted"))

    # ページ・大きさを、ルートデータセットに追加する
    add_pages(crate, entry)
    add_extents(crate, entry.get("extent"))
    add_languages(crate, entry.get("language"))
    add_access_rights(crate, entry.get("access_rights"))

    # JPCOARスキーマのXMLファイルを追加
    with tempfile.TemporaryDirectory() as tempdir:
        with open(f"{tempdir}/jpcoar20.xml", "w", encoding="utf-8") as xml_file:
            ET.indent(root, space="\t", level=0)
            xml_file.write(ET.tostring(root, encoding="unicode", xml_declaration=True))
            # ファイルの大きさとハッシュ値を求める前に、書き込みを完了させる
            xml_file.flush()
            crate.add_file(
                xml_file.name,
                dest_path="jpcoar20.xml",
                properties={
                    "contentSize": str(os.path.getsize(xml_file.name)),
                    "encodingFormat": "application/xml",
                    "sha256": sha256_of(xml_file.name),
                },
            )

        # RO-Crateを作成したソフトウェア（Togura）を記録する
        add_generator(crate)

        # ディレクトリを出力
        crate_dir = os.path.join(output_dir, entry_id)
        crate.write(crate_dir)


TOGURA_URL = "https://github.com/nabeta/togura"


def add_generator(crate):
    """RO-Crateを作成したソフトウェアとして、Toguraの名前とバージョンを記録する

    RO-Crate 1.2以降の仕様（Provenance of entities）に従い、ソフトウェアを
    SoftwareApplication とし、ro-crate-metadata.json を result とする
    CreateAction の instrument から参照する
    """
    generator = crate.get(TOGURA_URL)
    if generator is None:
        generator = SoftwareApplication(
            crate,
            TOGURA_URL,
            properties={
                "name": "Togura",
                "version": metadata.version("togura"),
                "url": TOGURA_URL,
            },
        )
        crate.add(generator)
    crate.add_action(
        generator,
        identifier="#togura-create-ro-crate",
        result=crate.metadata,
        properties={
            "@type": "CreateAction",
            "name": "ToguraによるRO-Crateの作成",
            "endTime": datetime.datetime.now(datetime.UTC)
            .replace(microsecond=0)
            .isoformat(),
        },
    )


def sha256_of(path, chunk_size=1024 * 1024):
    """ファイルのSHA-256のハッシュ値（16進数の文字列）

    RO-Crate 1.3のJSON-LDのコンテキストでは、sha256 は http://schema.org/sha256 と定義されている。
    大きなファイルでもメモリを使いすぎないよう、分割して読み込む
    """
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def orcid_of(person):
    """作成者・寄与者のORCIDをURLの形式で返す。ORCIDがなければ None を返す"""
    for name_identifier in person.get("name_identifier") or []:
        identifier = str(name_identifier.get("identifier") or "").strip()
        if name_identifier.get("identifier_scheme") == "ORCID" and identifier:
            return f"https://orcid.org/{identifier.removeprefix('https://orcid.org/')}"
    return None


def add_people(crate, people, name_key, property_name):
    """作成者・寄与者を Person としてRO-Crateに追加し、ルートデータセットから参照する

    ORCIDがあれば、ORCIDのURLを Person の @id とする（RO-Crateの推奨）。
    同じORCIDの人物は1つの Person とし、同じ項目から2回以上参照しない
    """
    for data in people or []:
        names = data.get(name_key) or []
        if not names:
            continue

        orcid = orcid_of(data)
        person = crate.get(orcid) if orcid else None
        if person is None:
            person = Person(crate, orcid, properties={"name": names[0]["name"]})
            crate.add(person)

        link_from_root(crate, property_name, person)


def link_from_root(crate, property_name, entity):
    """ルートデータセットの項目から、エンティティを参照する。すでに参照していれば追加しない"""
    linked = crate.root_dataset.get(property_name) or []
    if not isinstance(linked, list):
        linked = [linked]
    if entity not in linked:
        crate.root_dataset.append_to(property_name, entity)


def add_rights(crate, rights):
    """権利情報を CreativeWork としてRO-Crateに追加し、ルートデータセットの license から参照する

    権利情報のURIがあれば、URIを CreativeWork の @id とする（RO-Crateの推奨）。
    URIがなければ、RO-Crate内のIDとする。同じURIの権利情報は1つの CreativeWork とする
    """
    for data in rights or []:
        uri = str(data.get("rights_uri") or "").strip()
        text = str(data.get("rights") or "").strip()
        if not uri and not text:
            continue

        license_entity = crate.get(uri) if uri else None
        if license_entity is None:
            license_entity = ContextEntity(
                crate,
                uri or None,
                properties={"@type": "CreativeWork", "name": text or uri},
            )
            crate.add(license_entity)

        link_from_root(crate, "license", license_entity)


def add_descriptions(crate, descriptions):
    """内容記述をルートデータセットの abstract・description に追加する

    内容記述の種類が Abstract のものは abstract に、それ以外は description に追加する。
    RO-Crateではルートデータセットに description が必要なため、抄録以外の内容記述が
    なければ、抄録を description にも追加する。同じ文字列は1回だけ追加する
    """
    abstracts = []
    others = []
    for data in descriptions or []:
        text = str(data.get("description") or "").strip()
        if not text:
            continue
        if data.get("description_type") == "Abstract":
            abstracts.append(text)
        else:
            others.append(text)

    # 1件の場合は文字列、2件以上の場合はリストとする
    for text in dict.fromkeys(abstracts):
        crate.root_dataset.append_to("abstract", text, compact=True)
    for text in dict.fromkeys(others or abstracts):
        crate.root_dataset.append_to("description", text, compact=True)


def unique_texts(values):
    """前後の空白を除き、空の値と重複を除いた文字列の一覧"""
    texts = (str(value or "").strip() for value in values)
    return list(dict.fromkeys(text for text in texts if text))


def add_organization(crate, names):
    """組織を Organization としてRO-Crateに追加し、ルートデータセットの publisher から参照する

    最初の名前を name とし、2つ目以降の名前（ほかの言語の名前など）を alternateName とする
    """
    properties = {"@type": "Organization", "name": names[0]}
    if len(names) > 1:
        properties["alternateName"] = names[1:]
    organization = ContextEntity(crate, properties=properties)
    crate.add(organization)
    link_from_root(crate, "publisher", organization)


def add_publishers(crate, jpcoar_publishers, publishers):
    """出版者を Organization としてRO-Crateに追加し、ルートデータセットの publisher から参照する

    - 出版者情報（jpcoar_publisher）: 出版者ごとに1つの Organization とする
    - 出版者（publisher）: 言語ごとの名前が同じ出版者かどうかわからないため、
      名前ごとに1つの Organization とする。出版者情報と同じ名前は除く
    """
    used_names = set()
    for data in jpcoar_publishers or []:
        names = unique_texts(
            name.get("publisher_name") for name in data.get("publisher_name") or []
        )
        if names:
            add_organization(crate, names)
            used_names.update(names)

    for name in unique_texts(data.get("publisher") for data in publishers or []):
        if name not in used_names:
            add_organization(crate, [name])
            used_names.add(name)


def iso_date(value):
    """日付をISO 8601の文字列（YYYY、YYYY-MM、YYYY-MM-DD）にする

    日付の範囲（1777/1830 など）や読み込めない値の場合は None を返す
    """
    if isinstance(value, datetime.datetime):
        return value.date().isoformat()
    if isinstance(value, datetime.date):
        return value.isoformat()
    text = str(value).strip()
    if re.fullmatch(r"[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?", text):
        try:
            year, month, day = (text.split("-") + ["1", "1"])[:3]
            datetime.date(int(year), int(month), int(day))
        except ValueError:
            return None
        return text
    return None


def add_dates(crate, dates):
    """日付の種類が Created・Updated の日付を、dateCreated・dateModified とする

    作成日が複数あれば最も早い日、更新日が複数あれば最も遅い日とする。
    ISO 8601の日付として出力できない日付は、警告を記録して出力しない
    """
    values = {"Created": [], "Updated": []}
    for date in dates or []:
        date_type = date.get("date_type")
        if date_type not in values:
            continue
        value = iso_date(date.get("date"))
        if value is None:
            logger.warning(
                f"日付 {date.get('date')} はISO 8601の日付ではないため、RO-Crateに出力しませんでした"
            )
            continue
        values[date_type].append(value)
    # YYYY、YYYY-MM、YYYY-MM-DD は、文字列の順序で日付の順序になる
    if values["Created"]:
        crate.root_dataset["dateCreated"] = min(values["Created"])
    if values["Updated"]:
        crate.root_dataset["dateModified"] = max(values["Updated"])


def date_published(dates, date_granted=None):
    """資料の発行日を、RO-Crateの datePublished に使用するISO 8601の日付で返す

    1. 日付の種類が Issued の日付（複数あれば最も早い日）。日付の範囲（1777/1830 など）
       の場合は、開始日とする
    2. 学位授与年月日（date_granted）
    どちらもなければ None を返す
    """
    issued = []
    for date in dates or []:
        if date.get("date_type") != "Issued":
            continue
        value = date.get("date")
        # 日付の範囲は開始日とする
        if isinstance(value, str) and "/" in value:
            value = value.split("/")[0]
        if iso := iso_date(value):
            issued.append(iso)
    if issued:
        return min(issued)
    if date_granted is not None:
        return iso_date(date_granted)
    return None


def set_date_published(crate, dates, date_granted=None):
    """ルートデータセットの datePublished を、資料の発行日とする

    ro-crate-py は datePublished に実行日時を設定するため、資料の発行日で置き換える。
    発行日がわからない場合は、RO-Crateで必須のため実行日時のままとし、警告を記録する
    """
    value = date_published(dates, date_granted)
    if value is None:
        logger.warning(
            "発行日（Issued）がないため、RO-Crateの datePublished は出力した日時になります"
        )
        return
    crate.root_dataset["datePublished"] = value


def language_tag(code):
    """ISO 639-3の言語コード（jpn など）を、BCP 47の言語タグ（ja など）にする

    2文字の言語コードがない言語は、3文字の言語コードのままとする
    """
    code = str(code).strip()
    try:
        return iso639.Language.match(code).part1 or code
    except iso639.LanguageNotFoundError:
        return code


def add_languages(crate, languages):
    """言語をルートデータセットの inLanguage とする。1件の場合は文字列、2件以上はリスト"""
    tags = list(dict.fromkeys(language_tag(code) for code in languages or [] if code))
    for tag in tags:
        crate.root_dataset.append_to("inLanguage", tag, compact=True)


def add_access_rights(crate, access_rights):
    """アクセス権（open access など）をルートデータセットの conditionsOfAccess とする"""
    if access_rights:
        crate.root_dataset["conditionsOfAccess"] = str(access_rights)


def add_pages(crate, entry):
    """開始ページ・終了ページ・ページ数を pageStart・pageEnd・numberOfPages とする

    ページは「iv」「e123」のような値もあるため文字列、ページ数は整数とする。
    整数にできないページ数は、警告を記録して出力しない
    """
    for key, property_name in [("page_start", "pageStart"), ("page_end", "pageEnd")]:
        value = str(entry.get(key) or "").strip()
        if value:
            crate.root_dataset[property_name] = value

    num_pages = entry.get("num_pages")
    if num_pages is None or str(num_pages).strip() == "":
        return
    try:
        crate.root_dataset["numberOfPages"] = int(str(num_pages).strip())
    except ValueError:
        logger.warning(
            f"ページ数 {num_pages} は整数ではないため、RO-Crateに出力しませんでした"
        )


def add_extents(crate, extents):
    """大きさを materialExtent とする。1件の場合は文字列、2件以上はリスト"""
    values = dict.fromkeys(
        str(data.get("extent") or "").strip() for data in extents or []
    )
    for value in values:
        if value:
            crate.root_dataset.append_to("materialExtent", value, compact=True)
