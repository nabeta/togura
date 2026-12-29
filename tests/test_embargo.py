"""update-embargo コマンドのテスト"""

import datetime
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from togura.cli import app
from togura.embargo import parse_w3cdtf

runner = CliRunner()
SAMPLES_DIR = Path(__file__).resolve().parent.parent / "src" / "togura" / "samples"

# メタデータの例。{access_rights} と {dates} を置き換えて使用する
YAML_TEMPLATE = """# yaml-language-server: $schema=../../schema/jpcoar.json
# この行のコメントは保持される
title:
- title: テスト
  lang: ja
access_rights: {access_rights}
date:
{dates}
type: journal article
"""


def write_entry(dir_: Path, name: str, dates: str, access_rights="embargoed access"):
    path = dir_ / name / "jpcoar20.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(
        YAML_TEMPLATE.format(access_rights=access_rights, dates=dates),
        encoding="utf-8",
    )
    return path


def available(value: str) -> str:
    return f"- date: {value}\n  date_type: Available"


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "work").mkdir()
    return tmp_path / "work"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (datetime.date(2016, 4, 1), datetime.date(2016, 4, 1)),
        (datetime.datetime(2016, 4, 1, 10, 0), datetime.date(2016, 4, 1)),
        ("2016-04-01", datetime.date(2016, 4, 1)),
        ("2016-04-01T10:00:00+09:00", datetime.date(2016, 4, 1)),
        # 年のみ・年月のみは、その期間の最終日とする
        ("2016", datetime.date(2016, 12, 31)),
        (2016, datetime.date(2016, 12, 31)),
        ("2016-02", datetime.date(2016, 2, 29)),
        ("2016-13", None),
        ("2016年4月", None),
        ("", None),
    ],
)
def test_parse_w3cdtf(value, expected):
    assert parse_w3cdtf(value) == expected


