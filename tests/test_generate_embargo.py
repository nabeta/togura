"""エンバーゴ期間中の資料のファイルを、generate コマンドで公開しないことのテスト"""

import json
from datetime import date, timedelta

import pytest
from PIL import Image
from ruamel.yaml import YAML
from test_generate import add_work, project, runner  # noqa: F401

from togura import embargo
from togura.cli import app

TODAY = date.today()
TOMORROW = TODAY + timedelta(days=1)


def add_entry(project, access_rights, available):  # noqa: F811
    """本文ファイルと画像ファイルのある資料を追加する。available は利用可能日の一覧"""
    work = add_work(project, "1_article")
    yaml = YAML()
    file = work / "jpcoar20.yaml"
    entry = yaml.load(file.read_text(encoding="utf-8"))
    entry["access_rights"] = access_rights
    entry["date"] = [{"date_type": "Issued", "date": "2020-01-01"}] + [
        {"date_type": "Available", "date": value} for value in available
    ]
    with open(file, "w", encoding="utf-8") as f:
        yaml.dump(entry, f)
    (work / "secret.pdf").write_bytes(b"secret")
    Image.new("RGB", (2, 2)).save(work / "secret.png")
    return work


def files_mentioning_secret(project):  # noqa: F811
    """public フォルダの、名前か内容に資料のファイル名を含むファイル"""
    return [
        path
        for path in (project / "public").rglob("*")
        if path.is_file() and ("secret" in path.name or b"secret" in path.read_bytes())
    ]


@pytest.mark.parametrize(
    ("access_rights", "available"),
    [
        ("embargoed access", [TOMORROW]),
        ("embargoed access", [str(TOMORROW)]),
        ("embargoed access", ["2016-04-01", TOMORROW]),
        ("embargoed access", []),
        ("embargoed access", ["未定"]),
        ("restricted access", [TOMORROW]),
        ("restricted access", []),
        ("restricted access", [TODAY]),
        ("restricted access", ["2016-04-01"]),
    ],
)
def test_generate_skips_embargoed_files(project, access_rights, available):  # noqa: F811
    """restricted access の資料は、利用可能日を過ぎていてもファイルを公開しない"""
    add_entry(project, access_rights, available)
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert "資料 1_article はエンバーゴ期間中のため" in result.output
    public = project / "public" / "1"
    assert files_mentioning_secret(project) == []
    assert not (public / "data").exists()
    assert not (public / "manifest.json").exists()
    # メタデータは公開する
    for name in ["jpcoar20.xml", "ro-crate-metadata.json", "ro-crate-preview.html"]:
        assert (public / name).is_file()
    # ファイルの破損を検出できるよう、チェックサムは記録する
    assert "secret.pdf" in (project / "checksums" / "1.sha256").read_text()


@pytest.mark.parametrize(
    ("access_rights", "available"),
    [
        ("embargoed access", [TODAY]),
        ("embargoed access", ["2016-04-01"]),
        ("open access", [TOMORROW]),
    ],
)
def test_generate_publishes_files(project, access_rights, available):  # noqa: F811
    add_entry(project, access_rights, available)
    result = runner.invoke(app, ["generate"])
    assert result.exit_code == 0, result.output
    assert "エンバーゴ期間中" not in result.output
    public = project / "public" / "1"
    assert (public / "data" / "secret.pdf").read_bytes() == b"secret"
    assert (public / "manifest.json").is_file()
    assert "data/secret.pdf" in (public / "jpcoar20.xml").read_text(encoding="utf-8")
    assert "data/secret.pdf" in (public / "ro-crate-preview.html").read_text(
        encoding="utf-8"
    )
    graph = json.loads((public / "ro-crate-metadata.json").read_text())["@graph"]
    assert "data/secret.pdf" in [entity["@id"] for entity in graph]


@pytest.mark.parametrize("available", [[], ["未定"]])
def test_generate_warns_undeterminable_embargo(project, caplog, available):  # noqa: F811
    add_entry(project, "embargoed access", available)
    assert runner.invoke(app, ["generate"]).exit_code == 0
    assert "エンバーゴ期間の終了を判定できません" in caplog.text


def test_generate_restricted_without_available_date(project, caplog):  # noqa: F811
    """利用可能日にかかわらず公開しないため、restricted access では利用可能日の入力を求めない"""
    add_entry(project, "restricted access", [])
    assert runner.invoke(app, ["generate"]).exit_code == 0
    assert "利用可能日を入力してください" not in caplog.text


def test_generate_warns_leftover_embargoed_file(project, caplog):  # noqa: F811
    """公開したあとでエンバーゴ期間を設定した場合、残っているファイルを警告し、マニフェストは削除する"""
    work = add_entry(project, "open access", [TOMORROW])
    assert runner.invoke(app, ["generate"]).exit_code == 0
    file = work / "jpcoar20.yaml"
    text = file.read_text(encoding="utf-8")
    file.write_text(
        text.replace("access_rights: open access", "access_rights: embargoed access"),
        encoding="utf-8",
    )
    caplog.clear()
    assert runner.invoke(app, ["generate"]).exit_code == 0
    assert (
        "エンバーゴ期間中の資料のファイル public/1/data/secret.pdf が残っています"
        in caplog.text
    )
    assert not (project / "public" / "1" / "manifest.json").exists()


def test_is_under_embargo_today():
    entry = {
        "access_rights": "embargoed access",
        "date": [{"date_type": "Available", "date": "2024-04"}],
    }
    assert embargo.is_under_embargo(entry, date(2024, 4, 29))
    assert not embargo.is_under_embargo(entry, date(2024, 4, 30))
