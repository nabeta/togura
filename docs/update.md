# アップデート

Toguraのアップデートを行うには、ターミナルを起動し、以下のコマンドを実行します。

```sh
uv tool upgrade togura
togura setup --update-templates --update-schema
```

テンプレートを編集していた場合、編集内容は更新後のテンプレートに引き継がれません。更新前のテンプレートは`templates_backup`フォルダに保存されますので、「[テンプレートの更新](customize.md#テンプレートの更新)」を参照して、編集内容を反映し直してください。

Toguraで使用するAPIキー（CiNii ResearchやOpenAlex）やMiradorのURLの更新を行うには、`togura setup`コマンドを再度実行してください。

## `uv venv`でインストールしたToguraからの移行

バージョン0.1.0b2以前の手順（`uv venv; uv pip install togura`）でToguraをインストールした場合は、以下の手順で移行してください。登録した資料や設定ファイルは、そのまま使用できます。

1. 以下のコマンドでToguraをインストールします。
    ```sh
    uv tool install togura
    ```
1. 以下のコマンドで、テンプレートファイルとメタデータの定義ファイルを更新します。
    ```sh
    togura setup --update-templates --update-schema
    ```
1. Toguraのフォルダの中にある`.venv`フォルダを削除します。macOSのFinderで表示されない場合は、`Command`+`Shift`+`.`（ピリオド）キーを押すと表示されます。
    - **`.venv`以外のフォルダは削除しないでください。**
1. 以降は、`uv run togura generate`の代わりに`togura generate`のように、`uv run`を付けずにコマンドを実行します。
