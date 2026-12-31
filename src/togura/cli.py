import re
import shutil
import subprocess
import sys
import traceback
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from enum import Enum
from importlib import metadata
from logging import INFO, basicConfig, getLogger
from pathlib import Path
from typing import Annotated, NoReturn

import pwinput
import typer
import xmlschema
from ruamel.yaml import YAML, YAMLError

import togura.migrate as migrate_repository
from togura import (
    collection,
    embargo,
    fixity,
    html,
    iiif,
    importer,
    jalc,
    jpcoar,
    openalex,
    resourcesync,
    ro_crate,
    sitemap,
    verify,
)
from togura.collection import entry_id_of
from togura.config import Config, write_config
from togura.progress import ProgressDisplay

__version__ = metadata.version("togura")
app = typer.Typer()
basicConfig()
logger = getLogger(__name__)
logger.setLevel(INFO)

# XML 1.0で使用できない文字（タブと改行を除く制御文字など） https://www.w3.org/TR/xml/#charsets
XML_INVALID_CHARACTER = re.compile(
    r"[^\t\n\r\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]"
)

work_file_app = typer.Typer(help="資料の情報のファイルを作成します")
app.add_typer(work_file_app, name="work-file")


def version_callback(value: bool):
    if value:
        print(__version__)
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool | None,
        typer.Option("--version", callback=version_callback, is_eager=True),
    ] = None,
):
    pass


PACKAGE_DIR = Path(__file__).parent
# setup で作成する空のディレクトリ
PROJECT_DIRS = ["archive", "checksums", "public/.well-known", "schema", "trash", "work"]
# setup でパッケージからコピーするディレクトリ
PROJECT_COPY_DIRS = ["samples", "templates", ".vscode"]
# setup --update-templates で、更新前のテンプレートを保存するフォルダ
TEMPLATES_BACKUP_DIR = "templates_backup"
# schema フォルダに置く、メタデータの定義ファイル（JSON Schema）
SCHEMA_FILENAME = "jpcoar.json"
# setup --update-schema で、更新前の定義ファイルを保存するフォルダ
SCHEMA_BACKUP_DIR = "schema_backup"

DEFAULT_ORGANIZATION = "鳥座大学"
DEFAULT_BASE_URL = "https://togura.example.jp"
DEFAULT_JALC_SITE_ID = "SI/togura.dummy"
DEFAULT_LOGO_FILENAME = "logo.png"
# publish コマンドのアップロード先の例
PUBLISH_DESTINATION_EXAMPLE = "myserver:/var/www/html"


def copy_missing_files(source: Path, dest: Path) -> None:
    """source のファイルのうち、dest にないファイルのみをコピーする

    既存のファイル（編集したテンプレートなど）は上書きしない
    """
    for file in source.rglob("*"):
        if not file.is_file():
            continue
        target = dest / file.relative_to(source)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, target)


def create_backup_dir(parent: Path) -> Path:
    """更新前のファイルを保存する、実行した日時のフォルダを作成する"""
    # 以前のバックアップを上書きしないよう、フォルダがすでにある場合はエラーにする
    timestamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
    backup_dir = parent / timestamp
    backup_dir.mkdir(parents=True)
    return backup_dir


def update_template_files(project_dir: Path) -> tuple[list[str], Path | None]:
    """templates フォルダのテンプレートを、パッケージに含まれるテンプレートに更新する

    内容の異なるファイルのみを、templates_backup/<日時> フォルダにバックアップしてから置き換える。
    ロゴなどの画像ファイル（images フォルダ）と、パッケージにないファイル（head_custom.html など）は
    変更しない。更新したファイル名の一覧と、バックアップのフォルダを返す
    """
    source_dir = PACKAGE_DIR / "templates"
    templates_dir = project_dir / "templates"
    outdated = [
        source.name
        for source in sorted(source_dir.iterdir())
        if source.is_file()
        and (templates_dir / source.name).is_file()
        and (templates_dir / source.name).read_bytes() != source.read_bytes()
    ]
    if not outdated:
        return [], None

    backup_dir = create_backup_dir(project_dir / TEMPLATES_BACKUP_DIR)
    # すべてのファイルのバックアップが終わってから置き換える
    for name in outdated:
        shutil.copy2(templates_dir / name, backup_dir / name)
    for name in outdated:
        shutil.copyfile(source_dir / name, templates_dir / name)
    return outdated, backup_dir


def update_schema_file(project_dir: Path) -> Path | None:
    """schema フォルダの定義ファイルを、パッケージに含まれる定義ファイルに更新する

    内容が異なる場合のみ、schema_backup/<日時> フォルダにバックアップしてから置き換える。
    XSDなど、schema フォルダのほかのファイルは変更しない。
    バックアップのファイルを返す。更新しなかった場合はNoneを返す
    """
    source = PACKAGE_DIR / "schema" / SCHEMA_FILENAME
    target = project_dir / "schema" / SCHEMA_FILENAME
    if target.read_bytes() == source.read_bytes():
        return None

    backup = create_backup_dir(project_dir / SCHEMA_BACKUP_DIR) / SCHEMA_FILENAME
    shutil.copy2(target, backup)
    shutil.copyfile(source, target)
    return backup


def create_project_files(project_dir: Path) -> None:
    """Toguraのフォルダとファイルを作成する

    すでにあるフォルダやファイルは変更しないため、何度実行しても同じ結果になる
    """
    for name in PROJECT_DIRS:
        (project_dir / name).mkdir(parents=True, exist_ok=True)

    schema = project_dir / "schema" / SCHEMA_FILENAME
    if not schema.exists():
        shutil.copy2(PACKAGE_DIR / "schema" / SCHEMA_FILENAME, schema)
    for name in PROJECT_COPY_DIRS:
        copy_missing_files(PACKAGE_DIR / name, project_dir / name)

    # テンプレートのヘッダーファイルを作成する。編集済みのファイルは上書きしない
    head_custom = project_dir / "templates" / "head_custom.html"
    if not head_custom.exists():
        shutil.copyfile(PACKAGE_DIR / "templates" / "bootstrap.html", head_custom)


def load_config_values(path: Path) -> dict:
    """設定ファイルの内容を読み込む。ファイルがなければ空の辞書を返す"""
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8") as file:
        values = YAML().load(file)
    return values if isinstance(values, dict) else {}


def ask(message: str, default: str = "") -> str:
    """入力を受け付け、空欄の場合は初期値を返す"""
    return input(message).strip() or default


def ask_secret(message: str, current: str = "") -> str:
    """APIキーなど、画面に表示しない入力を受け付ける

    設定済みの値がある場合、空欄なら設定済みの値をそのまま使用する
    """
    if current:
        message = f"{message}（設定済み。変更しない場合は空欄）"
    return pwinput.pwinput(f"{message}:", mask="*").strip() or current


def report_template_update(project_dir: Path) -> None:
    """テンプレートを更新し、結果を表示する"""
    updated, backup_dir = update_template_files(project_dir)
    if not updated:
        typer.echo("テンプレートはすべて最新です。")
        return
    typer.echo(f"{len(updated)}件のテンプレートを更新しました。")
    for name in updated:
        typer.echo(f"  {name}")
    typer.echo(
        f"更新前のテンプレートは {backup_dir} に保存しました。"
        "テンプレートを編集していた場合は、編集内容を更新後のテンプレートに反映してください。"
    )


def report_schema_update(project_dir: Path) -> None:
    """メタデータの定義ファイルを更新し、結果を表示する"""
    backup = update_schema_file(project_dir)
    if backup is None:
        typer.echo("メタデータの定義ファイルは最新です。")
        return
    typer.echo(
        f"メタデータの定義ファイル（schema/{SCHEMA_FILENAME}）を更新しました。"
        f"更新前のファイルは {backup} に保存しました。"
    )