def test_update_embargo_dry_run_samples(work):
    """README の実行例と同じ結果を出力する"""
    for name in [
        "01_departmental_bulletin_paper_oa",
        "02_journal_article_embargoed",
        "04_journal_article_accepted_embargoed",
    ]:
        shutil.copytree(SAMPLES_DIR / name, work / name)
    result = runner.invoke(app, ["update-embargo", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert result.output == (
        "2016-04-01\twork/02_journal_article_embargoed/jpcoar20.yaml\n"
        "2016-04-01\twork/04_journal_article_accepted_embargoed/jpcoar20.yaml\n"
    )


def test_update_embargo_dry_run_targets(work):
    """エンバーゴ期間が終了している資料のみを、フォルダ名の順に出力する"""
    write_entry(work, "3_quoted", available('"2016-04-01"'))
    write_entry(work, "1_unquoted", available("2016-04-01"))
    write_entry(work, "2_year", available("2016"))
    write_entry(work, "4_future", available("2999-01-01"))
    write_entry(work, "5_open", available("2016-04-01"), access_rights="open access")
    write_entry(work, "6_issued", "- date: 2016-04-01\n  date_type: Issued")
    result = runner.invoke(app, ["update-embargo", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [
        "2016-04-01\twork/1_unquoted/jpcoar20.yaml",
        "2016\twork/2_year/jpcoar20.yaml",
        "2016-04-01\twork/3_quoted/jpcoar20.yaml",
    ]


def test_update_embargo_dry_run_today(work):
    """利用可能日が実行日の資料も出力する"""
    today = datetime.date.today().isoformat()
    write_entry(work, "1_today", available(today))
    result = runner.invoke(app, ["update-embargo", "--dry-run"])
    assert result.output.splitlines() == [f"{today}\twork/1_today/jpcoar20.yaml"]


def test_update_embargo_dry_run_multiple_available_dates(work):
    """利用可能日が複数あれば、最も遅い日を1回だけ出力する"""
    write_entry(
        work,
        "1_expired",
        "\n".join([available("2015-01-01"), available("2016-04-01")]),
    )
    # 最も遅い利用可能日が未来であれば出力しない
    write_entry(
        work,
        "2_not_expired",
        "\n".join([available("2016-04-01"), available("2999-01-01")]),
    )
    result = runner.invoke(app, ["update-embargo", "--dry-run"])
    assert result.output.splitlines() == ["2016-04-01\twork/1_expired/jpcoar20.yaml"]


def test_update_embargo_dry_run_invalid_date(work, caplog):
    """日付として読み込めない利用可能日は、警告を表示して無視する"""
    path = write_entry(work, "1_invalid", available("2016年4月"))
    result = runner.invoke(app, ["update-embargo", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert (
        f"利用可能日 2016年4月 を日付として読み込めませんでした。{path.relative_to(work.parent)}"
        in caplog.messages
    )


def test_update_embargo_dry_run_dir(work):
    """--dir で指定したフォルダの資料をチェックする"""
    write_entry(work, "1_work", available("2016-04-01"))
    write_entry(work.parent / "archive", "2_archive", available("2016-04-01"))
    result = runner.invoke(app, ["update-embargo", "--dry-run", "--dir", "archive"])
    assert result.output.splitlines() == ["2016-04-01\tarchive/2_archive/jpcoar20.yaml"]


def test_update_embargo_dry_run_missing_dir(work):
    result = runner.invoke(app, ["update-embargo", "--dry-run", "--dir", "missing"])
    assert result.exit_code == 1
    assert "エラー: フォルダ missing がありません。" in result.output


def test_update_embargo(work):
    """エンバーゴ期間が終了している資料のみ open access に更新する"""
    expired = write_entry(
        work,
        "1_expired",
        "\n".join([available('"2015-01-01"'), available("2016-04-01")]),
    )
    future = write_entry(work, "2_future", available("2999-01-01"))
    future_before = future.read_text(encoding="utf-8")

    result = runner.invoke(app, ["update-embargo"])
    assert result.exit_code == 0, result.output
    # 標準出力には、更新した資料の一覧のみを出力する
    assert result.stdout == "2016-04-01\twork/1_expired/jpcoar20.yaml\n"
    assert "1件の資料の access_rights を open access に更新しました。" in result.stderr
    assert "togura generate" in result.stderr

    # access_rights のみを変更し、コメントや引用符は保持する
    assert expired.read_text(encoding="utf-8") == YAML_TEMPLATE.format(
        access_rights="open access",
        dates="\n".join([available('"2015-01-01"'), available("2016-04-01")]),
    )
    assert future.read_text(encoding="utf-8") == future_before

    # 更新後は出力されない
    result = runner.invoke(app, ["update-embargo", "--dry-run"])
    assert result.output == ""


@pytest.mark.parametrize("args", [[], ["--dry-run"]])
@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "メタデータが空、または正しくありません。"),
        ("title: [\n", "メタデータのYAMLの書式が正しくありません。"),
        (
            "access_rights: embargoed access\ndate:\n- 2016-04-01\n",
            "メタデータの date の書式が正しくありません。",
        ),
        (
            "access_rights: embargoed access\ndate: 2016-04-01\n",
            "メタデータの date の書式が正しくありません。",
        ),
    ],
)
def test_update_embargo_dry_run_invalid_file(work, text, message, args):
    """正しくないファイルがあれば、ファイル名を表示して、どのファイルも更新せずに終了する"""
    expired = write_entry(work, "1_expired", available("2016-04-01"))
    before = expired.read_bytes()
    invalid = work / "2_invalid" / "jpcoar20.yaml"
    invalid.parent.mkdir()
    invalid.write_text(text, encoding="utf-8")

    result = runner.invoke(app, ["update-embargo", *args])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert f"エラー: {message}\nwork/2_invalid/jpcoar20.yaml\n" in result.output
    assert expired.read_bytes() == before


@pytest.mark.parametrize("args", [[], ["--dry-run"]])
def test_update_embargo_dry_run_not_utf8(work, args):
    """文字コードがUTF-8でないファイルがあれば、どのファイルも更新せずに終了する"""
    expired = write_entry(work, "1_expired", available("2016-04-01"))
    sjis = write_entry(work, "2_sjis", available("2016-04-01"))
    sjis.write_text(sjis.read_text(encoding="utf-8"), encoding="cp932")
    before = [expired.read_bytes(), sjis.read_bytes()]

    result = runner.invoke(app, ["update-embargo", *args])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit)
    assert "エラー: メタデータの文字コードがUTF-8ではありません。" in result.output
    assert "work/2_sjis/jpcoar20.yaml" in result.output
    assert [expired.read_bytes(), sjis.read_bytes()] == before


@pytest.mark.parametrize(
    "value",
    [
        "embargoed access",
        "'embargoed access'",
        '"embargoed access"  # コメント',
        "&rights embargoed access",
    ],
)
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("bom", ["", "\ufeff"])
def test_update_embargo_keeps_format(work, value, newline, bom):
    """access_rights の値以外は、長い行・字下げ・改行コードも含めて変更しない"""
    text = (
        f"{bom}# embargoed access の資料\n"
        "title:\n"
        f"    - title: {'embargoed access ' * 20}😀\n"
        "      lang: en\n"
        f"access_rights: {value}\n"
        "date:\n"
        "  - {date: 2016-04-01,   date_type: Available}\n"
        "\n"
        "language: [ jpn ]"
    ).replace("\n", newline)
    path = work / "1_expired" / "jpcoar20.yaml"
    path.parent.mkdir()
    path.write_bytes(text.encode())

    result = runner.invoke(app, ["update-embargo"])
    assert result.exit_code == 0, result.output
    expected = text.replace(
        f"access_rights: {value}",
        f"access_rights: {value.replace('embargoed', 'open')}",
    )
    assert path.read_bytes() == expected.encode()


def test_update_embargo_unsupported(work):
    """access_rights だけを書き換えられないファイルがあれば、どのファイルも更新しない"""
    expired = write_entry(work, "1_expired", available("2016-04-01"))
    # access_rights の値を、ほかの項目から参照している
    shared = write_entry(
        work,
        "2_shared",
        available("2016-04-01") + "\nversion: *rights",
        access_rights="&rights embargoed access",
    )
    before = [expired.read_bytes(), shared.read_bytes()]

    result = runner.invoke(app, ["update-embargo"])
    assert result.exit_code == 1
    assert "access_rights を書き換えられませんでした" in result.output
    assert "work/2_shared/jpcoar20.yaml" in result.output
    assert [expired.read_bytes(), shared.read_bytes()] == before


def test_update_embargo_no_target(work):
    """対象の資料がなければ、どのファイルも更新しない"""
    future = write_entry(work, "1_future", available("2999-01-01"))
    before = future.read_bytes()
    result = runner.invoke(app, ["update-embargo"])
    assert result.exit_code == 0, result.output
    assert result.stdout == ""
    assert "エンバーゴ期間が終了している資料はありません。" in result.stderr
    assert future.read_bytes() == before


def test_update_embargo_dir(work):
    """--dir で指定したフォルダの資料のみを更新する"""
    in_work = write_entry(work, "1_work", available("2016-04-01"))
    archived = write_entry(
        work.parent / "archive", "2_archive", available("2016-04-01")
    )
    result = runner.invoke(app, ["update-embargo", "--dir", "archive"])
    assert result.exit_code == 0, result.output
    assert "access_rights: embargoed access" in in_work.read_text(encoding="utf-8")
    assert "access_rights: open access" in archived.read_text(encoding="utf-8")


def test_check_expired_embargo_deprecated(work):
    """以前のコマンドも、警告を標準エラー出力に表示して、同じ処理を行う"""
    path = write_entry(work, "1_expired", available("2016-04-01"))
    before = path.read_bytes()
    listing = "2016-04-01\twork/1_expired/jpcoar20.yaml\n"

    result = runner.invoke(app, ["check-expired-embargo", "--dir", "work"])
    assert result.exit_code == 0, result.output
    assert result.stdout == listing
    assert "togura update-embargo --dry-run" in result.stderr
    assert path.read_bytes() == before

    result = runner.invoke(app, ["check-expired-embargo", "--update"])
    assert result.exit_code == 0, result.output
    assert result.stdout == listing
    assert "togura update-embargo コマンド" in result.stderr
    assert "access_rights: open access" in path.read_text(encoding="utf-8")
