# Togura - 極めてシンプルな機関リポジトリ

Togura（とぐら、[鳥座](https://ja.wiktionary.org/wiki/%E9%B3%A5%E5%BA%A7)）は、極めてシンプルな機関リポジトリを構築するためのアプリケーションです。

![Togura](https://github.com/nabeta/togura/blob/main/src/togura/templates/images/logo.svg?raw=true)

動作例は https://nabeta.github.io/togura/ にあります。

## 特長

Toguraは[JPCOARスキーマ](https://schema.irdb.nii.ac.jp/ja/schema) 2.0のメタデータの記述、ならびに[ResourceSync](https://www.openarchives.org/rs/toc)によるメタデータのハーベストに対応しており、[IRDB](https://irdb.nii.ac.jp/)を通して、[CiNii Research](https://cir.nii.ac.jp/)でのメタデータの検索や[JaLC](https://japanlinkcenter.org/top/)によるDOIの付与が行えるようになっています。また、IRDBを通さずにJaLC DOIを付与するためのXMLファイルの出力も行えます。  
IIIFマニフェストの出力やIIIFビューアでの画像表示にも対応しています。

Toguraで構築する機関リポジトリでの論文や研究データの公開は、ローカル環境（手元のパソコン）でメタデータファイルやHTMLファイルを作成し、それらのファイルを論文や研究データのファイルといっしょにWebサーバにアップロードすることで行います。このため、以下のような特長を持っています。

- Toguraでは直接JPCOARスキーマのメタデータを記述するため、[JAIRO Cloud](https://jpcoar.org/support/jairo-cloud/)などでのメタデータマッピングの設定が不要になります。
- Toguraはメタデータの簡易チェック機能を提供しており、JPCOARスキーマに適合しないメタデータを記述した場合でも容易に誤りに気づくことができます。
- 手元のパソコンだけで登録作業を行うため、インターネットに接続されていない環境でも作業を行うことができます（インターネット接続は公開作業のときのみ必要）。メンテナンスによって登録作業を行えなくなる期間も発生しません。
- メタデータファイルをはじめ、登録に使用するファイルがすべて手元のパソコンに残るため、手元のパソコンのバックアップを取ることで、機関リポジトリ全体のバックアップが行えます。データの復旧も、バックアップからファイルをコピーするだけで行えます。
- 複数台のパソコンから接続できる共有フォルダがあれば、複数人で登録作業を行うことができます。
- Toguraによって構築された機関リポジトリは静的ファイルだけで構成されるため、リポジトリへのアクセスが非常に軽くなります。また、Webサーバ上で動くアプリケーションではないため、セキュリティの問題が発生する可能性は極めて低くなります。

一方で、以下のような制限があります。

- メタデータの編集にWebブラウザではなくテキストエディタを使用することを前提としているため、編集に慣れるまで少し時間がかかるかもしれません。
- JPCOARスキーマ以外の独自のメタデータ項目を定義することはできません。
- ファイルを公開するためのWebサーバの用意が別途必要になります。
    - ただし、サーバはHTMLファイルなどの静的ファイル（内容が変化しないファイル）がアップロードできるものであればよく、月数百円程度のレンタルサーバで動作させることが可能です。PHPやPython, Rubyなどのプログラミング言語の実行環境は不要です。
- IRDBによるハーベストに対応させる場合、Togura専用のホスト名を用意する必要があります。
    - ハーベスト可: `https://togura.example.ac.jp/`
    - ハーベスト不可: `https://www.example.ac.jp/togura/`
- Toguraで扱うファイルは、一律で全体公開となります。ユーザ認証やアクセス元のIPアドレスによる限定公開機能はありません。
    - Toguraにはアクセス制御の機能はありませんが、Webサーバの設定（`.htaccess`など）によってパスワードやIPアドレスによるアクセス制御をかけることは可能です。
- Toguraの画面のデザインを変更するには、HTMLテンプレートファイルを直接編集する必要があります（「[テンプレートの更新](#テンプレートの更新)」「[ロゴの変更](#ロゴの変更)」を参照）。
- Togura自体に検索機能はありません。作業中のファイルは自分のパソコンの検索機能、公開中のファイルはCiNii Researchなどのハーベスト先や検索エンジンで検索する必要があります。
- Togura自体に利用統計機能はありません。別途Google Analyticsなどのアクセス統計機能を用意する必要があります。
- Togura自体にファイルのアップロード機能はありません。研究者によるセルフアーカイブを実現するには、別途アップロード用のフォームを用意する必要があります。

## 使い方

### 必要なソフトウェアのインストール

Toguraは、ターミナル（WindowsのPowerShell、macOSの「ターミナル」など）でコマンドを入力して操作します。メタデータの編集には、メモ帳などUTF-8の扱えるテキストエディタを使用します。  
テキストエディタに[Visual Studio Code](https://code.visualstudio.com/)(VSCode)を使用すると、メタデータの入力候補の表示やチェックの機能が使えるようになります。詳細は「[VSCodeを使ったメタデータの編集](#vscodeを使ったメタデータの編集)」をごらんください。

1. ターミナルを起動します。
    - Windowsの場合: スタートメニューで`PowerShell`と入力し、「Windows PowerShell」を起動します。
    - macOSの場合: 「アプリケーション」→「ユーティリティ」→「ターミナル」を起動します。
1. 以下のコマンドをターミナルで入力してEnterキーを押し、[uvコマンドをインストール](https://docs.astral.sh/uv/getting-started/installation/)します。
    - Windowsの場合:
        ```powershell
        powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
        ```
    - macOSやLinuxの場合
        ```sh
        curl -LsSf https://astral.sh/uv/install.sh | sh
        ```
1. ターミナルを起動し直して、以下のコマンドでToguraをインストールします。
    ```sh
    uv tool install togura
    ```
1. 以下のコマンドを実行し、Toguraのバージョンが表示されることを確認します。エラーになる場合は、「[エラーへの対応](#エラーへの対応)」を参照してください。
    ```sh
    togura --version
    ```

### Toguraの実行準備

1. エクスプローラーなどで、Toguraの登録作業に利用するための空のフォルダを作成します。フォルダの名前はなんでもかまいませんが、半角英数小文字を使用することをおすすめします。以降、このフォルダを「Toguraのフォルダ」と記述します。
1. ターミナルを起動し、作業フォルダをToguraのフォルダに変更します。以下の実行例は、「マイ ドキュメント」フォルダの中に`togura`という名前でToguraのフォルダを作成した場合のものです。
    - Windowsの場合:
        ```powershell
        cd "$home\Documents/togura"
        ```
        エクスプローラーでToguraのフォルダを開き、アドレスバーに`powershell`と入力してEnterキーを押すと、Toguraのフォルダを作業フォルダとしてPowerShellを起動することもできます。
    - macOSやLinuxの場合:
        ```sh
        cd ~/Documents/togura
        ```

    **以降のToguraのコマンドは、すべて作業フォルダをToguraのフォルダに変更したターミナルで実行します。 ターミナルを起動し直した場合は、上記のコマンドで再度作業フォルダを変更してください。**
1. ターミナルで以下のコマンドを実行して、Toguraの初期設定を行います。このコマンドでは、Toguraのフォルダ（`work`・`public`など）とサンプル・テンプレートのファイル、設定ファイル`config.yaml`が作成されます。
    ```sh
    togura setup
    ```
    以下の項目を質問されますので、入力してください。
    - 組織の名称: 大学名など、機関リポジトリを運用する組織の名称です。
    - 機関リポジトリの名称: 機関リポジトリの名称です。
    - 機関リポジトリのトップページのURL: 公開先のWebサーバのトップページのURLです。末尾のスラッシュの入力は不要です。
        - Webサーバによる公開を行わず、自分のパソコンだけで動作を試す場合には、入力は不要です。
    - メールアドレス: 機関リポジトリの連絡担当者のメールアドレスです。空欄でもかまいません。
    - OpenAlexのAPIキー: [OpenAlex](https://openalex.org/)のWebAPIを用いてメタデータを検索する際に使用するAPIキーです。APIキーの取得方法は、[OpenAlexのWebサイト](https://help.openalex.org/api/authentication/)をごらんください。OpenAlexからのメタデータの取得を行わない場合は、空欄でかまいません。
    - CiNii ResearchのAPIキー: [CiNii Research](https://cir.nii.ac.jp/)からメタデータを取得する際に使用するアプリケーションID（`appid`）です。APIキーの取得方法は、[CiNiiのWebサイト](https://support.nii.ac.jp/ja/cinii/api/developer)をごらんください。CiNii Researchからのメタデータの取得を行わない場合は、空欄でかまいません。
    - JaLCのサイトID: JaLCのサイトIDです。[JaLCの正会員](https://japanlinkcenter.org/top/admission/index.html)がDOIの登録を行う際に必要です。JaLCの正会員でない場合、入力は不要です。
    - MiradorのURL: IIIFビューア[Mirador](https://projectmirador.org/)のURLです。IIIFビューアの機能を使用する場合に指定します。機能を使用しない場合は、空欄でかまいません。
        - 入力例: `https://unpkg.com/mirador@4.3.0/dist/mirador.min.js`

リポジトリの名称やAPIキーなど、入力した設定を変更したい場合は、再度`togura setup`コマンドを実行してください。再度実行した場合、設定済みの値が初期値として表示されますので、変更しない項目は空欄のままでかまいません。
- APIキーは画面に表示されませんが、空欄のままにすると設定済みの値がそのまま使われます。
- 作成済みのフォルダやファイル（編集したテンプレートなど）は変更されません。削除したサンプル・テンプレートのファイルは作成し直されます。
- `--skip-config`を指定すると、設定の項目を質問せず、フォルダとファイルのみを作成します。設定ファイル`config.yaml`は作成・変更されません。
    ```sh
    togura setup --skip-config
    ```

### VSCodeを使ったメタデータの編集

テキストエディタにVSCodeを使用してメタデータファイル`jpcoar20.yaml`を編集すると、以下の機能が利用できます。

- 一部のメタデータ項目名の最初の数文字を入力すると、自動的に入力候補が表示されます。
- JPCOARスキーマに適合しないメタデータを記述している場合、赤色の波線が表示されます。

また、VSCodeに内蔵されているターミナルでToguraのコマンドを実行することもできます。VSCodeを使用する場合は、「[Toguraの実行準備](#toguraの実行準備)」が終わった後に、以下の手順で準備を行います。

1. [VSCode](https://code.visualstudio.com/)をインストールします。Windowsをお使いの場合、[Microsoft Store](https://apps.microsoft.com/detail/xp9khm4bk9fz7q?hl=ja-JP&gl=JP)からもインストールできます。
1. VSCodeを起動し、画面上部のメニューから「View」→「Extensions」を選択します。画面左側に拡張機能のウインドウが表示されるので、`Japanese Language Pack`と入力すると、検索結果に"[Japanese Language Pack for Visual Studio Code](https://marketplace.visualstudio.com/items?itemName=MS-CEINTL.vscode-language-pack-ja)"が表示されるので、"Install"ボタンを押します。
1. 画面右下に「Change Language and Restart」というボタンが表示されるので、ボタンを押してVSCodeを再起動します。
1. VSCodeのメニューから「ファイル」→「フォルダーを開く」を選び、Toguraのフォルダを選んで開きます。
1. 「このフォルダ内のファイルの作成者を信頼しますか?」と尋ねられたら、「はい、作成者を信頼します」を選びます。
1. 画面上部のメニューから「表示」→「拡張機能」を選びます。画面左側のウインドウに拡張機能の一覧が表示されるので、以下の2つに対してそれぞれ「インストール」ボタンを押します。  
画面右下に 「このリポジトリ 用のおすすめ拡張機能 をインストールしますか?」というメッセージが表示された場合、「インストール」を選んでください。ただし、この場合でも別途画面左側のウインドウでそれぞれの拡張機能に対して「インストール」ボタンを押す必要があります。
    - [Python](https://marketplace.visualstudio.com/items?itemName=ms-python.python)
    - [YAML](https://marketplace.visualstudio.com/items?itemName=redhat.vscode-yaml)
1. VSCodeのメニューで「ファイル」→「名前をつけてワークスペースを保存」を選び、そのまま「保存」を選びます。

VSCodeの画面上部のメニューから「ターミナル」→「新しいターミナル」を選ぶと、Toguraのフォルダを作業フォルダとしてターミナルが画面下部に開きます。このターミナルでは、作業フォルダを変更せずにToguraのコマンドを実行できます。

VSCodeでのメタデータのチェック機能を動作させるには、`jpcoar20.yaml`の1行目に以下の記述が必要です。サンプルのメタデータファイルには記述済みです。もし削除してしまった場合や、メモ帳など別のテキストエディタで新しく作成した場合は、1行目に同じ記述を追加してください。

```yaml
# yaml-language-server: $schema=../../schema/jpcoar.json
```

### 動作テスト

1. Windowsのエクスプローラーなどで、Toguraのフォルダを開きます。次のフォルダが存在することを確認します。
    - `archive`: 作業済み・取り下げ済みのファイルを保存するフォルダ
    - `checksums`: 資料のファイルのチェックサムの記録を保存するフォルダ（「[破損ファイルのチェック](#破損ファイルのチェック)」を参照）
        - **このフォルダに保存されたファイルは編集・削除しないこと**
    - `public`: **公開用のファイルが出力されるフォルダ**
        - データを公開するには、このフォルダの中身をWebサーバにアップロードする
        - **このフォルダに保存されたファイルは編集しないこと**
    - `samples`: メタデータのサンプルのフォルダ
    - `schema`: メタデータスキーマの定義ファイルを保存するフォルダ
    - `templates`: HTMLテンプレートファイルを保存するフォルダ
    - `trash`: ResourceSyncの出力から削除するファイルを保存するフォルダ
    - `work`: **作業用フォルダ**
        - **このフォルダに保存されたファイルを編集すること**
1. `samples`フォルダを開き、サンプルの資料のフォルダが保存されていることを確認します。サンプルの資料は、[JPCOARスキーマ2.0のサンプルファイル](https://github.com/JPCOAR/schema/tree/master/2.0/samples)をもとに作成しています。
1. `public`フォルダと`work`フォルダを開き、それぞれ中身が空であることを確認します。
    - お使いのパソコンで隠しファイルを表示する設定になっている場合、`public`フォルダの中に`.well-known`フォルダが表示されます。このフォルダはResourceSyncのXMLファイルの出力で使用するため、削除せずそのままにしておいてください。
1. `samples`フォルダの中にある`00_sample`などのフォルダをすべて選択して、`work`フォルダにコピーします。
1. ターミナルで以下のコマンドを実行します。
    ```sh
    togura generate
    ```
1. `public`フォルダの中に作成されている`index.html`ファイルを開き、サンプルの資料の情報が表示されていることを確認します。

### 資料の登録

1. WindowsのエクスプローラーなどでToguraのフォルダを開き、`work`フォルダの中に新しいフォルダを作成します。フォルダ名は以下の規則に従う必要があります。
    - 1文字以上の半角数字で始まること
        - この数字がリポジトリでの資料の**登録番号**となり、**公開する際のURLの一部**として使用されます。たとえば`1001_my_article`というフォルダを作成した場合、そのフォルダの資料は`https://リポジトリのホスト名/1001/ro-crate-preview.html`というURLで公開されます。
        - 登録番号はリポジトリ内で重複していない番号を使用する必要がありますが、連番である必要はなく、リポジトリの運用担当者で規則を決めてかまいません（もちろん連番でもかまいません）。なお、Excelなどの表計算ソフトウェアで資料の一覧を管理する際のトラブルを防ぐため、登録番号の先頭の数字は`0`で始めないことを強くおすすめします。
    - 登録番号の後ろに`_`（半角のアンダースコア）を含めること
    - `_`の後ろの文字は任意の文字列を入力可能
        - 資料名など、わかりやすいものであればなんでもかまいません。

    ここでは`work`フォルダの中に`1001_my_article`フォルダを作ったこととして、以降そのフォルダを`work/1001_my_article`フォルダと記述します。
1. `samples`フォルダの中にあるサンプルのメタデータファイルから、登録する資料の種類に適したものを選んで、`work/1001_my_article`フォルダにコピーします。ファイル名は`jpcoar20.yaml`のままとしてください。
1. `work/1001_my_article`フォルダに、登録したい論文ファイルや研究データファイルをコピーします。ファイル名はなんでもかまいませんが、データを公開するときのURLに使用されるため、英数小文字を使用することをおすすめします。ただし、`work/1001_my_article`フォルダの中にフォルダを作成すると、これ以降の処理が正常に動作しなくなりますので注意してください。
1. メモ帳やVSCodeなどのテキストエディタで`work/1001_my_article`フォルダのメタデータファイル`jpcoar20.yaml`を開き、編集と保存を行ってください。
    - `jpcoar20.yaml`の文字コードはUTF-8としてください。メモ帳など文字コードを選べるテキストエディタで保存する場合は、文字コードがUTF-8になっていることを確認してください。
    - VSCodeで編集すると、メタデータの入力候補の表示やチェックの機能が利用できます（「[VSCodeを使ったメタデータの編集](#vscodeを使ったメタデータの編集)」を参照）。

### コレクションの作成

紀要の巻号や研究プロジェクトなど、資料をまとまりごとに分けて一覧を表示する場合は、コレクションのフォルダを作成します。`work`フォルダの中に、名前が`_`（半角のアンダースコア）で始まるフォルダを作成すると、コレクションとして扱われます。資料のフォルダは、コレクションのフォルダの中に作成します。コレクションのフォルダの中に、さらにコレクションのフォルダを作成することもできます。

`togura generate`コマンドを実行すると、`public/collections`フォルダの中にコレクションのフォルダが`_`を取り除いた名前で作成され、資料へのリンクを表示する一覧ページ`index.html`が出力されます。

| `work`フォルダ | 資料の出力先 | コレクションの一覧ページ |
|---|---|---|
| `work/1001_my_article` | `public/1001` | （なし） |
| `work/_kiyo/1002_my_article` | `public/1002` | `public/collections/kiyo/index.html` |
| `work/_kiyo/_vol1/1003_my_article` | `public/1003` | `public/collections/kiyo/vol1/index.html` |

一覧ページには、そのコレクションに直接登録されている資料と、中にあるコレクションが表示されます。コレクションの名前として、先頭の`_`を1つ取り除いたフォルダ名が表示されます（後述の`collection.yml`でタイトルを設定できます）。資料が100件を超える場合、一覧ページは100件ごとに分かれ、2ページ目以降は`index2.html`、`index3.html`のようなファイル名になります。また、最上位のコレクションの一覧ページ`public/collections/index.html`も作成されます。

コレクションの一覧ページにタイトルと説明を表示するには、コレクションのフォルダの中に`collection.yml`という名前のファイルを作成し、言語コードごとに入力します（例: `work/_kiyo/collection.yml`）。文字コードはUTF-8としてください。サンプルのファイルは`samples/_test_collection`フォルダにあります。

```yaml
title:
  ja: 鳥座大学紀要
  en: Bulletin of Togura University
description:
  ja: 鳥座大学が発行する紀要です。
  en: This is the bulletin of Togura University.
```

- コレクションのタイトルには、`collection.yml`の`title`に**最初に入力した言語**のものを使用します。言語の種類ではなく入力した順序で決まりますので、日本語のタイトルを使用する場合は`ja`を、英語のタイトルを使用する場合は`en`を最初に入力してください。
    - 最初に入力した言語のタイトルは、一覧ページの見出しと、トップページなどからコレクションへのリンクに表示されます。
    - ほかの言語のタイトルは、一覧ページの見出しの下に表示されます。
- `title`を入力しない場合は、先頭の`_`を1つ取り除いたフォルダ名が表示されます。数字のみの場合は、`ja: "2024"`のように引用符で囲んでください。
- `description`は、入力したすべての言語のものが表示されます。HTMLのタグは使用できません。

コレクションの作成にあたっては、以下の点に注意してください。

- 資料のURLにはコレクションの名前が含まれないため、資料を別のコレクションに移動しても、資料のURLは変わりません。
- コレクションの名前は一覧ページのURLの一部になるため、半角英数小文字を使用することをおすすめします。
- 資料の登録番号は、コレクションが異なる場合であっても、リポジトリ全体で重複しない番号を使用してください。
- VSCodeを使用する場合、コレクションの資料の`jpcoar20.yaml`の1行目の`$schema`は、階層が深くなる分だけ`../`を追加してください（例: `work/_kiyo/1002_my_article`では`../../../schema/jpcoar.json`）。
- 名前が半角の数字でも`_`でもない文字で始まるフォルダが`work`フォルダやコレクションのフォルダにある場合、`togura generate`コマンドはエラーになります。
- バージョン0.1.0b5以前のToguraで作成したフォルダでは、`templates`フォルダのテンプレートが古いため、トップページにコレクションが表示されず、コレクションの一覧ページから資料へのリンクも正しく動作しません。「[テンプレートの更新](#テンプレートの更新)」の手順でテンプレートを更新してください。

### 識別子一覧ファイルによるメタデータの一括作成

注意: この機能は現在開発中です。

著者の識別子（ORCIDやresearchmapのURL）を記入したExcelファイルをもとに、その著者の論文のDOIやCiNii ResearchのURLの一覧のExcelファイルを自動的に作成することができます。また、そのExcelファイルをもとに、Toguraのメタデータファイルを一括で作成することができます。  
DOIのある論文については、[OpenAlexのWebAPI](https://help.openalex.org/api/)を用いて、その論文のライセンスやオープンアクセスの状況（ゴールドオープンアクセス・グリーンオープンアクセスなど）の情報を自動的に取得し、Excelファイルに保存します。

実行する前に`togura setup`コマンドを用いて、OpenAlexのAPIキーを設定してください。OpenAlexのAPIキーは、OpenAlexのアカウントを作成後、[設定画面](https://openalex.org/settings/api)で確認できます。  
次に、自機関に所属する研究者のORCIDやresearchmapのURLの一覧を、Excelで作成します。以下のように`url`列を作成し、その列にORCIDやresearchmapのURLを記述します。ここでは`authors.xlsx`という名前で一覧のExcelファイルを作成し、Toguraのフォルダに保存したものとします。

| url |
|----|
| https://orcid.org/0000-0002-9986-7223 |
| https://researchmap.jp/tanabe |

`togura work-file create-by-author-id`コマンドを実行し、DOI・CiNii ResearchのURL一覧と、OpenAlexから取得したオープンアクセスの情報を含むExcelファイルを作成します。以下の例では、Toguraのフォルダにある`authors.xlsx`ファイルの著者情報をもとに、`works.xlsx`が作成されます。

```sh
togura work-file create-by-author-id authors.xlsx works.xlsx
```

`works.xlsx`の書式は以下のようになっています。

| id | url | publication_year | oa_status |
|----|----|----|----|
| | https://cir.nii.ac.jp/crid/1570291227970272256 | 2013 | |
| | https://doi.org/10.5555/12345678 | 2023 | gold |
| | https://doi.org/10.5555/12345679 | 2024 | gold |

このファイルの`id`列に、以下のような書式で登録番号を記入し、Toguraのフォルダに保存します。

| id | url | publication_year | oa_status |
|----|----|----|----|
| 1001 | https://cir.nii.ac.jp/crid/1570291227970272256 | 2013 | |
| 1002 | https://doi.org/10.5555/12345678 | 2023 | gold |
| 1003 | https://doi.org/10.5555/12345679 | 2024 | gold |

登録番号を記入したら、以下のコマンドを実行します。

```sh
togura work-file import works.xlsx
```

実行に成功すると、`work`フォルダに、Excelファイルで指定した登録番号と資料のタイトルを用いてフォルダが作成され、その中にメタデータファイル`jpcoar20.yaml`が保存されます。あとは論文や研究データのファイルをこのフォルダに保存し、適宜メタデータファイルの追記や修正を行ってください。

以下の行は、メタデータファイルを作成せずにスキップします。

- `id`列に登録番号を記入していない行、または登録番号が半角の数字でない行
- `url`列がDOIでもCiNii ResearchのURLでもない行。メタデータは、DOIの場合はOpenAlexから、CiNii ResearchのURL（`https://cir.nii.ac.jp/crid/…`、`https://ci.nii.ac.jp/naid/…`）の場合はCiNii Researchから取得します
- CiNii Researchがアクセスを制限しているなど、CiNii Researchからメタデータを取得できない行
- `work`フォルダに同じ登録番号の資料のフォルダがすでにある行。作成済みのメタデータファイルは上書きしません
- OpenAlexに書誌情報がない行

### リポジトリ公開用ファイルの出力

ターミナルで以下のコマンドを実行し、YAMLで作成したメタデータファイルをHTMLファイルとJPCOARスキーマのXMLファイルに変換します。

```sh
togura generate
```

スクリプトの実行が正常に完了すると、ターミナルに以下のメッセージが表示されます。もしこのメッセージが表示されず、エラーになっている場合は、後述の「[エラーへの対応](#エラーへの対応)」をごらんください。

```
Toguraによるリポジトリの構築処理が完了しました。
```

コマンドの実行中は、処理の進捗状況（処理した資料の件数と、処理中の資料のフォルダ名）がターミナルに表示されます。

また、`public`フォルダの中に以下のファイルとフォルダが作成されます。エクスプローラーなどで`index.html`や`ro-crate-preview.html`ファイルを開き、登録した資料の情報が表示されることを確認してください。

- 登録一覧のHTMLファイル`index.html`
- 登録番号のついたフォルダ
    - `data`: 登録した論文ファイル・研究データファイルを保存するフォルダ
    - `ro-crate-preview.html`: メタデータを表示するためのHTMLファイル。[RO-Crate](https://www.researchobject.org/ro-crate/)の規格に則ったファイル名になっています
    - `ro-crate-metadata.json`: RO-CrateのメタデータJSONファイル
    - `jpcoar20.xml`: JPCOARスキーマのXMLファイル
    - `manifest.json`: [IIIF Presentation API 3.0](https://iiif.io/api/presentation/3.0/)のマニフェストファイル。画像ファイルを登録した資料のみ作成されます

メタデータの編集は`work`フォルダの中のファイルのみを用いて行います。`public`フォルダの中に作成されたファイルは編集しないでください。編集しても、再度`togura generate`コマンドを実行することで上書きされます。

`togura generate`コマンドは、`public`フォルダにコピーした論文ファイル・研究データファイルとJPCOARスキーマのXMLファイルが元のファイルと一致すること（ファイルサイズとSHA-256のチェックサム）を確認します。一致しないファイルがある場合はエラーで終了しますので、該当するファイルを確認してください。詳細は「[エラーへの対応](#エラーへの対応)」を参照してください。

`togura generate`コマンドは、検索エンジン向けに`public`フォルダに`sitemap.xml`（トップページ・一覧ページ・各資料の詳細画面のURL）と`robots.txt`（`sitemap.xml`の場所を記述）も出力します。`robots.txt`はToguraが作成したものだけを上書きし、自分で作成した`robots.txt`がある場合は上書きしません。なお、`robots.txt`はWebサイトの最上位のディレクトリ（例: `https://togura.example.jp/robots.txt`）に設置する必要がありますのでご注意ください。

### リポジトリ公開用ファイルのアップロード

`public`フォルダに保存されたフォルダとファイルの一式を、Webサーバにアップロードします。アップロードの方法は、FTPクライアントやWeb管理画面など、お使いのWebサーバによって異なりますので、サーバの管理者（大学のIT担当部署・レンタルサーバの業者など）におたずねください。

### テンプレートの更新

Toguraを新しいバージョンに更新しても、Toguraのフォルダの`templates`フォルダにあるテンプレート（HTMLファイルの雛形）は自動的には更新されません。テンプレートを更新するには、以下のコマンドを実行します。

```sh
togura setup --update-templates
```

- 内容が最新のものと異なるテンプレートのみを更新します。更新前のテンプレートは、`templates_backup`フォルダの中の、実行した日時のフォルダに保存されます。
- テンプレートを編集していた場合、編集内容は更新後のテンプレートに引き継がれません。`templates_backup`フォルダのファイルを参照して、編集内容を反映し直してください。
- ロゴなどの画像ファイル（`templates/images`フォルダ）と`templates/head_custom.html`は変更しません。

更新が完了したら、`togura generate`コマンドを実行して、公開用のファイルに反映させてください。

### ロゴの変更

ロゴのファイルは`templates/images/logo.png`に保存されています。ロゴを変更するには、このファイルを新しいファイルで上書きしてください。  
ロゴのファイル名は`logo.png`、ファイル形式はpngでなければなりません。

### エンバーゴ期間が終了している資料のチェック

Toguraでは、資料に対してエンバーゴ期間が終了しているかどうかの一括チェックを行うことができます。具体的には、以下の条件にあてはまる資料の一覧を出力することができます。

- メタデータの`access_rights`が`embargoed access`になっている
- メタデータの`date`の`date_type`が`Available`、かつ`date`が実行日以前の日付になっている

`date_type`が`Available`の`date`が複数ある場合は、最も遅い日付で判定します。また、`2016`のような年のみの日付は年の最終日（2016年12月31日）、`2016-04`のような年月のみの日付は月の最終日（2016年4月30日）として判定します。日付として読み込めない値は、警告を表示して判定の対象外とします。

エンバーゴ期間のチェックは`togura check-expired-embargo`コマンドを用いて行います。指定できる項目は以下のとおりです。

- `--dir`: チェック対象のフォルダを指定します。個別の資料のフォルダではなく、`work`フォルダのような、資料の一式が保存されているフォルダを指定してください。指定しない場合、`work`が指定されたものとして動作します。指定したフォルダがない場合はエラーになります。
- `--update`: このオプションが指定された場合、エンバーゴ期間が終了している資料のメタデータファイル`jpcoar20.yaml`に対して、`access_rights`の値を`embargoed access`から`open access`に更新します。更新は確認なしで実行されますので、このオプションを指定する前に、後述の手順で、必ずエンバーゴ期間のチェック結果をテキストファイルに書き出しておいてください。

以下がコマンドの実行例です。

```sh
togura check-expired-embargo

# archiveフォルダの資料をチェック対象とする場合
togura check-expired-embargo --dir archive
```

出力結果は以下のようになります。メタデータに記述した利用可能日（`date_type`に`Available`を指定している`date`）と資料のメタデータの保存場所が、資料のフォルダ名の順に出力されますので、メタデータの`access_rights`の値を`open access`などに変更してください。

```
2016-04-01	work/02_journal_article_embargoed/jpcoar20.yaml
2016-04-01	work/04_journal_article_accepted_embargoed/jpcoar20.yaml
```

出力結果はテキストファイルに書き出すこともできます。以下の実行例は、チェック結果を`expired_embargo.txt`というファイルに書き出す例です。この例では、`expired_embargo.txt`ファイルはToguraのフォルダに保存されます。
- Windowsの場合:
    ```powershell
    togura check-expired-embargo | Tee-Object -FilePath expired_embargo.txt
    ```
- macOSやLinuxの場合:
    ```sh
    togura check-expired-embargo | tee expired_embargo.txt
    ```

メタデータの`access_rights`の更新は、以下のコマンドで一括で行うこともできます。必ず実行前に、エンバーゴ期間の一覧をテキストファイルに保存しておいてください。

```sh
togura check-expired-embargo --update
```

メタデータの更新が完了したら、`togura generate`コマンドで更新を公開用のファイルに反映させてください。

### 公開した資料の取り下げ

1. すでにWebサーバで取り下げ対象の資料を公開している場合、サーバからその資料のフォルダを削除します。
1. `public`フォルダを開き、取り下げ対象の資料のフォルダを削除します。
1. 同様に`work`フォルダを開き、取り下げ対象の資料のフォルダを`archive`フォルダに移動します。
1. 「[リポジトリ公開用ファイルの出力](#リポジトリ公開用ファイルの出力)」の手順に沿って、`togura generate`コマンドを実行し、ファイルを再作成します。
1. 「[リポジトリ公開用ファイルのアップロード](#リポジトリ公開用ファイルのアップロード)」の手順に沿って、再作成したファイルをWebサーバにアップロードします。

### ファイル数とディスク使用量の確認

`work`・`public`・`archive`・`trash`フォルダのファイル数とディスク使用量は、以下のコマンドで確認できます。Webサーバの容量の見積もりなどに利用してください。

```sh
togura stats
```

以下のように出力されます。

```
work: 152ファイル, 1.2 GB (1,288,490,188 バイト)
public: 913ファイル, 1.3 GB (1,395,864,371 バイト)
archive: 12ファイル, 85.3 MB (89,443,532 バイト)
trash: 0ファイル, 0 B (0 バイト)
```

### JPCOARスキーマ・JaLC XMLファイルの出力チェック

Toguraでは、JPCOARスキーマやJaLCのXMLファイルが正しい書式で`public`フォルダに出力されているかどうかを確認することができます。

#### JPCOARスキーマ

JPCOARスキーマのXMLファイルの出力チェックを行うには、事前に以下の準備を行い、スキーマファイルを保存する必要があります。

1. `schema`フォルダの中に`jpcoar`フォルダを作成します。
1. [GitHubのJPCOARスキーマのリポジトリ](https://github.com/JPCOAR/schema)から、「Code」ボタンの「Download ZIP」でzipファイルをダウンロードします。
1. ダウンロードしたzipファイルを展開し、中にある`2.0`フォルダを先ほど作成した`jpcoar`フォルダの中にコピーします。

出力チェックは以下のコマンドで行います。

```sh
togura validate jpcoar20-xml
```

`schema/jpcoar/2.0`フォルダにスキーマファイルがない場合は、以下のメッセージが表示されます。上記の準備を行ってから、再度実行してください。

```
エラー: JPCOARスキーマのXSDが /home/nabeta/togura/schema/jpcoar/2.0/jpcoar_scm.xsd にありません。https://github.com/JPCOAR/schema からファイルをダウンロードし、2.0 フォルダを schema/jpcoar フォルダの中にコピーしてください。
```

出力にエラーがない場合、以下のメッセージが表示されます。

```
ToguraによるJPCOARスキーマXMLファイルのチェックが完了しました。
```

出力にエラーがある場合、以下のようなメッセージが表示されます。

```
以下のJPCOARスキーマXMLファイルにエラーがあります。
/home/nabeta/togura/public/1/jpcoar20.xml
invalid XML syntax: mismatched tag: line 3, column 35
ToguraによるJPCOARスキーマXMLファイルのチェックが完了しました。
3件中1件のJPCOARスキーマXMLファイルにエラーがあります。
```

#### JaLC

JaLCのXMLファイルの出力チェックを行うには、事前に以下の準備を行う必要があります。

1. [JaLCのWebサイト](https://japanlinkcenter.org/top/material/service_technical.html)から、XSDスキーマのzipファイルをダウンロードします。
1. zipファイルを展開すると`XSDスキーマ`という名前のフォルダが作成されますので、そのまま`schema`フォルダの中にコピーします。

出力チェックは以下のコマンドで行います。

```sh
togura validate jalc-xml
```

`schema`フォルダに`XSDスキーマ`フォルダがない場合は、以下のメッセージが表示されます。上記の準備を行ってから、再度実行してください。

```
エラー: JaLCのXSDスキーマが /home/nabeta/togura/schema/XSDスキーマ にありません。JaLCのWebサイトからXSDスキーマのzipファイルをダウンロードし、展開した「XSDスキーマ」フォルダを schema フォルダの中にコピーしてください。
```

出力にエラーがある場合、以下のようなメッセージが表示されます。

```
以下のJaLC XMLファイルにエラーがあります。
/home/nabeta/togura/public/1/jalc.xml
failed validating '' with XsdPatternFacets(['[0-9]+']):

Reason: value doesn't match any pattern of ['[0-9]+']

Schema component:

  <xs:pattern xmlns:xs="http://www.w3.org/2001/XMLSchema" value="[0-9]+" />

Instance type: <class 'xml.etree.ElementTree.Element'>

Instance:

  <year />

Path: /root/body/content/publication_date/year

ToguraによるJaLC XMLファイルのチェックが完了しました。
1件中1件のJaLC XMLファイルにエラーがあります。
```

### 他の機関リポジトリからの移行

Toguraでは、JPCOARスキーマでのOAI-PMHの出力に対応している機関リポジトリから、登録されている資料とメタデータを移行することができます。移行には`togura migrate`コマンドを使用します。

指定できる項目は以下のとおりです。

- `--base-url`（必須）: OAI-PMHのベースURLです。JAIRO Cloudの場合、各リポジトリのトップページのURLに`/oai`を追加したものになります。たとえばリポジトリのトップページのURLが`https://jpcoar.repo.nii.ac.jp`の場合、OAI-PMHのベースURLは`https://jpcoar.repo.nii.ac.jp/oai`になります。
- `--export-dir`（必須）: 取得した資料の本文ファイルとメタデータを保存するフォルダ（ディレクトリ）です。任意の名前のフォルダを指定できます。相対パスの場合は、コマンドを実行したフォルダからのパスになります。絶対パスも指定できます。
- `--date-from`: 移行対象の開始日で、この日よりも後に登録・更新された資料を移行します。`yyyy-MM-dd`（年4桁・月2桁・日2桁の半角数字、半角ハイフン区切り）形式で指定します。指定しない場合、コマンド実行時の30日前の日付が指定されたものとして動作します。
- `--date-until`: 移行対象の終了日で、この日よりも前に登録・更新された資料を移行します。`yyyy-MM-dd`（年4桁・月2桁・日2桁の半角数字、半角ハイフン区切り）形式で指定します。指定しない場合、コマンド実行時の日付が指定されたものとして動作します。
- `--metadata-prefix`: 取得するメタデータの種類です。`jpcoar_1.0`か`jpcoar_2.0`を指定します。指定しない場合、`jpcoar_2.0`が指定されたものとして動作します。
- `--metadata-only`: 本文ファイルをダウンロードせず、JPCOARスキーマのメタデータファイルのみをダウンロードします。
- `--cc-only`: Creative Commonsライセンス（CC0を含む）またはパブリックドメインの資料のみをダウンロードします。それ以外の資料は、本文ファイルもメタデータファイルもダウンロードしません。ライセンスは、移行元のメタデータの権利情報(`dc:rights`)の`rdf:resource`属性に記述されているURL（例: `https://creativecommons.org/licenses/by/4.0/`）で判定します。ライセンスのURLがない資料や、権利情報の文章の中にのみライセンスが記述されている資料は対象になりません。
- `--retries`: 資料の一覧の取得や、本文ファイルのダウンロードに失敗した場合に再試行する回数です。指定しない場合、3回再試行します。`0`を指定すると再試行しません。
- `--timeout`: 資料の一覧（メタデータ）を取得する際に、移行元のサーバの応答を待つ時間（秒）です。指定しない場合、120秒待ちます。本文ファイルのダウンロードには影響しません。

以下がコマンドの実行例です。実際に実行するときには、`--base-url`などを適宜変更してください。また、この実行例では本文ファイルのダウンロードを行うため、実行に長い時間がかかる場合があることにご注意ください。

```sh
togura migrate --base-url https://another.repo.example.ac.jp/oai --export-dir another --date-from 2025-08-01 --date-until 2025-08-31 --metadata-prefix jpcoar_1.0
```

コマンドの実行が完了すると、`--export-dir`で指定したフォルダ（上記の例では`another`）の中に各資料のフォルダが作成され、その中に本文ファイルとメタデータ`jpcoar20.yaml`が保存されています。この各資料のフォルダを`work`フォルダに移動し、`togura generate`コマンドを実行すると、移行した資料がToguraに登録されます。

本文ファイルのURLが別のURLにリダイレクト（転送）される場合は、転送先からダウンロードし、元のURLのファイル名で保存します。ただし、HTML以外のファイルがログイン画面などのHTMLのページに転送された場合は、アクセスが制限されているファイルとみなしてダウンロードせず、警告としてファイルのURLを表示します。

本文ファイルは、受信したデータの大きさが移行元のサーバの応答（`Content-Length`）と一致した場合のみ保存します。通信が途中で切れた場合や、移行元のサーバが混雑している場合（HTTPのステータスコードが429・500・502・503・504の場合）は、2秒・4秒・8秒と待ち時間を倍にしながら、`--retries`で指定した回数まで再試行します。移行元のサーバが待ち時間を指定した場合（`Retry-After`ヘッダ）は、その時間だけ待ちます（いずれも最大60秒）。再試行しても正しくダウンロードできなかったファイルは保存せず、ほかの資料の移行を続けます。移行の完了後、以下のようなエラーが表示された場合は、時間をおいて再度`togura migrate`コマンドを実行してください。再度実行した場合、メタデータと、ダウンロードできたファイルは上書きされます。ダウンロードに失敗したファイルは、保存済みの同じ名前のファイルを上書きしません。

```
エラー: 1件のファイルを正しくダウンロードできませんでした。途中までダウンロードしたファイルは保存していません。時間をおいて、再度 migrate コマンドを実行してください。
  https://another.repo.example.ac.jp/record/1/files/fulltext.pdf（受信中に失敗しました（...））
    保存先: ./another/1_論文のタイトル
```

資料の一覧の取得が、再試行してもタイムアウトした場合は、以下のようなエラーを表示して移行を途中で終了します。それまでに取得した資料は保存されています。`--timeout`の値を大きくするか、`--date-from`と`--date-until`で対象の期間を短くして、再度実行してください。

```
エラー: 移行元のリポジトリから資料の一覧を取得できませんでした（移行元のサーバから120秒以内に応答がありませんでした）。移行は途中で終了しています。--timeout の値を大きくするか、--date-from と --date-until で対象の期間を短くして、再度 migrate コマンドを実行してください。
```

アクセスが制限されているファイルなど、移行元のサーバがファイルを返さなかった（HTTPのステータスコードが200以外で、上記の再試行の対象でない）場合は、再試行せず、警告としてファイルのURLを表示します。必要に応じて、移行元のリポジトリから手動でダウンロードしてください。

指定した期間に登録された資料がない場合、以下のエラーが出力されます。対象の期間を広げて、再度実行してください。

```
NoRecordsMatch: The combination of the values of the from, until, set and
metadataPrefix arguments results in an empty list.
```

### 破損ファイルのチェック

`togura generate`コマンドは、`work`フォルダの資料のフォルダに保存した論文ファイル・研究データファイルのチェックサム（SHA-256）と更新日時を、`checksums`フォルダの`<登録番号>.sha256`というファイルに記録します。2回目以降の実行では、記録と現在のファイルを比べ、ファイルの破損や削除がないことを確認します。

- 新しく追加したファイルは、自動的に記録されます。
- 論文ファイルを新しい版に差し替えた場合など、内容と更新日時がともに変わったファイルは、意図して置き換えたものとみなして、記録を自動的に更新します。この場合、以下のメッセージが表示されます。
    ```
    資料 1001_my_article のファイル fulltext.pdf が置き換えられたため、チェックサムの記録を更新しました。
    ```
- 以下のファイルがある場合は、エラーを表示して終了します。この場合、`public`フォルダのファイルは出力されず、記録も変更されません。
    - 更新日時が変わっていないのに、内容が記録と一致しないファイル（ディスクの故障などで破損した可能性があります）
    - 記録があるのに見つからないファイル
    ```
    エラー: 資料 1001_my_article のファイル fulltext.pdf の内容が、記録したチェックサムと一致しません。ファイルの更新日時は変わっていません。
    ファイルが破損しているか、意図せず削除された可能性があります。バックアップからファイルを復元してください。
    ファイルが正しいことを確認した場合や、ファイルを意図して削除した場合は、以下のコマンドを実行して記録を更新してください。
    togura generate --accept-changes 1001
    ```

ファイルを意図して削除した場合や、エラーになったファイルが正しいことを確認した場合は、`--accept-changes`に登録番号を指定して実行し、記録を現在のファイルで更新します。複数の資料を指定する場合は、`--accept-changes 1001 --accept-changes 1002`のように繰り返して指定します。

```sh
togura generate --accept-changes 1001
```

`checksums`フォルダの記録ファイルは`sha256sum`コマンドと同じ形式です（更新日時は`#`で始まる行に記録しています）。Linuxなど、GNU coreutilsの`sha256sum`コマンドが使える環境では、資料のフォルダで以下のコマンドを実行して、Toguraを使わずに確認することもできます。

```sh
cd work/1001_my_article
sha256sum -c ../../checksums/1001.sha256
```

また、`togura verify`コマンドで、資料のファイルが破損・削除されていないかをいつでも確認できます。

```sh
togura verify
```

このコマンドは以下の内容を確認します。

- `work`・`archive`・`trash`フォルダの資料のファイルを、上記の`checksums`フォルダの記録と比べます。
- `public`フォルダのファイルを、各資料の`ro-crate-metadata.json`に記録した大きさ・チェックサムと比べます。

確認が終わると、以下のように結果が表示されます。エラーがある場合は、バックアップからファイルを復元してください。

```
12件のファイルを確認しました。エラー: 0件、警告: 0件
```

`--remote`を指定して実行すると、`public`フォルダのファイルとWebサーバ上のファイルを比較します。すべてのファイルをダウンロードするため、時間がかかることがあります。

```sh
togura verify --remote
```

特定の資料のみを確認する場合は、`--entry`に登録番号を指定します。複数の資料を指定する場合は、`--entry 1001 --entry 1002`のように繰り返して指定します。

```sh
togura verify --remote --entry 1001
```

### バックアップとリストア

バックアップはToguraのフォルダをコピーするだけで行えます。外付けディスクなどにコピーしておいてください。  
バックアップのファイルが破損していないかは、`--dir`にバックアップのToguraのフォルダを指定して`togura verify`コマンドを実行すると確認できます（「[破損ファイルのチェック](#破損ファイルのチェック)」を参照）。バックアップに含まれる`checksums`フォルダの記録と比べるため、ファイルの更新日時を保持してコピーしてください（エクスプローラーやFinderでのコピーでは保持されます）。以下は、バックアップが`D:\togura-backup`にある場合の例です。

```sh
togura verify --dir D:\togura-backup
```

新しいパソコンでバックアップからのリストア（復元）を行うには、新しいパソコンにToguraを再インストールした後、外付けディスクなどに保存したToguraのフォルダを新しいパソコンにコピーしてください。

### Toguraの更新

ターミナルを起動し、以下のコマンドを実行します。

```sh
uv tool upgrade togura
togura setup --update-templates
```

テンプレートを編集していた場合、編集内容は更新後のテンプレートに引き継がれません。更新前のテンプレートは`templates_backup`フォルダに保存されますので、「[テンプレートの更新](#テンプレートの更新)」を参照して、編集内容を反映し直してください。

Toguraで使用するAPIキー（CiNii ResearchやOpenAlex）やMiradorのURLの更新を行うには、`togura setup`コマンドを再度実行してください。

#### `uv venv`でインストールしたToguraからの移行

バージョン0.1.0b2以前の手順（`uv venv; uv pip install togura`）でToguraをインストールした場合は、以下の手順で移行してください。登録した資料や設定ファイルは、そのまま使用できます。

1. 以下のコマンドでToguraをインストールします。
    ```sh
    uv tool install togura
    ```
1. 以下のコマンドで、テンプレートファイルを更新します。
    ```sh
    togura setup --update-templates
    ```
1. Toguraのフォルダの中にある`.venv`フォルダを削除します。macOSのFinderで表示されない場合は、`Command`+`Shift`+`.`（ピリオド）キーを押すと表示されます。
    - **`.venv`以外のフォルダは削除しないでください。**
1. 以降は、`uv run togura generate`の代わりに`togura generate`のように、`uv run`を付けずにコマンドを実行します。

### エラーへの対応

#### 「uv : 用語 'uv' は、コマンドレット、関数、スクリプト ファイル、または操作可能なプログラムの名前として認識されません。」というエラーになる

uvがインストールされていないか、uvコマンドが認識されていない可能性があります。「[必要なソフトウェアのインストール](#必要なソフトウェアのインストール)」を参照してuvをインストールした後、ターミナルを終了して起動し直してください。VSCodeのターミナルを使用している場合は、VSCodeを再起動してください。

#### 「togura : 用語 'togura' は、コマンドレット、関数、スクリプト ファイル、または操作可能なプログラムの名前として認識されません。」「togura: command not found」というエラーになる

Toguraがインストールされていないか、toguraコマンドが認識されていない可能性があります。以下のコマンドを実行した後、ターミナルを終了して起動し直してください。VSCodeのターミナルを使用している場合は、VSCodeを再起動してください。

```sh
uv tool install togura
uv tool update-shell
```

#### 「設定ファイル config.yaml がありません」というエラーになる

Toguraのフォルダでない場所でToguraを実行しているか、初期設定が完了していない可能性があります。「[Toguraの実行準備](#toguraの実行準備)」を参照して、ターミナルの作業フォルダをToguraのフォルダに変更してください。

#### togura generateコマンドの実行時に、「以下のメタデータの（項目名）にエラーがあります」というエラーになる

メタデータのYAMLファイルに記述の誤りがある可能性があります。エラーメッセージに、エラーの発生しているメタデータの項目名とファイル名が表示されていますので、該当するメタデータのファイルを開き、エラーになっている箇所（VSCodeを使用している場合、赤の波線が表示されています）を確認してください。メタデータを修正したら、再度`togura generate`コマンドを実行してください。

メタデータに誤りが見つからないのに`togura generate`コマンドでエラーになる場合、Toguraの不具合が考えられますので、後述の「[使い方の質問](#使い方の質問)」に記載されている連絡先までお問い合わせください。

#### 「メタデータの文字コードがUTF-8ではありません」というエラーになる

エラーメッセージに表示されたメタデータのファイルが、Shift_JISなどUTF-8以外の文字コードで保存されています。ファイルをテキストエディタで開き、文字が正しく表示されることを確認してから、文字コードをUTF-8にして保存し直してください。メモ帳では、「名前を付けて保存」の画面にある「エンコード」で文字コードを選べます。

#### togura generateコマンドの実行時に、「以下のメタデータにタイトル（title）がないか、書式が正しくありません」というエラーになる

エラーメッセージに表示されたすべてのメタデータのファイルを開き、`title`にタイトルを入力してください。タイトルが数字のみの場合は、`title: "2024"`のように引用符で囲んでください。

#### togura generateコマンドの実行時に、「記録したチェックサムと一致しません」「ファイル（ファイル名）が見つかりません」というエラーになる

資料のファイルが破損しているか、意図せず削除された可能性があります。「[破損ファイルのチェック](#破損ファイルのチェック)」をごらんください。

#### togura generateコマンドの実行時に、「公開用のフォルダへのファイルのコピーに失敗しました」というエラーになる

`public`フォルダにコピーしたファイルが、`work`フォルダの元のファイルと一致していません。ディスクの空き容量が不足しているか、ディスクに問題がある可能性があります。空き容量などを確認して、再度`togura generate`コマンドを実行してください。

#### togura generateコマンドの実行時に、「公開用のフォルダに、work フォルダにないファイル（資料のフォルダ）があります」という警告が表示される

`work`フォルダから削除したファイルや`archive`フォルダに移動した資料のフォルダが、`public`フォルダに残っています。公開を取りやめる場合は、警告に表示されたファイルやフォルダを`public`フォルダから削除し、Webサーバからも削除してください（「[公開した資料の取り下げ](#公開した資料の取り下げ)」を参照）。公開を続ける場合は、`work`フォルダにファイルや資料のフォルダを戻してください。

#### togura generateコマンドの実行時に、"IsADirectoryError:"というエラーになる

資料のフォルダの中に、別のフォルダが作成されている可能性がありますので、削除するか別の場所に移動してください。Toguraでは、資料のフォルダの中にフォルダを作成することはできません。

#### メタデータで記述した項目がHTMLに表示されていない

Toguraの不具合の可能性が高いので、「[使い方の質問](#使い方の質問)」に記載されている連絡先までお知らせください。

#### 上記以外のエラーになる

実行しようとしていた内容とエラーメッセージの全文を、「[使い方の質問](#使い方の質問)」に記載されている連絡先までお知らせください。

### メタデータスキーマの定義ファイルの更新

この作業は開発者が行うもので、メタデータの編集では必要ありません。

1. yqコマンドをインストールします。
    ```sh
    sudo apt-get install yq
    ```
1. [src/togura/schema/jpcoar.yaml](https://github.com/nabeta/togura/blob/main/src/togura/schema/jpcoar.yaml)ファイルを編集します。
1. yqコマンドで`src/togura/schema/jpcoar.yaml`ファイルをJSON Schemaのファイルに変換します。
    ```sh
    yq . src/togura/schema/jpcoar.yaml > src/togura/schema/jpcoar.json
    ```

## TODO

- RO-Crateで出力する項目を追加する
- [JaLCのWebAPI](https://japanlinkcenter.org/top/material/service_technical.html)を用いてDOIを直接付与できるようにする
- JaLCやCrossref、DataCiteの書誌情報を用いて、自動的にメタデータのYAMLファイルを作成する
- [GakuNin RDMのコマンドラインツール](https://support.rdm.nii.ac.jp/usermanual/Setting-07/)と連携して、GakuNin RDMからファイルとメタデータの情報を取得する

## 使い方の質問

使い方やエラーの対応でわからないことがある場合は、[Code4Lib JAPANのDiscord](https://wiki.code4lib.jp/#Code4Lib_JAPAN_Discord)、もしくは[GitHubのIssues](https://github.com/nabeta/togura/issues)でお知らせください。[作者](#作者)にメールを送っていただいてもかまいませんが、返信が遅れる可能性が高いため、できるだけDiscordかGitHubでの連絡をお願いします。

## 参考資料

- [Togura（とぐら、鳥座）: 超省力機関リポジトリ](https://doi.org/10.34477/0002000593) （[COAR Annual Conference 2025](https://coar-repositories.org/news-updates/coar-annual-conference-2025/)のポスター）
- [Hussein Suleman. Designing Repositories in Poor Countries, Open Repositories 2023, 2023.](https://doi.org/10.5281/zenodo.8111568)
    - [Simple DL](https://github.com/slumou/simpledl)
- [Super – Simple – Static – Sustainable: a low resource repository jam](https://or2024.openrepositories.org/program-registration/workshops-and-tutorials/w02/) （Open Repositories 2024のワークショップ）
    - [Super-Simple-Static-Sustainable](https://github.com/OpenRepositoriesConference/Super-Simple-Static-Sustainable) （ワークショップの成果物）
- [阿達 藍留, 山田 俊幸, 大向 一輝. DAKit: 低コストなデータ共有のための静的デジタルアーカイブジェネレータの提案, 情報知識学会誌, 2022, 32巻4号, p.406-409.](https://doi.org/10.2964/jsik_2022_035)
    - [DAKit](https://github.com/utokyodh/dakit)

## 作者

田辺浩介 ([@nabeta](https://github.com/nabeta), nabeta at fastmail dot fm)