@app.command()
def setup(
    dir_name: Annotated[
        Path, typer.Argument(help="Toguraのフォルダ。省略時は現在のフォルダ")
    ] = Path("."),
    skip_config: Annotated[
        bool,
        typer.Option(
            "--skip-config",
            help="設定ファイル（config.yaml）の作成を行わず、フォルダとファイルのみを作成する",
        ),
    ] = False,
    update_templates: Annotated[
        bool,
        typer.Option(
            "--update-templates",
            help="templates フォルダのテンプレートをバックアップして、最新のものに更新する。設定ファイルの作成は行わない",
        ),
    ] = False,
    update_schema: Annotated[
        bool,
        typer.Option(
            "--update-schema",
            help="schema フォルダのメタデータの定義ファイル（jpcoar.json）をバックアップして、最新のものに更新する。設定ファイルの作成は行わない",
        ),
    ] = False,
):
    """
    Toguraのフォルダを作成し、初期設定を行います。

    何度実行しても、作成済みのフォルダ・ファイルは変更しません。設定ファイルが
    すでにある場合は、設定済みの値を初期値とします。

    --update-templates を指定した場合のみ、作成済みのテンプレートを更新します。
    --update-schema を指定した場合のみ、作成済みのメタデータの定義ファイルを更新します。
    """
    create_project_files(dir_name)

    # テンプレートや定義ファイルの更新のみを行う場合は、質問をせずに終了する
    if update_templates:
        report_template_update(dir_name)
    if update_schema:
        report_schema_update(dir_name)
    if update_templates or update_schema:
        return

    # 設定ファイルの作成を行わない場合は、質問をせずに終了する
    if skip_config:
        typer.echo(f"Toguraのフォルダを作成しました: {dir_name}")
        return

    config_path = dir_name / "config.yaml"
    config = load_config_values(config_path)

    organization = ask(
        f"組織名を入力してください（初期値: {config.get('organization') or DEFAULT_ORGANIZATION}）:",
        config.get("organization") or DEFAULT_ORGANIZATION,
    )
    default_site_name = config.get("site_name") or f"{organization}機関リポジトリ"
    site_name = ask(
        f"機関リポジトリの名称を入力してください（初期値: {default_site_name}）:",
        default_site_name,
    )
    default_base_url = config.get("base_url") or DEFAULT_BASE_URL
    base_url = ask(
        f"機関リポジトリのトップページのURLを入力してください（初期値: {default_base_url}）:",
        default_base_url,
    )
    current_email = config.get("email") or ""
    email = ask(
        "機関リポジトリの連絡担当者のメールアドレスを入力してください。空欄でもかまいません"
        + (f"（初期値: {current_email}）:" if current_email else ":"),
        current_email,
    )
    openalex_api_key = ask_secret(
        "OpenAlexのWebAPIキーを入力してください。OpenAlexからの書誌情報の取得を行わない場合は、空欄のままでかまいません",
        config.get("openalex_api_key") or "",
    )
    cinii_api_key = ask_secret(
        "CiNii ResearchのWebAPIキーを入力してください。CiNii Researchからの書誌情報の取得を行わない場合は、空欄のままでかまいません",
        config.get("cinii_api_key") or "",
    )
    default_jalc_site_id = config.get("jalc_site_id") or DEFAULT_JALC_SITE_ID
    jalc_site_id = ask(
        f"JaLCのサイトIDを入力してください。JaLCの正会員でない場合は、初期値のままでかまいません（初期値: {default_jalc_site_id}）:",
        default_jalc_site_id,
    )
    current_mirador_url = config.get("mirador_url") or ""
    mirador_url = ask(
        "IIIFビューア（Mirador）のJavaScriptのURLを入力してください。IIIFビューアを使用しない場合は、空欄のままでかまいません"
        + (f"（初期値: {current_mirador_url}）:" if current_mirador_url else ":"),
        current_mirador_url,
    )
    current_destination = str(config.get("publish_destination") or "")
    # パスワードが含まれている可能性がある値は、画面に表示しない
    shown_destination = (
        "設定済み"
        if is_url(current_destination) or is_connection_string(current_destination)
        else current_destination
    )
    publish_destination = ask(
        "publish コマンドのアップロード先を、rcloneの接続先の名前とフォルダで入力してください"
        f"（例: {PUBLISH_DESTINATION_EXAMPLE}）。WebサイトのURLではありません。publish コマンドを使用しない場合は、空欄のままでかまいません"
        + (f"（初期値: {shown_destination}）:" if current_destination else ":"),
        current_destination,
    )

    # 質問していない設定（logo_filename など）は、設定済みの値を残す
    config.update(
        {
            "organization": organization,
            "site_name": site_name,
            "base_url": base_url,
            "email": email,
            "openalex_api_key": openalex_api_key,
            "cinii_api_key": cinii_api_key,
            "jalc_site_id": jalc_site_id,
            "mirador_url": mirador_url,
            "publish_destination": publish_destination,
        }
    )
    config.setdefault("logo_filename", DEFAULT_LOGO_FILENAME)
    write_config(config_path, config)
    typer.echo(f"Toguraの初期設定が完了しました。設定ファイル: {config_path}")


def check_work_files(files: list[Path], data_dir: Path) -> list[str]:
    """work フォルダとコレクションのフォルダにある、フォルダ以外のファイルのエラーの一覧を返す"""
    return [
        f"work フォルダにファイル {path.relative_to(data_dir).as_posix()} があります。資料のファイルは資料ごとのフォルダの中に保存してください。"
        for path in files
    ]


def check_entry_ids(paths: list[Path]) -> list[str]:
    """登録番号の書式と重複を確認し、エラーの一覧を返す

    登録番号は、コレクションが異なる場合も重複できない（公開用のフォルダやチェックサムの記録を登録番号で管理するため）
    """
    errors = []
    entry_dirs: dict[str, list[Path]] = {}
    for path in paths:
        entry_id = entry_id_of(path)
        if not re.match(r"[0-9]", path.name):
            errors.append(
                f"フォルダ {path.name} の名前の書式が正しくありません。"
                "資料のフォルダの名前は半角の数字（登録番号）で、コレクションのフォルダの名前は _ （アンダースコア）で始めてください。"
                f"\n{path}"
            )
        elif not re.fullmatch(r"[0-9]+", entry_id):
            errors.append(
                f"登録番号 {entry_id} の書式が正しくありません。半角の数字に変更してください。また、登録番号のあとに _ （アンダースコア）を入力していることを確認してください。"
                f"\n{path}"
            )
        else:
            entry_dirs.setdefault(entry_id, []).append(path)

    for entry_id, dirs in entry_dirs.items():
        if len(dirs) > 1:
            errors.append(
                f"登録番号 {entry_id} が重複しています。別の番号を使用してください。\n"
                + "\n".join(str(path) for path in dirs)
            )
    return errors


def check_symlinks(paths: list[Path]) -> list[str]:
    """資料のフォルダの中にシンボリックリンクがあれば、すべてのリンクを記述したエラーを返す

    リンク先のファイルが資料のフォルダの外にあっても、公開用のフォルダにコピーされてしまうため、
    出力を始める前に確認する。名前が . で始まる隠しファイルは、コピーされないため対象外とする
    """
    links = [
        file
        for path in paths
        for file in sorted(path.iterdir())
        if file.is_symlink() and not file.name.startswith(".")
    ]
    if not links:
        return []
    return [
        "資料のフォルダにシンボリックリンクがあります。リンク先のファイルが意図せず公開されることを防ぐため、"
        "シンボリックリンクは使用できません。リンクを削除し、公開するファイルの場合はファイル自体をコピーして、"
        "再度 generate コマンドを実行してください。\n"
        + "\n".join(f"{link} → {link.readlink()}" for link in links)
    ]


