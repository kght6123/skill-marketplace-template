"""差分で足した行がコメントか空行だけで、消した行が無いかを確かめる。

使い方:
    git diff -U0 <基準> | python3 -I check_comment_only.py
    git show -U0 --format= <コミット> | python3 -I check_comment_only.py

コメントだけなら 0、それ以外の変更があれば 1 で終わる。
"""
import re
import sys
from pathlib import PurePosixPath

LINE_COMMENT = {
    "//": (".rs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".go", ".java", ".kt",
           ".kts", ".swift", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".php", ".dart", ".scala"),
    "#": (".py", ".rb", ".sh", ".bash", ".zsh", ".yml", ".yaml", ".toml", ".r", ".pl", ".php"),
    "--": (".sql", ".lua", ".hs"),
}
HASH_NAMES = ("Dockerfile", "Makefile", "Gemfile", "Rakefile")
DOC_SUFFIXES = (".md", ".mdx", ".txt", ".rst")
HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def comment_prefixes(path):
    name = PurePosixPath(path).name
    if name in HASH_NAMES or name.startswith(".env"):
        return ["#"]
    suffix = PurePosixPath(path).suffix.lower()
    return [prefix for prefix, suffixes in LINE_COMMENT.items() if suffix in suffixes]


def is_doc(path):
    return PurePosixPath(path).suffix.lower() in DOC_SUFFIXES


def check(diff_text):
    problems = []
    comments = 0
    files = set()
    path = None
    in_hunk = False
    old_no = new_no = 0

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            path = None
            in_hunk = False
            continue
        if not in_hunk:
            if line.startswith("+++ "):
                target = line[4:].strip()
                path = None if target == "/dev/null" else target.removeprefix("b/")
            match = HUNK.match(line)
            if match:
                old_no, new_no = int(match.group(1)), int(match.group(2))
                in_hunk = True
            continue

        match = HUNK.match(line)
        if match:
            old_no, new_no = int(match.group(1)), int(match.group(2))
            continue
        if line.startswith("\\"):
            continue

        if line.startswith("-"):
            if path is None or not is_doc(path):
                problems.append(f"{path or '(消したファイル)'}:{old_no} 行を消しています: {line[1:].strip()}")
            old_no += 1
        elif line.startswith("+"):
            body = line[1:].strip()
            if path is not None and not is_doc(path) and body:
                prefixes = comment_prefixes(path)
                if not prefixes:
                    problems.append(f"{path}:{new_no} コメントの書き方が分からないファイルです: {body}")
                elif any(body.startswith(prefix) for prefix in prefixes):
                    comments += 1
                    files.add(path)
                else:
                    problems.append(f"{path}:{new_no} コメントではない行を足しています: {body}")
            new_no += 1

    return problems, comments, len(files)


def main():
    problems, comments, files = check(sys.stdin.read())
    if problems:
        print("NG: コメント以外の変更があります。")
        for problem in problems:
            print(f"  {problem}")
        return 1
    print(f"OK: {files} ファイルで {comments} 行のコメントを足しただけです。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
