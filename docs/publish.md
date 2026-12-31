# リポジトリの公開

## リポジトリ公開用ファイルの出力

ターミナルで以下のコマンドを実行し、YAMLで作成したメタデータファイルをHTMLファイルとJPCOARスキーマのXMLファイルに変換します。

```sh
togura generate
```

スクリプトの実行が正常に完了すると、ターミナルに以下のメッセージが表示されます。もしこのメッセージが表示されず、エラーになっている場合は、後述の「[エラーへの対応](troubleshooting.md)」をごらんください。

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

`togura generate`コマンドは、`public`フォルダにコピーした論文ファイル・研究データファイルとJPCOARスキーマのXMLファイルが元のファイルと一致すること（ファイルサイズとSHA-256のチェックサム）を確認します。一致しないファイルがある場合はエラーで終了しますので、該当するファイルを確認してください。詳細は「[エラーへの対応](troubleshooting.md)」を参照してください。

`togura generate`コマンドは、検索エンジン向けに`public`フォルダに`sitemap.xml`（トップページ・一覧ページ・各資料の詳細画面のURL）と`robots.txt`（`sitemap.xml`の場所を記述）も出力します。`robots.txt`はToguraが作成したものだけを上書きし、自分で作成した`robots.txt`がある場合は上書きしません。なお、`robots.txt`はWebサイトの最上位のディレクトリ（例: `https://togura.example.jp/robots.txt`）に設置する必要がありますのでご注意ください。

メタデータの`access_rights`が`embargoed access`で、利用可能日（`date_type`が`Available`の`date`）を過ぎていない資料は、エンバーゴ期間中とみなします。エンバーゴ期間中の資料は、メタデータのみを出力し、`work`フォルダに論文ファイル・研究データファイルがあっても、`public`フォルダへのコピーやリンクの出力を行いません。利用可能日がない場合や、日付として読み込めない場合も、エンバーゴ期間中とみなします。日付の判定方法は「[エンバーゴ期間が終了している資料のチェック](embargo.md)」と同じです。

- エンバーゴ期間が終了しても、ファイルは自動では公開されません。利用可能日以降に、再度`togura generate`コマンドを実行し、出力されたファイルをWebサーバにアップロードしてください。
- `access_rights`が`restricted access`の資料は、利用可能日にかかわらず、常にエンバーゴ期間中の資料と同じ扱いとし、ファイルを公開しません。ファイルを公開する場合は、`access_rights`を`open access`などに変更してください。
- 以前に出力したファイルが`public`フォルダに残っている場合は、警告が表示されます。ファイルは自動では削除されませんので、`public`フォルダとWebサーバから削除してください。

## リポジトリ公開用ファイルのアップロード

`public`フォルダに保存されたフォルダとファイルの一式を、Webサーバにアップロードします。FTP・SFTPクライアントなどを使用するる方法と、`togura publish`コマンドを使用する方法があります。

### FTP・SFTPクライアントによるアップロード

