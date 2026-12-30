# コマンド一覧

Toguraのコマンドの一覧です。`togura setup`コマンドと、`togura verify`コマンドで`--dir`を指定する場合を除き、コマンドはToguraのフォルダで実行してください。

`togura --version`でToguraのバージョンを、`togura --help`でコマンドの一覧を表示します。`togura generate --help`のように、各コマンドに`--help`を付けて実行すると、そのコマンドの使い方を表示します。

[TOC]

## togura setup

Toguraのフォルダを作成し、初期設定を行います。詳細は「[インストールと初期設定](install.md)」を参照してください。

```sh
togura setup [オプション] [フォルダ]
```

フォルダを省略した場合は、現在のフォルダが対象になります。何度実行しても、作成済みのフォルダは変更しません。

| オプション | 内容 |
| --- | --- |
| `--skip-config` | 設定ファイル`config.yaml`の作成を行わず、フォルダとファイルのみを作成します。 |
| `--update-templates` | `templates`フォルダのテンプレートをバックアップして、最新のものに更新します。 |
| `--update-schema` | `schema`フォルダのメタデータの定義ファイルをバックアップして、最新のものに更新します。 |

## togura generate

公開用のHTMLファイルとメタデータファイルを出力します。詳細は「[リポジトリの公開](publish.md)」を参照してください。

```sh
togura generate [オプション]
```

| オプション | 内容 |
| --- | --- |
| `--date-from` | ResourceSyncの変更リスト（`changelist.xml`）に含める変更の開始日を、`YYYY-MM-DD`形式で指定します。 |
| `--accept-changes` | ファイルを意図して置き換え・削除した資料の登録番号を指定し、チェックサムの記録を更新します。複数の資料を指定する場合は、`--accept-changes 1001 --accept-changes 1002`のように繰り返します。 |

## togura publish

公開用のファイルを、[rclone](https://rclone.org/)を使用してWebサーバにアップロードします。詳細は「[リポジトリの公開](publish.md#リポジトリ公開用ファイルのアップロード)」を参照してください。

```sh
togura publish [オプション]
```

| オプション | 内容 |
| --- | --- |
| `--destination` | アップロード先を`myserver:/var/www/html`の形式で指定します。省略時は`config.yaml`の`publish_destination`です。 |
| `--delete` | `public`フォルダにないファイルを、アップロード先から削除します。 |
| `--dry-run` | 対象のファイルの表示のみを行い、アップロード先は変更しません。 |

## togura work-file create-by-author-id

著者識別子の一覧から資料識別子の一覧を作成します。詳細は「[メタデータの一括作成](import.md)」を参照してください。

```sh
togura work-file create-by-author-id [オプション] 著者識別子一覧のExcelファイル 資料識別子一覧のExcelファイル
```

| オプション | 内容 |
| --- | --- |
| `--overwrite` | 資料識別子一覧のExcelファイルがすでにある場合に上書きします。記入した登録番号は失われます。 |

## togura work-file import

資料識別子の一覧からメタデータを作成します。詳細は「[メタデータの一括作成](import.md)」を参照してください。

```sh
togura work-file import 資料識別子一覧のExcelファイル
```

## togura update-embargo

エンバーゴ期間が終了している資料を`open access`に更新します。詳細は「[エンバーゴ期間のチェック](embargo.md)」を参照してください。

```sh
togura update-embargo [オプション]
```

| オプション | 内容 |
| --- | --- |
| `--dry-run` | 対象の資料の一覧のみを出力し、ファイルは変更しません。 |
| `--dir` | 資料の一式が保存されているフォルダを指定します。省略時は`work`です。 |

## togura validate

出力したXMLファイルをチェックします。詳細は「[XMLファイルの出力チェック](validate.md)」を参照してください。

```sh
togura validate フォーマット
```

フォーマットには、以下のいずれかを指定します。

| フォーマット | 内容 |
| --- | --- |
| `jpcoar20-xml` | JPCOARスキーマ 2.0のXMLファイルをチェックします。 |
| `jalc-xml` | JaLCのXMLファイルをチェックします。 |

## togura verify

資料のファイルが破損・変更・削除されていないか確認します。詳細は「[破損ファイルのチェック](maintenance.md#破損ファイルのチェック)」を参照してください。

```sh
togura verify [オプション]
```

| オプション | 内容 |
| --- | --- |
| `--dir` | 確認するToguraのフォルダ（バックアップのコピーなど）を指定します。省略時は現在のフォルダです。 |
| `--remote` | 公開用のフォルダのファイルを、Webサーバ上のファイルと比べます。すべてのファイルをダウンロードします。 |
| `--entry` | 確認する資料の登録番号を指定します。複数の資料を指定する場合は、`--entry 1001 --entry 1002`のように繰り返します。 |

## togura stats

フォルダごとのファイル数とディスク使用量を出力します。詳細は「[ファイル数とディスク使用量の確認](maintenance.md#ファイル数とディスク使用量の確認)」を参照してください。

```sh
togura stats
```

オプションはありません。

## togura migrate

他の機関リポジトリから資料を移行します。資料は、移行元のsetごとに作成される[コレクション](collections.md)のフォルダに保存します。詳細は「[他の機関リポジトリからの移行](migrate.md)」を参照してください。

```sh
togura migrate --base-url URL --export-dir フォルダ [オプション]
```

| オプション | 内容 |
| --- | --- |
| `--base-url`（必須） | 移行元のOAI-PMHのベースURLを指定します。 |
| `--export-dir`（必須） | ファイルの保存先のフォルダを指定します。 |
| `--date-from` | 移行対象の開始日を`YYYY-MM-DD`形式で指定します。省略時は実行日の30日前です。 |
| `--date-until` | 移行対象の終了日を`YYYY-MM-DD`形式で指定します。省略時は実行日です。 |
| `--metadata-prefix` | 移行元の`metadataPrefix`を指定します。省略時は`jpcoar_2.0`です。 |
| `--metadata-only` | メタデータのみをダウンロードします。 |
| `--cc-only` | クリエイティブ・コモンズ・ライセンスまたはパブリックドメインの資料のみを移行します。 |
| `--retries` | 資料の一覧の取得やファイルのダウンロードに失敗した場合に再試行する回数を指定します。省略時は3回です。 |
| `--timeout` | 資料の一覧を取得する際に、移行元のサーバの応答を待つ時間（秒）を指定します。省略時は120秒です。 |
| `--force-download` | 移行元で変更されていない保存済みのファイルも、ダウンロードし直します。 |
