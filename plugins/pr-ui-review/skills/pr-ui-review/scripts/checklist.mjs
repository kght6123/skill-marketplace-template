// 見た目が変わった画面の「承認チェックリスト」を作り、読み取り、状態表示（UI Review）を付けるファイル。
// 前半は「純粋な関数」（入力だけから答えを作り、外へ何も送らない関数）で、テストしやすくしてある。
// 後半は、コマンドとして動かしたときの処理（publish と approve の 2 つ）。

// import { 名前 } from '場所' は、ほかのファイルから export された物を取り込む書き方。
// node: で始まる場所は、Node.js に最初から入っている部品。readFile はファイルを読む関数（Promise 版）。
import { readFile } from 'node:fs/promises';
// fileURLToPath は「file:// の URL」を普通のファイルの場所に変える関数。直接動かされたかを調べるのに使う。
import { fileURLToPath } from 'node:url';
// 同じフォルダの github.mjs から道具を取り込む。./ は「このファイルと同じフォルダ」。
// ここで playwright を取り込まないことが大事。approve は npm ci をしない環境で動くため。
import {
    MARKER,
    findChecklistComment,
    upsertComment,
    publishArtifact,
    setStatus,
    getPermission,
    getPull,
    repo,
} from './github.mjs';

// 状態ごとの日本語の表示名。{ キー: 値 } のオブジェクトを辞書として使う。
const LABEL = { changed: '変更', added: '追加', removed: '削除' };

// 1 行分のチェック項目を見つける正規表現（文字の並びのパターン）。/.../ で囲んで書く。
// ^ は行の頭、\s* は空白 0 個以上、\[( |x|X)\] は [ ] か [x] か [X]、( ) で囲んだ所はあとで取り出せる「グループ」。
// .*? は「何でも、できるだけ短く」、([^\s]+) は「空白以外が 1 文字以上」。
// 末尾の m は「複数行モード（^ を各行の頭に合わせる）」、g は「全部探す」。
const ITEM_RE = /^\s*-\s*\[( |x|X)\].*?<!--\s*story=([^\s]+)\s+hash=([^\s]+)\s*-->/gm;
// head の SHA を書いた目印を探す正規表現。[0-9a-f]+ は 16 進数の文字が 1 個以上。
const HEAD_RE = /<!--\s*ui-review:head=([0-9a-f]+)\s*-->/;

// コメント本文を読んで、head の SHA とチェック項目の一覧を返す。
export function parseChecklist(body) {
    // String(x ?? '') で、null が来ても空の文字として扱う。
    const text = String(body ?? '');
    // 文字列.match(正規表現) は、合った部分を配列で返す（合わなければ null）。[1] は 1 番目のグループ。
    const head = text.match(HEAD_RE);
    // [...文字列.matchAll(正規表現)] は、合った所を全部集めて配列にする（... で並びを配列に広げる）。
    // .map(関数) は、配列の要素を 1 つずつ変換した新しい配列を作る。
    // (m) => ({ ... }) のように、オブジェクトを返すアロー関数は ( ) で囲む（{ } が関数の本体と区別されるように）。
    const items = [...text.matchAll(ITEM_RE)].map((m) => ({
        id: m[2],
        hash: m[3],
        // m[1] が x か X なら「チェック済み」。toLowerCase() は小文字にする。
        checked: m[1].toLowerCase() === 'x',
    }));
    // head ? head[1] : null は「見つかれば SHA、なければ null」。
    return { headSha: head ? head[1] : null, items };
}

// チェック項目の一覧から、状態表示の state と説明文を決める。
export function summarize(items) {
    // hash=error の行は撮影に失敗した見本。チェックしても承認にならない（成功にしない）。
    const errors = items.filter((i) => i.hash === 'error').length;
    items = items.filter((i) => i.hash !== 'error');
    // filter(関数) は条件に合う要素だけを残す。length は個数。
    const done = items.filter((i) => i.checked).length;
    if (errors)
        return { state: 'pending', description: `撮影エラー ${errors} 件・${done}/${items.length} 画面を承認済み` };
    if (items.length === 0) return { state: 'success', description: '見た目の変化はありません' };
    if (done === items.length) return { state: 'success', description: `${done}/${items.length} 画面をすべて承認済み` };
    return { state: 'pending', description: `${done}/${items.length} 画面を承認済み` };
}

