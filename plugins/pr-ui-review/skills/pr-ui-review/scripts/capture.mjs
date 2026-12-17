// base（PR の元のコミット）と head（PR の最新のコミット）の Storybook を、見本（story）ごとに撮影して見比べるファイル。
// 使い方: node scripts/ui-review/capture.mjs --base <base の storybook-static> --head <head の storybook-static> --out <出力先>
// 出力: out/report.json（結果の一覧）と out/images/*.jpg（変わった見本の画像）。

// node:http は Web サーバーを作る部品。createServer でサーバーを作る。
import { createServer } from 'node:http';
// mkdir はフォルダを作る、stat はファイルの情報を得る関数。
import { readFile, writeFile, mkdir, stat } from 'node:fs/promises';
// join は場所をつなげる、extname は拡張子（.js など）を取り出す、normalize は ../ などを整理する。
import { join, resolve, extname, normalize, sep } from 'node:path';
// createHash はハッシュ（中身から作る短い指紋のような値）を作る関数。同じ画像なら同じ値になる。
import { createHash } from 'node:crypto';
// playwright はブラウザを動かす部品。chromium は Chrome と同じ中身のブラウザ。
import { chromium } from 'playwright';

// ノイズとみなす画素数の上限。環境変数 UI_REVIEW_NOISE_PIXELS で変えられる（既定 50）。
// 縮小したサムネイル画像のまわりなどで、数画素だけ描画がぶれることがあるため。
// Number.parseInt は文字列を整数に変える関数。第 2 引数 10 は 10 進数の意味。
const parsedNoise = Number.parseInt(process.env.UI_REVIEW_NOISE_PIXELS ?? '', 10);
// Number.isInteger は整数かどうかを調べる。数字でない値（NaN）や負の数なら既定の 50 を使う。
const NOISE_PIXELS = Number.isInteger(parsedNoise) && parsedNoise >= 0 ? parsedNoise : 50;

// 拡張子ごとの Content-Type（ブラウザに「これは何のファイルか」を伝える値）。
const TYPES = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.mjs': 'text/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.gif': 'image/gif',
    '.webp': 'image/webp',
    '.ico': 'image/x-icon',
    '.woff': 'font/woff',
    '.woff2': 'font/woff2',
    '.ttf': 'font/ttf',
    '.map': 'application/json',
    '.txt': 'text/plain; charset=utf-8',
};

// 動きを止める CSS。アニメーションや点滅するカーソルで、撮るたびに画像が変わるのを防ぐ。
const FREEZE_CSS = `*, *::before, *::after {
  animation-duration: 0s !important; animation-delay: 0s !important; animation-iteration-count: 1 !important;
  transition-duration: 0s !important; transition-delay: 0s !important; caret-color: transparent !important;
}`;

// 1 色（R・G・B・A のどれか）の差がこれ以下なら「同じ」とみなす。文字のにじみなどの小さな揺れを無視するため。
const TOLERANCE = 16;
// 同時に開くページの数。多すぎると CI のマシンが重くなる。
const CONCURRENCY = 4;

// コマンドの引数を { base, head, out } にする（checklist.mjs と同じ考え方）。
function parseArgs(argv) {
    const out = {};
    for (let i = 0; i < argv.length; i++) if (argv[i].startsWith('--')) out[argv[i].slice(2)] = argv[++i];
    // ++i は「先に 1 足してから使う」。値の分を飛ばす。
    return out;
}

