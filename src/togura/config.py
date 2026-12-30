import os
from pathlib import Path

from ruamel.yaml import YAML


def write_config(path: Path, values: dict) -> None:
    """設定ファイルを書き出す"""
    with open(path, "w", encoding="utf-8") as file:
        YAML().dump(values, file)


class Config:
    def __init__(self):
        file = f"{Path.cwd()}/config.yaml"
        yaml = YAML()
        if os.path.isfile(file):
            with open(file, encoding="utf-8") as f:
                self.entry = yaml.load(f)

    @property
    def organization(self):
        return self.entry["organization"]

    @property
    def site_name(self):
        return self.entry["site_name"]

    @property
    def base_url(self):
        return self.entry["base_url"]

    @property
    def email(self):
        return self.entry["email"]

    @property
    def jalc_site_id(self):
        return self.entry["jalc_site_id"]

    @property
    def openalex_api_key(self):
        return self.entry.get("openalex_api_key", "")

    @property
    def cinii_api_key(self):
        """CiNii ResearchのAPIキー（appid）。設定されていなければ空文字列"""
        entry = getattr(self, "entry", None) or {}
        return entry.get("cinii_api_key") or ""

    @property
    def mirador_url(self):
        """IIIFビューア（Mirador）のJavaScriptのURL。設定されていなければ空文字列"""
        entry = getattr(self, "entry", None) or {}
        return entry.get("mirador_url") or ""

    @property
    def publish_destination(self):
        """publish コマンドのアップロード先（rcloneの形式）。設定されていなければ空文字列"""
        entry = getattr(self, "entry", None) or {}
        return entry.get("publish_destination") or ""
