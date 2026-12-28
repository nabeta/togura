# エンバーゴ期間が終了している資料のチェック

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