// フォルダの中身を配る小さな Web サーバーを作り、{ url, close } を返す。フォルダが無ければ null。
async function serve(dir) {
    // .catch(() => null) で「無ければエラーではなく null」にする。
    const info = await stat(join(dir, 'index.json')).catch(() => null);
    if (!info) return null;
    const root = resolve(dir);
    // createServer((req, res) => ...) の req は届いた要求、res は返す応答。
    const server = createServer(async (req, res) => {
        try {
            // new URL(...) で要求の URL を分解する。pathname は ? より前の道の部分。
            const { pathname } = new URL(req.url, 'http://x');
            // decodeURIComponent で %20 などを元の文字に戻し、normalize で ../ を整理する。
            let file = normalize(join(root, decodeURIComponent(pathname)));
            // root の外のファイル（../../ で外に出る要求）は配らない。
            if (file !== root && !file.startsWith(root + sep)) {
                res.writeHead(403).end();
                return;
            }
            // フォルダが指定されたら index.html を返す。
            if ((await stat(file).catch(() => null))?.isDirectory()) file = join(file, 'index.html');
            const body = await readFile(file);
            // TYPES[拡張子] が無ければ application/octet-stream（よく分からないバイト列）とする。
            res.writeHead(200, { 'Content-Type': TYPES[extname(file).toLowerCase()] ?? 'application/octet-stream' });
            res.end(body);
        } catch {
            // catch のあとに ( ) を書かないと、エラーの中身を使わない書き方になる。ファイルが無いときは 404。
            res.writeHead(404).end();
        }
    });
    // new Promise((ok) => ...) で「listen が終わったら ok を呼ぶ」待ち合わせを作る。
    // ポート 0 は「空いている番号を OS に選んでもらう」。127.0.0.1 は自分のマシンだけから見える住所。
    await new Promise((ok) => server.listen(0, '127.0.0.1', ok));
    const { port } = server.address();
    return { url: `http://127.0.0.1:${port}/`, close: () => new Promise((ok) => server.close(ok)) };
}

// index.json を読み、type が 'story' の見本だけを id → 見本 の Map（辞書）にして返す。
async function loadStories(dir) {
    try {
        const json = JSON.parse(await readFile(join(dir, 'index.json'), 'utf8'));
        // Object.values は、オブジェクトの値だけを配列にする。
        // new Map(配列) は [キー, 値] の組の配列から辞書を作る。
        return new Map(
            Object.values(json.entries ?? {})
                .filter((e) => e.type === 'story')
                .map((e) => [e.id, e]),
        );
    } catch {
        // base のビルドが失敗したときなど。空の辞書を返し、全部「追加」扱いにする。
        return new Map();
    }
}

// sha256 の 16 進数の文字を作る。digest('hex') で 0-9a-f の文字にする。
const sha256 = (buf) => createHash('sha256').update(buf).digest('hex');

// 時計を止める日時。「3 日前」のような相対の日付が、撮るたびに変わらないようにする。
const FIXED_TIME = new Date('2026-01-01T09:00:00+09:00');
// Storybook の描画（play 関数も含む）が終わったことを表す段階の名前（Storybook 8 以降の StoryRender.phase）。
const DONE_PHASES = ['completed', 'finished', 'errored', 'aborted'];