def check_collections(collections: list[Path]) -> list[str]:
    """コレクションのフォルダの名前と collection.yaml を確認し、エラーの一覧を返す"""
    errors = []
    for path in collections:
        name = collection.public_name(path)
        if not name or name.startswith("."):
            errors.append(
                f"コレクションのフォルダ {path.name} の名前が正しくありません。_ のあとに . 以外の文字で始まる名前を入力してください。"
                f"\n{path}"
            )
        try:
            collection.load_info(path)
        except collection.CollectionFileError as e:
            errors.append(
                f"コレクションの {collection.COLLECTION_FILENAME} の{e}"
                f"\n{path / collection.COLLECTION_FILENAME}"
            )
    return errors


def warn_leading_zero_dirs(paths: list[Path]) -> None:
    """名前が0で始まる資料のフォルダがあれば警告を表示する

    登録番号はURLなどに文字列のまま使われるため、01 と 1 は別の資料として扱われる
    """
    for path in paths:
        if path.is_dir() and path.name.startswith("0"):
            logger.warning(
                f"フォルダ {path.name} の名前が0で始まっています。登録番号は0で始めないことをお勧めします。"
            )


def exit_with_error(message: str, path: Path | None = None) -> NoReturn:
    """エラーを表示して、終了コード1で終了する"""
    typer.echo(f"エラー: {message}", err=True)
    if path is not None:
        typer.echo(path, err=True)
    raise typer.Exit(code=1)


def exit_if_errors(errors: list[str]) -> None:
    """エラーがあれば、すべてのエラーを表示して、終了コード1で終了する"""
    if errors:
        for message in errors:
            typer.echo(f"エラー: {message}", err=True)
        raise typer.Exit(code=1)


