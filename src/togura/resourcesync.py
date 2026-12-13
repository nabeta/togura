import datetime
import os
from pathlib import Path
from urllib.parse import urljoin

from resync import CapabilityList, ChangeList, Resource, ResourceList, SourceDescription

# 公開用のフォルダのうち、資料のフォルダではないもの
NON_ENTRY_DIRS = {".keep", ".well-known", "images"}


def generate(output_dir, trash_dir, base_url, data_dir=None, date_from=None):
    """ResourceSyncのXMLファイルを出力する

    data_dir は資料のメタデータを保存しているフォルダ（work）で、変更リストの作成に使用する。
    date_from（datetime.datetime）を指定した場合、変更リストにはその日時以降の変更のみを含める
    """
    output_dir = Path(output_dir)
    trash_dir = Path(trash_dir)
    now = datetime.datetime.now(datetime.UTC)

    rsd = SourceDescription()
    caps = CapabilityList()
    rl = resource_list(output_dir, base_url)
    cl = change_list(data_dir, trash_dir, base_url, date_from, now)

    caps.add_capability(rl, urljoin(base_url, "resourcelist.xml"))
    caps.add_capability(cl, urljoin(base_url, "changelist.xml"))

    (output_dir / "capabilitylist.xml").write_text(caps.as_xml(), encoding="utf-8")
    (output_dir / "resourcelist.xml").write_text(rl.as_xml(), encoding="utf-8")
    (output_dir / "changelist.xml").write_text(cl.as_xml(), encoding="utf-8")

    rsd.add_capability_list(urljoin(base_url, "capabilitylist.xml"))
    (output_dir / ".well-known").mkdir(parents=True, exist_ok=True)
    (output_dir / ".well-known" / "resourcesync").write_text(
        rsd.as_xml(), encoding="utf-8"
    )


def mtime(path):
    """ファイルの更新日時（UTC）"""
    return datetime.datetime.fromtimestamp(os.path.getmtime(path), datetime.UTC)


def entry_url(base_url, entry_id):
    """資料のJPCOARスキーマのXMLファイルのURL"""
    return urljoin(base_url, f"{entry_id}/jpcoar20.xml")


def resource_list(output_dir, base_url):
    """公開用のフォルダの資料のJPCOARスキーマのXMLファイルの一覧（リソースリスト）"""
    rl = ResourceList()
    for entry_dir in sorted(output_dir.iterdir()):
        if not entry_dir.is_dir() or entry_dir.name in NON_ENTRY_DIRS:
            continue
        rl.add(
            Resource(
                entry_url(base_url, entry_dir.name),
                lastmod=mtime(entry_dir / "jpcoar20.xml").isoformat(),
            )
        )
    return rl


def change_list(data_dir, trash_dir, base_url, date_from, now):
    """資料の変更の一覧（変更リスト）

    - work フォルダの資料: jpcoar20.yaml の更新日時を変更日時とし、updated とする。
      date_from を指定した場合は、jpcoar20.yaml の更新日時がその日時以降の資料のみを含める
    - trash フォルダの資料: jpcoar20.yaml の更新日時を変更日時とし、deleted とする。
      date_from に関わらず、すべて含める

    公開用のJPCOARスキーマのXMLファイルは generate のたびに作成し直すため、
    メタデータのYAMLファイルの更新日時を使用する
    """
    updates = []
    if data_dir is not None:
        updates = entry_changes(Path(data_dir), base_url, "updated")
        if date_from is not None:
            updates = [change for change in updates if change[0] >= date_from]
    changes = updates + entry_changes(trash_dir, base_url, "deleted")

    cl = ChangeList()
    # 変更リストの対象期間。開始日時は、指定した開始日時と最も古い変更の日時のうち古いほう
    md_from = min(
        [t for t, _, _ in changes] + ([date_from] if date_from else []),
        default=now,
    )
    cl.md_from = md_from.isoformat()
    cl.md_until = now.isoformat()
    # 変更は日時の古い順に並べる
    for changed_at, uri, change in sorted(changes):
        cl.add(Resource(uri, lastmod=changed_at.isoformat(), change=change))
    return cl


def entry_changes(entries_dir, base_url, change):
    """資料のフォルダごとの (変更日時, URL, 変更の種類) の一覧"""
    if not entries_dir.is_dir():
        return []
    changes = []
    for entry_dir in sorted(entries_dir.iterdir()):
        yaml_path = entry_dir / "jpcoar20.yaml"
        if entry_dir.name.startswith(".") or not yaml_path.is_file():
            continue
        entry_id = entry_dir.name.split("_")[0]
        changes.append((mtime(yaml_path), entry_url(base_url, entry_id), change))
    return changes
