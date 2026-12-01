"""ro_crate.py のテスト"""

import datetime
import hashlib
import json
from pathlib import Path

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


# --- 内容記述 ---


def description(text, description_type=None, lang="ja"):
    data = {"description": text, "lang": lang}
    if description_type:
        data["description_type"] = description_type
    return data


def test_abstract_and_description(tmp_path, monkeypatch):
    """抄録は abstract に、それ以外の内容記述は description に追加する"""
    root = generate_graph(
        tmp_path,
        monkeypatch,
        description=[
            description("日本語の抄録", "Abstract"),
            description("English abstract", "Abstract", "en"),
            description("目次", "TableOfContents"),
            description("手法", "Methods"),
            description("技術情報", "TechnicalInfo"),
            description("その他", "Other"),
            description("種類のない内容記述"),
        ],
    )["./"]
    assert root["abstract"] == ["日本語の抄録", "English abstract"]
    assert root["description"] == [
        "目次",
        "手法",
        "技術情報",
        "その他",
        "種類のない内容記述",
    ]


def test_single_values_are_strings(tmp_path, monkeypatch):
    """1件の場合はリストではなく文字列にする"""
    root = generate_graph(
        tmp_path,
        monkeypatch,
        description=[description("抄録", "Abstract"), description("その他", "Other")],
    )["./"]
    assert root["abstract"] == "抄録"
    assert root["description"] == "その他"


def test_abstract_only(tmp_path, monkeypatch):
    """抄録しかなければ、抄録を description にも追加する"""
    root = generate_graph(
        tmp_path,
        monkeypatch,
        description=[
            description("日本語の抄録", "Abstract"),
            description("English abstract", "Abstract", "en"),
        ],
    )["./"]
    assert root["abstract"] == ["日本語の抄録", "English abstract"]
    assert root["description"] == ["日本語の抄録", "English abstract"]


def test_description_without_abstract(tmp_path, monkeypatch):
    """抄録がなければ abstract は出力しない"""
    root = generate_graph(
        tmp_path, monkeypatch, description=[description("その他", "Other")]
    )["./"]
    assert "abstract" not in root
    assert root["description"] == "その他"


def test_duplicate_and_empty_descriptions(tmp_path, monkeypatch):
    """同じ文字列は1回だけ追加し、値のない内容記述は出力しない"""
    root = generate_graph(
        tmp_path,
        monkeypatch,
        description=[
            description(" 抄録 ", "Abstract"),
            description("抄録", "Abstract"),
            description("", "Other"),
        ],
    )["./"]
    assert root["abstract"] == "抄録"
    assert root["description"] == "抄録"


@pytest.mark.parametrize("descriptions", [None, []])
def test_without_descriptions(tmp_path, monkeypatch, descriptions):
    fields = {} if descriptions is None else {"description": descriptions}
    root = generate_graph(tmp_path, monkeypatch, **fields)["./"]
    assert "abstract" not in root
    assert "description" not in root


# --- 出版者 ---


def publishers_of(graph):
    """ルートデータセットの publisher から参照する Organization の一覧"""
    return [graph[item["@id"]] for item in graph["./"].get("publisher", [])]


def test_publisher(tmp_path, monkeypatch):
    """出版者は Organization とし、ルートデータセットの publisher から参照する"""
    graph = generate_graph(
        tmp_path,
        monkeypatch,
        publisher=[
            {"publisher": "情報知識学会", "lang": "ja"},
            {"publisher": "Japan Society of Information and Knowledge", "lang": "en"},
            # 同じ名前と空の値は除く
            {"publisher": " 情報知識学会 ", "lang": "ja"},
            {"publisher": "", "lang": "ja"},
        ],
    )
    publishers = publishers_of(graph)
    # 言語ごとの名前が同じ出版者かどうかわからないため、名前ごとに1つの Organization とする
    assert [(p["@type"], p["name"]) for p in publishers] == [
        ("Organization", "情報知識学会"),
        ("Organization", "Japan Society of Information and Knowledge"),
    ]
    assert all(p["@id"].startswith("#") for p in publishers)
    assert all("alternateName" not in p for p in publishers)


