"""差分で足した行がコメントか空行だけで、消した行が無いかを確かめる。

使い方:
    git diff -U0 <基準> | python3 -I check_comment_only.py
    git show -U0 --format= <コミット> | python3 -I check_comment_only.py

コメントだけなら 0、それ以外の変更があれば 1 で終わる。
"""
# import は別のファイル（モジュール）を読み込む。re は正規表現、sys は標準入力や終了コード。
import re
import sys
# from A import B は、A の中の B だけを取り込み、B と短く書けるようにする。
# PurePosixPath は「/ 区切りのパス」を、ファイルに触らずに文字列として分解する型。
from pathlib import PurePosixPath

# { キー: 値, ... } は辞書（キーから値を引く表）。大文字の名前は「変えない値」という慣習。
# ( ... ) はタプル（変えられない並び）。ここでは「コメントの書き出し → それを使う拡張子の並び」。
LINE_COMMENT = {
    "//": (".rs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".go", ".java", ".kt",
           ".kts", ".swift", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".php", ".dart", ".scala"),
    "#": (".py", ".rb", ".sh", ".bash", ".zsh", ".yml", ".yaml", ".toml", ".r", ".pl", ".php"),
    "--": (".sql", ".lua", ".hs"),
}
# 拡張子が無く、# でコメントを書くファイル名。
HASH_NAMES = ("Dockerfile", "Makefile", "Gemfile", "Rakefile")
# 文書のファイル。書き換えても NG にしない（ガイドを直すため）。
DOC_SUFFIXES = (".md", ".mdx", ".txt", ".rst")
# re.compile で正規表現を先に組み立てておく。r"..." は \ をそのまま文字として書ける文字列。
# (\d+) は「数字の並びを取り出す」、(?:...) は「まとめるが取り出さない」、? は「あってもなくてもよい」。
# 差分の @@ -10,2 +11,3 @@ から、元の行番号 10 と新しい行番号 11 を取り出す。
HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


# def は関数の定義。path が引数。: の後ろの字下げした行が中身。
def comment_prefixes(path):
    # .name はパスの最後の部分（ファイル名）。
    name = PurePosixPath(path).name
    # in は「並びの中にあるか」。or は「どちらかが真なら真」。startswith は「その文字で始まるか」。
    if name in HASH_NAMES or name.startswith(".env"):
        # return で値を返して関数を抜ける。[ ... ] はリスト（変えられる並び）。
        return ["#"]
    # .suffix は拡張子（.rs など）。.lower() で小文字にそろえる。
    suffix = PurePosixPath(path).suffix.lower()
    # [式 for ... in ... if 条件] はリスト内包表記。条件に合うものだけで新しいリストを作る。
    # .items() は辞書の（キー, 値）の組を1つずつ出す。2つの名前で受けると、組が分かれて入る。
    return [prefix for prefix, suffixes in LINE_COMMENT.items() if suffix in suffixes]


# 文書のファイルなら True を返す。比べた結果（真か偽）をそのまま返している。
def is_doc(path):
    return PurePosixPath(path).suffix.lower() in DOC_SUFFIXES


def check(diff_text):
    # 見つけた問題を入れる空のリスト。
    problems = []
    comments = 0
    # set() は重複しない集まり。同じファイルを何度足しても1つと数える。
    files = set()
    # None は「まだ値が無い」。
    path = None
    in_hunk = False
    # 2つの変数に同じ値（0）を一度に入れる。
    old_no = new_no = 0

    # for x in 並び: で1つずつ取り出して繰り返す。splitlines() は文字列を行ごとのリストにする。
    for line in diff_text.splitlines():
        # 新しいファイルの差分が始まったら、状態を戻す。
        if line.startswith("diff --git "):
            path = None
            in_hunk = False
            # continue はこの回の残りを飛ばして、次の行へ進む。
            continue
        # not は「真偽を反対にする」。@@ より前の見出しの行を読んでいる間。
        if not in_hunk:
            if line.startswith("+++ "):
                # line[4:] は4文字目から最後まで（先頭の "+++ " を落とす）。strip() は前後の空白を消す。
                target = line[4:].strip()
                # A if 条件 else B は、条件が真なら A、偽なら B。消したファイルは /dev/null になる。
                # removeprefix は、先頭がその文字なら取り除く。
                path = None if target == "/dev/null" else target.removeprefix("b/")
            # match はその行の先頭が正規表現に合えば結果を、合わなければ None を返す。
            match = HUNK.match(line)
            # if match: は「None でなければ」。
            if match:
                # group(1) は1つ目の ( ) で取り出した文字。int() で数に変える。
                old_no, new_no = int(match.group(1)), int(match.group(2))
                in_hunk = True
            continue

        # 同じファイルの次の @@ なら、行番号を読み直す。
        match = HUNK.match(line)
        if match:
            old_no, new_no = int(match.group(1)), int(match.group(2))
            continue
        # "\" で始まる行（\ No newline at end of file）は飛ばす。"\\" は \ 1文字のこと。
        if line.startswith("\\"):
            continue

        # - で始まる行は消した行。
        if line.startswith("-"):
            # 文書のファイルでなければ問題として記録する。
            if path is None or not is_doc(path):
                # f"...{式}..." は f文字列。{} の中の値を埋め込む。a or b は a が空や None なら b。
                # append はリストの最後に足す。
                problems.append(f"{path or '(消したファイル)'}:{old_no} 行を消しています: {line[1:].strip()}")
            # += 1 は「1足して入れ直す」。
            old_no += 1
        # elif は「そうでなくて、もし」。+ で始まる行は足した行。
        elif line.startswith("+"):
            body = line[1:].strip()
            # and は「どちらも真なら真」。空文字 "" は偽として扱われるので、空行はここに入らない。
            if path is not None and not is_doc(path) and body:
                prefixes = comment_prefixes(path)
                # 空のリストは偽。書き出しが分からないファイル。
                if not prefixes:
                    problems.append(f"{path}:{new_no} コメントの書き方が分からないファイルです: {body}")
                # any(...) は、中のどれか1つでも真なら真。( ... for ... ) は1つずつ作って渡す形。
                elif any(body.startswith(prefix) for prefix in prefixes):
                    comments += 1
                    # add は集まりに1つ足す。
                    files.add(path)
                # else は「どれにも当てはまらなければ」。
                else:
                    problems.append(f"{path}:{new_no} コメントではない行を足しています: {body}")
            new_no += 1

    # カンマで区切ると、3つの値をタプルとしてまとめて返す。len() は数。
    return problems, comments, len(files)


def main():
    # sys.stdin.read() は標準入力（パイプで渡した差分）を全部読む。返ってきた3つを3つの名前で受ける。
    problems, comments, files = check(sys.stdin.read())
    if problems:
        # print は画面に出す。
        print("NG: コメント以外の変更があります。")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print(f"OK: {files} ファイルで {comments} 行のコメントを足しただけです。")
    return 0


# __name__ は、このファイルを直接動かしたときだけ "__main__" になる。
# テストから読み込んだときは main() を動かさないための決まった書き方。
if __name__ == "__main__":
    # sys.exit は終了コードを渡してプログラムを終える（0 は成功、1 は失敗）。
    sys.exit(main())
