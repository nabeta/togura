"""researchmapの業績の取得"""

from logging import INFO, getLogger
from urllib.parse import urlparse

import requests

from togura.webapi import REQUEST_TIMEOUT, normalize_doi_url

logger = getLogger(__name__)
logger.setLevel(INFO)


def researchmap_works(researchmap_url):
    """researchmapのWebAPIから、著者の論文のDOI・CiNii ResearchのURLの一覧を取得する"""
    try:
        response = requests.get(
            f"https://api.researchmap.jp{urlparse(researchmap_url).path}",
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        graphs = response.json()["@graph"]
    except (requests.RequestException, ValueError, KeyError):
        logger.error(f"{researchmap_url}の業績を取得できませんでした")
        return []

    work_ids = []
    for graph in graphs:
        if graph.get("@type") != "published_papers":
            continue
        for paper in graph.get("items", []):
            identifiers = paper.get("identifiers", {})
            if identifiers.get("doi"):
                work_ids.append(normalize_doi_url(identifiers["doi"][0]))
            elif identifiers.get("cinii_na_id"):
                work_ids.append(
                    f"https://ci.nii.ac.jp/naid/{identifiers['cinii_na_id'][0]}"
                )

    return work_ids
