# 識別子一覧ファイルによるメタデータの一括作成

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

`works.xlsx`がすでにある場合は、記入した登録番号が失われないよう、エラーになります。別のファイル名を指定するか、上書きしてもよい場合は`--overwrite`オプションを指定してください。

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

OpenAlexに接続できない場合や、OpenAlexのAPIキーが正しくない場合は、途中で終了します。原因を解消して、再度同じコマンドを実行してください。作成済みの資料はスキップし、残りの資料のメタデータファイルを作成します。
