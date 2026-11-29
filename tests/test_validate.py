"""validate コマンドのテスト"""

import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from ruamel.yaml import YAML
from typer.testing import CliRunner

from togura import cli, jalc, jpcoar
from togura.cli import app

runner = CliRunner()
ROOT = Path(__file__).resolve().parent.parent
SAMPLE_YAML = (
    ROOT / "src/togura/samples/01_departmental_bulletin_paper_oa/jpcoar20.yaml"
)
JPCOAR_XSD = ROOT / "tests/jpcoar/schema/2.0/jpcoar_scm.xsd"
JALC_XSD_DIR = ROOT / "tests/jalc"
BASE_URL = "https://togura.example.jp"

needs_jpcoar_xsd = pytest.mark.skipif(
    not JPCOAR_XSD.is_file(),
    reason="JPCOARスキーマのXSDが tests/jpcoar/schema/2.0 にありません",
)
needs_jalc_xsd = pytest.mark.skipif(
    not JALC_XSD_DIR.is_dir(), reason="JaLCのXSDスキーマが tests/jalc にありません"
)


@pytest.fixture
def project(tmp_path, monkeypatch):
    """設定ファイルと public フォルダのあるToguraのフォルダ"""
    monkeypatch.chdir(tmp_path)
    with open(tmp_path / "config.yaml", "w", encoding="utf-8") as f:
        YAML().dump(
            {
                "organization": "鳥座大学",
                "site_name": "鳥座大学機関リポジトリ",
                "base_url": BASE_URL,
                "email": "",
                "jalc_site_id": "SI/togura.dummy",
                "logo_filename": "logo.png",
            },
            f,
        )
    (tmp_path / "public").mkdir()
    return tmp_path


def load_sample() -> dict:
    with open(SAMPLE_YAML, encoding="utf-8") as f:
        return YAML().load(f)


def write_jpcoar_xml(project: Path, entry_id: str) -> Path:
    entry = load_sample()
    entry["id"] = entry_id
    path = project / "public" / entry_id / "jpcoar20.xml"
    path.parent.mkdir(parents=True)
    path.write_text(
        ET.tostring(jpcoar.generate(entry, BASE_URL), encoding="unicode"),
        encoding="utf-8",
    )
    return path


def write_jalc_xml(project: Path, entry_id: str) -> Path:
    data_dir = project / "work" / f"{entry_id}_sample"
    data_dir.mkdir(parents=True)
    shutil.copy(SAMPLE_YAML, data_dir / "jpcoar20.yaml")
    (project / "public" / entry_id).mkdir(parents=True)
    jalc.generate(str(data_dir), str(project / "public"), BASE_URL)
    return project / "public" / entry_id / "jalc.xml"


@pytest.fixture
def local_jpcoar_xsd(project):
    """JPCOARスキーマのリポジトリの2.0フォルダのXSDを schema/jpcoar/2.0 にコピーする"""
    dest = project / "schema" / "jpcoar" / "2.0"
    dest.mkdir(parents=True)
    for xsd in JPCOAR_XSD.parent.glob("*.xsd"):
        shutil.copy(xsd, dest)


@pytest.fixture
def jalc_xsd(project):
    shutil.copytree(JALC_XSD_DIR, project / "schema" / "XSDスキーマ")


# --- 共通 ---


def test_validate_unknown_format(project):
    """チェックできないフォーマットはエラーにする"""
    result = runner.invoke(app, ["validate", "togura-yaml"])
    assert result.exit_code == 2
    assert "jpcoar20-xml" in result.output
    assert "jalc-xml" in result.output


# --- JPCOARスキーマ ---


@needs_jpcoar_xsd
def test_validate_jpcoar(project, local_jpcoar_xsd):
    write_jpcoar_xml(project, "1")
    write_jpcoar_xml(project, "2")
    result = runner.invoke(app, ["validate", "jpcoar20-xml"])
    assert result.exit_code == 0, result.output
    assert "エラー" not in result.output
    assert "JPCOARスキーマXMLファイルのチェックが完了しました。" in result.output


@needs_jpcoar_xsd
def test_validate_jpcoar_errors(project, local_jpcoar_xsd):
    """エラーのあるファイルをすべて表示し、終了コード1で終了する"""
    write_jpcoar_xml(project, "1")
    # XMLとして正しくないファイル
    broken = write_jpcoar_xml(project, "2")
    broken.write_text("<jpcoar:jpcoar", encoding="utf-8")
    # スキーマに適合しないファイル
    invalid = write_jpcoar_xml(project, "3")
    invalid.write_text(
        invalid.read_text(encoding="utf-8").replace("dc:title", "dc:unknown"),
        encoding="utf-8",
    )
    result = runner.invoke(app, ["validate", "jpcoar20-xml"])
    assert result.exit_code == 1
    assert (
        result.output.count("以下のJPCOARスキーマXMLファイルにエラーがあります。") == 2
    )
    assert str(broken) in result.output
    assert str(invalid) in result.output
    assert "チェックが完了しました。" in result.output
    assert "3件中2件のJPCOARスキーマXMLファイルにエラーがあります。" in result.output


