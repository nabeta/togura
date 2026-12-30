import hashlib
import json
import math
import os
import re
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass
from logging import INFO, getLogger
from pathlib import Path
from urllib.parse import urlparse

import httpx2
from lxml import etree
from oaipmh_scythe import Scythe
from oaipmh_scythe.config import HTTPConfig, RetryConfig
from oaipmh_scythe.exceptions import OAIPMHException
from oaipmh_scythe.models import Set
from ruamel.yaml import YAML

from togura import collection, fixity

logger = getLogger(__name__)
logger.setLevel(INFO)

# OAI-PMHのリクエストのタイムアウト（秒）の初期値。接続まで、およびデータの受信の間隔の上限
OAI_TIMEOUT = 120
# OAI-PMHのリクエストを再試行するまでの待ち時間（秒）。サーバのエラーで Retry-After ヘッダがない場合の
# 待ち時間で、タイムアウトなど通信の失敗の場合の待ち時間の上限にもなる
OAI_RETRY_WAIT = 10
# ファイルのダウンロードのタイムアウト（秒）。接続まで、およびデータの受信の間隔の上限
DOWNLOAD_TIMEOUT = httpx2.Timeout(60, connect=10)
# ファイルをダウンロードする際に、一度に読み込む大きさ（バイト）
DOWNLOAD_CHUNK_SIZE = 1024 * 1024
# 資料のフォルダに保存しないファイル名（メタデータのファイルを上書きしないため）
RESERVED_FILENAMES = {"jpcoar20.yaml"}
# ダウンロードしたファイルのURL・ETag・チェックサムを、資料のフォルダに記録する隠しファイル
DOWNLOAD_STATE_FILENAME = ".togura-download.json"
# フォルダやファイルの名前に使用しない文字（フォルダの区切り、Windowsで使用できない文字、制御文字）
UNSAFE_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
# OAI-PMHのリクエストやファイルのダウンロードに失敗した場合に再試行する回数の初期値
DOWNLOAD_RETRIES = 3
# 再試行までの待ち時間（秒）。1回目は2秒、2回目は4秒、3回目は8秒と倍にする
DOWNLOAD_RETRY_BACKOFF = 2
# 再試行までの待ち時間の上限（秒）。Retry-After ヘッダの値もこの時間までとする
DOWNLOAD_RETRY_MAX_WAIT = 60
# 一時的な問題を表し、再試行するHTTPのステータスコード
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}
# クリエイティブ・コモンズ・ライセンス、CC0、パブリックドメインマークのURL
CC_LICENSE_URL = re.compile(
    r"https?://(?:www\.)?creativecommons\.org/(?:licenses/[a-z]|publicdomain/[a-z])",
    re.IGNORECASE,
)


@dataclass
class DownloadProblem:
    """ダウンロードできなかったファイル

    error が True の場合は、再試行しても通信の失敗やファイルの大きさの不一致、
    サーバのエラー（HTTPのステータスコード 429・5xx）が続き、ファイルが正しく保存できなかったもの。
    False の場合は、それ以外の200以外のステータスコードや、ログイン画面などへの転送でスキップしたもの
    （アクセスが制限されたファイルなど）
    """

    url: str
    dir_name: str
    reason: str
    error: bool


class DownloadError(Exception):
    """ファイルが正しくダウンロードできなかった

    retryable: 通信の失敗など、再試行すれば成功する可能性があるか
    retry_after: 移行元のサーバが Retry-After ヘッダで指定した、再試行までの待ち時間（秒）
    """

    def __init__(
        self, message: str, retryable: bool = True, retry_after: float | None = None
    ):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after


class HarvestError(Exception):
    """OAI-PMHで資料の一覧を取得できなかった

    timed_out: タイムアウトによる失敗か
    """

    def __init__(self, message: str, timed_out: bool = False):
        super().__init__(message)
        self.timed_out = timed_out


class DownloadSkipped(Exception):
    """HTTPのステータスコードが200以外、またはログイン画面などに転送されたため、ファイルをダウンロードしなかった"""


def download_filename(url: str) -> str:
    """URLのパスの最後の部分を、保存するファイル名とする

    Windowsではバックスラッシュもフォルダの区切りになり、資料のフォルダの外に保存されてしまうため、
    ファイル名に使用できない文字は _ に置き換える。
    空の名前、"." で始まる名前（隠しファイル・".."）、メタデータのファイル名は使用できない
    """
    filename = UNSAFE_NAME_CHARS.sub("_", urlparse(url).path.split("/")[-1])
    if not filename or filename.startswith(".") or filename in RESERVED_FILENAMES:
        raise DownloadError(
            f"URLから保存するファイル名 {filename!r} を決められません", retryable=False
        )
    return filename


def is_redirected_to_page(response, filename: str) -> bool:
    """リダイレクト先が、ファイルではなくログイン画面などのHTMLのページか

    アクセスが制限されたファイルの場合、ログイン画面に転送してステータスコード 200 を返すサーバがあるため、
    HTMLではないファイルがHTMLのページに転送された場合は、ファイルとして扱わない
    """
    if not response.history or filename.lower().endswith((".html", ".htm", ".xhtml")):
        return False
    content_type = response.headers.get("Content-Type", "").split(";")[0]
    return content_type.strip().lower() in {"text/html", "application/xhtml+xml"}


def download_client() -> httpx2.Client:
    """ファイルのダウンロードに使用するHTTPクライアント"""
    return httpx2.Client(follow_redirects=True, timeout=DOWNLOAD_TIMEOUT)


def read_download_state(dir_name: str) -> dict[str, dict]:
    """資料のフォルダのダウンロードの記録（ファイル名と、url・etag・sha256 の辞書）を読み込む

    記録がない場合や読み込めない場合は空の辞書を返し、ファイルをすべてダウンロードし直す
    """
    path = os.path.join(dir_name, DOWNLOAD_STATE_FILENAME)
    try:
        with open(path, encoding="utf-8") as file:
            state = json.load(file)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        logger.warning(f"ダウンロードの記録 {path} を読み込めませんでした（{e}）")
        return {}
    if not isinstance(state, dict):
        logger.warning(f"ダウンロードの記録 {path} の書式が正しくありません")
        return {}
    return {name: entry for name, entry in state.items() if isinstance(entry, dict)}


