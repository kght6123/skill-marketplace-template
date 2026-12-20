---
name: manga-planner
description: 漫画に詳しくない人でも、選択肢を選んでいくだけで日本式の4コマ・8コマ・1ページ・2ページ漫画（起承転結・コマ割り・ショット・台詞・吹き出し・擬音）を設計できる対話型スキル。設計書（spec.json）とネーム画像（SVG）を作り、MOSS-Image 用の Layout 下書き（moss-image-prompt-craft に渡す）か、MiniMax-H3-Image 用の英文プロンプトに変換する。漫画（4コマ・8コマ・1ページ・2ページ・見開き）を作りたい、ネーム・コマ割り・漫画の話を考えたい、MOSS や H3-Image で漫画を作りたいと頼まれたら必ず使う（「manga planner」と名前で呼ばれたときも）。画像生成AIで漫画を作る前に、話とコマ割りを固めたいときにも積極的に使う。
---

# 漫画プランナー

ユーザーは漫画に詳しくない。**考えるのは Claude、ユーザーは選ぶだけ**。各ステップで候補を出し、選んでもらって次へ進む。出来上がるのは画像ではなく、モデルに依存しない **漫画の設計書（spec.json）** と、その確認用の **ネーム画像（SVG）** 。生成用のプロンプトは設計書から作る。

現在の対応: **4コマ・8コマ（4コマ×2列）・1ページ・2ページ** ／ 出力先 **MOSS-Image・MiniMax-H3-Image**。H3（動画）への出力はまだない。頼まれたらそう伝え、静止画を H3-Image か MOSS で作るか聞く。2ページは横長の1枚（2304×1632）で生成し、あとで中央で左右に切る。

## 選択肢の出し方

AskUserQuestion がある環境では、それで出す（1回に最大4問、各2〜4択）。各 option の label は短い日本語、description に一言の説明。「Other」欄で自由に書き込めることを一言添える。AskUserQuestion がない環境では、番号付きリストをテキストで出して返事を待つ。

ユーザーが「おまかせ」と答えたら、Claude が一番良いと思う案を選び、選んだものを1行で伝えて先へ進む。

## 流れ

### Step 1: 基本設定（1回でまとめて聞く）

題材がメッセージに書いてあればそれを使う（なければ Step 3 で引く）。4つの質問を1回の AskUserQuestion で聞く。形式とコマ割りは **1つの質問** で決め、質問を2往復にしない。

| 質問 | 選択肢 |
|---|---|
| 形式とコマ割り | 4コマ（縦・タイトルあり `yonkoma-title`）／8コマ（4コマ×2列 `hachikoma-title`）／1ページ（基本の6コマ `page-basic-6`）／2ページ（最初とオチが大ゴマ `spread-open-end-10`） |
| ジャンル | `pick.py --category genre --n 4` で引いた4つ |
| オチの型 | `pick.py --category ending --n 4` で引いた4つ |
| 色 | モノクロ／フルカラー（細かい画風は Step 5） |

候補を引くコマンド（`<このスキルのディレクトリ>` は SKILL.md のあるディレクトリの絶対パス）:

```bash
python3 -I <このスキルのディレクトリ>/scripts/pick.py --category genre --n 4
python3 -I <このスキルのディレクトリ>/scripts/pick.py --category ending --n 4
```

- 出力は1行1候補の TSV（category, key, ja_name, description, en）。label に `ja_name`、description に `description` を入れる。spec の `genre` / `ending` には `key` を入れる
- 「Other」欄で「別の候補」と打てば、その質問だけ `--exclude` に出した key を入れて引き直す。自由入力の希望はそのまま使う
- スクリプトが使えない環境では `references/catalog.tsv` を読み、自分でランダムに選ぶ
- SNSに載せると言われていたら、1ページの選択肢を「正方形のコマ4つ（SNS向け `page-square-4`）」に入れ替える
- メッセージに見せ方の希望があれば、その希望に合うテンプレートを選択肢に入れる（例:「オチを大きく」→ `page-big-ending-5`、「見開きの大ゴマ」→ `spread-climax-8`、「横長のバナー」→ `yonkoma-wide`）
- 8コマの組み立て（2本立て／前後編）と、2ページの見せ方（見開き `spread`／めくり `turn`）は、ここでは聞かない。Step 3 のネタ案で決める

### Step 2: 登場人物

| 質問 | 選択肢 |
|---|---|
| 人数 | 1人／2人（3人は Other。4コマでは2人までがおすすめ） |
| 見た目の決め方 | おまかせ／言葉で指定する／character-look-picker・outfit-picker で選ぶ |

