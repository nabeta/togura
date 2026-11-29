"""ro_crate.py のテスト"""

import json

import pytest
from ruamel.yaml import YAML

from togura import jpcoar, ro_crate

BASE_URL = "https://togura.example.jp"


def person(name_key, name, orcid=None):
    data = {name_key: [{"name": name, "lang": "ja"}]}
    if orcid:
        data["name_identifier"] = [{"identifier_scheme": "ORCID", "identifier": orcid}]
    return data


def generate_graph(tmp_path, monkeypatch, **fields):
    """メタデータからRO-Crateを出力し、@graph の要素を @id ごとに返す"""
    monkeypatch.chdir(tmp_path)
    entry = {
        "title": [{"title": "RO-Crateのテスト", "lang": "ja"}],
        "type": "dataset",
        **fields,
    }
    data_dir = tmp_path / "work" / "1_test"
    data_dir.mkdir(parents=True)
    with open(data_dir / "jpcoar20.yaml", "w", encoding="utf-8") as f:
        YAML().dump(entry, f)
    entry["id"] = "1"
    ro_crate.generate(
        str(data_dir), str(tmp_path / "public"), jpcoar.generate(entry, BASE_URL)
    )
    metadata = json.loads(
        (tmp_path / "public" / "1" / "ro-crate-metadata.json").read_text(
            encoding="utf-8"
        )
    )
    return {item["@id"]: item for item in metadata["@graph"]}


def ids(value):
    return [item["@id"] for item in value]


def test_creators_and_contributors(tmp_path, monkeypatch):
    """作成者は author、寄与者は contributor としてルートデータセットから参照する"""
    graph = generate_graph(
        tmp_path,
        monkeypatch,
        creator=[
            person(
                "creator_name", "田辺, 浩介", "https://orcid.org/0000-0002-9986-7223"
            ),
        ],
        contributor=[
            person("contributor_name", "鳥座, 太郎", "0000-0001-0002-0003"),
            person("contributor_name", "鳥座, 花子"),
        ],
    )
    root = graph["./"]
    assert ids(root["author"]) == ["https://orcid.org/0000-0002-9986-7223"]
    # ORCIDはURLの形式にする。ORCIDのない人物は、RO-Crate内のIDになる
    contributor_ids = ids(root["contributor"])
    assert contributor_ids[0] == "https://orcid.org/0000-0001-0002-0003"
    assert contributor_ids[1].startswith("#")

    for person_id, name in [
        ("https://orcid.org/0000-0002-9986-7223", "田辺, 浩介"),
        ("https://orcid.org/0000-0001-0002-0003", "鳥座, 太郎"),
        (contributor_ids[1], "鳥座, 花子"),
    ]:
        assert graph[person_id]["@type"] == "Person"
        assert graph[person_id]["name"] == name


def test_same_person_is_added_once(tmp_path, monkeypatch):
    """同じORCIDの人物は1つの Person とし、作成者と寄与者の両方から参照する"""
    orcid = "https://orcid.org/0000-0002-9986-7223"
    graph = generate_graph(
        tmp_path,
        monkeypatch,
        creator=[person("creator_name", "田辺, 浩介", orcid)],
        contributor=[
            person("contributor_name", "田辺, 浩介", orcid),
            person("contributor_name", "Tanabe, Kosuke", orcid),
        ],
    )
    people = [item for item in graph.values() if item.get("@type") == "Person"]
    assert [p["@id"] for p in people] == [orcid]
    assert ids(graph["./"]["author"]) == [orcid]
    assert ids(graph["./"]["contributor"]) == [orcid]


@pytest.mark.parametrize(
    "contributor",
    [None, [], [{"contributor_name": []}]],
)
def test_without_contributors(tmp_path, monkeypatch, contributor):
    """寄与者がいない、または名前がなければ contributor を出力しない"""
    fields = {"creator": [person("creator_name", "田辺, 浩介")]}
    if contributor is not None:
        fields["contributor"] = contributor
    graph = generate_graph(tmp_path, monkeypatch, **fields)
    assert "contributor" not in graph["./"]
    assert len(graph["./"]["author"]) == 1


def test_output_dir(tmp_path, monkeypatch):
    """RO-Crateは、実行時のフォルダではなく指定した出力先に出力する"""
    monkeypatch.chdir(tmp_path)
    entry = {"title": [{"title": "出力先のテスト"}], "type": "dataset"}
    data_dir = tmp_path / "work" / "1_test"
    data_dir.mkdir(parents=True)
    with open(data_dir / "jpcoar20.yaml", "w", encoding="utf-8") as f:
        YAML().dump(entry, f)
    entry["id"] = "1"
    output_dir = tmp_path / "site"

    ro_crate.generate(str(data_dir), output_dir, jpcoar.generate(entry, BASE_URL))

    assert (output_dir / "1" / "ro-crate-metadata.json").is_file()
    assert not (tmp_path / "public").exists()


# --- 権利情報 ---

CC_BY = "https://creativecommons.org/licenses/by/4.0/deed.en"


def test_rights(tmp_path, monkeypatch):
    """権利情報は CreativeWork とし、ルートデータセットの license から参照する"""
    graph = generate_graph(
        tmp_path,
        monkeypatch,
        rights=[
            {
                "rights": "Creative Commons Attribution 4.0 International",
                "rights_uri": CC_BY,
                "lang": "en",
            },
            # 同じURIの日本語の権利情報は、同じ CreativeWork とする
            {
                "rights": "クリエイティブ・コモンズ 表示 4.0",
                "rights_uri": CC_BY,
                "lang": "ja",
            },
            # URIのない権利情報は、RO-Crate内のIDとする
            {"rights": "本文の二次利用には許諾が必要です", "lang": "ja"},
            # URIのみの権利情報は、URIを名前とする
            {"rights_uri": "https://creativecommons.org/publicdomain/zero/1.0/"},
            # 値のない権利情報は出力しない
            {"lang": "ja"},
        ],
    )
    license_ids = ids(graph["./"]["license"])
    assert license_ids[0] == CC_BY
    assert license_ids[1].startswith("#")
    assert license_ids[2] == "https://creativecommons.org/publicdomain/zero/1.0/"
    assert len(license_ids) == 3

    assert [(graph[i]["@type"], graph[i]["name"]) for i in license_ids] == [
        ("CreativeWork", "Creative Commons Attribution 4.0 International"),
        ("CreativeWork", "本文の二次利用には許諾が必要です"),
        ("CreativeWork", "https://creativecommons.org/publicdomain/zero/1.0/"),
    ]


@pytest.mark.parametrize("rights", [None, [], [{"lang": "en"}]])
def test_without_rights(tmp_path, monkeypatch, rights):
    """権利情報がなければ license を出力しない"""
    fields = {} if rights is None else {"rights": rights}
    graph = generate_graph(tmp_path, monkeypatch, **fields)
    assert "license" not in graph["./"]
    # RO-Crateのメタデータファイル自体も CreativeWork のため除く
    assert not [
        i
        for i in graph.values()
        if i.get("@type") == "CreativeWork" and i["@id"] != "ro-crate-metadata.json"
    ]