def to_plain(value):
    """YAMLから読み込んだ値を、通常の辞書・リスト・文字列に変換する

    ruamel.yaml の値は、書式やコメントなど、YAMLに書き戻すための情報も保持しており、
    メモリを多く使用する。日付や数値などは変換しない。
    title や lang などのキーは多くの資料で繰り返し使用するため、同じ文字列を共有する
    """
    if isinstance(value, dict):
        return {
            sys.intern(str(key)) if isinstance(key, str) else key: to_plain(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [to_plain(item) for item in value]
    if isinstance(value, str):
        return str(value)
    return value


class MetadataFileError(ValueError):
    """jpcoar20.yaml を読み込めない場合のエラー"""


def read_entry(yaml: YAML, yaml_path: Path) -> dict:
    """jpcoar20.yaml を読み込む

    文字コードがUTF-8でない、YAMLの書式が正しくない、内容が空の場合は、MetadataFileError を送出する
    """
    try:
        with open(yaml_path, encoding="utf-8") as file:
            entry = yaml.load(file)
    except UnicodeDecodeError as e:
        raise MetadataFileError(
            "メタデータの文字コードがUTF-8ではありません。"
            "テキストエディタで、文字コードをUTF-8にして保存し直してください。"
            f"\n{yaml_path}"
        ) from e
    except YAMLError as e:
        raise MetadataFileError(
            f"メタデータのYAMLの書式が正しくありません。\n{yaml_path}\n{e}"
        ) from e
    if not isinstance(entry, dict):
        raise MetadataFileError(
            f"メタデータが空、または正しくありません。\n{yaml_path}"
        )
    return entry


def load_entries(
    paths: list[Path], progress: ProgressDisplay
) -> list[tuple[Path, dict]]:
    """資料のフォルダの jpcoar20.yaml をすべて読み込む

    ファイルがない、YAMLの書式が正しくない、内容が空、タイトルがない、使用できない文字が
    含まれている場合は、すべての資料のエラーを表示して終了する
    """
    yaml = YAML()
    entries = []
    errors = []
    for path in progress.track(paths, "メタデータの読み込み", lambda path: path.name):
        yaml_path = path / "jpcoar20.yaml"
        if not yaml_path.is_file():
            errors.append(
                f"資料のフォルダ {path.name} に jpcoar20.yaml がありません。\n{path}"
            )
            continue
        try:
            entry = read_entry(yaml, yaml_path)
        except MetadataFileError as e:
            errors.append(str(e))
            # 読み込みに失敗した YAML は、次のファイルの読み込みに使用しない
            yaml = YAML()
            continue
        entry["id"] = entry_id_of(path)
        # 資料が多い場合にメモリを使いすぎないよう、変換した値のみを保持する
        entries.append((path, to_plain(entry)))
    exit_if_errors(errors + check_titles(entries) + check_characters(entries))
    return entries


def has_valid_title(entry: dict) -> bool:
    """タイトル（title）が1件以上あり、すべてに空ではない文字列が入力されているか"""
    titles = entry.get("title")
    return (
        isinstance(titles, list)
        and len(titles) > 0
        and all(
            isinstance(title, dict)
            and isinstance(title.get("title"), str)
            and title["title"].strip() != ""
            for title in titles
        )
    )


def check_titles(entries: list[tuple[Path, dict]]) -> list[str]:
    """タイトルのない資料があれば、すべての資料のメタデータのファイルを記述したエラーを返す"""
    yaml_paths = [
        str(path / "jpcoar20.yaml")
        for path, entry in entries
        if not has_valid_title(entry)
    ]
    if not yaml_paths:
        return []
    return [
        "以下のメタデータにタイトル（title）がないか、書式が正しくありません。"
        "タイトルを入力して、再度 generate コマンドを実行してください。\n"
        + "\n".join(yaml_paths)
    ]


def code_point(character: str) -> str:
    """文字のコードポイントの表記（U+0001 など）"""
    return f"U+{ord(character):04X}"


def escape_invalid_characters(text: str) -> str:
    """XMLで使用できない文字を、ターミナルに表示できるコードポイントの表記に置き換える"""
    return XML_INVALID_CHARACTER.sub(lambda match: f"<{code_point(match[0])}>", text)


def find_invalid_characters(value, location: str = "") -> Iterator[tuple[str, str]]:
    """メタデータの値と項目名から、XMLで使用できない文字を探し、項目の場所と文字の組を順に返す

    場所は title[0].title のような表記とする。1つの値に複数ある場合は、最初の文字のみを返す
    """
    if isinstance(value, str):
        if match := XML_INVALID_CHARACTER.search(value):
            yield location, match[0]
    elif isinstance(value, dict):
        for key, item in value.items():
            name = escape_invalid_characters(str(key))
            item_location = f"{location}.{name}" if location else name
            yield from find_invalid_characters(key, item_location)
            yield from find_invalid_characters(item, item_location)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from find_invalid_characters(item, f"{location}[{index}]")


def check_characters(entries: list[tuple[Path, dict]]) -> list[str]:
    """XMLで使用できない文字がメタデータかファイル名にあれば、すべての場所を記述したエラーを返す

    そのまま出力すると、読み込めないXMLファイルが作成されるため、出力を始める前に確認する
    """
    problems = []
    for path, entry in entries:
        for location, character in find_invalid_characters(entry):
            problems.append(
                f"{path / 'jpcoar20.yaml'}: {location} ({code_point(character)})"
            )
        # ファイル名もJPCOARスキーマのXMLに出力される
        for file in sorted(path.iterdir()):
            if match := XML_INVALID_CHARACTER.search(file.name):
                problems.append(f"{file}: ファイル名 ({code_point(match[0])})")
    if not problems:
        return []
    return [
        "以下のメタデータの項目またはファイル名に、使用できない文字（制御文字など）が"
        "含まれています。文字を削除して、再度 generate コマンドを実行してください。\n"
        + "\n".join(escape_invalid_characters(problem) for problem in problems)
    ]


def check_checksums(
    entries: list[tuple[Path, dict]],
    checksums_dir: Path,
    accepted_ids: list[str],
    progress: ProgressDisplay,
) -> dict[str, dict[str, fixity.FileRecord]]:
    """資料のファイルを記録したチェックサムと比べ、問題がなければ記録を更新する

    - 新しいファイル: 記録する
    - チェックサムと更新日時が変わったファイル: 意図して置き換えたものとみなし、記録を更新する
    - チェックサムが変わったのに更新日時が変わっていないファイル（破損した可能性がある）と、
      記録があるのに見つからないファイル: エラーを表示して終了する。この場合、記録は変更しない

    accepted_ids で指定した登録番号の資料は、エラーにせず、記録を現在のファイルで更新する

    登録番号と、現在のファイルのチェックサム（ファイル名と記録の辞書）の辞書を返す
    """
    entry_ids = {entry["id"] for _, entry in entries}
    for entry_id in accepted_ids:
        if entry_id not in entry_ids:
            exit_with_error(
                f"--accept-changes で指定した登録番号 {entry_id} の資料が work フォルダにありません。"
            )

    checks = [
        fixity.check_entry(path, entry["id"], checksums_dir)
        for path, entry in progress.track(
            entries, "チェックサムの確認", lambda item: item[0].name
        )
    ]
    problems = [
        check
        for check in checks
        if check.has_problems and check.entry_id not in accepted_ids
    ]
    if problems:
        for check in problems:
            for name in check.corrupted:
                typer.echo(
                    f"エラー: 資料 {check.entry_dir.name} のファイル {name} の内容が、記録したチェックサムと一致しません。ファイルの更新日時は変わっていません。",
                    err=True,
                )
            for name in check.missing:
                typer.echo(
                    f"エラー: 資料 {check.entry_dir.name} のファイル {name} が見つかりません。",
                    err=True,
                )
        problem_ids = " ".join(
            f"--accept-changes {check.entry_id}" for check in problems
        )
        typer.echo(
            "ファイルが破損しているか、意図せず削除された可能性があります。"
            "バックアップからファイルを復元してください。\n"
            "ファイルが正しいことを確認した場合や、ファイルを意図して削除した場合は、"
            "以下のコマンドを実行して記録を更新してください。\n"
            f"togura generate {problem_ids}",
            err=True,
        )
        raise typer.Exit(code=1)

    added = 0
    for check in checks:
        accepted = check.entry_id in accepted_ids
        if check.outdated or accepted:
            fixity.record(check, checksums_dir)
        for name in check.replaced:
            typer.echo(
                f"資料 {check.entry_dir.name} のファイル {name} が置き換えられたため、チェックサムの記録を更新しました。"
            )
        if accepted and check.has_problems:
            typer.echo(
                f"資料 {check.entry_dir.name} のチェックサムの記録を更新しました。"
            )
        added += len(check.added)
    if added:
        typer.echo(f"{added}件のファイルのチェックサムを新しく記録しました。")
    return {check.entry_id: check.current for check in checks}


class EntryOutputError(ValueError):
    """メタデータの誤りのため、資料のファイルを出力できない場合のエラー"""


def generate_entry_files(
    path: Path,
    entry: dict,
    output_dir: Path,
    config: Config,
    file_records: dict[str, fixity.FileRecord],
):
    """資料ごとのJPCOARスキーマのXML、RO-Crate、JaLC XML、IIIFマニフェストを出力する

    YAMLの読み込みとチェックサムの計算には時間がかかるため、読み込み済みのメタデータと設定、
    計算済みの資料のファイルのチェックサム（file_records）を使用する。
    メタデータに誤りがあり、出力できない場合は EntryOutputError を送出する
    """
    base_url = config.base_url
    try:
        root = jpcoar.generate(entry, base_url)
        jpcoar.add_directory_file(path, entry, root, base_url)
        ro_crate.generate(
            path, output_dir, root, entry=entry, file_records=file_records
        )
        jalc.generate(path, output_dir, base_url, entry=entry, config=config)
        # 画像ファイルがある資料のみ、jpcoar20.xml と同じフォルダにIIIFマニフェストを出力する
        iiif.generate(path, output_dir, entry, base_url)
    except KeyError as e:
        raise EntryOutputError(f"以下のメタデータの{e}にエラーがあります。") from e
    except jalc.JalcError as e:
        raise EntryOutputError(str(e)) from e
    except embargo.DateFormatError as e:
        raise EntryOutputError(f"以下のメタデータの {e}。") from e
    except (AttributeError, TypeError) as e:
        # 一覧を入力する項目に文字列を入力しているなど、メタデータの構造が正しくない場合。
        # Toguraの不具合の場合もあるため、例外の内容と発生した場所も表示する
        frame = traceback.extract_tb(e.__traceback__)[-1]
        raise EntryOutputError(
            "以下のメタデータの項目の書式が正しくない可能性があります"
            f"（{type(e).__name__}: {e}、{Path(frame.filename).name} {frame.lineno}行目）。"
        ) from e


def report_embargoed_files(entries: list[tuple[Path, dict]]) -> None:
    """エンバーゴ期間中のため、ファイルを公開用のフォルダに出力しなかった資料を表示する"""
    for path, entry in entries:
        if not embargo.is_under_embargo(entry) or not fixity.data_files(path):
            continue
        typer.echo(
            f"資料 {path.name} はエンバーゴ期間中のため、ファイルを出力しませんでした。"
        )
        # restricted access の資料は利用可能日にかかわらず公開しないため、入力を求めない
        if entry.get("access_rights") == embargo.EMBARGOED_ACCESS and not any(
            embargo.parse_w3cdtf(d) for d in embargo.available_dates(entry)
        ):
            logger.warning(
                f"資料 {path.name} の利用可能日（date_type が Available の date）がないか、"
                "日付として読み込めないため、エンバーゴ期間の終了を判定できません。"
                f"利用可能日を入力してください。{path / 'jpcoar20.yaml'}"
            )


def warn_leftover_output(
    output_dir: Path, entries: list[tuple[Path, dict]], collection_paths: list[str]
) -> None:
    """work フォルダから削除したあとも公開用のフォルダに残っているファイル・資料とコレクションのフォルダがあれば、警告を表示する

    公開用のフォルダのファイルは削除しない
    """
    entry_ids = {entry["id"] for _, entry in entries}
    embargoed_ids = {
        entry["id"] for _, entry in entries if embargo.is_under_embargo(entry)
    }
    for entry_id in sorted(entry_ids):
        for name in verify.leftover_data_files(output_dir, entry_id):
            if entry_id in embargoed_ids:
                logger.warning(
                    f"公開用のフォルダに、エンバーゴ期間中の資料のファイル public/{entry_id}/{name} が残っています。"
                    "このファイルを削除し、Webサーバからも削除してください。"
                )
                continue
            logger.warning(
                f"公開用のフォルダに、work フォルダにないファイル public/{entry_id}/{name} があります。"
                "公開を取りやめる場合は、このファイルを削除し、Webサーバからも削除してください。"
            )
    for entry_id in verify.leftover_entry_dirs(output_dir, entry_ids):
        logger.warning(
            f"公開用のフォルダに、work フォルダにない資料のフォルダ public/{entry_id} があります。"
            "資料を取り下げた場合は、このフォルダを削除し、Webサーバからも削除してください。"
            "削除するまで、ResourceSyncのリソースリストにも含まれます。"
        )
    for path in verify.leftover_collection_dirs(output_dir, collection_paths):
        logger.warning(
            f"公開用のフォルダに、work フォルダにないコレクションのフォルダ public/{path} があります。"
            "コレクションを削除した場合は、このフォルダを削除し、Webサーバからも削除してください。"
        )


def validate_date(value: str | None) -> str | None:
    """値が YYYY-MM-DD 形式の実在する日付であることを確認する（指定がない場合は確認しない）"""
    if value is None:
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    except ValueError:
        parsed = None
    # strptime は「2025-8-1」や全角数字も受け付けるため、元の値と一致することも確認する
    if parsed != value:
        raise typer.BadParameter(
            f"{value!r} は正しい日付ではありません。YYYY-MM-DD 形式（例: 2025-08-01）で指定してください。"
        )
    return value


@app.command()
def generate(
    date_from: Annotated[
        str | None,
        typer.Option(
            "--date-from",
            metavar="YYYY-MM-DD",
            callback=validate_date,
            help="ResourceSyncの変更リスト（changelist.xml）に含める変更の開始日（YYYY-MM-DD）",
        ),
    ] = None,
    accept_changes: Annotated[
        list[str] | None,
        typer.Option(
            "--accept-changes",
            help="ファイルを意図して置き換え・削除した資料の登録番号。チェックサムの記録を現在のファイルで更新します（複数指定可）",
        ),
    ] = None,
):
    """
    HTMLファイルとメタデータファイルを出力します。
    """
    data_dir = Path.cwd() / "work"
    output_dir = Path.cwd() / "public"
    trash_dir = Path.cwd() / "trash"
    checksums_dir = Path.cwd() / fixity.CHECKSUMS_DIR

    if not (Path.cwd() / "config.yaml").is_file():
        exit_with_error(
            "設定ファイル config.yaml がありません。togura setup コマンドを実行してください。"
        )
    if not data_dir.is_dir():
        exit_with_error(
            f"フォルダ {data_dir} がありません。Toguraのフォルダで実行しているか確認してください。"
        )
    config = Config()
    base_url = config.base_url

    # .DS_Store などの隠しファイルは対象外とする（html.generate と同じ）
    all_paths = collection.walk(data_dir)
    collections = [path for path in all_paths if collection.is_collection(path)]
    files = [path for path in all_paths if not path.is_dir()]
    paths = [
        path
        for path in all_paths
        if path.is_dir() and not collection.is_collection(path)
    ]
    # 出力を始める前に、work フォルダの中身、すべての資料の登録番号とメタデータを確認する
    exit_if_errors(
        check_work_files(files, data_dir)
        + check_entry_ids(paths)
        + check_collections(collections)
        + check_symlinks(paths)
    )
    warn_leading_zero_dirs(paths)
    with ProgressDisplay() as progress:
        entries = load_entries(paths, progress)
        # 資料のファイルが破損・変更・削除されていないか確認する
        try:
            file_records = check_checksums(
                entries, checksums_dir, accept_changes or [], progress
            )
        except ValueError as e:
            exit_with_error(str(e))

        output_errors = []
        copy_errors = []
        for path, entry in progress.track(
            entries, "メタデータとファイルの出力", lambda item: item[0].name
        ):
            try:
                generate_entry_files(
                    path, entry, output_dir, config, file_records[entry["id"]]
                )
            except EntryOutputError as e:
                # すべての資料のエラーを表示するため、残りの資料の処理を続ける
                output_errors.append(f"{e}\n{path / 'jpcoar20.yaml'}")
                continue
            # 公開用のフォルダにコピーしたファイルが、元のファイルと一致することを確認する
            copy_errors += verify.check_entry_output(output_dir, entry["id"])
        if output_errors:
            output_errors.append(
                f"{len(output_errors)}件の資料のメタデータに誤りがあるため、処理を中止しました。"
                "メタデータを修正して、再度 generate コマンドを実行してください。"
                "それまで、public フォルダのファイルはWebサーバにアップロードしないでください。"
            )
        if copy_errors:
            copy_errors.append(
                "公開用のフォルダへのファイルのコピーに失敗しました。"
                "ディスクの空き容量などを確認して、再度 generate コマンドを実行してください。"
                "それまで、public フォルダのファイルはWebサーバにアップロードしないでください。"
            )
        exit_if_errors(output_errors + copy_errors)
        report_embargoed_files(entries)
        warn_leftover_output(output_dir, entries, collection.public_paths(data_dir))

        html.generate(
            data_dir,
            output_dir,
            base_url,
            loaded_entries=dict(entries),
            track=lambda paths: progress.track(
                paths, "HTMLの出力", lambda path: path.name
            ),
        )
        with progress.step("ResourceSync・サイトマップの出力"):
            # 開始日は実行しているパソコンのタイムゾーンの0時とする
            resourcesync.generate(
                output_dir,
                trash_dir,
                base_url,
                data_dir=data_dir,
                date_from=(
                    datetime.strptime(date_from, "%Y-%m-%d").astimezone()
                    if date_from
                    else None
                ),
            )
            for message in sitemap.generate(data_dir, output_dir, base_url):
                logger.warning(message)

    typer.echo("Toguraによるリポジトリの構築処理が完了しました。")


def is_url(destination: str) -> bool:
    """https://... や sftp://... の形式のURLか"""
    return re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", destination) is not None


def is_connection_string(destination: str) -> bool:
    """rcloneの接続文字列（:sftp,host=...:/path や myserver,user=...:/path）か

    パスワードなど、接続先の設定を含むことができる https://rclone.org/docs/#connection-strings
    """
    # 値に改行が含まれている場合も判定できるよう、DOTALLを指定する
    return re.match(r":|[^/\\:,]+,.*:", destination, re.DOTALL) is not None


def check_publish_destination(destination: str, from_config: bool) -> None:
    """アップロード先がrcloneの形式でなければ、エラーを表示して終了する

    パスワードが含まれている可能性があるため、エラーにはアップロード先の値を表示しない
    """
    if not destination:
        exit_with_error(
            "アップロード先が指定されていません。config.yaml の publish_destination か "
            f"--destination で、{PUBLISH_DESTINATION_EXAMPLE} のように指定してください。"
        )
    # rcloneは sftp://... を「sftp」という名前の接続先とみなすため、URLは受け付けない
    if is_url(destination):
        exit_with_error(
            "アップロード先にURLは指定できません。"
            f"rcloneの接続先の名前とフォルダを、{PUBLISH_DESTINATION_EXAMPLE} のように指定してください。"
        )
    if is_connection_string(destination):
        # 接続文字列はコマンドを実行する設定（ssh など）を含むことができるため、
        # 他の人が作成した設定ファイルから意図せず実行しないよう、コマンドの引数でのみ受け付ける
        if from_config:
            exit_with_error(
                "config.yaml の publish_destination に、rcloneの接続文字列は指定できません。"
                "rclone config コマンドで接続先を登録し、"
                f"{PUBLISH_DESTINATION_EXAMPLE} のように指定してください。"
            )
        return
    # 接続先の名前がない場合、rcloneはパソコンの中のフォルダとみなすため、書き間違いを防ぐ
    if not re.match(r"[^/\\:]+:", destination) and not Path(destination).is_absolute():
        exit_with_error(
            "アップロード先に、rcloneの接続先の名前が含まれていません。"
            f"{PUBLISH_DESTINATION_EXAMPLE} のように指定してください。"
            "このパソコンのフォルダにコピーする場合は、絶対パスで指定してください。"
        )


def sync_filters(output_dir: Path) -> list[str]:
    """アップロード先にのみある .htaccess を削除しないための、rclone sync のオプションを返す

    rclone sync は、除外したファイルをアップロードも削除もしない。public フォルダにある .htaccess は
    アップロードするため、除外の条件よりも先に指定する https://rclone.org/filtering/
    """
    rules = ["- .DS_Store"]
    for file in sorted(output_dir.rglob(".htaccess")):
        path = file.relative_to(output_dir).as_posix()
        # フォルダ名に含まれる、rcloneのパターンの記号をエスケープする
        rules.append("+ /" + re.sub(r"([\\*?\[\]{}])", r"\\\1", path))
    rules.append("- .htaccess")
    return [arg for rule in rules for arg in ("--filter", rule)]


def check_publish_output(data_dir: Path, output_dir: Path) -> list[str]:
    """公開してはならない可能性があるファイルが公開用のフォルダにあれば、エラーの一覧を返す

    - エンバーゴ期間中の資料のファイル: generate コマンドの実行後にエンバーゴ期間を設定した場合も
      検出できるよう、出力済みのメタデータではなく work フォルダのメタデータで判定する
    - work フォルダにない資料のフォルダ: 取り下げた資料か、エンバーゴ期間中の資料かを判定できない
    """
    paths = [
        path
        for path in collection.walk(data_dir)
        if path.is_dir() and not collection.is_collection(path)
    ]
    with ProgressDisplay() as progress:
        entries = load_entries(paths, progress)
    files = [
        file.relative_to(output_dir.parent).as_posix()
        for _, entry in entries
        if embargo.is_under_embargo(entry)
        for file in sorted((output_dir / entry["id"] / verify.DATA_DIR).rglob("*"))
        if not file.is_dir() and file.name != ".DS_Store"
    ]
    # 利用者が独自に作成したフォルダ（css など）は対象外とし、登録番号のフォルダのみを確認する
    leftover_dirs = [
        f"{output_dir.name}/{name}"
        for name in verify.leftover_entry_dirs(
            output_dir, {entry["id"] for _, entry in entries}
        )
        if re.fullmatch(r"[0-9]+", name)
    ]
    errors = []
    if files:
        errors.append(
            "公開用のフォルダに、エンバーゴ期間中の資料のファイルがあるため、アップロードを中止しました。"
            "以下のファイルを削除し、togura generate コマンドを実行してから、再度 publish コマンドを実行してください。"
            "すでにアップロードしている場合は、Webサーバからも削除してください。\n"
            + "\n".join(files)
        )
    if leftover_dirs:
        errors.append(
            "公開用のフォルダに、work フォルダにない資料のフォルダがあるため、アップロードを中止しました。"
            "資料を取り下げた場合は、以下のフォルダを削除し、Webサーバからも削除してください。"
            "公開を続ける場合は、資料のフォルダを work フォルダに戻してください。"
            "その後、togura generate コマンドを実行してから、再度 publish コマンドを実行してください。\n"
            + "\n".join(leftover_dirs)
        )
    return errors


@app.command()
def publish(
    destination: Annotated[
        str | None,
        typer.Option(
            "--destination",
            help=f"アップロード先（例: {PUBLISH_DESTINATION_EXAMPLE}）。省略時は config.yaml の publish_destination",
        ),
    ] = None,
    delete: Annotated[
        bool,
        typer.Option(
            "--delete",
            help="public フォルダにないファイルを、アップロード先から削除する（.htaccess は削除しない）",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="アップロード・削除の対象のファイルを表示するのみで、アップロード先は変更しない",
        ),
    ] = False,
):
    """
    公開用のファイルをWebサーバにアップロードします。

    public フォルダの中身を、rclone（https://rclone.org/）を使用してアップロードします。
    あらかじめrcloneをインストールし、rclone config コマンドで接続先を登録してください。
    """
    data_dir = Path.cwd() / "work"
    output_dir = Path.cwd() / "public"
    if not (Path.cwd() / "config.yaml").is_file():
        exit_with_error(
            "設定ファイル config.yaml がありません。togura setup コマンドを実行してください。"
        )
    if not data_dir.is_dir():
        exit_with_error(
            f"フォルダ {data_dir} がありません。Toguraのフォルダで実行しているか確認してください。"
        )
    # 空のフォルダを --delete でアップロードして、公開中のファイルをすべて削除することを防ぐ
    if not (output_dir / "index.html").is_file():
        exit_with_error(
            f"公開用のファイル {output_dir / 'index.html'} がありません。togura generate コマンドを実行してください。"
        )
    from_config = destination is None
    if destination is None:
        destination = str(Config().publish_destination)
    destination = destination.strip()
    check_publish_destination(destination, from_config)

    # Windowsでは、PATHのほか、現在のフォルダ（Toguraのフォルダ）に置いた rclone.exe も使用できる
    rclone = shutil.which("rclone")
    if rclone is None:
        exit_with_error(
            "rclone がインストールされていません。"
            "https://rclone.org/install/ の手順に沿ってインストールしてください。"
        )

    exit_if_errors(check_publish_output(data_dir, output_dir))

    if delete:
        command = [rclone, "sync", *sync_filters(output_dir)]
    else:
        command = [rclone, "copy", "--exclude", ".DS_Store"]
    if dry_run:
        command.append("--dry-run")
    command.append("--progress" if sys.stdout.isatty() else "--verbose")
    command += ["--", str(output_dir), destination]
    result = subprocess.run(command, check=False)
    if result.returncode != 0:
        exit_with_error(
            f"rclone によるアップロードに失敗しました（終了コード: {result.returncode}）。"
            "rclone のメッセージを確認して、再度 publish コマンドを実行してください。"
        )
    if dry_run:
        typer.echo(
            "アップロードの対象を確認しました。アップロード先のファイルは変更していません。"
        )
    else:
        # 接続文字列にはパスワードが含まれている可能性があるため、表示しない
        shown = "" if is_connection_string(destination) else f"{destination} への"
        typer.echo(f"{shown}アップロードが完了しました。")


@app.command()
def migrate(
    base_url: str = typer.Option(..., "--base-url", help="移行元のOAI-PMHのベースURL"),
    export_dir: str = typer.Option(
        ..., "--export-dir", help="ファイルの保存先のディレクトリ"
    ),
    date_from: str = typer.Option(
        (datetime.now().astimezone() - timedelta(days=30)).strftime("%Y-%m-%d"),
        "--date-from",
        metavar="YYYY-MM-DD",
        callback=validate_date,
        help="移行対象の開始日（YYYY-MM-DD）",
    ),
    date_until: str = typer.Option(
        datetime.now().astimezone().strftime("%Y-%m-%d"),
        "--date-until",
        metavar="YYYY-MM-DD",
        callback=validate_date,
        help="移行対象の終了日（YYYY-MM-DD）",
    ),
    metadata_prefix: str = typer.Option(
        "jpcoar_2.0",
        "--metadata-prefix",
        help="移行元のmetadataPrefix。移行元が jpcoar_2.0 に対応していない場合は jpcoar_1.0 を指定する",
    ),
    metadata_only: bool = typer.Option(
        False, "--metadata-only", is_flag=True, help="メタデータのみをダウンロードする"
    ),
    cc_only: bool = typer.Option(
        False,
        "--cc-only",
        is_flag=True,
        help="クリエイティブ・コモンズ・ライセンスまたはパブリックドメインの資料のみを移行する。それ以外の資料は、メタデータもダウンロードしない",
    ),
    retries: int = typer.Option(
        migrate_repository.DOWNLOAD_RETRIES,
        "--retries",
        min=0,
        help="資料の一覧の取得やファイルのダウンロードに失敗した場合に再試行する回数。0を指定すると再試行しない",
    ),
    timeout: int = typer.Option(
        migrate_repository.OAI_TIMEOUT,
        "--timeout",
        min=1,
        help="資料の一覧を取得する際に、移行元のサーバの応答を待つ時間（秒）",
    ),
    force_download: bool = typer.Option(
        False,
        "--force-download",
        is_flag=True,
        help="移行元で変更されていない保存済みのファイルも、ダウンロードし直す",
    ),
):
    """
    他の機関リポジトリから本文ファイルとメタデータファイルをToguraに移行します。

    \b
    例: 2025年8月に登録・更新された資料を another フォルダに保存する
      togura migrate --base-url https://another.repo.example.ac.jp/oai \\
        --export-dir another --date-from 2025-08-01 --date-until 2025-08-31
    """

    # どちらも YYYY-MM-DD 形式であることを確認済みのため、文字列のまま比較できる
    if date_from > date_until:
        raise typer.BadParameter(
            f"開始日（{date_from}）が終了日（{date_until}）よりも後になっています。"
            "終了日と同じか、それより前の日付を指定してください。",
            param_hint="'--date-from'",
        )

    try:
        problems = migrate_repository.migrate(
            base_url,
            metadata_prefix,
            date_from,
            date_until,
            export_dir,
            metadata_only,
            retries=retries,
            cc_only=cc_only,
            timeout=timeout,
            force_download=force_download,
        )
    except migrate_repository.HarvestError as e:
        if e.timed_out:
            advice = (
                "--timeout の値を大きくするか、--date-from と --date-until で"
                "対象の期間を短くして、再度 migrate コマンドを実行してください。"
            )
        else:
            advice = "--base-url の値を確認するか、時間をおいて、再度 migrate コマンドを実行してください。"
        exit_with_error(
            f"移行元のリポジトリから資料の一覧を取得できませんでした（{e}）。"
            f"移行は途中で終了しています。{advice}"
        )

    skipped = [problem for problem in problems if not problem.error]
    errors = [problem for problem in problems if problem.error]
    if skipped:
        files = "".join(f"\n  {problem.url}（{problem.reason}）" for problem in skipped)
        logger.warning(
            f"{len(skipped)}件のファイルは、アクセスが制限されているなどの理由でダウンロードしませんでした。{files}"
        )
    if errors:
        typer.echo(
            f"エラー: {len(errors)}件のファイルを正しくダウンロードできませんでした。"
            "途中までダウンロードしたファイルは保存していません。"
            "時間をおいて、再度 migrate コマンドを実行してください。",
            err=True,
        )
        for problem in errors:
            typer.echo(f"  {problem.url}（{problem.reason}）", err=True)
            typer.echo(f"    保存先: {problem.dir_name}", err=True)
        raise typer.Exit(code=1)

    typer.echo("Toguraによるリポジトリの移行処理が完了しました。")


def find_expired_embargo(work_path: Path) -> list[tuple[Path, object]]:
    """エンバーゴ期間が終了している資料の (メタデータのファイル, 利用可能日) の一覧を返す。コレクションの中の資料も含む

    日付として読み込めない利用可能日は、警告を表示して無視する
    """
    yaml = YAML()
    today = date.today()
    expired = []
    for path in collection.entry_dirs(work_path):
        file = path / "jpcoar20.yaml"
        if not file.is_file():
            continue
        try:
            entry = read_entry(yaml, file)
        except MetadataFileError as e:
            exit_with_error(str(e))
        if entry.get("access_rights") != embargo.EMBARGOED_ACCESS:
            continue
        try:
            values = embargo.available_dates(entry)
        except embargo.DateFormatError as e:
            exit_with_error(f"メタデータの {e}。", file)
        for value in values:
            if embargo.parse_w3cdtf(value) is None:
                logger.warning(
                    f"利用可能日 {value} を日付として読み込めませんでした。{file}"
                )
        expired_date = embargo.expired_date(values, today)
        if expired_date is not None:
            expired.append((file, expired_date))
    return expired


def update_to_open_access(files: list[Path]) -> None:
    """メタデータのファイルの access_rights を open access に更新する

    一部のファイルだけが更新されないよう、すべての更新内容を作成してから書き出す
    """
    updates = []
    for file in files:
        # 改行コードを変更しないよう、newline="" を指定する
        with open(file, encoding="utf-8", newline="") as f:
            text = f.read()
        try:
            updates.append((file, embargo.open_access_text(text)))
        except embargo.AccessRightsUpdateError as e:
            exit_with_error(
                f"メタデータの {e}。ファイルは更新していません。"
                "以下のファイルの access_rights を直接編集してください。",
                file,
            )
    for file, text in updates:
        with open(file, "w", encoding="utf-8", newline="") as f:
            f.write(text)


@app.command()
def update_embargo(
    work_dir: Annotated[
        str,
        typer.Option(
            "--dir", help="対象のフォルダ（資料の一式が保存されているフォルダ）"
        ),
    ] = "work",
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run", help="対象の資料の一覧のみを出力し、ファイルは変更しません"
        ),
    ] = False,
):
    """
    エンバーゴ期間が終了している資料の access_rights を open access に更新します。

    対象の資料の jpcoar20.yaml を書き換え、書き換えた資料の一覧を出力します。
    """
    work_path = Path(work_dir)
    if not work_path.is_dir():
        exit_with_error(f"フォルダ {work_dir} がありません。")

    expired = find_expired_embargo(work_path)
    if not dry_run:
        update_to_open_access([file for file, _ in expired])
    for file, expired_date in expired:
        typer.echo(f"{expired_date}\t{file}")
    if dry_run:
        return
    # 標準出力には一覧のみを出力する
    if not expired:
        typer.echo("エンバーゴ期間が終了している資料はありません。", err=True)
        return
    typer.echo(
        f"{len(expired)}件の資料の access_rights を open access に更新しました。"
        "公開用のファイルに反映するには、togura generate コマンドを実行してください。",
        err=True,
    )