def jpcoar_publisher(names=(), location=None):
    """出版者情報。記述しない項目はキーを含めない"""
    data = {}
    if names:
        data["publisher_name"] = [
            {"publisher_name": name, "lang": lang} for name, lang in names
        ]
    if location:
        data["location"] = [{"location": location, "lang": "ja"}]
    return data


def test_jpcoar_publisher(tmp_path, monkeypatch):
    """出版者情報は出版者ごとに1つの Organization とし、ほかの言語の名前は alternateName とする"""
    graph = generate_graph(
        tmp_path,
        monkeypatch,
        jpcoar_publisher=[
            jpcoar_publisher(
                [("須原屋, 茂兵衞", "ja"), ("Suharaya, Mohei", "en")], location="江戸"
            ),
            jpcoar_publisher([("山本, 平左衞門", "ja")]),
            # 名前のない出版者情報は出力しない
            jpcoar_publisher(location="京都"),
        ],
        # 出版者情報と同じ名前の出版者は除く
        publisher=[
            {"publisher": "須原屋, 茂兵衞", "lang": "ja"},
            {"publisher": "出雲寺, 文次郎", "lang": "ja"},
        ],
    )
    assert [(p["name"], p.get("alternateName")) for p in publishers_of(graph)] == [
        ("須原屋, 茂兵衞", ["Suharaya, Mohei"]),
        ("山本, 平左衞門", None),
        ("出雲寺, 文次郎", None),
    ]


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"publisher": []},
        {"publisher": [{"publisher": "", "lang": "ja"}]},
        {"jpcoar_publisher": [jpcoar_publisher()]},
    ],
)
def test_without_publisher(tmp_path, monkeypatch, fields):
    """出版者がいなければ publisher を出力しない"""
    graph = generate_graph(tmp_path, monkeypatch, **fields)
    assert "publisher" not in graph["./"]
    assert not [i for i in graph.values() if i.get("@type") == "Organization"]


# --- ファイルのSHA-256 ---


def file_sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_files_have_sha256(tmp_path, monkeypatch):
    """資料のファイルと jpcoar20.xml に、SHA-256のハッシュ値と大きさを出力する"""
    monkeypatch.chdir(tmp_path)
    entry = {
        "title": [{"title": "ハッシュ値のテスト", "lang": "ja"}],
        "type": "dataset",
    }
    data_dir = tmp_path / "work" / "1_test"
    data_dir.mkdir(parents=True)
    with open(data_dir / "jpcoar20.yaml", "w", encoding="utf-8") as f:
        YAML().dump(entry, f)
    (data_dir / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (data_dir / "paper.pdf").write_bytes(b"%PDF-1.7\n" + bytes(range(256)) * 100)
    entry["id"] = "1"
    ro_crate.generate(
        str(data_dir), str(tmp_path / "public"), jpcoar.generate(entry, BASE_URL)
    )

    crate_dir = tmp_path / "public" / "1"
    graph = {
        item["@id"]: item
        for item in json.loads(
            (crate_dir / "ro-crate-metadata.json").read_text(encoding="utf-8")
        )["@graph"]
    }
    for name in ["data.csv", "paper.pdf", "jpcoar20.xml"]:
        # 出力したRO-Crateのファイルと一致する
        assert graph[name]["sha256"] == file_sha256(crate_dir / name), name
        assert graph[name]["contentSize"] == str((crate_dir / name).stat().st_size)
    # jpcoar20.yaml はRO-Crateに含めない
    assert "jpcoar20.yaml" not in graph


def test_sha256_of_large_file(tmp_path):
    """ファイルを分割して読み込んでも、ハッシュ値は同じ"""
    path = tmp_path / "large.bin"
    path.write_bytes(bytes(range(256)) * 5000)
    assert ro_crate.sha256_of(path, chunk_size=1000) == file_sha256(path)
    assert ro_crate.sha256_of(path) == file_sha256(path)


def test_sha256_of_empty_file(tmp_path):
    path = tmp_path / "empty.txt"
    path.write_bytes(b"")
    assert ro_crate.sha256_of(path) == hashlib.sha256(b"").hexdigest()


# --- 作成日・更新日、言語、アクセス権 ---


def test_date_created_and_modified(tmp_path, monkeypatch):
    """作成日は最も早い Created、更新日は最も遅い Updated とする"""
    root = generate_graph(
        tmp_path,
        monkeypatch,
        date=[
            {"date": "2015-07-01", "date_type": "Issued"},
            {"date": "2014-01-01", "date_type": "Created"},
            {"date": "2013-06", "date_type": "Created"},
            {"date": "2015-09-29", "date_type": "Updated"},
            {"date": "2016", "date_type": "Updated"},
        ],
    )["./"]
    assert root["dateCreated"] == "2013-06"
    assert root["dateModified"] == "2016"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2014-01-01", "2014-01-01"),
        ("2014-01", "2014-01"),
        ("2014", "2014"),
        (datetime.date(2014, 1, 1), "2014-01-01"),
        (datetime.datetime(2014, 1, 1, 10, 0), "2014-01-01"),
        ("1777/1830", None),
        ("2014-02-30", None),
        ("2014-13", None),
        ("安永6", None),
    ],
)
def test_iso_date(value, expected):
    assert ro_crate.iso_date(value) == expected


