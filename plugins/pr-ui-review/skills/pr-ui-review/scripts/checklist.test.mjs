// checklist.mjs の純粋な関数を確かめるテスト。node --test scripts/ui-review/ で動く。
// node:test は Node.js 付属のテストの仕組み。test(名前, 関数) で 1 つのテストを書く。
import test from 'node:test';
// node:assert/strict は「値が期待どおりか」を確かめる道具。違えばテストが失敗する。
import assert from 'node:assert/strict';
import { buildChecklist, parseChecklist, summarize } from './checklist.mjs';

// テスト用の見本データ。status ごとに 1 つずつ用意する。
const stories = [
    { id: 'a--one', title: 'A', name: 'One', status: 'changed', headHash: 'aaa111' },
    { id: 'b--two', title: 'B', name: 'Two', status: 'added', headHash: 'bbb222' },
    { id: 'c--three', title: 'C', name: 'Three', status: 'removed', headHash: null },
    { id: 'd--four', title: 'D', name: 'Four', status: 'unchanged', headHash: 'ddd444' },
];

test('変化なしの見本は並ばず、ほかは未チェックで並ぶ', () => {
    const body = buildChecklist({ stories, headSha: 'abc123', previousBody: '' });
    const parsed = parseChecklist(body);
    assert.equal(parsed.headSha, 'abc123');
    // deepEqual は、配列やオブジェクトの中身まで同じかを比べる。
    assert.deepEqual(parsed.items, [
        { id: 'a--one', hash: 'aaa111', checked: false },
        { id: 'b--two', hash: 'bbb222', checked: false },
        { id: 'c--three', hash: 'removed', checked: false },
    ]);
});

test('同じ見た目ならチェックを引き継ぎ、見た目が変わったら外れる', () => {
    // まず全部チェックした本文を作る。replaceAll は全部置き換える。
    const prev = buildChecklist({ stories, headSha: 'old', previousBody: '' }).replaceAll('- [ ]', '- [x]');
    // a--one だけ見た目（hash）が変わった次の push。
    const next = stories.map((s) => (s.id === 'a--one' ? { ...s, headHash: 'zzz999' } : s));
    const parsed = parseChecklist(buildChecklist({ stories: next, headSha: 'new', previousBody: prev }));
    assert.deepEqual(
        parsed.items.map((i) => [i.id, i.checked]),
        [
            ['a--one', false],
            ['b--two', true],
            ['c--three', true],
        ],
    );
});

test('summarize: 全部承認で success、途中は pending、変化なしは success', () => {
    assert.deepEqual(summarize([]).state, 'success');
    assert.deepEqual(summarize([{ checked: true }, { checked: false }, { checked: false }]), {
        state: 'pending',
        description: '1/3 画面を承認済み',
    });
    assert.equal(summarize([{ checked: true }, { checked: true }]).state, 'success');
});

test('parseChecklist は大文字の X も承認として読む', () => {
    const parsed = parseChecklist('<!-- ui-review:head=ff00 -->\n- [X] **A** <!-- story=a hash=h1 -->');
    assert.deepEqual(parsed, { headSha: 'ff00', items: [{ id: 'a', hash: 'h1', checked: true }] });
});

test('変化が無いときはその旨を書く', () => {
    const body = buildChecklist({ stories: [stories[3]], headSha: 'abc', previousBody: null });
    assert.match(body, /見た目の変化はありません/);
    assert.equal(summarize(parseChecklist(body).items).state, 'success');
});

test('撮影エラーは承認できない行になり、チェックしても成功にならない', () => {
    const errors = [{ id: 'e--broken', message: 'Timeout' }];
    // 変化なしだけ＋エラー 1 件。エラーの行を [x] にしても pending のまま。
    const body = buildChecklist({ stories: [stories[3]], headSha: 'abc', previousBody: '', errors }).replaceAll(
        '- [ ]',
        '- [x]',
    );
    const items = parseChecklist(body).items;
    assert.deepEqual(items, [{ id: 'e--broken', hash: 'error', checked: true }]);
    const sum = summarize(items);
    assert.equal(sum.state, 'pending');
    assert.match(sum.description, /撮影エラー 1 件/);
});
