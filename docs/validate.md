# JPCOARスキーマ・JaLC XMLファイルの出力チェック

Toguraでは、JPCOARスキーマやJaLCのXMLファイルが正しい書式で`public`フォルダに出力されているかどうかを確認することができます。

## JPCOARスキーマ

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

## JaLC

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
