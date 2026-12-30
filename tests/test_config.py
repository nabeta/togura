from togura.config import Config


def test_mirador_url(tmp_path, monkeypatch):
    """mirador_url が設定されていれば、その値を使用する"""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text(
        "mirador_url: https://cdn.example.jp/mirador.min.js\n", encoding="utf-8"
    )
    assert Config().mirador_url == "https://cdn.example.jp/mirador.min.js"


def test_mirador_url_blank(tmp_path, monkeypatch):
    """mirador_url が未設定・空欄・設定ファイルなしの場合は、空文字列"""
    monkeypatch.chdir(tmp_path)
    assert Config().mirador_url == ""
    (tmp_path / "config.yaml").write_text("site_name: テスト\n", encoding="utf-8")
    assert Config().mirador_url == ""
    (tmp_path / "config.yaml").write_text("mirador_url:\n", encoding="utf-8")
    assert Config().mirador_url == ""


def test_publish_destination(tmp_path, monkeypatch):
    """publish_destination が設定されていれば、その値を使用する"""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text(
        "publish_destination: myserver:/var/www/html\n", encoding="utf-8"
    )
    assert Config().publish_destination == "myserver:/var/www/html"


def test_publish_destination_blank(tmp_path, monkeypatch):
    """publish_destination が未設定・空欄・設定ファイルなしの場合は、空文字列"""
    monkeypatch.chdir(tmp_path)
    assert Config().publish_destination == ""
    (tmp_path / "config.yaml").write_text("site_name: テスト\n", encoding="utf-8")
    assert Config().publish_destination == ""
    (tmp_path / "config.yaml").write_text("publish_destination:\n", encoding="utf-8")
    assert Config().publish_destination == ""
