# StudyLink

高校生同士で勉強の質問や学習方法を共有するFlask製掲示板アプリです。

## 実装済み

- ユーザー登録・ログイン・ログアウト
- パスワードのハッシュ化保存
- 投稿作成・一覧・詳細・自分の投稿削除
- 科目カテゴリー、キーワード検索、学年別絞り込み
- コメント
- いいね（同じユーザーによる重複いいねを防止）
- 投稿者本人による解決済み切り替え
- マイページ
- いいね数順のランキング
- POSTフォームのCSRF対策

## ローカルでの起動方法（Windows / VS Code）

PowerShellでStudyLinkフォルダーを開き、次を実行します。

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

`.env.example` をコピーして `.env` を作成し、`SECRET_KEY` を長いランダムな文字列に変更してください。アプリ起動時に `.env` が読み込まれます。

```powershell
Copy-Item .env.example .env
notepad .env
python app.py
```

`.env` の `SECRET_KEY` を必ず自分だけが知る長いランダムな文字列に変更してください。

ブラウザで `http://127.0.0.1:5000` を開きます。データベースは初回起動時に `instance/studylink.db` として自動作成されます。

## Azure公開前の注意

Azure App Service（Linux）では、起動コマンドの例として `gunicorn --bind=0.0.0.0 --timeout 600 app:app` を設定します。`SECRET_KEY`、`DATABASE_PATH`、`COOKIE_SECURE=1` はAzureのアプリ設定に登録します。

- `SECRET_KEY` はAzureのアプリ設定（環境変数）に登録し、ソースコードやGitHubに書かないでください。
- HTTPSで公開するときは `COOKIE_SECURE=1` を設定してください。
- このサンプルはSQLiteを使います。Azure App ServiceでSQLiteを使う場合は、永続化される保存先（Linux App Serviceなら `/home` 配下など）を `DATABASE_PATH` に設定してください。複数インスタンス運用や本格運用では、Azure Database for PostgreSQLなどの外部データベースを推奨します。
- Azureの発行プロファイル、SASトークン、接続文字列、実際の `.env` はPublicリポジトリにコミットしないでください。
- 現段階では、管理者向け通報確認画面、勉強記録、プロフィール編集、投稿編集は未実装です。

## 安全上の注意

メールアドレスはログイン用途のみで、画面には表示しません。パスワードはハッシュ化して保存し、投稿・コメントはログインユーザーのみ可能です。投稿削除と解決状態の変更は投稿者本人だけが実行できます。HTMLはJinjaの自動エスケープを利用して表示します。

実際に高校生が利用する公開サービスにする場合は、管理者による通報対応・不適切投稿の削除手順・利用規約・プライバシーポリシーなどを追加してください。