def test_dates_not_iso(tmp_path, monkeypatch, caplog):
    """ISO 8601の日付でない作成日・更新日は、警告を記録して出力しない"""
    root = generate_graph(
        tmp_path,
        monkeypatch,
        date=[
            {"date": "1777/1830", "date_type": "Created"},
            {"date": "2014-02-30", "date_type": "Updated"},
        ],
    )["./"]
    assert "dateCreated" not in root
    assert "dateModified" not in root
    assert "1777/1830" in caplog.text


def test_without_created_and_updated(tmp_path, monkeypatch):
    root = generate_graph(
        tmp_path, monkeypatch, date=[{"date": "2015-07-01", "date_type": "Issued"}]
    )["./"]
    assert "dateCreated" not in root
    assert "dateModified" not in root


@pytest.mark.parametrize(
    ("languages", "expected"),
    [
        (["jpn"], "ja"),
        (["eng", "jpn"], ["en", "ja"]),
        # 2文字の言語コードがない言語は、3文字の言語コードのまま
        (["ain"], "ain"),
        # 同じ言語は1回だけ
        (["jpn", "jpn"], "ja"),
    ],
)
def test_in_language(tmp_path, monkeypatch, languages, expected):
    """言語は inLanguage にBCP 47の言語タグで出力する"""
    root = generate_graph(tmp_path, monkeypatch, language=languages)["./"]
    assert root["inLanguage"] == expected


@pytest.mark.parametrize(
    "access_rights",
    ["open access", "embargoed access", "restricted access", "metadata only access"],
)
def test_conditions_of_access(tmp_path, monkeypatch, access_rights):
    """アクセス権は conditionsOfAccess に出力する"""
    root = generate_graph(tmp_path, monkeypatch, access_rights=access_rights)["./"]
    assert root["conditionsOfAccess"] == access_rights


def test_without_language_and_access_rights(tmp_path, monkeypatch):
    root = generate_graph(tmp_path, monkeypatch)["./"]
    assert "inLanguage" not in root
    assert "conditionsOfAccess" not in root


# --- 発行日（datePublished） ---


@pytest.mark.parametrize(
    ("dates", "date_granted", "expected"),
    [
        ([{"date": "2015-07-01", "date_type": "Issued"}], None, "2015-07-01"),
        # Issued が複数あれば最も早い日
        (
            [
                {"date": "2016-04-01", "date_type": "Issued"},
                {"date": "2015-07", "date_type": "Issued"},
            ],
            None,
            "2015-07",
        ),
        # 日付の範囲は開始日
        ([{"date": "1777/1830", "date_type": "Issued"}], None, "1777"),
        (
            [{"date": datetime.date(2015, 7, 1), "date_type": "Issued"}],
            None,
            "2015-07-01",
        ),
        # Issued 以外の日付は使用しない
        ([{"date": "2014-01-01", "date_type": "Created"}], None, None),
        # Issued がなければ学位授与年月日
        ([], datetime.date(2017, 3, 25), "2017-03-25"),
        ([{"date": "安永6", "date_type": "Issued"}], "2017-03-25", "2017-03-25"),
        ([], None, None),
    ],
)
def test_date_published(dates, date_granted, expected):
    assert ro_crate.date_published(dates, date_granted) == expected


