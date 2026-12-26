"""外部のWebAPIから書誌情報を取得する処理で、共通に使用する値と関数"""

import re

# 外部のWebAPIへのリクエストのタイムアウト（秒）
REQUEST_TIMEOUT = 30


def doi_url(doi):
    """DOIを https://doi.org/ で始まるURLにする。DOIの大文字・小文字は変更しない"""
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi.strip(), flags=re.IGNORECASE)
    return f"https://doi.org/{doi}"


def normalize_doi_url(doi):
    """DOIを https://doi.org/ で始まる小文字のURLにする（DOIは大文字・小文字を区別しない）"""
    return doi_url(doi).lower()
