---
url: https://www.ablenet.jp/rentalserver/support/site_check.html
title: ドメイン移管前のサイトの確認方法 | サポートページ | ABLENET®レンタルサーバー | さらに高速な共用サーバー
updated: 2026-12-18
---
# ドメイン移管前のサイトの確認方法 | サポートページ | ABLENET®レンタルサーバー | さらに高速な共用サーバー

### ドメイン移管前のサイトの確認方法

ドメイン情報が伝播するまでアップロードしたサイトの確認は、設定完了通知の仮ウェブページのURLでご確認いただけますが、下記方法でもご確認いただけます。 複数ドメインの移管前のサイトも下記方法でご確認いただけます。

#### Windowsの場合

1. Chromeを開いている場合は全て終了してください。

2. スタートボタンの上で右クリックし、検索を押してください。 検索ボックスに「コマンドプロンプト」と入力してコマンドプロンプトを立ち上げてください。

3. コマンドプロンプトに下記コマンドを例を参考にして入力してください。(ダブルクォーテーションも必要です。) コマンド " chromeをインストールしている場所 " --host-resolver-rules=" MAP 確認したいドメイン名 FTPホスト名 " 例 ●サーバーログイン情報(設定完了通知) chromeをインストールしている場所 : C:\Program Files (x86)\Google\Chrome\Application\chrome.exe 確認したいドメイン名 : testablenet.jp FTPホスト名/SSHホスト名 : december.ablenetuser.ne.jp コマンド入力例 " C:\Program Files (x86)\Google\Chrome\Application\chrome.exe " --host-resolver-rules="MAP testablenet.jp december.ablenetuser.ne.jp "

4. 入力後Enterキーを押してください。

5. 立ち上がってくるchromeに確認したいドメインを入力してアクセスしてください。

6. ブラウザを閉じるまで有効です。