- おまかせなら、ジャンルに合う見た目を Claude が決めて1行で伝える
- ピッカーを選んだら、そのスキルで決めた結果を受け取って使う
- 各キャラについて `name`（日本語の呼び名）、`look_ja`、`look_en`（髪型・髪色・服・持ち物の3〜4特徴。`references/direction.md` §6）を決める。動物や物も、演技するなら1人として数える

### Step 3: ネタを選ぶ

ネタの材料をランダムに引き、`references/story-structures.md` の型で **3案** に組み立てる。3案は材料の組み合わせを変え、似た話にしない。

```bash
python3 -I <このスキルのディレクトリ>/scripts/pick.py --category theme   --n 3   # 題材（ユーザーが題材を言っていれば引かない）
python3 -I <このスキルのディレクトリ>/scripts/pick.py --category setting --n 3   # 舞台
python3 -I <このスキルのディレクトリ>/scripts/pick.py --category twist   --n 3   # 転の仕掛け
```

- 1案に、題材・舞台・転の仕掛けを1つずつ使う。案の頭に使った材料を短く書く（例「題材: こたつ／舞台: 和室／仕掛け: 動物のしわざ」）。Step 1 のジャンルとオチの型は全案に使う
- 各案は「タイトル＋起・承・転・結を各1行（台詞つき）」。8コマなら1案に2本分（右の列→左の列）。1ページ・2ページなら、テンプレートのコマ数に合わせて各コマ1行で書き、大ゴマに何を描くかを先に決める（`story-structures.md` §7・§8）
- 8コマと2ページでは、各案の頭に組み立ても書く。8コマは「2本立て」か「前後編」（§6）、2ページは「見開き」か「めくり」（§8）。案ごとに話に合うほうを Claude が決め、選ばれた案のものを spec に使う（2ページは `page_turn`）。`spread-climax-8` は見開き専用なので、全案を見開きにする
- 選択肢は3案＋「別の3案を出して」。「別の3案」なら、出した材料の key を `--exclude` に入れて引き直す。選ばれた案の一部だけ直したいと言われたら、そこだけ直して再提示する

### Step 4: コマの演出を確認する

`references/direction.md` を読み、各コマの shot・angle・キャラの動き・吹き出しの種類・擬音を Claude が決めて、次の表で見せる。

| コマ | 出来事 | ショット／アングル | 台詞（吹き出し） | 擬音 |
|---|---|---|---|---|

選択肢: このままでOK／台詞を変えたい／絵の見せ方を変えたい／話を選び直す。変更があれば直して再提示する。台詞はユーザーの言葉を一字一句変えずに使う。

### Step 5: 画風

`pick.py --category style --n 3` で画風を3つ引き、「art-style-picker で選ぶ」を加えて4択にする。Step 1 の色と合わないもの（モノクロなのにフルカラーの画風など）は引き直す。選ばれた行の `en` 列を `style_en` に入れる。「別の候補」なら除外付きで引き直す。

### Step 6: 設計書とネームを作る

1. 作業ディレクトリに `manga/<題材の英小文字スラッグ>/spec.json` を書く。書式は作例（4コマ `examples/neko-satsuei.spec.json`、8コマ `examples/zaitaku.spec.json`、1ページ `examples/jisui.spec.json`、2ページ `examples/amagasa.spec.json`）と下の「spec の項目」に合わせる
2. 同梱スクリプトで検査とネーム出力をする。スクリプトのパスは作業ディレクトリではなく、この SKILL.md のあるディレクトリから解決し、絶対パスで実行する:

```bash
python3 -I <このスキルのディレクトリ>/scripts/manga_layout.py check   spec.json
python3 -I <このスキルのディレクトリ>/scripts/manga_layout.py preview spec.json --output name.svg
```

3. 「エラー」が出たら spec を直して再実行する。台詞が長すぎるエラーは、勝手に削らず、改行・吹き出しの分割・言い換えの候補を選択肢で出す。「注意」は直すか、意図どおりなら残す
4. `name.svg` をユーザーに見せる（画像として送れる環境なら送る）。ネームでは、灰色の点線の箱がキャラの位置、楕円が吹き出し（雲形は心の声）、赤字が擬音、下の灰色の文字がコマ番号・役割・演出。コマに収まらないメモは「…」で省略される（SVG をブラウザで開き、文字にマウスを乗せると全文が出る）
5. 選択肢: このままでOK／コマ割りを変える／台詞や演出を直す。「コマ割りを変える」なら、同じ形式のテンプレートを3つ引いて選択肢にする（4つ目は「別の候補」）。正方形を使っているなら `--square`、そうでなければ `--no-square` を付ける:

   ```bash
   python3 -I <このスキルのディレクトリ>/scripts/pick.py --layouts --format <format> --n 3 --exclude <今の layout>
   ```

   出力は format, key, label_ja, note_ja, コマ数。2ページは、1ページのテンプレートの組み合わせ（`spread-<1ページ目>--<2ページ目>`）も出る。コマ数が変わるときは、コマの配分を直して Step 4 の表を見せ直し、Step 6 をやり直す

