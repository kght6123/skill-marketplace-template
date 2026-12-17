// GitHub の REST API を呼ぶための小さな道具をまとめたファイル。
// 追加のライブラリは使わず、Node.js に最初から入っている fetch（ネットの通信をする関数）だけで書く。
// .mjs という拡張子は「ES モジュール（import / export を使う JavaScript）」として読む、という印。

// const は「あとで中身を入れ替えない変数」を作るキーワード。
// API の住所（ベース URL）。全ての呼び出しはこの後ろにパスを付けて送る。
const API = 'https://api.github.com';

// 承認チェックリストのコメントを見分けるための目印。HTML コメント <!-- --> は GitHub の画面には出ない。
// export を付けると、ほかのファイルから import（取り込み）して使える。
export const MARKER = '<!-- ui-review:checklist -->';

// コミットの状態表示（commit status）の名前。PR の下のチェック一覧にこの名前で出る。
export const STATUS_CONTEXT = 'UI Review';

// function 名前(引数) { ... } は関数（処理のまとまり）の定義。
// repo() は「owner/リポジトリ名」を返す。GITHUB_REPOSITORY は Actions が自動で入れてくれる環境変数。
export function repo() {
    // process.env は環境変数の入れ物。process.env.名前 で値を読む。
    const r = process.env.GITHUB_REPOSITORY;
    // if (!r) は「r が空（undefined や ''）なら」。! は「否定（〜でない）」。
    // throw new Error(...) は「エラーを投げて処理を止める」。
    if (!r) throw new Error('GITHUB_REPOSITORY が設定されていません');
    // return は「この値を呼び出し元へ返す」。
    return r;
}

// async を付けた関数は、中で await（終わるまで待つ）を使える。戻り値は Promise（あとで結果が届く約束）になる。
// request は API を 1 回呼ぶ共通の関数。method は 'GET' や 'PUT'、path は '/repos/...' のような道、body は送る中身。
export async function request(method, path, body) {
    const token = process.env.GITHUB_TOKEN;
    if (!token) throw new Error('GITHUB_TOKEN が設定されていません');
    // await fetch(...) は「通信が終わるまで待ち、応答（res）を受け取る」。
    // `...${式}...` はテンプレート文字列。バッククォートで囲み、${ } の中の値を文字に埋め込む。
    const res = await fetch(`${API}${path}`, {
        // { キー: 値 } はオブジェクト（名前付きの値の集まり）。method だけ書くのは method: method の省略形。
        method,
        headers: {
            // 'キー': 値 のようにキーを引用符で囲むと、- を含む名前も書ける。
            Accept: 'application/vnd.github+json',
            Authorization: `Bearer ${token}`,
            'X-GitHub-Api-Version': '2022-11-28',
            'User-Agent': 'ui-review-script',
            // 条件 ? A : B は「条件が true なら A、違えば B」（三項演算子）。
            // ...（スプレッド）は、オブジェクトの中身をここに広げて混ぜる書き方。body があるときだけ Content-Type を足す。
            ...(body ? { 'Content-Type': 'application/json' } : {}),
        },
        // JSON.stringify は、オブジェクトを JSON の文字に変える。body が無ければ undefined（何も送らない）。
        body: body ? JSON.stringify(body) : undefined,
    });
    // res.ok は「状態コードが 200 番台なら true」。
    if (!res.ok) {
        // await res.text() は応答の本文を文字として読む。
        const text = await res.text();
        // new Error を作り、あとで読めるように status と text を足してから投げる。
        const err = new Error(`GitHub API ${method} ${path} -> ${res.status}: ${text}`);
        err.status = res.status;
        err.text = text;
        throw err;
    }
    // 204 は「成功したが本文なし」。その時は null（何もない）を返す。
    if (res.status === 204) return null;
    // === は「型も値も同じか」を比べる。res.json() は本文を JSON として読み、オブジェクトにする。
    return res.json();
}

// PR の Artifacts タブに文書を載せる（同じ名前なら新しい版で置き換わる）。
// ({ pr, name, type, sha, body }) は分割代入。渡された 1 つのオブジェクトから、同じ名前のキーを取り出して変数にする。
export async function publishArtifact({ pr, name, type, sha, body }) {
    // encodeURIComponent は、空白などを URL で使える形（%20 など）に変える。
    return request('PUT', `/repos/${repo()}/pulls/${pr}/artifacts/${encodeURIComponent(name)}`, {
        type,
        commit_oid: sha,
        body,
    });
}

// PR のコメントの中から、ボットが書いたチェックリストを探す。見つからなければ null を返す。
export async function findChecklistComment(pr) {
    // let は「あとで中身を入れ替える変数」。page はページ番号。
    // for (初期化; 条件; 毎回の処理) は繰り返し。条件を書かない for (;;) は「ずっと繰り返す」。中の return で抜ける。
    for (let page = 1; ; page++) {
        // per_page=100 で 1 回に 100 件ずつ取る（ページ送り）。
        const list = await request('GET', `/repos/${repo()}/issues/${pr}/comments?per_page=100&page=${page}`);
        // 配列.find(関数) は、条件に合う最初の要素を返す。(c) => ... はアロー関数（短く書く関数）。
        // c.user?.login の ?. は「user が無ければエラーにせず undefined を返す」（オプショナルチェーン）。
        // ?? は「左が null か undefined なら右を使う」。body が無いときは '' として扱う。
        const hit = list.find((c) => c.user?.login === 'github-actions[bot]' && (c.body ?? '').includes(MARKER));
        if (hit) return hit;
        // 100 件より少なければ最後のページなので、終わりにする。
        if (list.length < 100) return null;
    }
}

// コメントを新しく書くか、すでにあれば書き換える（upsert = update か insert）。
// existing は、すでに探してあるコメント（無ければ省略してよい）。省いた引数は undefined になる。
export async function upsertComment(pr, body, existing) {
    // ??= は「左が null か undefined のときだけ右を代入」。渡されていなければここで探す。
    existing ??= await findChecklistComment(pr);
    if (existing) {
        // PATCH は「一部を書き換える」。issues/comments/{id} はコメント 1 件の住所。
        return request('PATCH', `/repos/${repo()}/issues/comments/${existing.id}`, { body });
    }
    // POST は「新しく作る」。PR のコメントは Issue の API で書く。
    return request('POST', `/repos/${repo()}/issues/${pr}/comments`, { body });
}

// コミットに状態（success / pending など）を付ける。targetUrl は「詳細」リンクの行き先。
export async function setStatus(sha, state, description, targetUrl) {
    return request('POST', `/repos/${repo()}/statuses/${sha}`, {
        state,
        // GitHub は description を 140 文字までしか受け付けないので、slice(0, 140) で先頭 140 文字に切る。
        description: description.slice(0, 140),
        context: STATUS_CONTEXT,
        // target_url が undefined のときは送らない（JSON.stringify は undefined のキーを省く）。
        target_url: targetUrl,
    });
}

// そのユーザーがリポジトリに持つ権限（admin / maintain / write / triage / read / none）を返す。
export async function getPermission(user) {
    const data = await request('GET', `/repos/${repo()}/collaborators/${encodeURIComponent(user)}/permission`);
    // role_name は細かい役割（maintain など）、permission は大まかな権限。role_name を優先する。
    return data.role_name ?? data.permission;
}

// PR の情報（今の head の SHA など）を取る。
export async function getPull(pr) {
    return request('GET', `/repos/${repo()}/pulls/${pr}`);
}