// Markdown の中で意味を持つ記号の前に \ を付けて、ただの文字として出す。
// replace(/[...]/g, '\\$&') の $& は「合った文字そのもの」。\\ は \ 1 文字を表す書き方。
function md(s) {
    return String(s).replace(/[\\`*_[\]<>|#]/g, '\\$&');
}

// チェックリストのコメント本文（Markdown）を作る。
// 引数を { stories, headSha, previousBody, artifactsUrl } と分割代入で受け取る。
// errors は撮影に失敗した見本の一覧。= [] は「渡されなければ空の配列」という初期値。
export function buildChecklist({ stories, headSha, previousBody, artifactsUrl, errors = [] }) {
    // 前のコメントで「チェック済み」だった (id, hash) の組を集める。
    // new Set() は「重複しない値の集まり」。has で入っているか調べられる。
    const approved = new Set(
        parseChecklist(previousBody)
            .items.filter((i) => i.checked)
            .map((i) => `${i.id}|${i.hash}`),
    );
    // 変化なし以外の見本（変更・追加・削除）だけを並べる。
    const targets = stories.filter((s) => s.status !== 'unchanged');
    // [ ... ] は配列。あとで join('\n') で改行でつなぐ。
    const lines = [MARKER, `<!-- ui-review:head=${headSha} -->`, '## UI レビュー（見た目の差分）', ''];
    if (targets.length === 0 && errors.length === 0) {
        // push は配列の最後に足す。
        lines.push('この PR では、Storybook の見た目の変化はありません。');
        return lines.join('\n');
    }
    lines.push(
        `見た目が変わった画面が ${targets.length} 件、撮影に失敗した画面が ${errors.length} 件あります。差分は PR の **Artifacts** タブの「UI Diff」で見られます（各自で Feature preview の「Pull Request Artifacts」を有効にしてください）。`,
    );
    // artifactsUrl があるときだけリンクを足す。if (条件) 文 は「条件が true のときだけ文を実行」。
    if (artifactsUrl) lines.push(`→ [Artifacts を開く](${artifactsUrl})`);
    lines.push(
        '',
        '確認できた画面のチェックボックスにチェックを入れると承認になります。すべて承認すると「UI Review」が成功になります。画面がまた変わると、その画面だけ承認が外れます。',
        '',
    );
    // for (const s of 配列) は、配列の要素を 1 つずつ s に入れて繰り返す。
    for (const s of targets) {
        // 削除された見本には head の画像が無いので、hash は 'removed' と決めておく。
        const hash = s.status === 'removed' ? 'removed' : s.headHash;
        // 同じ見本で同じ見た目のときだけ、前のチェックを引き継ぐ。
        const mark = approved.has(`${s.id}|${hash}`) ? 'x' : ' ';
        lines.push(
            `- [${mark}] **${md(s.title)} › ${md(s.name)}**（${LABEL[s.status] ?? s.status}）<!-- story=${s.id} hash=${hash} -->`,
        );
    }
    // 撮影に失敗した見本は、承認できない行として並べる（hash=error。summarize が成功にしない）。
    for (const e of errors) {
        lines.push(
            `- [ ] ⚠ 撮影エラー: ${md(e.id)}（直してから push し直してください）<!-- story=${e.id} hash=error -->`,
        );
    }
    return lines.join('\n');
}

// コマンドの引数（--report a.json --pr 3 など）を { report: 'a.json', pr: '3' } のオブジェクトにする。
function parseArgs(argv) {
    // {} は空のオブジェクト。
    const out = {};
    for (let i = 0; i < argv.length; i++) {
        // startsWith('--') は「-- で始まるか」。
        if (argv[i].startsWith('--')) {
            // slice(2) で先頭の -- を取り除く。out[名前] = 値 で、名前を変数で決めてキーを作る。
            out[argv[i].slice(2)] = argv[i + 1];
            // 値の分も 1 つ進める。
            i++;
        }
    }
    return out;
}

// publish: 撮影のあとに PR のワークフローから呼ぶ。コメント → HTML → Artifact → 状態表示 の順に行う。
async function publish(args) {
    // JSON.parse は JSON の文字をオブジェクトに戻す。'utf8' は文字コードの指定。
    const report = JSON.parse(await readFile(args.report, 'utf8'));
    // Number(...) は文字を数に変える。
    const pr = Number(args.pr);
    const head = args.head;
    const prUrl = `https://github.com/${repo()}/pull/${pr}`;
    const artifactsUrl = `${prUrl}/artifacts`;

    // 前のコメントを探して、チェックを引き継いだ新しい本文を作る。
    const previous = await findChecklistComment(pr);
    const body = buildChecklist({
        stories: report.stories,
        headSha: head,
        previousBody: previous?.body,
        artifactsUrl,
        errors: report.errors ?? [],
    });
    const comment = await upsertComment(pr, body, previous);
    // console.log はログに文字を出す。
    console.log(`チェックリストを更新しました: ${comment.html_url}`);

    // コメントの URL が決まってから HTML を作る（HTML の中にリンクを入れるため）。
    // await import('...') は「必要になったときに取り込む」動的 import。approve のときは読み込まれない。
    const { renderHtml } = await import('./render-html.mjs');
    const html = await renderHtml({ report, reportPath: args.report, pr, commentUrl: comment.html_url });
    // writeFile はファイルに書く関数。args.html があれば保存する（upload-artifact の控え用）。
    if (args.html) {
        const { writeFile } = await import('node:fs/promises');
        await writeFile(args.html, html);
    }

    // Artifact を載せる。プレビュー機能なので、失敗してもジョブは落とさず警告だけ出す。
    // try { ... } catch (e) { ... } は「中でエラーが起きたら catch に飛ぶ」書き方。
    try {
        await publishArtifact({ pr, name: 'UI Diff', type: 'embedded_html', sha: head, body: html });
        // Buffer.byteLength は文字のバイト数。/ 1024 で KB にし、toFixed(0) で小数点を消す。
        console.log(`Artifact「UI Diff」を公開しました（${(Buffer.byteLength(html) / 1024).toFixed(0)} KB）`);
    } catch (e) {
        // ::warning:: で始めると、GitHub の画面に警告として出る。
        const msg = `Artifact の公開に失敗しました: status=${e.status} body=${e.text ?? e.message}`;
        console.log(`::warning::${msg}`);
        // GITHUB_STEP_SUMMARY は、ジョブの「Summary」画面に出す文章を書き足すファイルの場所。あるときだけ書く。
        if (process.env.GITHUB_STEP_SUMMARY) {
            const { appendFile } = await import('node:fs/promises');
            // appendFile は、ファイルの最後に書き足す。
            await appendFile(
                process.env.GITHUB_STEP_SUMMARY,
                `\n### ⚠ UI Diff の Artifact を公開できませんでした\n\n${msg}\n\nチェックリストと状態表示は更新済みです。差分は upload-artifact の控え（report.html）で確認できます。\n`,
            );
        }
    }

    // 状態表示は、新しいコメントのチェック状況から決める。
    const { state, description } = summarize(parseChecklist(body).items);
    await setStatus(head, state, description, artifactsUrl);
    console.log(`UI Review: ${state}（${description}）`);
}

// approve: コメントのチェックボックスが編集されたときに、issue_comment のワークフローから呼ぶ。
async function approve() {
    // GITHUB_EVENT_PATH は、起きたイベントの中身（JSON）が置かれたファイルの場所。
    const event = JSON.parse(await readFile(process.env.GITHUB_EVENT_PATH, 'utf8'));
    // 分割代入で、event から issue、comment、sender を取り出す。
    const { issue, comment, sender } = event;
    // 条件をひとつずつ確かめ、合わなければログを出して何もせず終わる（return）。
    if (!issue?.pull_request) return console.log('PR のコメントではないので何もしません');
    if (comment?.user?.login !== 'github-actions[bot]') return console.log('ボットのコメントではないので何もしません');
    if (!(comment.body ?? '').includes(MARKER)) return console.log('チェックリストのコメントではないので何もしません');

    // チェックを入れた人が、書き込み以上の権限を持つか確かめる。
    const perm = await getPermission(sender.login);
    // [ ... ].includes(値) は「配列にその値が入っているか」。
    if (!['admin', 'maintain', 'write'].includes(perm)) {
        return console.log(`${sender.login} の権限が ${perm} のため、承認として扱いません`);
    }

    const parsed = parseChecklist(comment.body);
    const pull = await getPull(issue.number);
    // コメントが古い head 用なら（新しい push の撮影待ちなど）、状態は変えない。
    if (pull.head.sha !== parsed.headSha) {
        return console.log(
            `コメントの head（${parsed.headSha}）が PR の今の head（${pull.head.sha}）と違うため、何もしません`,
        );
    }
    const { state, description } = summarize(parsed.items);
    await setStatus(pull.head.sha, state, description, `${pull.html_url}/artifacts`);
    console.log(`UI Review: ${state}（${description}）`);
}

// このファイルがコマンドとして直接動かされたときだけ、下を実行する（テストから import されたときは動かさない）。
// import.meta.url はこのファイル自身の URL、process.argv[1] は動かされたファイルの場所。
if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
    // process.argv.slice(2) で、node とファイル名を除いた引数だけにする。[mode, ...rest] は「最初の 1 つと残り」に分ける分割代入。
    const [mode, ...rest] = process.argv.slice(2);
    // 呼ぶ関数を選ぶ。どちらでもなければエラー。
    const run = mode === 'publish' ? () => publish(parseArgs(rest)) : mode === 'approve' ? approve : null;
    if (!run) {
        console.error(
            '使い方: checklist.mjs publish --report out/report.json --pr N --head SHA --html out/report.html | checklist.mjs approve',
        );
        // process.exit(1) は「失敗として終わる」。
        process.exit(1);
    }
    // .catch(関数) は Promise がエラーになったときの処理。エラーを出して失敗として終わる。
    run().catch((e) => {
        console.error(e);
        process.exit(1);
    });
}
