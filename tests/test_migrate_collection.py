"""migrate で、資料をセット（setSpec）ごとのコレクションのフォルダに保存する処理のテスト"""

import logging
import os
from unittest.mock import MagicMock, patch

import httpx2
import pytest
from lxml import etree
from oaipmh_scythe.exceptions import NoSetHierarchy
from oaipmh_scythe.models import Set

from togura import collection, migrate


def build_record(set_specs, identifier="1"):
    sets = "".join(f"<setSpec>{spec}</setSpec>" for spec in set_specs)
    record = MagicMock()
    record.xml = etree.fromstring(
        f"""<record xmlns="http://www.openarchives.org/OAI/2.0/"><header>
        <identifier>oai:repo.example.jp:{identifier}</identifier>{sets}</header><metadata>
        <j:jpcoar xmlns:j="https://github.com/JPCOAR/schema/blob/master/2.0/"
            xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Title</dc:title></j:jpcoar>
        </metadata></record>"""
    )
    return record


def run_migrate(export_dir, *records, sets=None, error=None, cc_only=False):
    """資料を移行し、Scytheの代わりのモックを返す。error は ListSets の途中で発生させる例外"""

    def list_sets():
        for spec, name in (sets or {}).items():
            yield Set(
                etree.fromstring(
                    f"""<set xmlns="http://www.openarchives.org/OAI/2.0/">
                    <setSpec>{spec}</setSpec><setName>{name}</setName></set>"""
                )
            )
        if error:
            raise error

    with patch.object(migrate, "Scythe") as scythe_cls:
        scythe = scythe_cls.return_value
        scythe.list_records.return_value = iter(records)
        scythe.list_sets.side_effect = list_sets
        migrate.migrate(
            "https://repo.example.jp/oai",
            "jpcoar_2.0",
            "2000-01-01",
            "2100-01-01",
            str(export_dir),
            True,
            cc_only=cc_only,
        )
    return scythe


@pytest.fixture
def export(tmp_path):
    return tmp_path / "export"


def entries(export):
    return [str(path.relative_to(export)) for path in collection.entry_dirs(export)]


@pytest.mark.parametrize(
    ("set_specs", "expected", "schema"),
    [
        ([], "1_Title", "../../schema"),
        ([""], "1_Title", "../../schema"),
        ([":"], "1_Title", "../../schema"),
        (["kiyo"], "_kiyo/1_Title", "../../../schema"),
        (["kiyo:vol1"], "_kiyo/_vol1/1_Title", "../../../../schema"),
        # 上位の階層のセットは、下位のセットに含まれる
        (["kiyo", "kiyo:vol1"], "_kiyo/_vol1/1_Title", "../../../../schema"),
        (["a", "ab"], "_a/1_Title", "../../../schema"),
    ],
)
def test_entry_dir(export, set_specs, expected, schema):
    run_migrate(export, build_record(set_specs))
    assert entries(export) == [expected]
    first_line = (export / expected / "jpcoar20.yaml").read_text("utf-8").split("\n")[0]
    assert first_line == f"# yaml-language-server: $schema={schema}/jpcoar.json"


def test_relative_export_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run_migrate("./export", build_record(["kiyo"]))
    run_migrate("./export", build_record(["kiyo"]))
    assert entries(tmp_path / "export") == ["_kiyo/1_Title"]


def test_multiple_sets(export, caplog):
    """最初のセットにのみ保存し、ほかのセットのフォルダも作成する"""
    with caplog.at_level(logging.INFO):
        run_migrate(export, build_record(["b:c", "a"]))
    assert entries(export) == ["_b/_c/1_Title"]
    assert (export / "_a").is_dir()
    assert "複数のセット（b:c, a）" in caplog.text


@pytest.mark.parametrize(
    ("set_spec", "expected"),
    [
        ("..:..:outside", "_unknown/_unknown/_outside/1_Title"),
        ("../../outside", "_outside/1_Title"),
        ("/outside", "_outside/1_Title"),
        ("_a:.b", "_a/_b/1_Title"),
        ("a.", "_a/1_Title"),
        ("a::b", "_a/_b/1_Title"),
    ],
)
def test_unsafe_set_spec(tmp_path, export, set_spec, expected):
    run_migrate(export, build_record([set_spec]))
    assert os.listdir(tmp_path) == ["export"]
    assert entries(export) == [expected]


def test_collection_titles(export):
    sets = {"1": "紀要", "1:2": "Vol. 1", "1:3": "2024", "4": "使用しないセット"}
    records = [build_record(["1:2"], "1"), build_record(["1:3", "5"], "2")]
    scythe = run_migrate(export, *records, sets=sets)
    scythe.list_sets.assert_called_once()
    assert {
        path: collection.load_info(directory).titles
        for path, directory in collection.collection_dirs(export).items()
    } == {
        "collections/1": {"ja": "紀要"},
        "collections/1/2": {"en": "Vol. 1"},
        "collections/1/3": {"en": "2024"},
        "collections/5": {},
    }


def test_existing_collection_file_is_kept(export):
    (export / "_a").mkdir(parents=True)
    file = export / "_a" / "collection.yaml"
    file.write_text("title:\n  ja: 編集済み\n", encoding="utf-8")
    run_migrate(export, build_record(["a"]), sets={"a": "元の名前"})
    assert collection.load_info(export / "_a").titles == {"ja": "編集済み"}


@pytest.mark.parametrize(
    "error", [NoSetHierarchy("no sets"), httpx2.ReadTimeout("timed out")]
)
def test_list_sets_error(export, caplog, error):
    """途中で失敗した場合も、取得できた名前を使用して移行を続ける"""
    run_migrate(export, build_record(["a:b"]), sets={"a": "A"}, error=error)
    assert entries(export) == ["_a/_b/1_Title"]
    assert collection.load_info(export / "_a").titles == {"en": "A"}
    assert not (export / "_a" / "_b" / "collection.yaml").exists()
    assert "セットの名前を取得できませんでした" in caplog.text


def test_list_sets_is_not_called_without_set_spec(export):
    run_migrate(export, build_record([])).list_sets.assert_not_called()


@pytest.mark.parametrize(
    ("before", "set_specs", "after"),
    [
        # 以前のバージョンで保存したフォルダや、セットが変更された資料は移動する
        (".", ["a:b"], "_a/_b"),
        ("_old", ["a"], "_a"),
        ("_a", ["a"], "_a"),
        # 資料が属する別のセットに手動で移動した場合は、そのままにする
        ("_b", ["a", "b"], "_b"),
        # セットの情報がない場合も、そのままにする
        ("_manual", [], "_manual"),
    ],
)
def test_existing_entry(export, before, set_specs, after):
    old = export / before / "1_Title"
    old.mkdir(parents=True)
    (old / "a.pdf").write_bytes(b"%PDF")
    run_migrate(export, build_record(set_specs))
    assert entries(export) == [os.path.join(after, "1_Title")]
    assert (export / after / "1_Title" / "a.pdf").read_bytes() == b"%PDF"
    assert (export / after / "1_Title" / "jpcoar20.yaml").is_file()


def test_cc_only_does_not_create_collection(export):
    scythe = run_migrate(export, build_record(["a"]), cc_only=True)
    assert not export.exists()
    scythe.list_sets.assert_not_called()
