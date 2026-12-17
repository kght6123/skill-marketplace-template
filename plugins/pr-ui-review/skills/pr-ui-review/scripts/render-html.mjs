// report.json を読んで、PR の Artifacts に載せる 1 枚の HTML（report.html）を作るファイル。
// HTML は外のファイルを一切読まない作り（CSS は中に書き、画像は data: URI で埋め込む）。
// Artifacts はネットにつながらない枠（iframe）の中で表示されると考え、ボタンの動きは onclick= などの属性だけで書く。

import { readFile, writeFile } from 'node:fs/promises';
// path は「ファイルの場所」を扱う部品。dirname はフォルダ部分、resolve は場所をつなげて絶対の場所にする。
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

// HTML で特別な意味を持つ文字（& < > " '）を、そのまま表示される形（&amp; など）に変える。
// これをしないと、画面名などに < が入っていたときに HTML が壊れたり、悪いコードが動いたりする。
function esc(s) {
    // replace の 2 番目に関数を渡すと、合った文字 c ごとに返した文字で置き換える。
    // { '&': '&amp;', ... }[c] は「辞書から c の値を引く」書き方。
    return String(s ?? '').replace(
        /[&<>"']/g,
        (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
    );
}

const BADGE = { changed: '変更', added: '追加', removed: '削除', unchanged: '変化なし' };

// 画像ファイルを読み、data: URI（画像を文字にして HTML に直接埋め込む形）にする。無ければ null。
async function dataUri(baseDir, file) {
    if (!file) return null;
    // toString('base64') は、バイトの並びを Base64 という文字の形にする。
    const buf = await readFile(resolve(baseDir, file));
    return `data:image/jpeg;base64,${buf.toString('base64')}`;
}

// 見本 1 件分のカード（HTML の文字）を作る。
async function card(s, baseDir, i) {
    // Promise.all([...]) は、複数の非同期処理を同時に動かし、全部終わるのを待つ。結果は配列で返る。
    const [b, h, d] = await Promise.all([dataUri(baseDir, s.base), dataUri(baseDir, s.head), dataUri(baseDir, s.diff)]);
    // 画像が無いときの代わりの表示。
    // cls は img に付ける class。スライダーがこの class で並べて表示の画像を探し、同じ画像を使い回す（HTML に画像を 1 回だけ埋め込むため）。
    const img = (src, alt, cls = '') =>
        src ? `<img class="${cls}" src="${src}" alt="${esc(alt)}">` : `<div class="none">${esc(alt)}なし</div>`;
    // 変更のときだけ「スライダー」と「差分」を出す。追加・削除は片方しか画像が無いため。
    const both = s.status === 'changed';
    // toFixed(2) は小数点以下 2 桁の文字にする。
    const ratio = s.diffRatio != null ? `${(s.diffRatio * 100).toFixed(2)}%` : '';
    // 複数行のテンプレート文字列で HTML を組み立てる。
    // スライダーの img は最初 src が空。ボタンを押したとき、||= で「空のときだけ」並べて表示の画像の src を写す。
    // onclick="..." の中身は、ボタンを押したときに動く短い JavaScript。this は押されたボタン自身。
    // closest('.card') は、いちばん近い親の .card を探す。dataset.mode は data-mode 属性の値。
    return `
<section class="card" id="s${i}" data-mode="side">
  <header>
    <h2>${esc(s.title)} <span class="sep">›</span> ${esc(s.name)}</h2>
    ${s.unstable ? '<span class="ratio">⚠ 画像が落ち着かないまま撮影</span>' : ''}
    <span class="badge ${esc(s.status)}">${BADGE[s.status] ?? esc(s.status)}</span>
    ${ratio ? `<span class="ratio">差分 ${ratio}</span>` : ''}
  </header>
  ${
      both
          ? `<nav>
    <button onclick="this.closest('.card').dataset.mode='side'">並べて表示</button>
    <button onclick="const c=this.closest('.card');c.querySelectorAll('img[data-from]').forEach((i)=>{i.src||=c.querySelector('.side .'+i.dataset.from).src});c.dataset.mode='slider'">スライダー</button>
    <button onclick="this.closest('.card').dataset.mode='diff'">差分</button>
  </nav>`
          : ''
  }
  <div class="view side">
    <figure><figcaption>変更前（base）</figcaption>${img(b, '変更前の画像', 'b')}</figure>
    <figure><figcaption>変更後（head）</figcaption>${img(h, '変更後の画像', 'h')}</figure>
  </div>
  ${
      both
          ? `<div class="view slider">
    <div class="curtain"><img data-from="b" alt="変更前の画像"><div class="top" style="width:50%"><img data-from="h" alt="変更後の画像"></div></div>
    <input type="range" min="0" max="100" value="50" oninput="this.previousElementSibling.querySelector('.top').style.width=this.value+'%'">
    <p class="hint">左が変更後（head）、右が変更前（base）。つまみを動かして見比べます。</p>
  </div>
  <div class="view diff"><figure><figcaption>差分（赤が変わった所）</figcaption>${img(d, '差分画像')}</figure></div>`
          : ''
  }
</section>`;
}

// HTML 全体を作って文字で返す。checklist.mjs の publish から呼ばれる。
export async function renderHtml({ report, reportPath, pr, commentUrl }) {
    // 画像の場所は report.json からの相対の場所なので、report.json のあるフォルダを基準にする。
    const baseDir = dirname(resolve(reportPath));
    const stories = report.stories ?? [];
    // 状態ごとの件数を数える。reduce は配列を 1 つの値にまとめる関数（ここでは数の辞書）。
    // (acc, s) => ... の acc は途中までの結果。(acc[k] ?? 0) + 1 で「今の数 + 1」。
    const count = stories.reduce((acc, s) => ((acc[s.status] = (acc[s.status] ?? 0) + 1), acc), {});
    const targets = stories.filter((s) => s.status !== 'unchanged');
    const unchanged = stories.filter((s) => s.status === 'unchanged');
    const errors = report.errors ?? [];
    // targets.map(...) は Promise の配列になるので、Promise.all で全部待つ。join('') で 1 つの文字にする。
    const cards = (await Promise.all(targets.map((s, i) => card(s, baseDir, i)))).join('');
    // (x ?? '').slice(0, 7) で SHA を先頭 7 文字に短くする。
    const short = (x) => esc((x ?? '').slice(0, 7));
    const link = commentUrl
        ? `<a href="${esc(commentUrl)}" target="_blank" rel="noopener">PR のチェックリスト</a>`
        : 'PR のチェックリスト';

    return `<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>UI Diff #${esc(pr)}</title>
<style>
  /* :root は文書全体。--名前 は CSS の変数。明るい画面と暗い画面で色を変える。 */
  :root { --bg:#fff; --fg:#1f2328; --muted:#59636e; --line:#d1d9e0; --card:#f6f8fa; --accent:#0969da; color-scheme: light dark; }
  @media (prefers-color-scheme: dark) { :root { --bg:#0d1117; --fg:#e6edf3; --muted:#9198a1; --line:#3d444d; --card:#151b23; --accent:#4493f8; } }
  * { box-sizing: border-box; }
  body { margin:0; padding:24px; background:var(--bg); color:var(--fg); font:14px/1.6 system-ui, -apple-system, "Hiragino Sans", sans-serif; }
  h1 { font-size:20px; margin:0 0 4px; }
  .meta { color:var(--muted); margin:0 0 12px; }
  .counts { display:flex; flex-wrap:wrap; gap:8px; margin:0 0 12px; padding:0; list-style:none; }
  .counts li { border:1px solid var(--line); border-radius:999px; padding:2px 12px; }
  .note { border-left:4px solid var(--accent); background:var(--card); padding:8px 12px; margin:0 0 24px; }
  a { color:var(--accent); }
  .card { border:1px solid var(--line); border-radius:8px; background:var(--card); padding:16px; margin:0 0 24px; }
  .card header { display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
  .card h2 { font-size:16px; margin:0; }
  .sep { color:var(--muted); }
  .badge { font-size:12px; border-radius:999px; padding:1px 10px; color:#fff; }
  .badge.changed { background:#bf8700; } .badge.added { background:#1a7f37; } .badge.removed { background:#cf222e; }
  .ratio { color:var(--muted); font-size:12px; }
  nav { display:flex; gap:4px; margin:12px 0; }
  nav button { border:1px solid var(--line); background:var(--bg); color:var(--fg); border-radius:6px; padding:4px 12px; cursor:pointer; font:inherit; }
  /* [data-mode=side] は「data-mode 属性が side の要素」。選ばれたモードのボタンと表示だけを目立たせる。 */
  .card[data-mode=side] nav button:nth-child(1), .card[data-mode=slider] nav button:nth-child(2), .card[data-mode=diff] nav button:nth-child(3) { background:var(--accent); color:#fff; border-color:var(--accent); }
  .view { display:none; margin-top:12px; }
  .card[data-mode=side] .side, .card[data-mode=slider] .slider, .card[data-mode=diff] .diff { display:block; }
  .card[data-mode=side] .side { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
  figure { margin:0; }
  figcaption { color:var(--muted); font-size:12px; margin-bottom:4px; }
  img { display:block; max-width:100%; border:1px solid var(--line); background:#fff; }
  .none { border:1px dashed var(--line); padding:40px; text-align:center; color:var(--muted); }
  .curtain { position:relative; display:inline-block; max-width:100%; }
  .curtain .top { position:absolute; inset:0 auto 0 0; overflow:hidden; border-right:2px solid var(--accent); }
  .curtain .top img { max-width:none; width:auto; }
  .slider input { width:100%; margin-top:8px; }
  .hint { color:var(--muted); font-size:12px; }
  details { border:1px solid var(--line); border-radius:8px; padding:8px 16px; margin-bottom:16px; }
  details li { color:var(--muted); }
</style>
</head>
<body>
<h1>UI レビュー（見た目の差分） #${esc(pr)}</h1>
<p class="meta">base <code>${short(report.baseSha)}</code> → head <code>${short(report.headSha)}</code>・全 ${stories.length} 件の見本を撮影</p>
<ul class="counts">
  <li>変更 ${count.changed ?? 0}</li><li>追加 ${count.added ?? 0}</li><li>削除 ${count.removed ?? 0}</li><li>変化なし ${count.unchanged ?? 0}</li><li>エラー ${errors.length}</li>
</ul>
<p class="note">承認は ${link} のチェックボックスで行います。チェックを入れた画面が承認済みになり、全部そろうと「UI Review」が成功になります。</p>
${targets.length ? cards : errors.length ? '' : '<p>見た目の変化はありません。</p>'}
${
    errors.length
        ? `<details open><summary>⚠ 撮影できなかった見本（${errors.length}）— 承認できず、直るまで「UI Review」は成功になりません</summary><ul>${errors.map((e) => `<li>${esc(e.id)}: ${esc(e.message)}</li>`).join('')}</ul></details>`
        : ''
}
<details><summary>変化なし（${unchanged.length}）</summary><ul>${unchanged.map((s) => `<li>${esc(s.title)} › ${esc(s.name)}</li>`).join('')}</ul></details>
</body>
</html>
`;
}

// 直接動かしたとき（node render-html.mjs --report out/report.json --out out/report.html）の処理。手元での確認用。
if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
    const args = process.argv.slice(2);
    // indexOf は値の位置を返す（無ければ -1）。その次（+ 1）が値。無いときは undefined を返す。
    const get = (k) => (args.includes(`--${k}`) ? args[args.indexOf(`--${k}`) + 1] : undefined);
    const reportPath = get('report');
    const report = JSON.parse(await readFile(reportPath, 'utf8'));
    // ファイルの一番外側で await を書ける（トップレベル await。ES モジュールだけの書き方）。
    const html = await renderHtml({ report, reportPath, pr: get('pr') ?? '', commentUrl: get('comment-url') ?? null });
    await writeFile(get('out') ?? resolve(dirname(reportPath), 'report.html'), html);
}
