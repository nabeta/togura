# VSCodeを使ったメタデータの編集

テキストエディタにVSCodeを使用してメタデータファイル`jpcoar20.yaml`を編集すると、以下の機能が利用できます。

- 一部のメタデータ項目名の最初の数文字を入力すると、自動的に入力候補が表示されます。
- JPCOARスキーマに適合しないメタデータを記述している場合、赤色の波線が表示されます。

また、VSCodeに内蔵されているターミナルでToguraのコマンドを実行することもできます。VSCodeを使用する場合は、「[Toguraの実行準備](install.md#toguraの実行準備)」が終わった後に、以下の手順で準備を行います。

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