@app.command(hidden=True)
def check_expired_embargo(
    work_dir: Annotated[
        str, typer.Option("--dir", help="ファイルの保存先のディレクトリ")
    ] = "work",
    update: Annotated[
        bool, typer.Option("--update", help="メタデータを更新する")
    ] = False,
):
    """
    以前のバージョンとの互換性のためのコマンドです。update-embargo を使用してください。
    """
    new_command = "togura update-embargo" + ("" if update else " --dry-run")
    typer.echo(
        "警告: check-expired-embargo コマンドは今後のバージョンで廃止します。"
        f"代わりに {new_command} コマンドを使用してください。",
        err=True,
    )
    update_embargo(work_dir, dry_run=not update)


class ValidateFormat(str, Enum):
    """validate コマンドでチェックできるメタデータのフォーマット"""

    jpcoar20_xml = "jpcoar20-xml"
    jalc_xml = "jalc-xml"


# JPCOARスキーマのXSDを入手できるGitHubのリポジトリ
JPCOAR_SCHEMA_REPOSITORY = "https://github.com/JPCOAR/schema"

# JaLC XMLの content_classification と、JaLCのXSDのファイル名の対応
JALC_XSD_FILES = {
    "01": "article",
    "02": "book",
    "03": "research_data",
    "04": "e-learning",
    "99": "general_data",
}

