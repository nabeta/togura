import glob
import shutil
from pathlib import Path

from _pytest.monkeypatch import MonkeyPatch

from togura import html


def test_generate_creates_files(tmp_path: Path, monkeypatch: MonkeyPatch):
    # ダミーの Config を挿入してテンプレートで使われる値を確実にする
    class DummyConf:
        base_url = "https://example.test"
        site_name = "TestSite"
        mirador_url = "https://example.test/mirador.min.js"

    monkeypatch.setattr(html, "Config", lambda: DummyConf())

    # サンプルデータを一つコピーして data_dir を作成
    samples = sorted(glob.glob(f"{Path(__file__).parent}/../src/togura/samples/*"))
    assert samples, "samples フォルダが空です"
    sample_dir = samples[0]
    data_dir = tmp_path / "data"
    dst_sample = data_dir / Path(sample_dir).name
    shutil.copytree(sample_dir, dst_sample)

    output_dir = tmp_path / "out"
    output_dir.mkdir()

    # 実行
    html.generate(str(data_dir), str(output_dir), DummyConf.base_url, per_page=100)

    # 出力ファイルの存在を確認
    assert (output_dir / "index.html").exists()
    assert (output_dir / "index1.html").exists()
    # 画像フォルダがコピーされていること
    assert (output_dir / "images").is_dir()

    # サンプルの登録ID（ディレクトリ名の先頭）を取り出して ro-crate-preview を確認
    entry_id = Path(sample_dir).name.split("_")[0]
    assert (output_dir / entry_id / "ro-crate-preview.html").exists()
