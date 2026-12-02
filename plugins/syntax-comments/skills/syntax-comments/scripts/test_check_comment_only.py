import importlib.util
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("check_comment_only", HERE / "check_comment_only.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)

COMMENT_ONLY = """\
diff --git a/src/main.rs b/src/main.rs
index 1111111..2222222 100644
--- a/src/main.rs
+++ b/src/main.rs
@@ -0,0 +1,2 @@
+// use は名前を短く書けるように取り込む宣言。
+// :: は「〜の中の」。
@@ -3,0 +6,2 @@ use std::process::ExitCode;
+
+    // 最後の式に ; を付けないと、それが戻り値になる。
diff --git a/app/models.py b/app/models.py
index 3333333..4444444 100644
--- a/app/models.py
+++ b/app/models.py
@@ -10,0 +11 @@ class Desk:
+    # @property は、メソッドを属性のように読めるようにする。
diff --git a/docs/rust-guide.md b/docs/rust-guide.md
new file mode 100644
index 0000000..5555555
--- /dev/null
+++ b/docs/rust-guide.md
@@ -0,0 +1,2 @@
+# Rust のコードの読み方
+- `?` はエラーならその場で返す
"""

CODE_CHANGE = """\
diff --git a/src/main.rs b/src/main.rs
index 1111111..2222222 100644
--- a/src/main.rs
+++ b/src/main.rs
@@ -5 +5,2 @@ fn main() -> ExitCode {
-    app::configure().run()
+    // 起動する。
+    app::configure().run();
"""

UNKNOWN_FILE = """\
diff --git a/templates/page.html b/templates/page.html
index 1111111..2222222 100644
--- a/templates/page.html
+++ b/templates/page.html
@@ -1,0 +2 @@
+<!-- 見出し -->
"""

DOC_REWRITE = """\
diff --git a/docs/rust-guide.md b/docs/rust-guide.md
index 1111111..2222222 100644
--- a/docs/rust-guide.md
+++ b/docs/rust-guide.md
@@ -3 +3 @@
-1. **src/main.rs:** 入口
+1. **src/main.rs:** プログラムの入口
"""


ENV_FILE = """\
diff --git a/.env.example b/.env.example
index 1111111..2222222 100644
--- a/.env.example
+++ b/.env.example
@@ -1,0 +2 @@
+# = の左が変数名、右が値。
"""


class CheckTest(unittest.TestCase):
    def test_comment_only_passes(self):
        problems, comments, files = M.check(COMMENT_ONLY)
        self.assertEqual(problems, [])
        self.assertEqual(comments, 4)
        self.assertEqual(files, 2)

    def test_code_change_fails_with_line_numbers(self):
        problems, _, _ = M.check(CODE_CHANGE)
        self.assertEqual(len(problems), 2)
        self.assertIn("src/main.rs:5 行を消しています", problems[0])
        self.assertIn("src/main.rs:6 コメントではない行", problems[1])

    def test_unknown_extension_is_reported(self):
        problems, _, _ = M.check(UNKNOWN_FILE)
        self.assertEqual(len(problems), 1)
        self.assertIn("コメントの書き方が分からない", problems[0])

    def test_env_file_uses_hash(self):
        problems, comments, _ = M.check(ENV_FILE)
        self.assertEqual(problems, [])
        self.assertEqual(comments, 1)

    def test_docs_can_be_rewritten(self):
        problems, _, _ = M.check(DOC_REWRITE)
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