# validate でチェックできないXMLとして扱う例外
VALIDATION_ERRORS = (
    xmlschema.XMLSchemaValidationError,
    xmlschema.XMLResourceError,
    ET.ParseError,
)


@app.command("verify")
def verify_command(
    directory: Annotated[
        Path | None,
        typer.Option(
            "--dir",
            help="確認するToguraのフォルダ（バックアップのコピーなど）。指定しない場合は実行時のフォルダ",
        ),
    ] = None,
    remote: Annotated[
        bool,
        typer.Option(
            "--remote",
            help="公開用のフォルダのファイルを、Webサーバ上のファイルと比べます（すべてのファイルをダウンロードします）",
        ),
    ] = False,
    entry: Annotated[
        list[str] | None,
        typer.Option("--entry", help="確認する資料の登録番号（複数指定可）"),
    ] = None,
):
    """
    資料のファイルが破損・変更・削除されていないか確認します。ファイルやチェックサムの記録は変更しません。
    """
    root = (directory or Path.cwd()).resolve()
    if not (root / "config.yaml").is_file():
        exit_with_error(
            f"{root} に設定ファイル config.yaml がありません。Toguraのフォルダを指定してください。"
        )
    entry_ids = set(entry) if entry else None
    report = verify.Report()

    try:
        if remote:
            base_url = load_config_values(root / "config.yaml").get("base_url") or ""
            if not base_url:
                exit_with_error(
                    "config.yaml に base_url（トップページのURL）が設定されていません。"
                )
            typer.echo(f"Webサーバ（{base_url}）上のファイルを確認しています...")
            verify.check_remote(root, base_url, entry_ids, report)
        else:
            verify.check_entry_files(root, entry_ids, report)
            verify.check_public(root, entry_ids, report)
    except ValueError as e:
        exit_with_error(str(e))

    for message in report.warnings:
        logger.warning(message)
    for message in report.errors:
        typer.echo(f"エラー: {message}", err=True)
    typer.echo(
        f"{report.checked}件のファイルを確認しました。"
        f"エラー: {len(report.errors)}件、警告: {len(report.warnings)}件"
    )
    if report.errors:
        raise typer.Exit(code=1)