@pytest.mark.parametrize(
    ("format_", "format_name"),
    [("jpcoar20-xml", "JPCOARスキーマXMLファイル"), ("jalc-xml", "JaLC XMLファイル")],
)
def test_validate_without_files(project, monkeypatch, format_, format_name):
    """チェックするファイルがなければ、XSDを読み込まずにその旨を表示する"""

    def fail(_path):
        raise AssertionError("XSDを読み込んだ")

    monkeypatch.setattr(cli.xmlschema, "XMLSchema", fail)
    result = runner.invoke(app, ["validate", format_])
    assert result.exit_code == 0, result.output
    assert f"チェックする{format_name}がありません。" in result.output


def test_validate_jpcoar_without_xsd(project):
    """JPCOARスキーマのXSDがなければ、置き場所を表示して終了する"""
    write_jpcoar_xml(project, "1")
    result = runner.invoke(app, ["validate", "jpcoar20-xml"])
    assert result.exit_code == 1
    xsd = project / "schema" / "jpcoar" / "2.0" / "jpcoar_scm.xsd"
    assert f"エラー: JPCOARスキーマのXSDが {xsd} にありません。" in result.output
    assert "https://github.com/JPCOAR/schema" in result.output


@needs_jpcoar_xsd
def test_validate_jpcoar_incomplete_xsd(project, local_jpcoar_xsd):
    """読み込むXSDが足りなければ、エラーを表示して終了する"""
    (project / "schema" / "jpcoar" / "2.0" / "dc.xsd").unlink()
    write_jpcoar_xml(project, "1")
    result = runner.invoke(app, ["validate", "jpcoar20-xml"])
    assert result.exit_code == 1
    assert "JPCOARスキーマのXSDを読み込めませんでした" in result.output


# --- JaLC ---


@needs_jalc_xsd
def test_validate_jalc(project, jalc_xsd):
    write_jalc_xml(project, "1")
    result = runner.invoke(app, ["validate", "jalc-xml"])
    assert result.exit_code == 0, result.output
    assert "JaLC XMLファイルのチェックが完了しました。" in result.output


@needs_jalc_xsd
def test_validate_jalc_errors(project, jalc_xsd):
    """XMLとして正しくないファイルもエラーとして表示する"""
    write_jalc_xml(project, "1")
    broken = write_jalc_xml(project, "2")
    broken.write_text("<root><head>", encoding="utf-8")
    invalid = write_jalc_xml(project, "3")
    invalid.write_text(
        invalid.read_text(encoding="utf-8")
        .replace("<doi>", "<unknown>")
        .replace("</doi>", "</unknown>"),
        encoding="utf-8",
    )
    result = runner.invoke(app, ["validate", "jalc-xml"])
    assert result.exit_code == 1
    assert result.output.count("以下のJaLC XMLファイルにエラーがあります。") == 2
    assert str(broken) in result.output
    assert str(invalid) in result.output
    assert "3件中2件のJaLC XMLファイルにエラーがあります。" in result.output


def test_validate_jalc_without_xsd(project):
    """JaLCのXSDスキーマがなければ、置き場所を表示して終了する"""
    (project / "public" / "1").mkdir()
    (project / "public" / "1" / "jalc.xml").write_text("<root/>", encoding="utf-8")
    result = runner.invoke(app, ["validate", "jalc-xml"])
    assert result.exit_code == 1
    assert "JaLCのXSDスキーマが" in result.output
    assert "XSDスキーマ" in result.output


@needs_jalc_xsd
def test_jalc_schema_loader_caches_schema(project, jalc_xsd, monkeypatch):
    """同じ種別のXSDは1回だけ読み込む"""
    paths = [write_jalc_xml(project, str(i)) for i in range(1, 4)]
    loaded = []
    original = cli.xmlschema.XMLSchema

    def counting(path, *args, **kwargs):
        loaded.append(Path(path).name)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(cli.xmlschema, "XMLSchema", counting)
    schema_for = cli.jalc_schema_loader()
    for path in paths:
        schema_for(path)
    assert loaded == ["article.xsd"]


@needs_jpcoar_xsd
@needs_jalc_xsd
@pytest.mark.parametrize("format_", ["jpcoar20-xml", "jalc-xml"])
def test_validate_does_not_download_xsd(
    project, local_jpcoar_xsd, jalc_xsd, monkeypatch, format_
):
    """XSDはインターネットから取得せず、ローカルのファイルのみを読み込む"""
    write_jpcoar_xml(project, "1")
    write_jalc_xml(project, "2")
    calls = []
    original = cli.xmlschema.XMLSchema

    def spy(source, *args, **kwargs):
        calls.append((Path(source), kwargs.get("allow")))
        return original(source, *args, **kwargs)

    monkeypatch.setattr(cli.xmlschema, "XMLSchema", spy)
    result = runner.invoke(app, ["validate", format_])
    assert result.exit_code == 0, result.output
    assert calls
    for source, allow in calls:
        assert allow == "local"
        assert source.is_relative_to(project / "schema")