[FFFTP](https://github.com/ffftp/ffftp/releases)や[WinSCP](https://winscp.net/eng/docs/lang:jp)などのFTP・SFTPクライアントを使用して、Webサーバにファイルをアップロードします。アップロードの方法は、FTP・SFTPクライアントやWeb管理画面など、お使いのWebサーバによって異なりますので、サーバの管理者（大学のIT担当部署・レンタルサーバの業者など）におたずねください。

### togura publishコマンドによるアップロード

`togura publish`コマンドは、[rclone](https://rclone.org/)を使用して、SFTP・FTP・WebDAV・Amazon S3などに対応したサーバにファイルをアップロードします。

1. [rcloneのWebサイト](https://rclone.org/install/)の手順に沿って、rcloneをインストールします。rcloneがインストールされていない場合、`togura publish`コマンドはエラーになります。
    - Windowsの場合は、rcloneのWebサイトからZIPファイルをダウンロードして展開し、中にある`rclone.exe`をToguraのフォルダに保存します。または、`winget install Rclone.Rclone`コマンドでインストールすることもできます。
1. 以下のコマンドを実行し、アップロード先のWebサーバを接続先として登録します。サーバのホスト名やユーザ名などは、サーバの管理者におたずねください。パスワードなどの認証情報はrcloneの設定ファイルに保存され、Toguraの設定ファイルには保存されません。
    ```sh
    rclone config
    ```
    Windowsで`rclone.exe`をToguraのフォルダに保存した場合は、PowerShellで以下のように実行します。
    ```powershell
    .\rclone config
    ```
1. `togura setup`コマンドを再度実行するか、設定ファイル`config.yaml`を編集し、アップロード先（`publish_destination`）を設定します。`接続先の名前:フォルダ`の形式で、登録した接続先の名前と、Webサーバの公開用のフォルダを指定します。`https://`や`sftp://`で始まるURLや、rcloneの[接続文字列](https://rclone.org/docs/#connection-strings)は指定できません（接続文字列は`--destination`でのみ指定できます）。
    ```yaml
    publish_destination: myserver:/var/www/html
    ```
1. 以下のコマンドを実行し、アップロードの対象になるファイルを確認します。この時点では、ファイルはアップロードされません。
    ```sh
    togura publish --dry-run
    ```
1. 以下のコマンドを実行し、ファイルをアップロードします。
    ```sh
    togura publish
    ```

一時的に別の場所にアップロードする場合は、`togura publish --destination testserver:/var/www/html`のように、アップロード先を指定します。

`togura publish`コマンドは、アップロード先のファイルを削除しません。`public`フォルダにないファイルをアップロード先から削除するには、`--delete`を指定します。

```sh
togura publish --delete --dry-run
togura publish --delete
```

**`--delete`を指定すると、`.htaccess`を除き、Webサーバに直接設置したファイルなど、`public`フォルダにないファイルはすべて削除されます。**必ず`--dry-run`を付けて実行し、削除されるファイルを確認してください。残しておきたいファイルは、あらかじめ`public`フォルダにも保存してください。

Webサーバに直接設置した`.htaccess`は、サブフォルダにあるものも含めて削除されません。不要になった場合は、Webサーバから直接削除してください。`public`フォルダに`.htaccess`がある場合は、ほかのファイルと同様にアップロードされ、同じ場所にあるWebサーバの`.htaccess`は上書きされます。

エンバーゴ期間中の資料のファイルが`public`フォルダに残っている場合、`togura publish`コマンドはアップロードを行わずにエラーで終了します。表示されたファイルを削除し、`togura generate`コマンドを実行してから、再度アップロードしてください。

取り下げた資料など、`work`フォルダにない資料のフォルダが`public`フォルダに残っている場合も、同様にエラーで終了します。取り下げた資料の場合は、表示されたフォルダを`public`フォルダとWebサーバから削除してください。公開を続ける場合は、資料のフォルダを`work`フォルダに戻してください。その後、`togura generate`コマンドを実行してから、再度アップロードしてください。

## 公開した資料の取り下げ

1. すでにWebサーバで取り下げ対象の資料を公開している場合、サーバからその資料のフォルダを削除します。`togura publish --delete`コマンドを使用する場合は、最後のアップロードの際に削除されますので、この手順は不要です。
1. `public`フォルダを開き、取り下げ対象の資料のフォルダを削除します。
1. 同様に`work`フォルダを開き、取り下げ対象の資料のフォルダを`archive`フォルダに移動します。
1. 「[リポジトリ公開用ファイルの出力](#リポジトリ公開用ファイルの出力)」の手順に沿って、`togura generate`コマンドを実行し、ファイルを再作成します。
1. 「[リポジトリ公開用ファイルのアップロード](#リポジトリ公開用ファイルのアップロード)」の手順に沿って、再作成したファイルをWebサーバにアップロードします。
1. 資料が減って一覧ページの数が少なくなった場合、`togura generate`コマンドは不要になった一覧ページ（`index3.html`など）を`public`フォルダから削除し、警告を表示します。警告に表示されたファイルには取り下げた資料の情報が残っている可能性がありますので、Webサーバからも削除してください。`togura publish --delete`コマンドでアップロードした場合は、Webサーバからも削除されます。