def jpcoar_xsd_file() -> Path:
    """JPCOARスキーマのリポジトリからコピーしたJPCOARスキーマ2.0のXSD"""
    return Path.cwd() / "schema" / "jpcoar" / "2.0" / "jpcoar_scm.xsd"


def load_local_schema(path: Path) -> xmlschema.XMLSchema:
    """XSDを読み込む。インターネットからはファイルを取得しない"""
    return xmlschema.XMLSchema(str(path), allow="local")


def jalc_xsd_dir() -> Path:
    """JaLCのWebサイトからダウンロードしたXSDを置くフォルダ"""
    return Path.cwd() / "schema" / "XSDスキーマ"


def jalc_schema_loader():
    """JaLC XMLの content_classification に対応するXSDを返す関数を作成する

    同じ種別のXSDは1回だけ読み込む
    """
    schemas = {}

    def schema_for(file: Path) -> xmlschema.XMLSchema:
        classification = (
            ET.parse(file).getroot().findtext(".//head/content_classification")
        )
        # 対応する種別がなければ論文のXSDを使用する
        name = JALC_XSD_FILES.get(classification, "article")
        if name not in schemas:
            schemas[name] = load_local_schema(jalc_xsd_dir() / f"{name}.xsd")
        return schemas[name]

    return schema_for


