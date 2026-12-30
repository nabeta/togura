# インストールと初期設定

## 必要なソフトウェアのインストール

Toguraは、ターミナル（WindowsのPowerShell、macOSの「ターミナル」など）でコマンドを入力して操作します。メタデータの編集には、メモ帳などUTF-8の扱えるテキストエディタを使用します。  
テキストエディタに[Visual Studio Code](https://code.visualstudio.com/)(VSCode)を使用すると、メタデータの入力候補の表示やチェックの機能が使えるようになります。詳細は「[VSCodeを使ったメタデータの編集](vscode.md)」をごらんください。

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
1. 以下のコマンドを実行し、Toguraのバージョンが表示されることを確認します。エラーになる場合は、「[エラーへの対応](troubleshooting.md)」を参照してください。
    ```sh
    togura --version
    ```

## Toguraの実行準備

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
    - アップロード先: `togura publish`コマンドで公開用のファイルをアップロードする、[rclone](https://rclone.org/)の接続先の名前とフォルダです。WebサイトのURLは指定できません。`togura publish`コマンドを使用しない場合は、空欄でかまいません。詳細は「[リポジトリの公開](publish.md#リポジトリ公開用ファイルのアップロード)」をごらんください。
        - 入力例: `myserver:/var/www/html`

リポジトリの名称やAPIキーなど、入力した設定を変更したい場合は、再度`togura setup`コマンドを実行してください。再度実行した場合、設定済みの値が初期値として表示されますので、変更しない項目は空欄のままでかまいません。

- APIキーは画面に表示されませんが、空欄のままにすると設定済みの値がそのまま使われます。
- 作成済みのフォルダやファイル（編集したテンプレートなど）は変更されません。削除したサンプル・テンプレートのファイルは作成し直されます。
- `--skip-config`を指定すると、設定の項目を質問せず、フォルダとファイルのみを作成します。設定ファイル`config.yaml`は作成・変更されません。
    ```sh
    togura setup --skip-config
    ```

## 動作テスト

1. Windowsのエクスプローラーなどで、Toguraのフォルダを開きます。次のフォルダが存在することを確認します。
    - `archive`: 作業済み・取り下げ済みのファイルを保存するフォルダ
    - `checksums`: 資料のファイルのチェックサムの記録を保存するフォルダ（「[破損ファイルのチェック](maintenance.md#破損ファイルのチェック)」を参照）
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