// 1 つの見本を、毎回まっさらな利用者（context）で開いて、ページ全体の PNG を撮る。
// 戻り値は { png, unstable }。unstable は「何度撮っても画像が落ち着かなかった」印。
async function shoot(browser, baseUrl, id) {
    // newContext は、クッキーや保存データが別々の利用者を作る。毎回作るので、base と head の間で保存データがもれない。
    // timezoneId と locale で、時刻と言語の表示を CI のマシンに関係なく日本にそろえる。
    const context = await browser.newContext({
        viewport: { width: 1280, height: 800 },
        deviceScaleFactor: 1,
        reducedMotion: 'reduce',
        timezoneId: 'Asia/Tokyo',
        locale: 'ja-JP',
    });
    // try { ... } finally { ... } は「途中でエラーが起きても、最後に必ず finally を動かす」書き方。context を必ず閉じる。
    try {
        // clock.setFixedTime は、Date.now() などが返す時刻を固定する。setTimeout などのタイマーは普通に進む。
        await context.clock.setFixedTime(FIXED_TIME);
        const page = await context.newPage();
        // encodeURIComponent で id を URL に安全に入れる。
        await page.goto(`${baseUrl}iframe.html?id=${encodeURIComponent(id)}&viewMode=story`, {
            waitUntil: 'networkidle',
            timeout: 30000,
        });
        // addStyleTag で動きを止める CSS を足す。
        await page.addStyleTag({ content: FREEZE_CSS });
        // waitForFunction は「この関数が true を返すまで待つ」。Storybook の描画と play 関数が終わるまで待つ。
        // window.__STORYBOOK_PREVIEW__?.currentRender?.phase は、今の描画の段階。?. で途中が無くてもエラーにしない。
        // 最大 10 秒で時間切れ。古い Storybook などで値が無いときも、時間切れのあと撮影は続ける。
        await page
            .waitForFunction((done) => done.includes(window.__STORYBOOK_PREVIEW__?.currentRender?.phase), DONE_PHASES, {
                timeout: 10000,
                polling: 100,
            })
            .catch(() => console.log(`::notice::描画の完了を確認できないまま撮影します ${id}`));
        // evaluate は、ブラウザの中で関数を動かす。document.fonts.ready はフォントの読み込みが終わるのを待つ Promise。
        await page.evaluate(() => document.fonts.ready);
        // ページ内のすべての <img> の読み込みと decode（画面に出せる形への変換）が終わるのを待つ。
        // Promise.race は、先に終わった方の結果を使う。ここでは最大 5 秒で打ち切り、止まらないようにする。
        await page.evaluate(() =>
            Promise.race([
                // document.images はページ内の <img> の一覧。[...x] で配列に変えて map を使えるようにする。
                Promise.all(
                    [...document.images].map((img) =>
                        // complete は読み込みが終わったか。終わっていれば decode を待つ。失敗しても catch で無視する。
                        img.complete
                            ? img.decode().catch(() => {})
                            : // まだなら load（成功）か error（失敗）のどちらかが起きるまで待つ。once: true は 1 回だけ反応する指定。
                              new Promise((r) => {
                                  img.addEventListener('load', r, { once: true });
                                  img.addEventListener('error', r, { once: true });
                              }),
                    ),
                ),
                // setTimeout で 5 秒後に終わる Promise。
                new Promise((r) => setTimeout(r, 5000)),
            ]),
        );
        // 画像が落ち着くまで撮り直す。続けて撮った 2 枚がまったく同じなら「落ち着いた」とみなす。
        // play 関数のあとの通信（保存ボタンなど）が終わる前に撮ってしまうのを防ぐ。
        let prev = null;
        for (let i = 0; i < 8; i++) {
            // fullPage: true はスクロールしないと見えない所まで撮る。
            const png = await page.screenshot({ fullPage: true, animations: 'disabled', caret: 'hide' });
            // Buffer の equals は、バイトが 1 つ残らず同じかを比べる。
            if (prev && prev.equals(png)) return { png, unstable: false };
            prev = png;
            // waitForTimeout(200) は 200 ミリ秒待つ。
            await page.waitForTimeout(200);
        }
        // 8 回撮っても落ち着かなければ、最後の 1 枚を使い、unstable の印を付ける。
        return { png: prev, unstable: true };
    } finally {
        await context.close();
    }
}

// 承認に使う「見た目の指紋」を作る。生の PNG のバイトではなく、
// 1/4 に縮めて、色を 16 段階に丸めた（>> 4）画素から作るので、文字のにじみ程度の揺れでは変わらない。
async function visualHash(page, png) {
    const data = await page.evaluate(async (b) => {
        const img = new Image();
        // await new Promise(...) で画像の読み込みを待つ。
        await new Promise((ok, ng) => {
            img.onload = ok;
            img.onerror = ng;
            img.src = `data:image/png;base64,${b}`;
        });
        // Math.ceil は小数点以下を切り上げる。最低 1 画素にする。
        const w = Math.max(1, Math.ceil(img.width / 4));
        const h = Math.max(1, Math.ceil(img.height / 4));
        const c = document.createElement('canvas');
        c.width = w;
        c.height = h;
        const ctx = c.getContext('2d');
        // drawImage(img, x, y, 幅, 高さ) で縮めて描く。
        ctx.drawImage(img, 0, 0, w, h);
        const px = ctx.getImageData(0, 0, w, h).data;
        // >> 4 は「2 進数で右に 4 けたずらす」。0〜255 の色を 0〜15 に丸める。
        // Array.from(配列, 関数) で、丸めた値の普通の配列にして Node.js 側へ返す。
        return { w, h, px: Array.from(px, (v) => v >> 4) };
    }, png.toString('base64'));
    // 大きさも指紋に含める（大きさが違えば別の見た目）。Uint8Array.from で数の配列をバイト列にする。
    return sha256(Buffer.concat([Buffer.from(`${data.w}x${data.h}:`), Uint8Array.from(data.px)])).slice(0, 12);
}

