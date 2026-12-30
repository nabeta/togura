# Togura - 極めてシンプルな機関リポジトリ

Togura（とぐら、[鳥座](https://ja.wiktionary.org/wiki/%E9%B3%A5%E5%BA%A7)）は、極めてシンプルな機関リポジトリを構築するためのアプリケーションです。

![Togura](https://github.com/nabeta/togura/blob/main/src/togura/templates/images/logo.svg?raw=true)

動作例は https://nabeta.github.io/togura/ にあります。  
使い方は[Toguraのドキュメント](https://nabeta.github.io/togura/docs/)をごらんください。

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
- Toguraの画面のデザインを変更するには、HTMLテンプレートファイルを直接編集する必要があります（「[テンプレートの更新](https://nabeta.github.io/togura/docs/customize/#テンプレートの更新)」「[ロゴの変更](https://nabeta.github.io/togura/docs/customize/#ロゴの変更)」を参照）。
- Togura自体に検索機能はありません。作業中のファイルは自分のパソコンの検索機能、公開中のファイルはCiNii Researchなどのハーベスト先や検索エンジンで検索する必要があります。
- Togura自体に利用統計機能はありません。別途Google Analyticsなどのアクセス統計機能を用意する必要があります。
- Toguraには、公開用のファイルをWebサーバにアップロードする`togura publish`コマンドがありますが、研究者が論文や研究データを登録するためのアップロード機能はありません。研究者によるセルフアーカイブを実現するには、別途アップロード用のフォームを用意する必要があります。

## 使い方

インストールの手順や使い方は、[Toguraのドキュメント](https://nabeta.github.io/togura/docs/)をごらんください。

- [インストールと初期設定](https://nabeta.github.io/togura/docs/install/)
- [資料の登録](https://nabeta.github.io/togura/docs/register/)
- [リポジトリの公開](https://nabeta.github.io/togura/docs/publish/)
- [エラーへの対応](https://nabeta.github.io/togura/docs/troubleshooting/)
- [お問い合わせ・参考資料](https://nabeta.github.io/togura/docs/about/)
