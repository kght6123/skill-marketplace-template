---
name: pr-ui-review
description: PRのStorybookの見た目の差分を撮影して、GitHubのPull request artifactsに載せ、Chromaticのように画面ごとにチェックを付けて承認できるようにするスキル。同梱のスクリプトとワークフローのひな形を対象のリポジトリにコピーし、設定を合わせて下書きPRを出す。外部サービスは使わず、GitHub Actionsだけで動く。ユーザーが「PRでUIの差分を見たい」「Chromaticみたいに画面ごとに承認したい」「Storybookの見た目の差分をPRに出して」「Pull request artifacts」「UIの差分をArtifactsで」「ビジュアルリグレッションをGitHubだけで」「見た目の変化をPRでレビューしたい」「スクショの差分をPRに出したい」「pr-ui-review」などと言ったら必ず使う。Storybookのあるリポジトリで、見た目の変更を承認してからマージしたいときにも積極的に使う。
argument-hint: "[対象リポジトリのパス | 空なら今のリポジトリ]"
---

# pr-ui-review

PRのたびに、元（base）と最新（head）のStorybookを撮影して見比べる。
変わった画面の比較ページを、PRのArtifactsタブに載せる。
PRには、変わった画面のチェックリストをコメントで書く。
チェックを全部付けると、コミットの状態「UI Review」が成功になる。
Chromaticの承認の流れを、GitHubだけで再現する。

## 前提

- Storybookがあり、ビルドすると `index.json` を出力すること（Storybook 7以降）。
- CIでNode 20以降が使えること。
- Playwrightが devDependencies にあること。
  - 対象の package.json に `playwright` が無いときは、足す必要がある。
  - これはユーザーのプロジェクトを変えるインストールなので、必ず先にユーザーの了承を取る。

## 手順

1. 同梱の `scripts/` の5ファイルを、対象リポジトリの `scripts/ui-review/` にコピーする。中身は変えない。
2. 同梱の `templates/` の2ファイルを、対象リポジトリの `.github/workflows/` にコピーする。
3. `ui-review.yml` のジョブの `env:` にある2つを合わせる。
   - `STORYBOOK_BUILD`: Storybookを作るコマンド。既定は `npm run build-storybook`。`bash -c` で動かすので、`&&` や引用符を含む任意のシェルのコマンド行を書ける。
   - `STORYBOOK_OUT`: その出力フォルダ。リポジトリのルートからのパスで書く（例: モノレポなら `packages/ui/storybook-static`）。既定は `storybook-static`。baseのビルドも、baseのworktreeの中で同じパスを使う。
4. Nodeとパッケージマネージャーを確かめる。
   - `node-version` を、リポジトリの `.nvmrc` や `engines` に合わせる。
   - `npm ci` は2か所ある（headの依存を入れる手順と、baseのworktreeでビルドする手順）。両方を直す。
   - pnpmなら:
     - `actions/setup-node` の前に `pnpm/action-setup` を足す。
     - `cache: npm` を `cache: pnpm` にする。
     - `npm ci` を2か所とも `pnpm install --frozen-lockfile` にする。
     - Playwrightのインストールを `pnpm exec playwright install --with-deps chromium` にする。
   - yarn（berry）なら:
     - `cache: npm` を `cache: yarn` にする。
     - `npm ci` を2か所とも `yarn install --immutable` にする。
     - Playwrightのインストールを `yarn playwright install --with-deps chromium` にする。
   - Storybookを別のチェック（例: Chromatic）ですでにビルドしているリポジトリでも、このワークフローはheadとbaseの2回ビルドし直す。CIの時間が増えることを伝える。
5. `playwright` が無ければ、了承を取ってから devDependencies に足す。
6. ブランチを切り、下書きPRを出す。
7. 最初の実行を確かめる。
   - 何も変えていない画面が「変化あり」になっていないかを見る。
   - なっていたら、`UI_REVIEW_NOISE_PIXELS` を上げる（下の「設定」を参照）。

## 承認の仕組み

- `github-actions[bot]` が、PRにチェックリストのコメントを書く。
- レビューする人は、画面ごとにチェックを付ける。
- コメントが書き換わると `ui-review-approve.yml` が動く。
- 全部チェックが付くと、コミットの状態「UI Review」が成功になる。
- チェックが数えられるのは、書き込み・maintain・admin の権限がある人だけ。
- 新しいpushでも、画面の見た目のハッシュが同じなら、チェックは引き継がれる。
- 撮影に失敗した画面は、承認できない。

## ユーザーに伝える制限

- Pull request artifacts は、2026-12-15からのパブリックプレビュー。
- 見る人はそれぞれ、Feature preview で「Pull Request Artifacts」を有効にする必要がある。
- 承認のワークフローは、既定のブランチに入ってから動く。`issue_comment` のワークフローは、既定のブランチのファイルだけが使われるため。
- マージを本当に止めるには、ルールセットかブランチ保護で、コミットの状態「UI Review」を必須のステータスチェックにする。ジョブ「UI Review capture」ではない（ジョブは撮影が終われば成功になり、承認を待たない）。
- 組織やリポジトリの設定「Workflow permissions」が読み取りだけだと、YAMLの `permissions:` はそれを超えられない。コメント・状態・Artifactsを書けないので、Settings → Actions → General を確かめる。
- プライベートリポジトリでこれを使うには、GitHub Pro か有料の組織プランが要る。
- フォークからのPRでは動かない。
- baseのビルドに失敗すると、全部の画面が「追加」として出る。

## 設定

| 設定 | 既定 | 変える場所 |
|---|---|---|
| `UI_REVIEW_NOISE_PIXELS`（ノイズとみなす画素数の上限） | 50 | `ui-review.yml` の撮影の手順の `env:`（コメントを外す） |
| `TOLERANCE`（1画素の色の違いを許す幅） | 16 | `capture.mjs` |
| `CONCURRENCY`（同時に撮影する数） | 4 | `capture.mjs` |
| 時計の固定 | 2026-01-01T09:00+09:00 | `capture.mjs` の `FIXED_TIME` |
| タイムゾーン・言語 | Asia/Tokyo・ja-JP | `capture.mjs` の `timezoneId`・`locale` |

## 仕組み

| ファイル | 役割 |
|---|---|
| `scripts/capture.mjs` | baseとheadのStorybookを撮影し、見比べて `report.json` を作る |
| `scripts/render-html.mjs` | 比較ページ（`report.html`）を作る |
| `scripts/checklist.mjs` | チェックリストのコメント・Artifacts・状態表示を更新する。承認の数え直しもする |
| `scripts/github.mjs` | GitHub APIを呼ぶ小さな部品 |
| `scripts/checklist.test.mjs` | チェックリストのテスト（`node --test`） |
| `templates/ui-review.yml` | PRのたびに撮影・比較・公開をする |
| `templates/ui-review-approve.yml` | チェックリストのコメントが書き換わったら、状態「UI Review」を付け直す |