// ブラウザの中の canvas（絵を描ける板）で 2 枚の画像を見比べる。
// 戻り値: 違う画素の数、全体の割合、差分画像と base/head の JPEG（data URI）。
async function compare(page, basePng, headPng) {
    // ブラウザの中の関数には、文字（Base64）として画像を渡す。
    return page.evaluate(
        // async ({ b, h, tol }) => { ... } は、引数のオブジェクトを分割代入で受け取る非同期のアロー関数。
        async ({ b, h, tol }) => {
            // 画像を読み込む小さな関数。onload で読み込み完了を待つ。
            const load = (src) =>
                new Promise((ok, ng) => {
                    const img = new Image();
                    img.onload = () => ok(img);
                    img.onerror = ng;
                    img.src = src;
                });
            const toJpeg = (canvas) => canvas.toDataURL('image/jpeg', 0.75);
            // 画像 1 枚を canvas に描いて返す。
            const draw = (img, w, h2) => {
                const c = document.createElement('canvas');
                c.width = w;
                c.height = h2;
                const ctx = c.getContext('2d');
                // 余白は白で塗ってから絵を置く（サイズ違いの画像を同じ大きさにそろえるため）。
                ctx.fillStyle = '#fff';
                ctx.fillRect(0, 0, w, h2);
                if (img) ctx.drawImage(img, 0, 0);
                return c;
            };
            // b や h が null（片方しか無い）なら、ある方だけを JPEG にして返す。
            if (!b || !h) {
                const img = await load(`data:image/png;base64,${b ?? h}`);
                const jpg = toJpeg(draw(img, img.width, img.height));
                return { diffPixels: null, diffRatio: null, base: b ? jpg : null, head: h ? jpg : null, diff: null };
            }
            const [bi, hi] = await Promise.all([
                load(`data:image/png;base64,${b}`),
                load(`data:image/png;base64,${h}`),
            ]);
            // Math.max で大きい方の幅・高さにそろえる。
            const w = Math.max(bi.width, hi.width);
            const H = Math.max(bi.height, hi.height);
            const bc = draw(bi, w, H);
            const hc = draw(hi, w, H);
            // getImageData で画素の色（R,G,B,A が 4 つずつ並んだ配列）を取り出す。
            const bd = bc.getContext('2d').getImageData(0, 0, w, H).data;
            const hd = hc.getContext('2d').getImageData(0, 0, w, H).data;
            // 差分画像: head を薄くしたものの上に、違う画素を赤で塗る。
            const dc = draw(null, w, H);
            const dctx = dc.getContext('2d');
            // globalAlpha は描く時の透明度。0.25 で薄く描く。
            dctx.globalAlpha = 0.25;
            dctx.drawImage(hc, 0, 0);
            dctx.globalAlpha = 1;
            const out = dctx.getImageData(0, 0, w, H);
            let count = 0;
            // 画素ごとに見比べる。i は 4 ずつ進む（1 画素 = R,G,B,A の 4 つ）。
            for (let i = 0; i < bd.length; i += 4) {
                // y と x は今の画素の位置。Math.floor は小数点以下を切り捨てる。% は割り算の余り。
                const p = i / 4;
                const x = p % w;
                const y = Math.floor(p / w);
                // 片方の画像の外（そろえるために足した余白）は「違う」として数える。
                const outside = x >= bi.width || y >= bi.height || x >= hi.width || y >= hi.height;
                // Math.abs は絶対値（差の大きさ）。|| は「どれか 1 つでも true なら true」。
                const differ =
                    outside ||
                    Math.abs(bd[i] - hd[i]) > tol ||
                    Math.abs(bd[i + 1] - hd[i + 1]) > tol ||
                    Math.abs(bd[i + 2] - hd[i + 2]) > tol ||
                    Math.abs(bd[i + 3] - hd[i + 3]) > tol;
                if (differ) {
                    count++;
                    // 赤（R=255, G=0, B=0, 不透明）で塗る。
                    out.data[i] = 255;
                    out.data[i + 1] = 0;
                    out.data[i + 2] = 0;
                    out.data[i + 3] = 255;
                }
            }
            // 違いが無ければ画像は作らない（埋め込む量を減らす）。
            if (count === 0) return { diffPixels: 0, diffRatio: 0, base: null, head: null, diff: null };
            dctx.putImageData(out, 0, 0);
            return {
                diffPixels: count,
                diffRatio: count / (w * H),
                base: toJpeg(bc),
                head: toJpeg(hc),
                diff: toJpeg(dc),
            };
        },
        // ブラウザに渡す値。toString('base64') でバイト列を文字にする。
        { b: basePng?.toString('base64') ?? null, h: headPng?.toString('base64') ?? null, tol: TOLERANCE },
    );
}