### Step 7: 生成用に変換する

出力先を選択肢で聞く: MOSS-Image／MiniMax-H3-Image。会話の中で使うモデルが出ていれば聞かずにそれを使う。

#### MOSS-Image の場合

```bash
python3 -I <このスキルのディレクトリ>/scripts/manga_layout.py moss spec.json --output moss-draft.json
```

`moss-draft.json` は moss-image-prompt-craft の「編集用ドラフト」の形式。moss-image-prompt-craft スキルの §4 の手順（`compile_prompt.py` でコンパイル）と §6 の納品フォーマットで仕上げる。そのスキルが入っていなければ、次で入れるよう案内する:

```bash
npx skills add kght6123/skill-marketplace-template --skill moss-image-prompt-craft
```

2ページは、2ページ分を横長の1枚（2304×1632）として生成する。1枚で生成するので、ページの間でキャラの見た目がずれにくい。生成した画像を中央で左右に切り、**右半分を1ページ目、左半分を2ページ目** にする（どちらも 1152×1632、普通の漫画のページと同じ縦横比）。ネームの赤い点線が切る位置。切るコマンドの例（ffmpeg）:

```bash
ffmpeg -i spread.png -vf "crop=iw/2:ih:iw/2:0" page1.png
ffmpeg -i spread.png -vf "crop=iw/2:ih:0:0" page2.png
```

`spread-climax-8` の下半分の大ゴマは、切ると2ページに分かれる（本の見開きと同じ）。

#### MiniMax-H3-Image の場合

```bash
python3 -I <このスキルのディレクトリ>/scripts/manga_layout.py h3image spec.json --output h3-image.md
```

`h3-image.md` は minimax-h3-image-prompt-craft の出力形式（英文プロンプトのコードブロック、`Aspect ratio`、`推奨サイズ`）。そのスキルの「最終チェック」で確かめてから渡す。H3-Image には座標を渡せないので、コマの位置・大きさ・読む順、吹き出しと擬音のコマ内の位置を英文で書いている。台詞・擬音・タイトルは日本語のまま引用符に入る。

- 推奨サイズはテンプレートの縦横比のまま約16MP（両辺32の倍数）。メモリが足りなければ比を変えずに約4MPまで下げてよい
- MiniMax API では、推奨サイズをそのまま `size`（`"幅x高さ"`）に渡す。`aspect_ratio` は使わない。`Aspect ratio` の「約」は目安にすぎない。API の `size` は 655,360〜20,000,000 px、比は 1:3〜3:1 で、推奨サイズはこれに入る
- prompt expander（PE）は切る。ComfyUI の T2I テンプレートは prompt expander を OFF にする。ComfyUI の Image Edit テンプレート（`ref_image` があるとき）は「Boolean (Enable PE?)」ノードを OFF にする
- MiniMax API の T2I は `disable_prompt_enhanced: true` にする。編集（`/v1/images/edits`）は常に拡張され、切れない。コマの位置の文が書き換えられることがある。`ref_image` を使うなら、PE を切れるローカルの ComfyUI のほうが設計どおりになりやすい
- 細長4コマ（`yonkoma-slim`, 1:4）と横4コマ（`yonkoma-wide`, 10:3）は H3-Image の 1:3〜3:1 に入らないので、エラーになる。エラーに出た候補のテンプレートに変えて Step 6 からやり直すか、MOSS で作る
- キャラの立ち絵があれば `characters[].ref_image` にパスを入れる。プロンプトが参照つき（Edit）の書き方になり、公式どおり1段落になる。出力の「参照画像」の行の順に `<Picture 1>`, `<Picture 2>`… として渡す。ComfyUI の Image Edit テンプレートでは、1つ目の Load Image が `<Picture 1>`、次が `<Picture 2>`。最大16枚。立ち絵のないキャラは `look_en` の言葉で描く
- 立ち絵は短辺 1024 px 以上にする（顔を似せたいなら 2048 px 以上）。長辺:短辺は 4:1 まで。外れるとスクリプトが注意を出す。相対パスは spec.json のあるフォルダから探す。見つからなくても注意だけ（ComfyUI の input フォルダのパスでもよい）
- T2I（`disable_prompt_enhanced: true`）では、プロンプトの先頭の約 4096 トークンより後ろが切られる（公式 API）。参照つき（Edit）の上限は公式に書かれていないが、長いプロンプトは崩れやすい。日本語は1字およそ1トークン。スクリプトは見積もりが 3600 トークンを超えると注意を出す。そのときは `acting_en` や `background_en` を短くする
- 立ち絵が PNG・JPEG 以外（WebP・HEIC など）だと大きさを読めないので、スクリプトは注意を出す。1辺 128〜8192 px、長辺:短辺 4:1 まで、短辺 1024 px 以上かを手で確かめる
- 2ページは MOSS と同じく横長1枚で生成し、中央で左右に切る（右半分が1ページ目。切る幅は出力の「生成後」の行）
- 文字が多い画像は結果がぶれるので、2〜4枚出して選ぶ（MiniMax API は `n` で 1〜10 枚）。コマ割りが崩れたら、コマ数の少ないテンプレートにする