def test_date_published_from_issued(tmp_path, monkeypatch):
    """datePublished は、出力した日時ではなく資料の発行日とする"""
    root = generate_graph(
        tmp_path,
        monkeypatch,
        date=[
            {"date": "2014-01-01", "date_type": "Created"},
            {"date": "2015-07-01", "date_type": "Issued"},
        ],
    )["./"]
    assert root["datePublished"] == "2015-07-01"


def test_date_published_without_issued(tmp_path, monkeypatch, caplog):
    """発行日がなければ、RO-Crateで必須のため出力した日時とし、警告を記録する"""
    before = datetime.datetime.now(datetime.UTC).replace(microsecond=0)
    root = generate_graph(tmp_path, monkeypatch)["./"]
    published = datetime.datetime.fromisoformat(root["datePublished"])
    assert published >= before
    assert "datePublished は出力した日時になります" in caplog.text


def test_date_published_from_date_granted(tmp_path, monkeypatch):
    root = generate_graph(tmp_path, monkeypatch, date_granted="2017-03-25")["./"]
    assert root["datePublished"] == "2017-03-25"


# --- ページ・大きさ ---


def test_pages(tmp_path, monkeypatch):
    """開始ページ・終了ページは文字列、ページ数は整数で出力する"""
    root = generate_graph(
        tmp_path, monkeypatch, page_start="34", page_end="57", num_pages=24
    )["./"]
    assert root["pageStart"] == "34"
    assert root["pageEnd"] == "57"
    assert root["numberOfPages"] == 24


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        # 数字でないページはそのまま
        (
            {"page_start": "iv", "page_end": "e123"},
            {"pageStart": "iv", "pageEnd": "e123"},
        ),
        # 文字列のページ数は整数にする
        ({"num_pages": "24"}, {"numberOfPages": 24}),
        ({"page_start": "1"}, {"pageStart": "1"}),
    ],
)
def test_pages_values(tmp_path, monkeypatch, fields, expected):
    root = generate_graph(tmp_path, monkeypatch, **fields)["./"]
    assert {
        k: root[k] for k in ["pageStart", "pageEnd", "numberOfPages"] if k in root
    } == expected


def test_num_pages_not_integer(tmp_path, monkeypatch, caplog):
    """整数にできないページ数は、警告を記録して出力しない"""
    root = generate_graph(tmp_path, monkeypatch, num_pages="約300")["./"]
    assert "numberOfPages" not in root
    assert "ページ数 約300 は整数ではない" in caplog.text


def test_extent(tmp_path, monkeypatch):
    """大きさは materialExtent に出力する。重複と空の値は除く"""
    root = generate_graph(
        tmp_path,
        monkeypatch,
        extent=[
            {"extent": "34冊 ; 25.1×17.7cm", "lang": "ja"},
            {"extent": "34 vols.", "lang": "en"},
            {"extent": "34冊 ; 25.1×17.7cm", "lang": "ja"},
            {"extent": "", "lang": "ja"},
        ],
    )["./"]
    assert root["materialExtent"] == ["34冊 ; 25.1×17.7cm", "34 vols."]


def test_single_extent(tmp_path, monkeypatch):
    root = generate_graph(tmp_path, monkeypatch, extent=[{"extent": "1GB"}])["./"]
    assert root["materialExtent"] == "1GB"


def test_without_pages_and_extent(tmp_path, monkeypatch):
    root = generate_graph(tmp_path, monkeypatch)["./"]
    for key in ["pageStart", "pageEnd", "numberOfPages", "materialExtent"]:
        assert key not in root


def test_generator(tmp_path, monkeypatch):
    """RO-Crateを作成したソフトウェアとして、Toguraの名前とバージョンを記録する"""
    from importlib import metadata

    graph = generate_graph(tmp_path, monkeypatch)
    generator = graph[ro_crate.TOGURA_URL]
    assert generator["@type"] == "SoftwareApplication"
    assert generator["name"] == "Togura"
    assert generator["version"] == metadata.version("togura")

    action = graph["#togura-create-ro-crate"]
    assert action["@type"] == "CreateAction"
    assert action["instrument"] == {"@id": ro_crate.TOGURA_URL}
    assert action["result"] == {"@id": "ro-crate-metadata.json"}
    datetime.datetime.fromisoformat(action["endTime"])
