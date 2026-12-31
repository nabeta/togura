"""エンバーゴ期間の終了の判定と、アクセス権の更新"""

import calendar
import re
from datetime import date, datetime

from ruamel.yaml import YAML, YAMLError

EMBARGOED_ACCESS = "embargoed access"
RESTRICTED_ACCESS = "restricted access"
OPEN_ACCESS = "open access"


class DateFormatError(ValueError):
    """メタデータの date の書式が正しくない場合のエラー"""


class AccessRightsUpdateError(ValueError):
    """メタデータのファイルの access_rights を書き換えられない場合のエラー"""


def parse_w3cdtf(value) -> date | None:
    """W3CDTF形式の日付を date に変換する。変換できなければ None を返す

    年のみ（YYYY）、年月のみ（YYYY-MM）の場合は、その期間の最終日とする
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    try:
        if re.fullmatch(r"[0-9]{4}", text):
            return date(int(text), 12, 31)
        if match := re.fullmatch(r"([0-9]{4})-([0-9]{2})", text):
            year, month = int(match[1]), int(match[2])
            return date(year, month, calendar.monthrange(year, month)[1])
        # 時刻があれば日付の部分のみを使用する
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def available_dates(entry: dict) -> list:
    """利用可能日（date_type が Available の日付）の、YAMLに記述された値の一覧を返す"""
    dates = entry.get("date") or []
    if not isinstance(dates, list) or not all(isinstance(d, dict) for d in dates):
        raise DateFormatError("date の書式が正しくありません")
    return [d.get("date") for d in dates if d.get("date_type") == "Available"]


def expired_date(values: list, today: date):
    """エンバーゴ期間が終了していれば、最も遅い利用可能日の、YAMLに記述された値を返す

    利用可能日が複数ある場合は、最も遅い日を過ぎていれば終了とする。
    日付に変換できない値は無視する。終了していなければ None を返す
    """
    parsed = [(end, value) for value in values if (end := parse_w3cdtf(value))]
    if not parsed:
        return None
    end, value = max(parsed, key=lambda item: item[0])
    return value if end <= today else None


def is_under_embargo(entry: dict, today: date | None = None) -> bool:
    """資料がエンバーゴ期間中で、資料のファイルを公開できないか

    access_rights が embargoed access で、利用可能日を過ぎていない資料をエンバーゴ期間中とする。
    意図せず公開しないよう、利用可能日がない場合と、日付として読み込めない場合も期間中とする。
    restricted access の資料は、利用可能日にかかわらず、常に期間中とする
    """
    if entry.get("access_rights") == RESTRICTED_ACCESS:
        return True
    if entry.get("access_rights") != EMBARGOED_ACCESS:
        return False
    return expired_date(available_dates(entry), today or date.today()) is None


def open_access_text(text: str) -> str:
    """jpcoar20.yaml の内容のうち、access_rights の値のみを open access に置き換える

    YAMLとして出力し直すと改行や字下げが変わるため、値の部分の文字列だけを置き換える
    """
    yaml = YAML()
    expected = {**yaml.load(text), "access_rights": OPEN_ACCESS}
    for key, value in yaml.compose(text).value:
        if key.value == "access_rights":
            start, end = value.start_mark.index, value.end_mark.index
            replaced = text[start:end].replace(EMBARGOED_ACCESS, OPEN_ACCESS)
            new_text = text[:start] + replaced + text[end:]
            # アンカーで参照されている場合など、ほかの項目に影響する場合は書き換えない
            try:
                if yaml.load(new_text) == expected:
                    return new_text
            except YAMLError:
                pass
    raise AccessRightsUpdateError("access_rights を書き換えられませんでした")