// data:image/jpeg;base64,... の文字から、ファイルに書けるバイト列（Buffer）を取り出す。
// split(',')[1] は「, で分けた 2 番目」、つまり Base64 の本体。
const fromDataUri = (s) => Buffer.from(s.split(',')[1], 'base64');

// ここからが本体。async function main() { ... } にまとめ、最後に呼ぶ。
async function main() {
    const args = parseArgs(process.argv.slice(2));
    // !args.head || !args.out は「head か out のどちらかが無い」。
    if (!args.head || !args.out) throw new Error('使い方: capture.mjs --base <dir> --head <dir> --out <dir>');
    const outDir = resolve(args.out);
    // recursive: true は「途中のフォルダもまとめて作る」。すでにあってもエラーにしない。
    await mkdir(join(outDir, 'images'), { recursive: true });

    const baseStories = args.base ? await loadStories(args.base) : new Map();
    const headStories = await loadStories(args.head);
    // base のサーバーは、見本があるときだけ立てる。
    const baseSrv = baseStories.size ? await serve(args.base) : null;
    const headSrv = await serve(args.head);
    if (!headSrv) throw new Error(`head の Storybook（${args.head}/index.json）が見つかりません`);
    if (!baseSrv) console.log('::warning::base の Storybook が無いため、すべての見本を「追加」として扱います');

    // 両方の id を合わせ、重複を除いて並べる。new Set で重複を除き、[...] で配列に戻し、sort で並べ替える。
    const ids = [...new Set([...baseStories.keys(), ...headStories.keys()])].sort((a, b) => a.localeCompare(b));

    const browser = await chromium.launch();
    // 撮影は見本ごとに新しい context で行う（shoot の中）。ここでは比べる作業用の context だけを作る。
    const workContext = await browser.newContext();

    const stories = [];
    const errors = [];
    // 次に処理する見本の番号。複数の作業者で共有する。
    let next = 0;
    // 作業者 1 人分の処理。ページを 1 つ開き、見本がなくなるまで次々に撮る。
    const worker = async () => {
        // 比べたり指紋を作ったりする作業用のページ。Storybook はここでは開かない。
        const page = await workContext.newPage();
        // while (条件) は条件が true の間くり返す。next++ は「今の値を使ってから 1 足す」。
        while (next < ids.length) {
            const id = ids[next++];
            // 見本の情報は head を優先し、無ければ base から取る。
            const meta = headStories.get(id) ?? baseStories.get(id);
            try {
                // 片方にしか無ければ、もう片方は撮らない（null）。
                const baseShot = baseStories.has(id) ? await shoot(browser, baseSrv.url, id) : null;
                const headShot = headStories.has(id) ? await shoot(browser, headSrv.url, id) : null;
                const basePng = baseShot?.png ?? null;
                const headPng = headShot?.png ?? null;
                // どちらかが落ち着かなかったら印を残す。|| は「どちらか true なら true」。
                const unstable = Boolean(baseShot?.unstable || headShot?.unstable);
                if (unstable) console.log(`::warning::画像が落ち着きませんでした ${id}`);
                const headHash = headPng ? await visualHash(page, headPng) : null;
                // 状態を決める: head だけ → added、base だけ → removed、ハッシュが同じ → unchanged、そのほか → 画素で比べる。
                let status;
                let result = { diffPixels: 0, diffRatio: 0 };
                if (!basePng) status = 'added';
                else if (!headPng) status = 'removed';
                else if (sha256(basePng) === sha256(headPng)) status = 'unchanged';
                if (status !== 'unchanged') {
                    result = await compare(page, basePng, headPng);
                    // status がまだ決まっていない（両方ある）なら、違う画素の数で決める。??= は「左が null か undefined のときだけ代入」。
                    status ??= result.diffPixels === 0 ? 'unchanged' : 'changed';
                }
                // 違いが 1 画素以上でもノイズの上限（NOISE_PIXELS）以下なら、変化なしとして扱う。
                const noise = status === 'changed' && result.diffPixels > 0 && result.diffPixels <= NOISE_PIXELS;
                if (noise) status = 'unchanged';
                // ... で meta から必要な値だけを持つ新しいオブジェクトを作る。
                const entry = {
                    id,
                    title: meta.title,
                    name: meta.name,
                    status,
                    diffPixels: result.diffPixels,
                    diffRatio: result.diffRatio,
                    headHash,
                    unstable,
                    ...(noise ? { noise: true } : {}),
                };
                // 変化なし以外は、画像をファイルに保存し、その場所を entry に書く。
                if (status !== 'unchanged') {
                    // id の中の / などをファイル名に使えない文字として _ に変える。
                    const safe = id.replace(/[^a-zA-Z0-9_-]/g, '_');
                    // Object.entries は [キー, 値] の組の配列を返す。[kind, uri] で 1 組ずつ受け取る。
                    for (const [kind, uri] of Object.entries({
                        base: result.base,
                        head: result.head,
                        diff: result.diff,
                    })) {
                        if (!uri) continue;
                        // continue は「この回の残りを飛ばして次へ」。
                        const file = `images/${safe}.${kind}.jpg`;
                        await writeFile(join(outDir, file), fromDataUri(uri));
                        entry[kind] = file;
                    }
                }
                stories.push(entry);
                console.log(`${status.padEnd(9)} ${id}`);
                // padEnd(9) は「9 文字になるまで後ろに空白を足す」。ログをそろえるため。
            } catch (e) {
                // 1 つの見本が失敗しても、全体は止めずに errors に記録する。
                errors.push({ id, message: String(e?.message ?? e).split('\n')[0] });
                console.log(`::warning::撮影に失敗しました ${id}: ${e?.message}`);
            }
        }
        await page.close();
    };
    // Array.from({ length: n }, 関数) で n 個の要素を作る。作業者を CONCURRENCY 人動かして、全員が終わるのを待つ。
    await Promise.all(Array.from({ length: CONCURRENCY }, worker));

    await browser.close();
    // ?. を付けて、baseSrv が null のときは何もしない。
    await baseSrv?.close();
    await headSrv.close();

    // 並べ方を id 順にそろえる（作業者の終わる順はばらばらなので）。localeCompare は文字の大小を比べる。
    stories.sort((a, b) => a.id.localeCompare(b.id));
    const report = { baseSha: process.env.BASE_SHA ?? null, headSha: process.env.HEAD_SHA ?? null, stories, errors };
    // JSON.stringify(値, null, 2) は、2 文字の字下げで読みやすい JSON にする。
    await writeFile(join(outDir, 'report.json'), JSON.stringify(report, null, 2));
    const n = (st) => stories.filter((s) => s.status === st).length;
    console.log(
        `変更 ${n('changed')} / 追加 ${n('added')} / 削除 ${n('removed')} / 変化なし ${n('unchanged')} / エラー ${errors.length}`,
    );
}

main().catch((e) => {
    console.error(e);
    process.exit(1);
});