def update_download_state(dir_name: str, filename: str, entry: dict | None) -> None:
    """ファイルのダウンロードの記録を書き換える。entry が None の場合は記録を削除する"""
    state = read_download_state(dir_name)
    if state.get(filename) == entry:
        return
    if entry is None:
        del state[filename]
    else:
        state[filename] = entry
    path = os.path.join(dir_name, DOWNLOAD_STATE_FILENAME)
    # 書き込みの途中で終了しても記録が壊れないよう、別のファイルに書き込んでから置き換える
    with open(f"{path}.part", "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False, indent=2)
    os.replace(f"{path}.part", path)


def is_usable_etag(etag) -> bool:
    """If-None-Match ヘッダでそのまま送信できるETagか"""
    return (
        isinstance(etag, str) and etag != "" and etag.isascii() and etag.isprintable()
    )


def saved_etag(dir_name: str, filename: str, url: str) -> str | None:
    """保存済みのファイルのETag

    同じURLからダウンロードした記録があり、ファイルがその後変更・削除されていない場合のみ返す
    """
    entry = read_download_state(dir_name).get(filename)
    if entry is None or entry.get("url") != url:
        return None
    etag = entry.get("etag")
    path = os.path.join(dir_name, filename)
    if not is_usable_etag(etag) or not os.path.isfile(path):
        return None
    return etag if fixity.sha256_of(path) == entry.get("sha256") else None


def download_file(
    client: httpx2.Client, url: str, dir_name: str, *, force: bool = False
) -> str:
    """ファイルをダウンロードし、資料のフォルダに保存したファイルのパスを返す

    途中で失敗したファイルが残らないよう、同じフォルダの隠しファイル（.<ファイル名>.<ランダムな文字列>.part）に
    保存し、受信したデータの大きさが Content-Length と一致した場合のみ、本来のファイル名に変更する。
    失敗した場合、同じ名前の保存済みのファイルは変更しない。
    リダイレクトされた場合は転送先からダウンロードし、ファイル名には転送元のURL（url）のものを使用する。
    接続を再利用する（keep-alive）ため、複数のファイルで同じ client を使用する。
    保存済みのファイルのETagを If-None-Match ヘッダで送信し、移行元のファイルが変更されていなければ
    （HTTPのステータスコード 304）、保存済みのファイルをそのまま使用する。force が True の場合は送信しない
    """
    # ほかのファイルのダウンロードで受け取ったCookieを送信しない。
    # リダイレクトの途中で受け取ったCookieは、同じファイルのダウンロードの中では使用される
    client.cookies.clear()
    filename = download_filename(url)
    path = os.path.join(dir_name, filename)
    etag = None if force else saved_etag(dir_name, filename, url)
    headers = {} if etag is None else {"If-None-Match": etag}
    try:
        response = client.send(
            client.build_request("GET", url, headers=headers), stream=True
        )
    except httpx2.InvalidURL as e:
        raise DownloadError(f"URLが正しくありません（{e}）", retryable=False) from e
    except httpx2.TooManyRedirects as e:
        raise DownloadError(
            f"リダイレクトの回数が多すぎます（{e}）", retryable=False
        ) from e
    except httpx2.HTTPError as e:
        # タイムアウトなど、メッセージが空の例外がある
        raise DownloadError(
            f"接続に失敗しました（{str(e) or type(e).__name__}）"
        ) from e

    with closing(response):
        if response.status_code in RETRY_STATUS_CODES:
            raise DownloadError(
                f"HTTPのステータスコードが {response.status_code} です",
                retry_after=retry_after_seconds(response),
            )
        if etag is not None and response.status_code == httpx2.codes.NOT_MODIFIED:
            logger.info(f"not modified {url}")
            return path
        if response.status_code != httpx2.codes.OK:
            raise DownloadSkipped(
                f"HTTPのステータスコードが {response.status_code} です"
            )
        if is_redirected_to_page(response, filename):
            raise DownloadSkipped(
                "ファイルではなく、ログイン画面などのHTMLのページに転送されました"
            )

        fd, part_path = tempfile.mkstemp(
            dir=dir_name, prefix=f".{filename}.", suffix=".part"
        )
        try:
            with open(fd, "wb") as file:
                received = 0
                digest = hashlib.sha256()
                for chunk in response.iter_bytes(chunk_size=DOWNLOAD_CHUNK_SIZE):
                    file.write(chunk)
                    digest.update(chunk)
                    received += len(chunk)
                file.flush()
                os.fsync(file.fileno())
            check_content_length(response, received)
            # mkstemp は所有者のみ読み書きできるファイルを作成するため、
            # 通常の open() で作成した場合と同じアクセス権に戻す
            os.chmod(part_path, 0o666 & ~current_umask())
            # 途中で終了した場合に、古い記録と新しいファイルの組み合わせが残らないよう、先に記録を削除する
            update_download_state(dir_name, filename, None)
            os.replace(part_path, path)
        except httpx2.HTTPError as e:
            os.remove(part_path)
            raise DownloadError(
                f"受信中に失敗しました（{str(e) or type(e).__name__}）"
            ) from e
        except BaseException:
            os.remove(part_path)
            raise

        new_etag = response.headers.get("ETag")
        if is_usable_etag(new_etag):
            update_download_state(
                dir_name,
                filename,
                {"url": url, "etag": new_etag, "sha256": digest.hexdigest()},
            )
    logger.info(f"downloaded {url}")
    return path


def retry_after_seconds(response) -> float | None:
    """Retry-After ヘッダの待ち時間（秒）。秒数で指定されていない場合（日時など）は None"""
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


def download_file_with_retry(
    client: httpx2.Client,
    url: str,
    dir_name: str,
    retries: int = DOWNLOAD_RETRIES,
    sleep=None,
    *,
    force: bool = False,
) -> str:
    """ファイルをダウンロードし、一時的な問題で失敗した場合は retries 回まで再試行する

    通信の失敗・受信したデータの大きさの不一致・HTTPのステータスコード 429・5xx の場合に再試行する。
    再試行までの待ち時間は、Retry-After ヘッダがあればその秒数、なければ2秒・4秒・8秒…と倍にする
    （いずれも DOWNLOAD_RETRY_MAX_WAIT 秒まで）
    """
    if sleep is None:
        sleep = time.sleep
    attempts = retries + 1
    for attempt in range(1, attempts + 1):
        try:
            return download_file(client, url, dir_name, force=force)
        except DownloadError as e:
            if not e.retryable or attempt == attempts:
                if attempt > 1:
                    raise DownloadError(
                        f"{e}（{attempt}回試行しました）", retryable=False
                    ) from e
                raise
            wait = e.retry_after
            if wait is None:
                wait = DOWNLOAD_RETRY_BACKOFF * 2 ** (attempt - 1)
            wait = min(wait, DOWNLOAD_RETRY_MAX_WAIT)
            logger.warning(
                f"{url} のダウンロードに失敗しました（{e}）。{wait:g}秒後に再試行します（{attempt}/{retries}）"
            )
            sleep(wait)
    raise AssertionError("unreachable")


def current_umask() -> int:
    """現在のプロセスのumask（取得するには一度設定する必要があるため、同じ値を設定し直す）"""
    umask = os.umask(0)
    os.umask(umask)
    return umask


def check_content_length(response, received: int) -> None:
    """受信したデータの大きさが、レスポンスの Content-Length と一致することを確認する

    Content-Encoding（gzip など）で圧縮されている場合、Content-Length は圧縮後の大きさで、
    受信したデータ（展開後）の大きさと比べられないため、確認しない
    """
    content_length = response.headers.get("Content-Length")
    encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
    if content_length is None or encoding != "identity":
        return
    try:
        expected = int(content_length)
    except ValueError:
        return
    if received != expected:
        raise DownloadError(
            f"受信したデータの大きさ（{received}バイト）が、Content-Length（{expected}バイト）と一致しません"
        )


def is_cc_licensed(rights: list[dict] | None) -> bool:
    """権利情報（rights）に、クリエイティブ・コモンズ・ライセンスまたはパブリックドメインのURLが含まれるか

    dc:rights の rdf:resource 属性（rights_uri）のみを確認し、権利情報の文章の中に
    記述されたURLやライセンス名は対象としない
    """
    return any(
        CC_LICENSE_URL.match(right.get("rights_uri", "").strip())
        for right in rights or []
    )


def dir_identifier(identifier: str) -> str:
    """資料のフォルダ名に使用するため、移行元の識別子の使用できない文字を - に置き換える

    識別子に / や .. が含まれていても、資料のフォルダを export_dir の直下に作成するため。
    _ は登録番号の区切りになるため、置き換えには使用しない。先頭の . と _ は、隠しフォルダや
    コレクションのフォルダにならないように取り除く
    """
    name = UNSAFE_NAME_CHARS.sub("-", identifier)
    return name.lstrip("-._ ") or "unknown"


def record_set_specs(record, ns: dict[str, str]) -> list[str]:
    """資料が属するセット（OAI-PMHのヘッダの setSpec）の一覧

    空の値と重複、およびほかの setSpec の上位の階層（"a:b" に対する "a"）は除く
    """
    values = [
        (element.text or "").strip()
        for element in record.xml.findall("./root:header/root:setSpec", ns)
    ]
    specs = [spec for spec in dict.fromkeys(values) if spec.strip(":")]
    return [
        spec
        for spec in specs
        if not any(other.startswith(f"{spec}:") for other in specs)
    ]


def collection_path(set_spec: str) -> Path:
    """setSpec に対応するコレクションのフォルダの、export_dir からの相対パス

    setSpec の : は階層の区切りのため、"a:b" は _a/_b とする
    """
    # Windowsではフォルダ名の末尾の . と空白が無視されるため、取り除く
    return Path(
        *(
            collection.COLLECTION_PREFIX + dir_identifier(part).rstrip(". ")
            for part in set_spec.split(":")
            if part
        )
    )


def create_collection(export_path: Path, set_spec: str, names: dict[str, str]) -> Path:
    """setSpec に対応するコレクションのフォルダを上位の階層も含めて作成し、そのパスを返す

    セットの名前（names）がある場合は、コレクションのタイトルとして collection.yaml に保存する。
    編集した内容を失わないよう、すでにある collection.yaml は変更しない
    """
    path = export_path / collection_path(set_spec)
    path.mkdir(parents=True, exist_ok=True)
    parts = set_spec.split(":")
    for depth in range(1, len(parts) + 1):
        spec = ":".join(parts[:depth])
        name = names.get(spec)
        file = export_path / collection_path(spec) / collection.COLLECTION_FILENAME
        if not name or file.exists():
            continue
        # ListSets の応答には言語の情報がないため、ASCIIの文字のみの場合は英語とみなす
        lang = "en" if name.isascii() else "ja"
        with open(file, "w", encoding="utf-8") as f:
            YAML().dump({"title": {lang: name}}, f)
    return path


def select_entry_dir(
    export_path: Path, name: str, parents: list[Path], existing: list[Path]
) -> Path:
    """資料を保存するフォルダを決める。以前に保存したフォルダがあれば、必要に応じて移動する

    name は資料のフォルダ名、parents は保存先の候補のフォルダ（資料が属するコレクション。なければ空）、
    existing は export_dir の中にある同じ名前の資料のフォルダ
    """
    for path in existing:
        # 資料が属する別のコレクションに手動で移動した場合も、そのフォルダを使用する
        if not parents or path.parent in parents:
            return path
    target = (parents[0] if parents else export_path) / name
    if existing:
        # ダウンロード済みのファイルを再利用するため、フォルダごと移動する
        existing[0].rename(target)
        logger.info(f"moved {existing[0]} to {target}")
    return target


def oai_client(base_url: str, timeout: float, retries: int) -> Scythe:
    """OAI-PMHのクライアント。通信の失敗と一時的なサーバのエラーでは、retries 回まで再試行する"""
    return Scythe(
        base_url,
        http_config=HTTPConfig(timeout=timeout),
        retry_config=RetryConfig(
            max_retries=retries,
            retry_status_codes=RETRY_STATUS_CODES,
            default_retry_after=OAI_RETRY_WAIT,
            retry_on_transport_error=True,
            initial_backoff=DOWNLOAD_RETRY_BACKOFF,
        ),
    )


def harvest_set_names(base_url: str, timeout: float, retries: int) -> dict[str, str]:
    """OAI-PMHの ListSets で取得した、setSpec とセットの名前（setName）の辞書を返す

    名前はコレクションのタイトルにのみ使用するため、取得できない場合は警告を表示して移行を続ける
    """
    names: dict[str, str] = {}
    try:
        for item in oai_client(base_url, timeout, retries).list_sets():
            if not isinstance(item, Set):
                continue
            name = " ".join((item.setName or "").split())
            if item.setSpec and name:
                names[item.setSpec.strip()] = name
    except (OAIPMHException, httpx2.HTTPError, ValueError, etree.LxmlError) as e:
        logger.warning(
            f"移行元のリポジトリからセットの名前を取得できませんでした（{str(e) or type(e).__name__}）。"
            "名前を取得できなかったコレクションには、タイトルを設定しません"
        )
    return names


def harvest_records(base_url: str, timeout: float, retries: int, **query):
    """OAI-PMHの ListRecords で取得した資料を順に返す

    タイムアウトなどの通信の失敗と、HTTPのステータスコード 429・5xx の場合は、リクエストごとに
    retries 回まで再試行する。それでも取得できなければ HarvestError を発生させる
    """
    scythe = oai_client(base_url, timeout, retries)
    try:
        yield from scythe.list_records(**query)
    except httpx2.TimeoutException as e:
        raise HarvestError(
            f"移行元のサーバから{timeout:g}秒以内に応答がありませんでした",
            timed_out=True,
        ) from e
    # Retry-After ヘッダが秒数でない場合（日時など）、Scythe は ValueError を発生させる
    except (httpx2.HTTPError, ValueError) as e:
        raise HarvestError(str(e) or type(e).__name__) from e


def migrate(
    base_url,
    metadata_prefix,
    date_from,
    date_until,
    export_dir,
    metadata_only,
    retries: int = DOWNLOAD_RETRIES,
    cc_only: bool = False,
    timeout: float = OAI_TIMEOUT,
    force_download: bool = False,
) -> list[DownloadProblem]:
    """移行元のOAI-PMHから資料のメタデータとファイルを取得し、export_dir に保存する

    OAI-PMHのリクエストやファイルのダウンロードに一時的な問題で失敗した場合は、retries 回まで再試行する。
    timeout はOAI-PMHのリクエストのタイムアウト（秒）。資料の一覧を取得できなければ HarvestError を発生させる。
    cc_only が True の場合、クリエイティブ・コモンズ・ライセンスまたは
    パブリックドメインの資料のみを移行し、それ以外の資料はメタデータも保存しない。
    資料は、属するセット（setSpec）のコレクションのフォルダに保存する。複数のセットに属する場合は、登録番号が
    重複しないように最初のセットにのみ保存する。セットに属さない資料は export_dir の直下に保存する。
    移行元で変更されていない保存済みのファイルは、force_download が True の場合を除いてダウンロードしない。
    ダウンロードできなかったファイルの一覧を返す
    """
    problems: list[DownloadProblem] = []
    client = download_client()
    records = harvest_records(
        base_url,
        timeout,
        retries,
        metadata_prefix=metadata_prefix,
        from_=date_from,
        until=date_until,
        ignore_deleted=True,
    )

    if metadata_prefix == "jpcoar_1.0":
        jpcoar_ns = "https://github.com/JPCOAR/schema/blob/master/1.0/"
    else:
        jpcoar_ns = "https://github.com/JPCOAR/schema/blob/master/2.0/"

    ns = {
        "root": "http://www.openarchives.org/OAI/2.0/",
        "jpcoar": jpcoar_ns,
        "dc": "http://purl.org/dc/elements/1.1/",
        "dcterms": "http://purl.org/dc/terms/",
        "datacite": "https://schema.datacite.org/meta/kernel-4/",
        "oaire": "http://namespace.openaire.eu/schema/oaire/",
        "dcndl": "http://ndl.go.jp/dcndl/terms/",
        "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
        "xsi": "http://www.w3.org/2001/XMLSchema-instance",
    }

    yaml = YAML()

    export_path = Path(export_dir)
    # 以前に保存した資料のフォルダ。フォルダ名ごとの一覧
    existing_dirs: dict[str, list[Path]] = {}
    if export_path.is_dir():
        for path in collection.entry_dirs(export_path):
            existing_dirs.setdefault(path.name, []).append(path)
    # セットの名前。setSpec のある資料が見つかったときに取得する
    set_names: dict[str, str] | None = None

    for record in records:
        identifier = record.xml.find(".//root:identifier", ns).text.split(":")[-1]

        # 要素の値の前後の空白・改行を削除
        for element in record.xml.iter():
            if isinstance(element.tag, str) and element.text is not None:
                element.text = element.text.strip()

        # 1 タイトル
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/1
        titles = []
        for title in record.xml.findall(".//jpcoar:jpcoar/dc:title", ns):
            d = {"title": title.text}
            lang = title.get("{http://www.w3.org/XML/1998/namespace}lang")
            if lang is not None:
                d["lang"] = lang
            titles.append(d)

        # 2 その他のタイトル
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/2
        alternatives = []
        for alternative in record.xml.findall(
            ".//jpcoar:jpcoar/dcterms:alternative", ns
        ):
            d = {"title": alternative.text}
            lang = alternative.get("{http://www.w3.org/XML/1998/namespace}lang")
            if lang is not None:
                d["lang"] = lang
            alternatives.append(d)

        # 3 作成者
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/3
        creators = add_creator(record, ns)

        # 4 寄与者
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/4
        contributors = add_contributor(record, ns)

        # 5 アクセス権
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/5
        access_rights = None
        if record.xml.find(".//jpcoar:jpcoar/dcterms:accessRights", ns) is not None:
            access_rights = record.xml.find(
                ".//jpcoar:jpcoar/dcterms:accessRights", ns
            ).text

        # 6 権利情報
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/6
        rights = None
        if record.xml.find(".//jpcoar:jpcoar/dc:rights", ns) is not None:
            rights = []
            for right in record.xml.findall(".//jpcoar:jpcoar/dc:rights", ns):
                d = {}
                if right.text is not None:
                    d["rights"] = right.text
                rights_url = right.get(
                    "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource"
                )
                if rights_url is not None:
                    d["rights_uri"] = rights_url
                lang = right.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                rights.append(d)

        if cc_only and not is_cc_licensed(rights):
            logger.info(
                f"{identifier} はクリエイティブ・コモンズ・ライセンスまたはパブリックドメインの資料ではないため、移行しません"
            )
            continue

        # 7 権利者情報
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/7
        rights_holders = None
        for rights_holder in record.xml.findall(
            ".//jpcoar:jpcoar/jpcoar:rightsHolder", ns
        ):
            # 権利者識別子
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/7-.1
            name_identifiers = []
            for name_identifier in rights_holder.findall("./jpcoar:nameIdentifier", ns):
                scheme = name_identifier.get("nameIdentifierScheme")
                if scheme == "e-Rad":
                    scheme = "e-Rad_Researcher"
                holder_identifier = (
                    name_identifier.get("nameIdentifierURI")
                    or (name_identifier.text or "").strip()
                )
                # 値のない識別子は出力しない
                if not holder_identifier:
                    continue
                name_identifiers.append(
                    {"identifier_scheme": scheme, "identifier": holder_identifier}
                )

            # 権利者名
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/7-.2
            rights_holder_names = []
            for rights_holder_name in rights_holder.findall(
                "./jpcoar:rightsHolderName", ns
            ):
                d = {"name": rights_holder_name.text}
                lang = rights_holder_name.get(
                    "{http://www.w3.org/XML/1998/namespace}lang"
                )
                if lang is not None:
                    d["lang"] = lang
                rights_holder_names.append(d)

            # 権利者識別子と権利者名はどちらも任意のため、ある項目のみ出力する
            d = {}
            if name_identifiers:
                d["name_identifier"] = name_identifiers
            if rights_holder_names:
                d["rights_holder_name"] = rights_holder_names
            if d:
                if rights_holders is None:
                    rights_holders = []
                rights_holders.append(d)

        # 8 主題
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/8
        subjects = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:subject", ns) is not None:
            subjects = []
            for subject in record.xml.findall(".//jpcoar:jpcoar/jpcoar:subject", ns):
                d = {"subject": subject.text}
                lang = subject.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                subject_scheme = subject.get("subjectScheme")
                if subject_scheme is not None:
                    d["subject_scheme"] = subject_scheme
                subject_uri = subject.get("subjectURI")
                if subject_uri is not None:
                    d["subject_uri"] = subject_uri
                subjects.append(d)

        # 9 内容記述
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/9
        descriptions = None
        if record.xml.find(".//jpcoar:jpcoar/datacite:description", ns) is not None:
            descriptions = []
            for description in record.xml.findall(
                ".//jpcoar:jpcoar/datacite:description", ns
            ):
                d = {"description": description.text}
                lang = description.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                description_type = description.get("descriptionType")
                if description_type is not None:
                    d["description_type"] = description_type
                descriptions.append(d)

        # 10 出版者
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/10
        publishers = None
        if record.xml.find(".//jpcoar:jpcoar/dc:publisher", ns) is not None:
            publishers = []
            for publisher in record.xml.findall(".//jpcoar:jpcoar/dc:publisher", ns):
                d = {"publisher": publisher.text}
                lang = publisher.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                publishers.append(d)

        # 11 出版者情報
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/11
        jpcoar_publishers = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:publisher", ns) is not None:
            jpcoar_publishers = []
            for jpcoar_publisher in record.xml.findall(
                ".//jpcoar:jpcoar/jpcoar:publisher", ns
            ):
                # 出版者名
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/11-.1
                publisher_names = []
                for publisher_name in jpcoar_publisher.findall(
                    "./jpcoar:publisherName", ns
                ):
                    d = {"publisher_name": publisher_name.text}
                    lang = publisher_name.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    publisher_names.append(d)

                # 出版者注記
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/11-.2
                publisher_descriptions = []
                for publisher_description in jpcoar_publisher.findall(
                    "./jpcoar:publisherDescription", ns
                ):
                    d = {"publisher_description": publisher_description.text}
                    lang = publisher_description.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    publisher_descriptions.append(d)

                # 出版地
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/11-.3
                publisher_locations = []
                for publisher_location in jpcoar_publisher.findall(
                    "./dcndl:location", ns
                ):
                    d = {"location": publisher_location.text}
                    lang = publisher_location.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    publisher_locations.append(d)

                # 出版地（国名コード）
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/11-.4
                publication_places = []
                for publication_place in jpcoar_publisher.findall(
                    "./dcndl:publicationPlace", ns
                ):
                    d = {"publication_place": publication_place.text}
                    lang = publication_place.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    publication_places.append(d)

                jpcoar_publishers.append(
                    {
                        "publisher_name": publisher_names,
                        "publisher_description": publisher_descriptions,
                        "location": publisher_locations,
                        "publication_place": publication_places,
                    }
                )

        # 12 日付
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/12
        dates = None
        if record.xml.find(".//jpcoar:jpcoar/datacite:date", ns) is not None:
            dates = []
            for date in record.xml.findall(".//jpcoar:jpcoar/datacite:date", ns):
                dates.append({"date": date.text, "date_type": date.get("dateType")})

        # 13 日付（リテラル）
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/13
        dcterms_dates = None
        if record.xml.find(".//jpcoar:jpcoar/dcterms:date", ns) is not None:
            dcterms_dates = []
            for dcterms_date in record.xml.findall(".//jpcoar:jpcoar/dcterms:date", ns):
                d = {"date": dcterms_date.text}
                lang = dcterms_date.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                dcterms_dates.append(d)

        # 14 言語
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/14
        languages = None
        if record.xml.find(".//jpcoar:jpcoar/dc:language", ns) is not None:
            languages = []
            for language in record.xml.findall(".//jpcoar:jpcoar/dc:language", ns):
                languages.append(language.text)

        # 15 資源タイプ
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/15
        resource_type = None
        if record.xml.find(".//jpcoar:jpcoar/dc:type", ns) is not None:
            resource_type = record.xml.find(".//jpcoar:jpcoar/dc:type", ns).text

        # 16 バージョン情報
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/16
        version = None
        if record.xml.find(".//jpcoar:jpcoar/datacite:version", ns) is not None:
            version = record.xml.find(".//jpcoar:jpcoar/datacite:version", ns).text

        # 17 出版タイプ
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/17
        text_version = None
        if record.xml.find(".//jpcoar:jpcoar/oaire:version", ns) is not None:
            text_version = record.xml.find(".//jpcoar:jpcoar/oaire:version", ns).text

        # 18 識別子
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/18
        identifiers = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:identifier", ns) is not None:
            identifiers = []
            for d in record.xml.findall(".//jpcoar:jpcoar/jpcoar:identifier", ns):
                identifiers.append(d.text)

        # 19 ID登録
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/19
        identifier_registration = None
        if (
            record.xml.find(".//jpcoar:jpcoar/jpcoar:identifierRegistration", ns)
            is not None
        ):
            registration = record.xml.find(
                ".//jpcoar:jpcoar/jpcoar:identifierRegistration", ns
            )
            identifier_registration = {
                "identifier": registration.text,
                "identifier_type": registration.get("identifierType"),
            }

        # 20 関連情報
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/20
        relations = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:relation", ns) is not None:
            relations = []
            for relation in record.xml.findall(".//jpcoar:jpcoar/jpcoar:relation", ns):
                d = {}
                if relation.get("relationType") is not None:
                    d["relation_type"] = relation.get("relationType")

                # 関連識別子
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/20-.1
                if relation.find("./jpcoar:relatedIdentifier", ns) is not None:
                    related_identifier = relation.find("./jpcoar:relatedIdentifier", ns)
                    d["related_identifier"] = {"identifier": related_identifier.text}
                    if related_identifier.get("identifierType") is not None:
                        d["related_identifier"]["identifier_type"] = (
                            related_identifier.get("identifierType")
                        )

                # 関連名称
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/20-.2
                related_titles = []
                for related_title in relation.findall("./jpcoar:relatedTitle", ns):
                    d_title = {"related_title": related_title.text}
                    lang = related_title.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d_title["lang"] = lang
                    related_titles.append(d_title)
                d["related_title"] = related_titles

                relations.append(d)

        # 21 時間的範囲
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/21
        temporals = None
        if record.xml.find(".//jpcoar:jpcoar/dcterms:temporal", ns) is not None:
            temporals = []
            for temporal in record.xml.findall(".//jpcoar:jpcoar/dcterms:temporal", ns):
                d = {"temporal": temporal.text}
                lang = temporal.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                temporals.append(d)

        # 22 位置情報
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/22
        geo_locations = None
        if record.xml.find(".//jpcoar:jpcoar/datacite:geoLocation", ns) is not None:
            geo_locations = []
            for geo_location in record.xml.findall(
                ".//jpcoar:jpcoar/datacite:geoLocation", ns
            ):
                d = {}
                # 位置情報（点）
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/22-.1
                if geo_location.find("./datacite:geoLocationPoint", ns) is not None:
                    d["geo_location_point"] = {
                        "point_longitude": to_coordinate(
                            geo_location.findtext(
                                "./datacite:geoLocationPoint/datacite:pointLongitude",
                                namespaces=ns,
                            )
                        ),
                        "point_latitude": to_coordinate(
                            geo_location.findtext(
                                "./datacite:geoLocationPoint/datacite:pointLatitude",
                                namespaces=ns,
                            )
                        ),
                    }

                # 位置情報（空間）
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/22-.2
                if geo_location.find("./datacite:geoLocationBox", ns) is not None:
                    d["geo_location_box"] = {
                        "west_bound_longitude": to_coordinate(
                            geo_location.findtext(
                                "./datacite:geoLocationBox/datacite:westBoundLongitude",
                                namespaces=ns,
                            )
                        ),
                        "east_bound_longitude": to_coordinate(
                            geo_location.findtext(
                                "./datacite:geoLocationBox/datacite:eastBoundLongitude",
                                namespaces=ns,
                            )
                        ),
                        "south_bound_latitude": to_coordinate(
                            geo_location.findtext(
                                "./datacite:geoLocationBox/datacite:southBoundLatitude",
                                namespaces=ns,
                            )
                        ),
                        "north_bound_latitude": to_coordinate(
                            geo_location.findtext(
                                "./datacite:geoLocationBox/datacite:northBoundLatitude",
                                namespaces=ns,
                            )
                        ),
                    }

                # 位置情報（自由記述）
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/22-.2
                geo_location_places = []
                for geo_location_place in geo_location.findall(
                    "./datacite:geoLocationPlace", ns
                ):
                    geo_location_places.append(geo_location_place.text)
                if len(geo_location_places) > 0:
                    d["geo_location_place"] = geo_location_places

                geo_locations.append(d)

        # 23 助成情報
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/23
        funding_references = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:fundingReference", ns) is not None:
            funding_references = []
            for funding_reference in record.xml.findall(
                ".//jpcoar:jpcoar/jpcoar:fundingReference", ns
            ):
                d = {}
                # 助成機関識別子
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/23-.1
                funder_identifier = funding_reference.find(
                    "./jpcoar:funderIdentifier", ns
                )
                if funder_identifier is None:
                    funder_identifier = funding_reference.find(
                        "./datacite:funderIdentifier", ns
                    )
                if funder_identifier is not None:
                    d["funder_identifier"] = {
                        "funder_identifier": funder_identifier.text,
                        "funder_identifier_type": funder_identifier.get(
                            "funderIdentifierType"
                        ),
                    }
                    if funder_identifier.get("funderIdentifierTypeURI"):
                        d["funder_identifier"]["funder_identifier_type_uri"] = (
                            funder_identifier.get("funderIdentifierTypeURI")
                        )

                # 助成機関名
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/23-.2
                funder_names = None
                if funding_reference.find("./jpcoar:funderName", ns) is not None:
                    funder_names = []
                    for funder_name in funding_reference.findall(
                        "./jpcoar:funderName", ns
                    ):
                        d_name = {"funder_name": funder_name.text}
                        lang = funder_name.get(
                            "{http://www.w3.org/XML/1998/namespace}lang"
                        )
                        if lang is not None:
                            d_name["lang"] = lang
                        funder_names.append(d_name)
                    d["funder_name"] = funder_names

                # プログラム情報識別子
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/23-.3
                funding_stream_identifier = funding_reference.find(
                    "./jpcoar:fundingStreamIdentifier", ns
                )
                if funding_stream_identifier is not None:
                    d["funding_stream_identifier"] = {
                        "funding_stream_identifier": funding_stream_identifier.text
                    }
                    if funding_stream_identifier.get("fundingStreamIdentifierType"):
                        d["funding_stream_identifier"][
                            "funding_stream_identifier_type"
                        ] = funding_stream_identifier.get("fundingStreamIdentifierType")
                    if funding_stream_identifier.get("fundingStreamIdentifierTypeURI"):
                        d["funding_stream_identifier"][
                            "funding_stream_identifier_type_uri"
                        ] = funding_stream_identifier.get(
                            "fundingStreamIdentifierTypeURI"
                        )

                # プログラム情報
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/23-.4
                funding_streams = None
                if funding_reference.find("./jpcoar:fundingStream", ns) is not None:
                    funding_streams = []
                    for funding_stream in funding_reference.findall(
                        "./jpcoar:fundingStream", ns
                    ):
                        d_stream = {"funding_stream": funding_stream.text}
                        lang = funding_stream.get(
                            "{http://www.w3.org/XML/1998/namespace}lang"
                        )
                        if lang is not None:
                            d_stream["lang"] = lang
                        funding_streams.append(d_stream)
                    d["funding_stream"] = funding_streams

                # 研究課題番号
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/23-.5
                # https://schema.irdb.nii.ac.jp/ja/schema/1.0.2/22-.3
                award_number = funding_reference.find("./jpcoar:awardNumber", ns)
                if award_number is None:
                    award_number = funding_reference.find("./datacite:awardNumber", ns)
                if award_number is not None:
                    d["award_number"] = {"award_number": award_number.text}
                    if award_number.get("awardURI"):
                        d["award_number"]["award_uri"] = award_number.get("awardURI")
                    if award_number.get("awardNumberType"):
                        d["award_number"]["award_number_type"] = award_number.get(
                            "awardNumberType"
                        )

                # 研究課題名
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/23-.6
                award_titles = []
                for award_title in funding_reference.findall("./jpcoar:awardTitle", ns):
                    d_title = {"award_title": award_title.text}
                    lang = award_title.get("{http://www.w3.org/XML/1998/namespace}lang")
                    if lang is not None:
                        d_title["lang"] = lang
                    award_titles.append(d_title)
                d["award_title"] = award_titles

                funding_references.append(d)

        # 24 収録物識別子
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/24
        source_identifiers = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:sourceIdentifier", ns) is not None:
            source_identifiers = []
            for source_identifier in record.xml.findall(
                ".//jpcoar:jpcoar/jpcoar:sourceIdentifier", ns
            ):
                source_identifiers.append(
                    {
                        "identifier": source_identifier.text,
                        "identifier_type": source_identifier.get("identifierType"),
                    }
                )

        # 25 収録物名
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/25
        source_titles = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:sourceTitle", ns) is not None:
            source_titles = []
            for source_title in record.xml.findall(
                ".//jpcoar:jpcoar/jpcoar:sourceTitle", ns
            ):
                d = {"source_title": source_title.text}
                lang = source_title.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                source_titles.append(d)

        # 26 巻
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/26
        volume = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:volume", ns) is not None:
            volume = record.xml.find(".//jpcoar:jpcoar/jpcoar:volume", ns).text

        # 27 号
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/27
        issue = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:issue", ns) is not None:
            issue = record.xml.find(".//jpcoar:jpcoar/jpcoar:issue", ns).text

        # 28 ページ数
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/28
        num_pages = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:numPages", ns) is not None:
            num_pages_text = record.xml.find(
                ".//jpcoar:jpcoar/jpcoar:numPages", ns
            ).text

            # スキーマではページ数は整数のため変換する
            try:
                num_pages = int(num_pages_text)
            except (TypeError, ValueError):
                logger.warning(f"numPagesが整数ではありません: {num_pages_text}")

        # 29 開始ページ
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/29
        page_start = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:pageStart", ns) is not None:
            page_start = record.xml.find(".//jpcoar:jpcoar/jpcoar:pageStart", ns).text

        # 30 終了ページ
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/30
        page_end = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:pageEnd", ns) is not None:
            page_end = record.xml.find(".//jpcoar:jpcoar/jpcoar:pageEnd", ns).text

        # 31 学位授与番号
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/31
        dissertation_number = None
        if record.xml.find(".//jpcoar:jpcoar/dcndl:dissertationNumber", ns) is not None:
            dissertation_number = record.xml.find(
                ".//jpcoar:jpcoar/dcndl:dissertationNumber", ns
            ).text

        # 32 学位名
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/32
        degree_names = None
        if record.xml.find(".//jpcoar:jpcoar/dcndl:degreeName", ns) is not None:
            degree_names = []
            for degree_name in record.xml.findall(
                ".//jpcoar:jpcoar/dcndl:degreeName", ns
            ):
                d = {"degree_name": degree_name.text}
                lang = degree_name.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                degree_names.append(d)

        # 33 学位授与年月日
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/33
        date_granted = None
        if record.xml.find(".//jpcoar:jpcoar/dcndl:dateGranted", ns) is not None:
            date_granted = record.xml.find(
                ".//jpcoar:jpcoar/dcndl:dateGranted", ns
            ).text

        # 34 学位授与機関
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/34
        degree_grantors = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:degreeGrantor", ns) is not None:
            degree_grantors = []
            for degree_grantor in record.xml.findall(
                ".//jpcoar:jpcoar/jpcoar:degreeGrantor", ns
            ):
                # 学位授与機関識別子
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/34-.1
                degree_grantor_identifiers = None
                if degree_grantor.find("./jpcoar:nameIdentifier", ns) is not None:
                    degree_grantor_identifiers = []
                    for degree_grantor_identifier in degree_grantor.findall(
                        "./jpcoar:nameIdentifier", ns
                    ):
                        uri = degree_grantor_identifier.get("nameIdentifierURI")
                        text = (degree_grantor_identifier.text or "").strip()
                        d = {"identifier": text or uri}
                        if degree_grantor_identifier.get("nameIdentifierScheme"):
                            d["name_identifier_scheme"] = degree_grantor_identifier.get(
                                "nameIdentifierScheme"
                            )
                        if uri:
                            d["name_identifier_uri"] = uri
                        degree_grantor_identifiers.append(d)

                # 学位授与機関名
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/34-.2
                degree_grantor_names = None
                if degree_grantor.find("./jpcoar:degreeGrantorName", ns) is not None:
                    degree_grantor_names = []
                    for degree_grantor_name in degree_grantor.findall(
                        "./jpcoar:degreeGrantorName", ns
                    ):
                        d = {"name": degree_grantor_name.text}
                        lang = degree_grantor_name.get(
                            "{http://www.w3.org/XML/1998/namespace}lang"
                        )
                        if lang is not None:
                            d["lang"] = lang
                        degree_grantor_names.append(d)

                degree_grantors.append(
                    {
                        "name_identifier": degree_grantor_identifiers,
                        "degree_grantor_name": degree_grantor_names,
                    }
                )

        # 35 会議記述
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/35
        conferences = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:conference", ns) is not None:
            conferences = []
            for conference in record.xml.findall(
                ".//jpcoar:jpcoar/jpcoar:conference", ns
            ):
                # 会議名
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/35-.1
                conference_names = []
                for conference_name in conference.findall(
                    "./jpcoar:conferenceName", ns
                ):
                    d = {"conference_name": conference_name.text}
                    lang = conference_name.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    conference_names.append(d)

                # 回次
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/35-.2
                sequence = conference.find("./jpcoar:conferenceSequence", ns)

                # 主催機関
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/35-.3
                conference_sponsors = None
                if conference.find("./jpcoar:conferenceSponsor", ns) is not None:
                    conference_sponsors = []
                    for conference_sponsor in conference.findall(
                        "./jpcoar:conferenceSponsor", ns
                    ):
                        d = {"conference_sponsor": conference_sponsor.text}
                        lang = conference_sponsor.get(
                            "{http://www.w3.org/XML/1998/namespace}lang"
                        )
                        if lang is not None:
                            d["lang"] = lang
                        conference_sponsors.append(d)

                # 開催期間
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/35-.4
                conference_date = None
                conf_date = conference.find("./jpcoar:conferenceDate", ns)
                if conf_date is not None:
                    conference_date = {}
                    if conf_date.text:
                        conference_date["conference_date"] = conf_date.text
                        lang = conf_date.get(
                            "{http://www.w3.org/XML/1998/namespace}lang"
                        )
                        if lang is not None:
                            conference_date["lang"] = lang
                    for attr, key in [
                        ("startDay", "start_day"),
                        ("startMonth", "start_month"),
                        ("startYear", "start_year"),
                        ("endDay", "end_day"),
                        ("endMonth", "end_month"),
                        ("endYear", "end_year"),
                    ]:
                        if conf_date.get(attr):
                            conference_date[key] = int(conf_date.get(attr))

                # 開催会場
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/35-.5
                conference_venues = None
                if conference.find("./jpcoar:conferenceVenue", ns) is not None:
                    conference_venues = []
                    for conference_venue in conference.findall(
                        "./jpcoar:conferenceVenue", ns
                    ):
                        d = {"conference_venue": conference_venue.text}
                        lang = conference_venue.get(
                            "{http://www.w3.org/XML/1998/namespace}lang"
                        )
                        if lang is not None:
                            d["lang"] = lang
                        conference_venues.append(d)

                # 開催地
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/35-.6
                conference_places = None
                if conference.find("./jpcoar:conferencePlace", ns) is not None:
                    conference_places = []
                    for conference_place in conference.findall(
                        "./jpcoar:conferencePlace", ns
                    ):
                        d = {"conference_place": conference_place.text}
                        lang = conference_place.get(
                            "{http://www.w3.org/XML/1998/namespace}lang"
                        )
                        if lang is not None:
                            d["lang"] = lang
                        conference_places.append(d)

                # 開催国
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/35-.7
                country = conference.find("./jpcoar:conferenceCountry", ns)

                conf = {"conference_name": conference_names}

                if sequence is not None:
                    conf["conference_sequence"] = int(sequence.text)
                if conference_date:
                    conf["conference_date"] = conference_date
                if conference_sponsors is not None:
                    conf["conference_sponsor"] = conference_sponsors
                if conference_venues is not None:
                    conf["conference_venue"] = conference_venues
                if conference_places is not None:
                    conf["conference_place"] = conference_places
                if country is not None:
                    conf["conference_country"] = {"conference_country": country.text}
                    lang = country.get("{http://www.w3.org/XML/1998/namespace}lang")
                    if lang is not None:
                        conf["conference_country"]["lang"] = lang

                conferences.append(conf)

        # 36 版
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/36
        editions = None
        if record.xml.find(".//jpcoar:jpcoar/dcndl:edition", ns) is not None:
            editions = []
            for edition in record.xml.findall(".//jpcoar:jpcoar/dcndl:edition", ns):
                d = {"edition": edition.text}
                lang = edition.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                editions.append(d)

        # 37 部編名
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/37
        volume_titles = None
        if record.xml.find(".//jpcoar:jpcoar/dcndl:volumeTitle", ns) is not None:
            volume_titles = []
            for volume_title in record.xml.findall(
                ".//jpcoar:jpcoar/dcndl:volumeTitle", ns
            ):
                d = {"volume_title": volume_title.text}
                lang = volume_title.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                volume_titles.append(d)

        # 38 原文の言語
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/38
        original_languages = None
        if record.xml.find(".//jpcoar:jpcoar/dcndl:originalLanguage", ns) is not None:
            original_languages = []
            for original_language in record.xml.findall(
                ".//jpcoar:jpcoar/dcndl:originalLanguage", ns
            ):
                original_languages.append(original_language.text)

        # 39 大きさ
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/39
        extents = None
        if record.xml.find(".//jpcoar:jpcoar/dcterms:extent", ns) is not None:
            extents = []
            for extent in record.xml.findall(".//jpcoar:jpcoar/dcterms:extent", ns):
                d = {"extent": extent.text}
                lang = extent.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                extents.append(d)

        # 40 物理的形態
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/40
        formats = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:format", ns) is not None:
            formats = []
            for format in record.xml.findall(".//jpcoar:jpcoar/jpcoar:format", ns):
                d = {"format": format.text}
                lang = format.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                formats.append(d)

        # 41 所蔵機関
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/41
        holding_agent = None
        h = record.xml.find(".//jpcoar:jpcoar/jpcoar:holdingAgent", ns)
        if h is not None:
            holding_agent = {}
            # 所蔵機関識別子
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/41-.1
            h_identifier = h.find("./jpcoar:holdingAgentNameIdentifier", ns)
            if h_identifier is not None:
                holding_agent["holding_agent_name_identifier"] = {
                    "identifier": h_identifier.get("nameIdentifierURI")
                    or h_identifier.text,
                    "name_identifier_scheme": h_identifier.get("nameIdentifierScheme"),
                }

            # 所蔵機関名
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/41-.2
            holding_agent_names = []
            for h_name in h.findall("./jpcoar:holdingAgentName", ns):
                d = {"holding_agent_name": h_name.text}
                lang = h_name.get("{http://www.w3.org/XML/1998/namespace}lang")
                if lang is not None:
                    d["lang"] = lang
                holding_agent_names.append(d)
            holding_agent["holding_agent_name"] = holding_agent_names

        # 42 データセットシリーズ
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/42
        dataset_series = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:datasetSeries", ns) is not None:
            dataset_series = (
                record.xml.find(".//jpcoar:jpcoar/jpcoar:datasetSeries", ns).text
                == "True"
            )

        # 43 ファイル情報
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/43
        files = None
        if record.xml.find(".//jpcoar:jpcoar/jpcoar:file", ns) is not None:
            files = []
            for file in record.xml.findall(".//jpcoar:jpcoar/jpcoar:file", ns):
                # 本文URI
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/43-.1
                file_uri = None
                file_object_type = None
                file_label = None
                uri = file.find("./jpcoar:URI", ns)
                if uri is not None:
                    file_uri = uri.text
                    file_object_type = uri.get("objectType")
                    file_label = uri.get("label")

                # ファイルフォーマット
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/43-.2
                file_mime_type = None
                if file.find("./jpcoar:mimeType", ns) is not None:
                    file_mime_type = file.find("./jpcoar:mimeType", ns).text

                # サイズ
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/43-.3
                file_extents = None
                if file.find("./jpcoar:extent", ns) is not None:
                    file_extents = []
                    for extent in file.findall("./jpcoar:extent", ns):
                        file_extents.append(extent.text)

                # 日付
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/43-.4
                file_dates = None
                if file.find("./datacite:date", ns) is not None:
                    file_dates = []
                    for date in file.findall("./datacite:date", ns):
                        file_dates.append(
                            {"date": date.text, "date_type": date.get("dateType")}
                        )

                # バージョン情報
                # https://schema.irdb.nii.ac.jp/ja/schema/2.0/43-.5
                file_version = None
                v = file.find("./datacite:version", ns)
                if v is not None:
                    file_version = v.text

                d = {}
                if file_object_type is not None:
                    d["object_type"] = file_object_type
                if file_label is not None:
                    d["label"] = file_label
                if file_uri is not None:
                    d["uri"] = file_uri
                if file_mime_type is not None:
                    d["mime_type"] = file_mime_type
                if file_extents is not None:
                    d["extent"] = file_extents
                if file_dates is not None and len(file_dates) > 0:
                    d["date"] = file_dates
                if file_version is not None:
                    d["version"] = file_version

                if len(d) > 0:
                    files.append(d)

        # 44 カタログ
        # https://schema.irdb.nii.ac.jp/ja/schema/2.0/44
        c = record.xml.find(".//jpcoar:jpcoar/jpcoar:catalog", ns)
        catalog = None
        if c is not None:
            # 提供機関
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/44-.1
            catalog_contributors = add_contributor(
                record, ns, ".//jpcoar:jpcoar/jpcoar:catalog/jpcoar:contributor"
            )

            # 識別子
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/44-.2
            catalog_identifiers = None
            if c.find("./jpcoar:identifier", ns) is not None:
                catalog_identifiers = []
                for catalog_identifier in c.findall("./jpcoar:identifier", ns):
                    catalog_identifiers.append(catalog_identifier.text)

            # タイトル
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/44-.3
            catalog_titles = None
            if c.find("./dc:title", ns) is not None:
                catalog_titles = []
                for title in c.findall("./dc:title", ns):
                    d = {"title": title.text}
                    lang = title.get("{http://www.w3.org/XML/1998/namespace}lang")
                    if lang is not None:
                        d["lang"] = lang
                    catalog_titles.append(d)

            # 内容記述
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/44-.4
            catalog_descriptions = None
            if c.find("./datacite:description", ns) is not None:
                catalog_descriptions = []
                for description in c.findall("./datacite:description", ns):
                    d = {"description": description.text}
                    description_type = description.get("descriptionType")
                    if description_type is not None:
                        d["description_type"] = description_type
                    lang = description.get("{http://www.w3.org/XML/1998/namespace}lang")
                    if lang is not None:
                        d["lang"] = lang
                    catalog_descriptions.append(d)

            # 主題
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/44-.5
            catalog_subjects = None
            if c.find("./jpcoar:subject", ns) is not None:
                catalog_subjects = []
                for subject in c.findall("./jpcoar:subject", ns):
                    d = {"subject": subject.text}
                    lang = subject.get("{http://www.w3.org/XML/1998/namespace}lang")
                    if lang is not None:
                        d["lang"] = lang
                    subject_scheme = subject.get("subjectScheme")
                    if subject_scheme is not None:
                        d["subject_scheme"] = subject_scheme
                    subject_uri = subject.get("subjectURI")
                    if subject_uri is not None:
                        d["subject_uri"] = subject_uri
                    catalog_subjects.append(d)

            # ライセンス
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/44-.6
            catalog_licenses = None
            if c.find("./jpcoar:license", ns) is not None:
                catalog_licenses = []
                for catalog_license in c.findall("./jpcoar:license", ns):
                    d = {"license": catalog_license.text}
                    license_type = catalog_license.get("licenseType")
                    if license_type is not None:
                        d["license_type"] = license_type
                    license_url = catalog_license.get(
                        "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource"
                    )
                    if license_url is not None:
                        d["license_uri"] = license_url
                    catalog_licenses.append(d)

            # 権利情報
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/44-.7
            catalog_rights = None
            if c.find("./dc:rights", ns) is not None:
                catalog_rights = []
                for catalog_right in c.findall("./dc:rights", ns):
                    d = {"rights": catalog_right.text}
                    rights_url = catalog_right.get(
                        "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource"
                    )
                    if rights_url is not None:
                        d["rights_uri"] = rights_url
                    lang = catalog_right.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    catalog_rights.append(d)

            # アクセス権
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/44-.8
            catalog_access_rights = c.find("./dcterms:accessRights", ns)

            # 代表画像
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/44-.9
            c_file = c.find("./jpcoar:file/jpcoar:URI", ns)
            catalog_file = None
            if c_file is not None:
                catalog_file = {"uri": c_file.text}
                if c_file.get("objectType"):
                    catalog_file["object_type"] = c_file.get("objectType")

            catalog = {}
            if catalog_contributors is not None:
                catalog["contributor"] = catalog_contributors
            if catalog_identifiers is not None:
                catalog["identifier"] = catalog_identifiers
            if catalog_titles is not None:
                catalog["title"] = catalog_titles
            if catalog_descriptions is not None:
                catalog["description"] = catalog_descriptions
            if catalog_subjects is not None:
                catalog["subject"] = catalog_subjects
            if catalog_licenses is not None:
                catalog["license"] = catalog_licenses
            if catalog_rights is not None:
                catalog["rights"] = catalog_rights
            if catalog_access_rights is not None:
                catalog["access_rights"] = catalog_access_rights.text
            if catalog_file is not None:
                catalog["file"] = catalog_file

        entry = {
            "title": titles,
            "alternative": alternatives,
            "creator": creators,
            "contributor": contributors,
            "access_rights": access_rights,
            "rights": rights,
            "rights_holder": rights_holders,
            "subject": subjects,
            "description": descriptions,
            "publisher": publishers,
            "jpcoar_publisher": jpcoar_publishers,
            "date": dates,
            "dcterms_date": dcterms_dates,
            "language": languages,
            "type": resource_type,
            "version": version,
            "text_version": text_version,
            "identifier": identifiers,
            "identifier_registration": identifier_registration,
            "relation": relations,
            "temporal": temporals,
            "geo_location": geo_locations,
            "funding_reference": funding_references,
            "source_identifier": source_identifiers,
            "source_title": source_titles,
            "volume": volume,
            "issue": issue,
            "num_pages": num_pages,
            "page_start": page_start,
            "page_end": page_end,
            "dissertation_number": dissertation_number,
            "degree_name": degree_names,
            "date_granted": date_granted,
            "degree_grantor": degree_grantors,
            "conference": conferences,
            "edition": editions,
            "volume_title": volume_titles,
            "original_language": original_languages,
            "extent": extents,
            "format": formats,
            "holding_agent": holding_agent,
            "dataset_series": dataset_series,
            "file": files,
            "catalog": catalog,
        }

        # 値が空のキーを削除
        filtered_entry = {k: v for (k, v) in entry.items() if v is not None}

        if titles == []:
            # タイトルが空の場合、仮タイトルを設定
            title = "__title_is_blank__"
        else:
            # タイトルの改行コードを削除、先頭50文字のみを取得
            title = re.sub(
                r'[<>:"/\\|?*]', "_", " ".join(titles[0]["title"].splitlines())[:50]
            ).strip()

        # 資料が属するコレクションのフォルダを作成する
        set_specs = record_set_specs(record, ns)
        if set_specs and set_names is None:
            set_names = harvest_set_names(base_url, timeout, retries)
        parents = [
            create_collection(export_path, set_spec, set_names or {})
            for set_spec in set_specs
        ]

        entry_name = f"{dir_identifier(identifier)}_{title}"
        entry_path = select_entry_dir(
            export_path, entry_name, parents, existing_dirs.get(entry_name, [])
        )
        existing_dirs[entry_name] = [entry_path]
        # export_dir が絶対パスの場合、os.path.join は "." を無視する
        dir_name = os.path.join(".", entry_path)
        os.makedirs(dir_name, exist_ok=True)
        if len(set_specs) > 1:
            logger.info(
                f"{identifier} は複数のセット（{', '.join(set_specs)}）に属しているため、{dir_name} にのみ保存します"
            )

        # ファイルのダウンロード
        if metadata_only is False and files is not None:
            for file in files:
                file_uri = file.get("uri")
                if (
                    isinstance(file_uri, str)
                    and urlparse(file_uri).hostname == urlparse(base_url).hostname
                    and urlparse(file_uri).scheme == urlparse(base_url).scheme
                ):
                    try:
                        download_file_with_retry(
                            client,
                            file_uri,
                            dir_name,
                            retries,
                            force=force_download,
                        )
                    except DownloadSkipped as e:
                        logger.info(f"skipped {file_uri}: {e}")
                        problems.append(
                            DownloadProblem(file_uri, dir_name, str(e), error=False)
                        )
                    except DownloadError as e:
                        logger.warning(f"failed {file_uri}: {e}")
                        problems.append(
                            DownloadProblem(file_uri, dir_name, str(e), error=True)
                        )

        # メタデータの作成
        with open(f"{dir_name}/jpcoar20.yaml", "w", encoding="utf-8") as file:
            yaml.dump(filtered_entry, file)

        with open(f"{dir_name}/jpcoar20.yaml", "r+", encoding="utf-8") as file:
            content = file.read()
            file.seek(0, 0)
            # コレクションの階層の分だけ、schema フォルダまでの階層が深くなる
            depth = len(entry_path.relative_to(export_path).parts) + 1
            file.write(
                f"# yaml-language-server: $schema={'../' * depth}schema/jpcoar.json\n\n"
                + content
            )
        logger.info(f"created {dir_name}/jpcoar20.yaml")

    client.close()
    return problems


def to_coordinate(value: str | None) -> float | str | None:
    """緯度・経度を数値に変換する

    「139度41分」のような数値ではない値を登録しているリポジトリがあるため、
    変換できない場合は元の文字列をそのまま返す。
    """
    if value is None or not value.strip():
        return None
    try:
        number = float(value)
    except ValueError:
        number = None
    # "nan" や "inf" はfloatに変換できるが、緯度・経度の数値ではない
    if number is None or not math.isfinite(number):
        logger.warning(f"緯度・経度が数値ではありません: {value}")
        return value
    return number


def add_creator(record, ns):
    creators = None
    if record.xml.find(".//jpcoar:jpcoar/jpcoar:creator", ns) is not None:
        creators = []
        for creator in record.xml.findall(".//jpcoar:jpcoar/jpcoar:creator", ns):
            # 作成者識別子
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/3-.1
            creator_name_identifiers = []
            if creator.find("./jpcoar:nameIdentifier", ns) is not None:
                for name_identifier in creator.findall("./jpcoar:nameIdentifier", ns):
                    scheme = name_identifier.get("nameIdentifierScheme")
                    if scheme == "e-Rad":
                        scheme = "e-Rad_Researcher"
                    d = {"identifier_scheme": scheme}
                    if name_identifier.get("nameIdentifierURI") is not None:
                        d["identifier"] = name_identifier.get("nameIdentifierURI")
                    else:
                        d["identifier"] = name_identifier.text
                    creator_name_identifiers.append(d)

            # 作成者姓名
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/3-.2
            creator_names = []
            if creator.find("./jpcoar:creatorName", ns) is not None:
                for creator_name in creator.findall("./jpcoar:creatorName", ns):
                    d = {"name": creator_name.text}
                    lang = creator_name.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    name_type = creator_name.get("nameType")
                    if name_type is not None:
                        d["name_type"] = name_type
                    creator_names.append(d)

            # 作成者姓
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/3-.3
            creator_family_names = None
            if creator.find("./jpcoar:familyName", ns) is not None:
                creator_family_names = []
                for creator_family_name in creator.findall("./jpcoar:familyName", ns):
                    d = {"name": creator_family_name.text}
                    lang = creator_family_name.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    creator_family_names.append(d)

            # 作成者名
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/3-.4
            creator_given_names = None
            if creator.find("./jpcoar:givenName", ns) is not None:
                creator_given_names = []
                for creator_given_name in creator.findall("./jpcoar:givenName", ns):
                    d = {"name": creator_given_name.text}
                    lang = creator_given_name.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    creator_given_names.append(d)

            # 作成者別名
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/3-.5
            creator_alternatives = None
            if creator.find("./jpcoar:creatorAlternative", ns) is not None:
                creator_alternatives = []
                for creator_alternative in creator.findall(
                    "./jpcoar:creatorAlternative", ns
                ):
                    d = {"name": creator_alternative.text}
                    lang = creator_alternative.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    creator_alternatives.append(d)

            # 作成者所属
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/3-.6
            creator_affiliations = []
            if creator.find("./jpcoar:affiliation", ns) is not None:
                for affiliation in creator.findall("./jpcoar:affiliation", ns):
                    # 所属機関識別子
                    # https://schema.irdb.nii.ac.jp/ja/schema/2.0/3-.6-.1
                    name_identifiers = []
                    for name_identifier in affiliation.findall(
                        "./jpcoar:nameIdentifier", ns
                    ):
                        d = {
                            "identifier_scheme": name_identifier.get(
                                "nameIdentifierScheme"
                            ),
                            "identifier": name_identifier.get("nameIdentifierURI")
                            or name_identifier.text,
                        }
                        name_identifiers.append(d)

                    # 所属機関名
                    # https://schema.irdb.nii.ac.jp/ja/schema/2.0/3-.6-.2
                    affiliation_names = []
                    for affiliation_name in affiliation.findall(
                        "./jpcoar:affiliationName", ns
                    ):
                        d = {"name": affiliation_name.text}
                        lang = affiliation_name.get(
                            "{http://www.w3.org/XML/1998/namespace}lang"
                        )
                        if lang is not None:
                            d["lang"] = lang
                        affiliation_names.append(d)

                    creator_affiliations.append(
                        {
                            "name_identifier": name_identifiers,
                            "affiliation_name": affiliation_names,
                        }
                    )

            d = {}
            if creator.get("creatorType") is not None:
                d["creator_type"] = creator.get("creatorType")
            d["name_identifier"] = creator_name_identifiers
            d["creator_name"] = creator_names
            if creator_family_names is not None:
                d["family_name"] = creator_family_names
            if creator_given_names is not None:
                d["given_name"] = creator_given_names
            if creator_alternatives is not None:
                d["creator_alternative"] = creator_alternatives
            d["affiliation"] = creator_affiliations
            creators.append(d)

    return creators


def add_contributor(record, ns, path=".//jpcoar:jpcoar/jpcoar:contributor"):
    contributors = None
    if record.xml.find(path, ns) is not None:
        contributors = []
        for contributor in record.xml.findall(path, ns):
            # 寄与者識別子
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/4-.1
            contributor_name_identifiers = []
            if contributor.find("./jpcoar:nameIdentifier", ns) is not None:
                for name_identifier in contributor.findall(
                    "./jpcoar:nameIdentifier", ns
                ):
                    scheme = name_identifier.get("nameIdentifierScheme")
                    if scheme == "e-Rad":
                        scheme = "e-Rad_Researcher"
                    d = {"identifier_scheme": scheme}
                    if name_identifier.get("nameIdentifierURI") is not None:
                        d["identifier"] = name_identifier.get("nameIdentifierURI")
                    else:
                        d["identifier"] = name_identifier.text
                    contributor_name_identifiers.append(d)

            # 寄与者姓名
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/4-.2
            contributor_names = []
            if contributor.find("./jpcoar:contributorName", ns) is not None:
                for contributor_name in contributor.findall(
                    "./jpcoar:contributorName", ns
                ):
                    d = {"name": contributor_name.text}
                    lang = contributor_name.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    name_type = contributor_name.get("nameType")
                    if name_type is not None:
                        d["name_type"] = name_type
                    contributor_names.append(d)

            # 寄与者姓
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/4-.3
            contributor_family_names = None
            if contributor.find("./jpcoar:familyName", ns) is not None:
                contributor_family_names = []
                for contributor_family_name in contributor.findall(
                    "./jpcoar:familyName", ns
                ):
                    d = {"name": contributor_family_name.text}
                    lang = contributor_family_name.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    contributor_family_names.append(d)

            # 寄与者名
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/4-.4
            contributor_given_names = None
            if contributor.find("./jpcoar:givenName", ns) is not None:
                contributor_given_names = []
                for contributor_given_name in contributor.findall(
                    "./jpcoar:givenName", ns
                ):
                    d = {"name": contributor_given_name.text}
                    lang = contributor_given_name.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    contributor_given_names.append(d)

            # 寄与者別名
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/4-.5
            contributor_alternatives = None
            if contributor.find("./jpcoar:Alternative", ns) is not None:
                contributor_alternatives = []
                for contributor_alternative in contributor.findall(
                    "./jpcoar:Alternative", ns
                ):
                    d = {"name": contributor_alternative.text}
                    lang = contributor_alternative.get(
                        "{http://www.w3.org/XML/1998/namespace}lang"
                    )
                    if lang is not None:
                        d["lang"] = lang
                    contributor_alternatives.append(d)

            # 寄与者所属
            # https://schema.irdb.nii.ac.jp/ja/schema/2.0/4-.6
            contributor_affiliations = []
            if contributor.find("./jpcoar:affiliation", ns) is not None:
                for affiliation in contributor.findall("./jpcoar:affiliation", ns):
                    # 所属機関識別子
                    # https://schema.irdb.nii.ac.jp/ja/schema/2.0/4-.6-.1
                    name_identifiers = []
                    for name_identifier in affiliation.findall(
                        "./jpcoar:nameIdentifier", ns
                    ):
                        d = {
                            "identifier_scheme": name_identifier.get(
                                "nameIdentifierScheme"
                            ),
                            "identifier": name_identifier.get("nameIdentifierURI")
                            or name_identifier.text,
                        }
                        name_identifiers.append(d)

                    # 所属機関名
                    # https://schema.irdb.nii.ac.jp/ja/schema/2.0/4-.6-.2
                    affiliation_names = []
                    for affiliation_name in affiliation.findall(
                        "./jpcoar:affiliationName", ns
                    ):
                        d = {"name": affiliation_name.text}
                        lang = affiliation_name.get(
                            "{http://www.w3.org/XML/1998/namespace}lang"
                        )
                        if lang is not None:
                            d["lang"] = lang
                        affiliation_names.append(d)

                    contributor_affiliations.append(
                        {
                            "name_identifier": name_identifiers,
                            "affiliation_name": affiliation_names,
                        }
                    )

            contributors.append(
                {
                    "contributor_type": contributor.get("contributorType"),
                    "name_identifier": contributor_name_identifiers,
                    "contributor_name": contributor_names,
                    "affiliation": contributor_affiliations,
                }
            )

    return contributors
