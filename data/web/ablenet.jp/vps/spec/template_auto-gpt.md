---
url: https://www.ablenet.jp/vps/spec/template_auto-gpt.html
title: Ubntu Desktop 22.04 with Auto-GPT | レンタルサーバー ABLENET®のVPS
updated: 2026-12-18
---
# Ubntu Desktop 22.04 with Auto-GPT | レンタルサーバー ABLENET®のVPS

Ubuntu Desktop 22.04 with AutoGPTのテンプレート提供を終了しました。

### Ubuntu Desktop 22.04 with AutoGPTについて

#### Auto-GPTとは

GPT-4をベースに開発されたオープンソースのPythonアプリケーション(AIエージェント)で、ユーザーか らの指示なしに目標を自律的に解決してくれます。

#### 事前に用意するもの

・OpenAIのAPIキー ・Google Custom Search APIキー ・Custom Search Engine ID

OpenAIのAPIキーの取得方法

1. 以下からOpenAIのAPI管理ページ にアクセスし、【+ Create new secret key】をクリックしてください。 https://platform.openai.com/account/api-keys/ ※OpenAI社のアカウントをお持ちでない場合、アカウントを先に作成してください。

2. Name Optionalは、APIキーの区別用の名前になります。 例:1Auto-GPTと入力後、2【Create secret key】をクリックしてください。

3. 表示される文字列(APIキー)をメモ帳などにコピーしてください。

Google Custom Search APIキーの取得

1. Googleにログインして、以下からGoogle Cloud Platformの管理URLにアクセスしてください。 https://console.cloud.google.com/getting-started?hl=ja ※Googleアカウントをお持ちでない場合、アカウントを先に作成してください。

2. 1利用規約を見て問題なければチェックを入れ、2【同意して続行】をクリックしてください。

3. 【プロジェクトの選択】をクリックしてください。

4. 【新しいプロジェクト】をクリックしてください。

5. 1プロジェクト名を入力してください。 例:Auto-GPT 2場所を【組織なし】にして3【作成】をクリックしてください。

6. 画面右上の【プロジェクトを選択】をクリックしてください。

7. 1画面中央上の検索エンジンにCustom Search APIと入力し、2【検索】をクリックしてください。

8. 【有効にする】をクリックしてください。

9. 1【認証情報】をクリックし、2【認証情報を作成】をクリックして3【APIキー】をクリックしてください。

10. Google Custom Search APIキーが作成されるのでメモ帳などにコピーしてください。

Custom Search Engine IDの取得

1. 以下からプログラム可能な検索エンジンページにアクセスしてください。 https://programmablesearchengine.google.com/about/ 右上の【使ってみる】をクリックしてください。

2. 1検索エンジン名に検索エンジンの名前を入力してください。 例:Auto-GPT 2【ウェブ全体を検索】にチェックを入れ、3【私はロボットではありません】にチェックを入れてください。 4【作成】をクリックしてください。

3. 【カスタマイズ】をクリックしてください。

4. 検索エンジンID(Custom Search API)が作成されるのでメモ帳などにコピーしてください。

### Ubuntu Desktop 22.04 with AutoGPTの利用方法

#### お申し込み~ご利用方法

1. V1~V5プランでいずれかでお申し込みをしてください。 ※V0、Windowsプランは対象外 ※既に申し込み済の方は次の手順から お申し込みはこちら >

2. 申し込み後届くメール(設定完了通知)からABLEパネルにログインし、【初期化】を押してください。 ※VPSの電源をOFFにする必要があります。

3. 起動イメージの上書きの中から、1【Ubuntu Desktop 22.04 with AutoGPT】を選択し、2パスワードを入力後、3【確認】を押してください。 確認で【OK】を押し、最終確認で【実行OK】を押すと初期化が始まります。(約5分)

4. 【初期化が完了したら、電源をオンにする。】にチェックを入れてください。 完了後【OK】を押すとサーバーが起動します。

#### リモートデスクトップで接続

1. リモートデスクトップ接続を立ち上げ、1コンピュータに設定完了通知のサーバー情報にあるIPアドレスを入力し、2【接続】を押してください。

2. 1ユーザー名にubuntu、初期化時に入力したパスワードを入力して2【OK】を押してください。

3. リモートデスクトップ接続後に表示されるデスクトップにあるenv.txtをダブルクリック

4. 8行目(バージョンアップ等で行が異なる場合があります)OPENAI_API_KEY= の your-openai-api-key 部分を事前に用意したAPIキーに書き換えてください。

5. 1Ctrl+Fキーで検索を表示し、2googleと入力後、3【V】をクリックしてください。 4# GOOGLE_API_KEY= の#を削除し、5GOOGLE_API_KEY= の右側に事前に用意した Google Custom Search APIキー を入力してください。 6# GOOGLE_CUSTOM_SEARCH_ENGINE_ID= の#を削除し、7GOOGLE_CUSTOM_SEARCH_ENGINE_ID= の右側に事前に用意した Custom Search Engine ID を入力してください。

6. 1【保存】を押し、2閉じてください。

7. デスクトップにあるautoGPTのアイコンの上で右クリックし、【プログラムとして実行】を押してください。

8. Auto-GPTが起動します。