def load_jpcoar_schema():
    """JPCOARスキーマのXSDを読み込み、ファイルに対応するXSDを返す関数を返す"""
    path = jpcoar_xsd_file()
    if not path.is_file():
        typer.echo(
            f"エラー: JPCOARスキーマのXSDが {path} にありません。{JPCOAR_SCHEMA_REPOSITORY} からファイルをダウンロードし、2.0 フォルダを schema/jpcoar フォルダの中にコピーしてください。",
            err=True,
        )
        raise typer.Exit(code=1)
    try:
        schema = load_local_schema(path)
    except (OSError, xmlschema.XMLSchemaException) as e:
        typer.echo(
            f"エラー: JPCOARスキーマのXSDを読み込めませんでした。{path.parent} に 2.0 フォルダのすべてのファイルがあるか確認してください。",
            err=True,
        )
        typer.echo(e, err=True)
        raise typer.Exit(code=1) from e
    return lambda _file: schema


def load_jalc_schema():
    """JaLCのXSDスキーマがあるか確認し、ファイルに対応するXSDを返す関数を返す"""
    if not jalc_xsd_dir().is_dir():
        typer.echo(
            f"エラー: JaLCのXSDスキーマが {jalc_xsd_dir()} にありません。JaLCのWebサイトからXSDスキーマのzipファイルをダウンロードし、展開した「XSDスキーマ」フォルダを schema フォルダの中にコピーしてください。",
            err=True,
        )
        raise typer.Exit(code=1)
    return jalc_schema_loader()


def validate_files(files: list[Path], schema_for, format_name: str) -> int:
    """XMLファイルをXSDでチェックし、エラーを表示する。エラーのあったファイル数を返す"""
    error_count = 0
    for file in files:
        try:
            schema_for(file).validate(str(file))
        except VALIDATION_ERRORS as e:
            typer.echo(f"以下の{format_name}にエラーがあります。", err=True)
            typer.echo(file, err=True)
            typer.echo(e, err=True)
            error_count += 1
    return error_count


@app.command()
def validate(
    format: Annotated[ValidateFormat, typer.Argument(help="メタデータのフォーマット")],
):
    """
    メタデータの出力が正しく行われているかのチェックを行います。
    """
    output_dir = Path.cwd() / "public"
    match format:
        case ValidateFormat.jpcoar20_xml:
            format_name = "JPCOARスキーマXMLファイル"
            files = sorted(output_dir.glob("*/jpcoar20.xml"))
            load_schema = load_jpcoar_schema
        case ValidateFormat.jalc_xml:
            format_name = "JaLC XMLファイル"
            files = sorted(output_dir.glob("*/jalc.xml"))
            load_schema = load_jalc_schema

    # チェックするファイルがなければ、XSDを読み込まずに終了する
    if not files:
        typer.echo(f"チェックする{format_name}がありません。")
        return

    schema_for = load_schema()
    error_count = validate_files(files, schema_for, format_name)
    typer.echo(f"Toguraによる{format_name}のチェックが完了しました。")
    if error_count:
        typer.echo(
            f"{len(files)}件中{error_count}件の{format_name}にエラーがあります。",
            err=True,
        )
        raise typer.Exit(code=1)


# stats コマンドで集計するディレクトリ
STATS_DIRS = ["work", "public", "archive", "trash"]


def directory_usage(path: Path) -> tuple[int, int]:
    """ディレクトリの中のファイル数と合計サイズ（バイト）を返す

    シンボリックリンクはたどらず、数えない
    """
    file_count = 0
    total_size = 0
    for file in path.rglob("*"):
        if file.is_symlink() or not file.is_file():
            continue
        file_count += 1
        total_size += file.stat().st_size
    return file_count, total_size


def format_size(size: int) -> str:
    """バイト数を読みやすい単位の文字列に変換する"""
    value = float(size)
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if value < 1024 or unit == "TB":
            break
        value /= 1024
    if unit == "B":
        return f"{size} B"
    return f"{value:.1f} {unit}"


@app.command()
def stats():
    """
    work・public・archive・trashフォルダのファイル数とディスク使用量を出力します。
    """
    for name in STATS_DIRS:
        path = Path.cwd() / name
        if not path.is_dir():
            typer.echo(f"{name}: フォルダがありません。")
            continue
        file_count, total_size = directory_usage(path)
        typer.echo(
            f"{name}: {file_count}ファイル, {format_size(total_size)} ({total_size:,} バイト)"
        )


@work_file_app.command("import")
def import_from_work_id(
    file: Annotated[
        Path,
        typer.Argument(
            exists=True, dir_okay=False, help="資料識別子一覧のExcelファイル"
        ),
    ],
):
    """
    資料識別子の一覧からメタデータを作成します。
    """
    try:
        created = importer.import_from_work_id(file)
        stopped = None
    except importer.WorkIdFileError as e:
        typer.echo(f"エラー: {e}", err=True)
        raise typer.Exit(code=1) from e
    except importer.ImportStoppedError as e:
        # 途中で終了した場合も、それまでに作成したファイルを表示する
        created, stopped = e.created, e
    for path in created:
        typer.echo(path)
    typer.echo(f"{len(created)}件のメタデータファイルを作成しました。")
    if stopped is not None:
        exit_with_error(
            f"{stopped}\nメタデータの作成を途中で終了しました。再度 import コマンドを実行すると、"
            "作成済みの資料をスキップして、残りの資料のメタデータを作成します。"
        )


@work_file_app.command("create-by-author-id")
def generate_work_id_from_author_id(
    author_id_file: Annotated[
        Path,
        typer.Argument(
            exists=True, dir_okay=False, help="著者識別子一覧のExcelファイル"
        ),
    ],
    work_id_file: Annotated[
        Path, typer.Argument(dir_okay=False, help="資料識別子一覧のExcelファイル")
    ],
    overwrite: Annotated[
        bool,
        typer.Option(
            "--overwrite",
            help="資料識別子一覧のExcelファイルがすでにある場合に上書きします。記入した登録番号は失われます",
        ),
    ] = False,
):
    """
    著者識別子の一覧から資料識別子の一覧を作成します。
    """
    if work_id_file.exists():
        if work_id_file.samefile(author_id_file):
            exit_with_error(
                "著者識別子一覧と資料識別子一覧に同じファイルが指定されています。"
                "資料識別子一覧には別のファイル名を指定してください。",
                work_id_file,
            )
        # 記入済みの登録番号が失われないよう、指定がなければ上書きしない
        if not overwrite:
            exit_with_error(
                f"{work_id_file} はすでにあります。別のファイル名を指定してください。"
                "記入した登録番号などが失われてもよい場合は、--overwrite オプションを指定すると上書きします。"
            )
    try:
        importer.generate_work_id_from_author_id(author_id_file, work_id_file)
    except (importer.AuthorIdFileError, openalex.OpenAlexError) as e:
        typer.echo(f"エラー: {e}", err=True)
        raise typer.Exit(code=1) from e
    typer.echo(f"{work_id_file} を作成しました。")


if __name__ == "__main__":
    app()