そのスキルが入っていなければ、次で入れるよう案内する:

```bash
npx skills add kght6123/skill-marketplace-template --skill minimax-h3-image-prompt-craft
```

コマ割り・台詞・演出を直すときは、`moss-draft.json` や `h3-image.md` ではなく **spec.json を直して Step 6 から再実行** する（座標や位置の文はスクリプトが毎回作り直す）。

## spec の項目

| 項目 | 必須 | 内容 |
|---|---|---|
| `format` | ○ | `yonkoma` / `hachikoma` / `page` / `spread` |
| `page_turn` | 2ページは○ | `spread`（見開き）/ `turn`（めくり） |
| `layout` | ○ | `assets/layouts.json` のキー（その format 用のもの） |
| `title` | タイトル枠ありなら○ | 画像に描くタイトル（日本語のまま）。枠が1つなら文字列、2つ以上なら読む順のリスト（8コマは右の列が先） |
| `genre` / `ending` | | 記録用（`story-structures.md` の値） |
| `color` | | `monochrome`（既定）/ `full-color` |
| `style_en` | ○ | 画風を英語1文 |
| `characters[]` | ○ | `id`・`name`・`look_ja`・`look_en`。最大3人。H3-Image では任意で `ref_image`（立ち絵の画像のパス） |
| `panels[]` | ○ | テンプレートのコマ数分を読む順に。下の表 |

| panels の項目 | 必須 | 内容 |
|---|---|---|
| `role` | ○ | 4コマは順に `ki` `sho` `ten` `ketsu`。8コマはそれを2回（右の列、左の列）。1ページ・2ページは起→承→転→結の順で、同じ役割が続いてよい（4つとも1コマ以上。2ページは2ページ通しで数える） |
| `beat_ja` | ○ | そのコマで起きることを日本語1行 |
| `shot` / `angle` | shotは○ | `direction.md` §1・§2 の値（angle 既定は `eye-level`） |
| `background_en` | 起は推奨 | 場所・背景を英語で |
| `effects_en` | | 集中線などの効果を英語で |
| `cast[]` | | `id`・`acting_en`（動作と表情を英語で）・`acting_ja`（ネーム用の短いメモ）。最大2人。先に話す人が右に配置される |
| `balloons[]` | | `speaker`（cast の id。narration は不要）・`type`・`text`。最大2つ、読む順に書く |
| `sfx[]` | | `text`、任意で `caption_en` |

`*_en` は英語で書く（生成モデルには英語が安定する）。画像に描く文字（`title`・`text`）は日本語のまま。

## 仕上げに伝えること

1. 決まった内容の要約（タイトル・起承転結を各1行・キャラ）
2. 作ったファイルのパス（spec.json・name.svg・moss-draft.json か h3-image.md）
3. 仕上げたプロンプト（MOSS は moss-image-prompt-craft の納品フォーマット、H3-Image は h3-image.md の中身）
4. 次の一手を1つ（例: 「文字が崩れたら、吹き出しの台詞を短くして再生成」）

## 保守

- コマ割りを増やすときは `assets/layouts.json` にテンプレートを足す（幅・高さは16の倍数、座標は左上原点のピクセル `[x0, y0, x1, y1]`）。1ページのテンプレート（正方形以外）を足すと、2ページの組み合わせも自動で増える
- 選択肢の候補を増やすときは `references/catalog.tsv` に行を足すだけでよい（列: category, key, ja_name, description, en。en は style だけ必須）
- テスト: `python3 -I scripts/test_manga_layout.py`
