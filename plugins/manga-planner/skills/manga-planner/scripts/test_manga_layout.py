import copy
import importlib.util
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("manga_layout", HERE / "manga_layout.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)

EXAMPLES = HERE.parent / "examples"
EXAMPLE = EXAMPLES / "neko-satsuei.spec.json"
MOSS_COMPILER = (HERE.parents[3] / "moss-image-prompt-craft" / "skills" / "moss-image-prompt-craft"
                 / "scripts" / "compile_prompt.py")


def load_example():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def reading_order_ok(panels, reading):
    """日本式の読み順になっているか。columns: 右の列から上→下。rows: 上の段から右→左。"""
    def key(b):
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        return (-cx, cy) if reading == "columns" else None
    if reading == "columns":
        return panels == sorted(panels, key=key)
    for a, b in zip(panels, panels[1:]):
        same_row = a[1] < b[3] and b[1] < a[3]
        if same_row and not b[2] <= a[0]:
            return False
        if not same_row and not b[1] >= a[3]:
            return False
    return True


class LayoutTemplateTests(unittest.TestCase):
    def test_templates_fit_canvas_and_do_not_overlap(self):
        for name, lay in M.load_layouts().items():
            with self.subTest(layout=name):
                W, H = lay["width"], lay["height"]
                self.assertEqual(W % 16, 0)
                self.assertEqual(H % 16, 0)
                self.assertLessEqual(W * H, 4 * 1024 * 1024)  # MOSS の上限 4M 画素
                boxes = [b for page in lay["pages"] for b in page["panels"] + page["titles"]]
                for x0, y0, x1, y1 in boxes:
                    self.assertTrue(0 <= x0 < x1 <= W and 0 <= y0 < y1 <= H)
                for i, a in enumerate(boxes):
                    for b in boxes[i + 1:]:
                        overlap = a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
                        self.assertFalse(overlap, (a, b))
                for page in lay["pages"]:
                    self.assertTrue(reading_order_ok(page["panels"], lay["reading"]))
                if lay.get("fold"):
                    mid = W / 2
                    for pi, page in enumerate(lay["pages"]):
                        for b in page["panels"]:
                            if b[0] < mid < b[2]:
                                continue  # ページをまたぐ大ゴマ
                            # 1ページ目は右半分、2ページ目は左半分
                            self.assertTrue(b[0] >= mid if pi == 0 else b[2] <= mid, (name, b))
                roles = M.FORMATS[lay["format"]]["roles"]
                if isinstance(roles, list):
                    self.assertEqual(len(M.panel_boxes(lay)), len(roles))


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.layouts = M.load_layouts()
        self.spec = load_example()

    def errors(self, spec):
        return M.check(spec, self.layouts)[0]

    def test_example_is_valid(self):
        self.assertEqual(self.errors(self.spec), [])

    def test_panel_count_must_match_layout(self):
        self.spec["panels"].append(copy.deepcopy(self.spec["panels"][0]))
        self.assertTrue(any("4 コマ必要" in e for e in self.errors(self.spec)))

    def test_role_order_is_kishotenketsu(self):
        self.spec["panels"][2]["role"] = "ketsu"
        self.assertTrue(any("role は 'ten'" in e for e in self.errors(self.spec)))

    def test_speaker_must_be_in_cast(self):
        self.spec["panels"][3]["balloons"][0]["speaker"] = "cat"
        self.assertTrue(any("speaker 'cat'" in e for e in self.errors(self.spec)))

    def test_too_many_balloons(self):
        b = {"speaker": "mina", "type": "normal", "text": "あ"}
        self.spec["panels"][0]["balloons"] = [b, b, b]
        self.assertTrue(any("吹き出しは 2 つまで" in e for e in self.errors(self.spec)))

    def test_too_long_dialogue(self):
        self.spec["panels"][0]["balloons"][0]["text"] = "あ" * 30
        self.assertTrue(any("30 字" in e for e in self.errors(self.spec)))

    def test_line_too_wide_for_panel(self):
        self.spec["panels"][0]["balloons"][0]["text"] = "あ" * 20
        self.assertTrue(any("改行" in e for e in self.errors(self.spec)))
        self.spec["panels"][0]["balloons"][0]["text"] = "あ" * 10 + "\n" + "あ" * 10
        self.assertEqual(self.errors(self.spec), [])

    def test_title_required_for_title_layout(self):
        del self.spec["title"]
        self.assertTrue(any("title を文字列で" in e for e in self.errors(self.spec)))
        self.spec["layout"] = "yonkoma-plain"
        self.assertEqual(self.errors(self.spec), [])

    def test_unknown_character_in_cast(self):
        self.spec["panels"][0]["cast"][0]["id"] = "nobody"
        self.assertTrue(any("'nobody'" in e for e in self.errors(self.spec)))

    def test_flat_direction_warns(self):
        for p in self.spec["panels"]:
            p["shot"], p["angle"] = "medium", "eye-level"
        warnings = M.check(self.spec, self.layouts)[1]
        self.assertTrue(any("全コマが同じ" in w for w in warnings))


class PlacementTests(unittest.TestCase):
    def setUp(self):
        self.layouts = M.load_layouts()
        self.spec = load_example()

    def test_first_speaker_is_on_the_right_and_reads_first(self):
        p = self.spec["panels"][0]
        p["cast"] = list(reversed(p["cast"]))  # 入力順に関係なく、先に話す人を右へ
        p["balloons"] = [
            {"speaker": "mina", "type": "normal", "text": "いた！"},
            {"speaker": "cat", "type": "normal", "text": "にゃ"},
        ]
        placed = M.place(self.spec, self.layouts["yonkoma-title"])[0]
        first, second = placed["balloons"]
        self.assertGreater(first["bbox"][0], second["bbox"][2] - 1)
        right_fig = max(placed["figures"], key=lambda f: f["bbox"][0])
        self.assertEqual(right_fig["member"]["id"], "mina")
        self.assertEqual(first["speaker_side"], "right")

    def test_boxes_stay_inside_their_panel(self):
        for name in [k for k, v in self.layouts.items() if v["format"] == "yonkoma"]:
            spec = copy.deepcopy(self.spec)
            spec["layout"] = name
            for pl in M.place(spec, self.layouts[name]):
                x0, y0, x1, y1 = pl["bbox"]
                for item in pl["balloons"] + pl["figures"] + pl["sfx"]:
                    bx0, by0, bx1, by1 = item["bbox"]
                    with self.subTest(layout=name):
                        self.assertTrue(x0 <= bx0 < bx1 <= x1 and y0 <= by0 < by1 <= y1)


class HachikomaTests(unittest.TestCase):
    def setUp(self):
        self.layouts = M.load_layouts()
        self.spec = json.loads((EXAMPLES / "zaitaku.spec.json").read_text(encoding="utf-8"))

    def test_example_is_valid(self):
        self.assertEqual(M.check(self.spec, self.layouts)[0], [])

    def test_each_strip_needs_kishotenketsu(self):
        self.spec["panels"][4]["role"] = "sho"
        errors = M.check(self.spec, self.layouts)[0]
        self.assertTrue(any("5コマ目" in e and "'ki'" in e for e in errors))

    def test_two_titles_required(self):
        self.spec["title"] = "ひとつだけ"
        errors = M.check(self.spec, self.layouts)[0]
        self.assertTrue(any("2 個のリスト" in e for e in errors))

    def test_right_strip_is_read_first(self):
        placed = M.place(self.spec, self.layouts["hachikoma-title"])
        self.assertGreater(placed[0]["bbox"][0], placed[4]["bbox"][2])

    def test_moss_draft_titles_and_caption(self):
        draft = M.moss_draft(self.spec, self.layouts)
        texts = [i["text"] for i in draft["items"] if i["label"] == "text"]
        self.assertEqual(texts[:2], ["オンライン会議", "昼休み"])
        self.assertIn("right strip first", draft["summary"]["caption"])
        self.assertEqual(sum(1 for i in draft["items"] if i["label"] == "object"), 8)


class PageTests(unittest.TestCase):
    def setUp(self):
        self.layouts = M.load_layouts()
        self.spec = json.loads((EXAMPLES / "jisui.spec.json").read_text(encoding="utf-8"))

    def test_example_is_valid(self):
        self.assertEqual(M.check(self.spec, self.layouts)[0], [])

    def test_roles_must_not_go_backwards(self):
        self.spec["panels"][3]["role"] = "sho"
        self.spec["panels"][2]["role"] = "ten"
        errors = M.check(self.spec, self.layouts)[0]
        self.assertTrue(any("起→承→転→結の順" in e for e in errors))

    def test_all_four_roles_required(self):
        for p in self.spec["panels"][1:4]:
            p["role"] = "sho"
        errors = M.check(self.spec, self.layouts)[0]
        self.assertTrue(any("転 がありません" in e for e in errors))

    def test_big_panel_used_for_sho_warns(self):
        self.spec["layout"] = "page-big-opening-5"
        self.spec["panels"][0]["role"] = "ki"
        roles = ["sho", "sho", "sho", "ten", "ketsu"]
        for p, r in zip(self.spec["panels"], roles):
            p["role"] = r
        self.spec["panels"][0]["role"] = "ki"
        self.assertEqual(M.check(self.spec, self.layouts)[1], [])
        self.spec["layout"] = "page-big-ending-5"
        self.spec["panels"][4]["role"] = "sho"
        self.spec["panels"][3]["role"] = "sho"
        warnings = M.check(self.spec, self.layouts)[1]
        self.assertTrue(any("大ゴマ" in w for w in warnings))

    def test_panel_count_follows_template(self):
        self.spec["layout"] = "page-basic-6"
        errors = M.check(self.spec, self.layouts)[0]
        self.assertTrue(any("6 コマ必要" in e for e in errors))

    def test_moss_caption_describes_page(self):
        draft = M.moss_draft(self.spec, self.layouts)
        self.assertIn("single Japanese manga page with 5 panels", draft["summary"]["caption"])
        self.assertEqual((draft["width"], draft["height"]), (1440, 2032))


class SquarePageTests(unittest.TestCase):
    def setUp(self):
        self.layouts = M.load_layouts()
        self.spec = load_example()  # 4コマの作例を正方形1ページに流し込む
        self.spec["format"] = "page"
        del self.spec["title"]

    def test_sns_template_has_four_square_panels(self):
        panels = self.layouts["page-square-4"]["pages"][0]["panels"]
        sizes = {(b[2] - b[0], b[3] - b[1]) for b in panels}
        self.assertEqual(len(panels), 4)
        self.assertEqual(len(sizes), 1)
        w, h = sizes.pop()
        self.assertEqual(w, h)

    def test_four_panel_story_fits_every_square_template(self):
        for name in ("page-square-4", "page-square-big-ending-4", "page-square-big-opening-4"):
            with self.subTest(layout=name):
                self.spec["layout"] = name
                self.assertEqual(M.check(self.spec, self.layouts)[0], [])
                draft = M.moss_draft(self.spec, self.layouts)
                self.assertEqual((draft["width"], draft["height"]), (1536, 1536))
                self.assertIn("single square Japanese manga page", draft["summary"]["caption"])


class SpreadTests(unittest.TestCase):
    def setUp(self):
        self.layouts = M.load_layouts()
        self.spec = json.loads((EXAMPLES / "amagasa.spec.json").read_text(encoding="utf-8"))

    def warnings(self):
        errors, warnings = M.check(self.spec, self.layouts)
        self.assertEqual(errors, [])
        return warnings

    def test_example_is_valid_without_warnings(self):
        self.assertEqual(self.warnings(), [])

    def test_page_turn_value(self):
        self.spec["page_turn"] = "flip"
        errors = M.check(self.spec, self.layouts)[0]
        self.assertTrue(any("page_turn" in e for e in errors))

    def test_turn_wants_twist_after_the_turn(self):
        self.spec["panels"][5]["role"] = "sho"
        self.assertTrue(any("めくり" in w for w in self.warnings()))

    def test_spread_hides_punchline_on_first_page(self):
        self.spec["page_turn"] = "spread"
        self.assertEqual(self.warnings(), [])
        self.spec["panels"][3]["role"] = "ten"
        for p in self.spec["panels"][4:]:
            p["role"] = "ketsu"
        self.assertTrue(any("見開き" in w for w in self.warnings()))

    def test_one_wide_draft_with_both_pages(self):
        draft = M.moss_draft(self.spec, self.layouts)
        self.assertEqual((draft["width"], draft["height"]), (2304, 1632))
        self.assertIn("right half is page 1", draft["summary"]["caption"])
        objects = [i for i in draft["items"] if i["label"] == "object"]
        self.assertEqual(len(objects), 10)
        self.assertGreaterEqual(objects[0]["bbox"][0], 1152)  # 1コマ目は右ページ
        self.assertLessEqual(objects[5]["bbox"][2], 1152)     # 6コマ目は左ページ

    def test_spanning_panel_needs_spread_mode(self):
        self.spec["layout"] = "spread-climax-8"
        self.spec["panels"] = self.spec["panels"][:3] + self.spec["panels"][5:]
        roles = ["ki", "ki", "sho", "ten", "ten", "ten", "ketsu", "ketsu"]
        for p, r in zip(self.spec["panels"], roles):
            p["role"] = r
        errors = M.check(self.spec, self.layouts)[0]
        self.assertTrue(any("ページをまたぐコマ" in e for e in errors))
        self.spec["page_turn"] = "spread"
        self.assertEqual(M.check(self.spec, self.layouts)[0], [])
        draft = M.moss_draft(self.spec, self.layouts)
        self.assertIn("spans across both pages", draft["summary"]["caption"])

    def test_preview_shows_fold(self):
        svg = M.preview_svg(self.spec, self.layouts)
        self.assertIn("p1（めくり前）", svg)
        self.assertIn('x1="1152"', svg)


PICK = importlib.util.spec_from_file_location("pick", HERE / "pick.py")
P = importlib.util.module_from_spec(PICK)
PICK.loader.exec_module(P)


class PickTests(unittest.TestCase):
    def test_catalog_is_large_enough_and_keys_are_unique(self):
        rows = P.load_catalog()
        minimum = {"genre": 12, "ending": 12, "theme": 30, "setting": 15, "twist": 15, "style": 10}
        for cat, n in minimum.items():
            keys = [r["key"] for r in rows if r["category"] == cat]
            with self.subTest(category=cat):
                self.assertGreaterEqual(len(keys), n)
                self.assertEqual(len(keys), len(set(keys)))
        for r in rows:
            if r["category"] == "style":
                self.assertTrue(r["en"] and M.is_ascii(r["en"]), r["key"])

    def test_exclude_is_respected(self):
        keys = [r["key"] for r in P.load_catalog() if r["category"] == "ending"]
        picked = P.pick_catalog("ending", 99, set(keys[:5]))
        self.assertEqual(len(picked), len(keys) - 5)
        self.assertTrue(all(r["key"] not in keys[:5] for r in picked))

    def test_layout_pick_filters_format_and_square(self):
        rows = P.pick_layouts("page", 99, set(), square=True)
        self.assertTrue(rows and all(lay["width"] == lay["height"] for _, lay in rows))
        rows = P.pick_layouts("page", 99, {"page-basic-6"}, square=False)
        self.assertTrue(all(k != "page-basic-6" and lay["width"] != lay["height"] for k, lay in rows))

    def test_generated_spreads_cover_every_page_pair(self):
        layouts = M.load_layouts()
        pages = [k for k, v in layouts.items() if v["format"] == "page" and v["width"] != v["height"]]
        spreads = [k for k, v in layouts.items() if v.get("generated")]
        self.assertGreaterEqual(len(pages), 10)
        self.assertGreaterEqual(len(spreads) + 4, len(pages) ** 2)

    def test_wide_yonkoma_caption_reads_right_to_left(self):
        spec = load_example()
        spec["layout"] = "yonkoma-wide"
        del spec["title"]
        layouts = M.load_layouts()
        self.assertEqual(M.check(spec, layouts)[0], [])
        self.assertIn("read from right to left", M.moss_draft(spec, layouts)["summary"]["caption"])


class OutputTests(unittest.TestCase):
    def setUp(self):
        self.layouts = M.load_layouts()
        self.spec = load_example()

    def test_moss_draft_keeps_dialogue_verbatim(self):
        draft = M.moss_draft(self.spec, self.layouts)
        texts = [i["text"] for i in draft["items"] if i["label"] == "text"]
        for p in self.spec["panels"]:
            for b in p.get("balloons", []):
                self.assertIn(b["text"], texts)
        self.assertEqual(draft["summary"]["canvas"], "multi_panel")
        self.assertEqual((draft["width"], draft["height"]), (768, 2048))

    @unittest.skipUnless(MOSS_COMPILER.exists(), "moss-image-prompt-craft が同じリポジトリにない")
    def test_moss_draft_compiles(self):
        spec = importlib.util.spec_from_file_location("compile_prompt", MOSS_COMPILER)
        compiler = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(compiler)
        for name in sorted(EXAMPLES.glob("*.spec.json")):
            spec = json.loads(name.read_text(encoding="utf-8"))
            with self.subTest(example=name.name):
                result = json.loads(compiler.compile_prompt(M.moss_draft(spec, self.layouts)))
                self.assertEqual(result["bbox_format"], "yxyx")

    def test_thought_balloon_is_a_cloud(self):
        self.spec["panels"][0]["balloons"][0]["type"] = "thought"
        pl = M.place(self.spec, self.layouts["yonkoma-title"])[0]
        svg = "".join(M.panel_svg(pl))
        self.assertGreaterEqual(svg.count("<circle"), 10)  # 縁の円8個以上＋しっぽの丸2個
        self.assertNotRegex(svg, r'<ellipse[^>]*stroke="#000"')  # 普通の楕円の吹き出しを描いていない

    def test_long_notes_are_shortened_inside_the_panel(self):
        long_note = "とても長い注記がここに入ってコマの幅をこえてしまう場合のテスト用の文章です"
        self.spec["panels"][0]["cast"][0]["acting_ja"] = long_note
        self.spec["panels"][0]["beat_ja"] = long_note * 2
        pl = M.place(self.spec, self.layouts["yonkoma-title"])[0]
        svg = "".join(M.panel_svg(pl))
        self.assertIn("…</text>", svg)
        self.assertIn(f"<title>{long_note}</title>", svg)
        x0, _, x1, _ = pl["figures"][0]["bbox"]
        self.assertLessEqual(M.text_width(M.fit_text(long_note, x1 - x0 - 12, 18), 18), x1 - x0 - 12)

    def test_preview_escapes_text(self):
        self.spec["panels"][0]["balloons"][0]["text"] = "<&>"
        svg = M.preview_svg(self.spec, self.layouts)
        self.assertIn("&lt;&amp;&gt;", svg)
        self.assertTrue(svg.startswith("<svg"))


# class 名前(親): はクラスの定義。unittest.TestCase を受け継ぐと、test_ で始まるメソッドが1つずつテストとして動く。
class H3ImageTests(unittest.TestCase):
    # setUp は、各テストの前に毎回呼ばれる。self はそのオブジェクト自身で、メソッドの最初の引数に書く。
    def setUp(self):
        # self.名前 = 値 で、オブジェクトに値を持たせる。ほかのメソッドから self.layouts で読める。
        self.layouts = M.load_layouts()

    # test_ で始まらないので、テストではなく手助けのメソッド。
    def examples(self):
        # .glob("*.spec.json") は、名前が合うファイルのパスを集める。* は「何文字でもよい」。sorted で名前順に並べる。
        for name in sorted(EXAMPLES.glob("*.spec.json")):
            # yield は値を1つずつ渡す（この関数はジェネレータになる）。呼んだ側の for が1回まわるたびに次へ進む。
            # name.name は、パスのファイル名の部分。
            yield name.name, json.loads(name.read_text(encoding="utf-8"))

    def test_size_keeps_ratio_at_16mp(self):
        for name, lay in self.layouts.items():
            # エラーのリストが空でなければ、そのテンプレートは飛ばす。
            if M.h3_size_errors(name, lay, self.layouts):
                continue
            # with self.subTest(...): は、失敗してもほかの値のテストを続け、どの値で失敗したかを表示する。
            with self.subTest(layout=name):
                w, h = M.h3_size(lay)
                # assertEqual(a, b) は a と b が等しいか確かめる。% は割った余り。
                self.assertEqual(w % 32, 0)
                self.assertEqual(h % 32, 0)
                # assertLess(a, b) は a < b か確かめる。
                self.assertLess(abs(w * h / M.H3_PIXELS - 1), 0.03)
                self.assertLess(abs((w / h) / (lay["width"] / lay["height"]) - 1), 0.015)
                if lay.get("fold"):
                    self.assertEqual((w // 2) % 32, 0)  # 中央で切ると左右が同じ幅になる

    def test_out_of_range_ratio_is_an_error(self):
        for name in ("yonkoma-slim", "yonkoma-wide"):
            with self.subTest(layout=name):
                errs = M.h3_size_errors(name, self.layouts[name], self.layouts)
                self.assertEqual(len(errs), 1)
                # assertIn(a, b) は、a が b の中にあるか確かめる。
                self.assertIn("1:3〜3:1", errs[0])
        self.assertEqual(M.h3_size_errors("page-basic-6", self.layouts["page-basic-6"], self.layouts), [])

    def test_lettering_is_quoted_verbatim(self):
        for name, spec in self.examples():
            with self.subTest(example=name):
                prompt, _, refs = M.h3image_prompt(spec, self.layouts)
                self.assertEqual(refs, [])
                for p in spec["panels"]:
                    # キーが無ければ空のリストにして、for を0回で終える。
                    for b in p.get("balloons", []):
                        for line in b["text"].split("\n"):
                            # ' で囲んだ f文字列（2回目）。台詞を " で囲んだ形でプロンプトにあるか。
                            self.assertIn(f'"{line}"', prompt)
                    for x in p.get("sfx", []):
                        self.assertIn(f'"{x["text"]}"', prompt)
                for t in M.titles_of(spec, self.layouts[spec["layout"]]):
                    self.assertIn(f'"{t}"', prompt)
                self.assertIn(f"Panel {len(spec['panels'])} ", prompt)
                # assertTrue(x) は x が真か確かめる。.endswith は「その文字で終わるか」。
                self.assertTrue(prompt.endswith("no other text, letters, numbers or panel numbers."))
                # assertNotIn は「中に無いか」。assertLessEqual は a <= b か。
                self.assertNotIn("bbox", prompt)
                self.assertLessEqual(M.h3_estimate_tokens(prompt), M.H3_SOFT_TOKENS)
                self.assertEqual(M.h3_warnings(spec, self.layouts), [])

    def test_markdown_follows_h3_skill_format(self):
        # ( ) で囲んでパスを作ってから .read_text を呼ぶ。json.loads は JSON の文字列を辞書などに変える。
        spec = json.loads((EXAMPLES / "neko-satsuei.spec.json").read_text(encoding="utf-8"))
        md = M.h3image_markdown(spec, self.layouts)
        self.assertTrue(md.startswith("```text\n"))
        self.assertIn("\nAspect ratio: 3:8\n", md)
        # assertRegex は正規表現に合うか。r"..." は \ をそのまま書ける文字列。\d+ は「数字が1つ以上」。
        self.assertRegex(md, r"推奨サイズ: \d+x\d+")

    def test_spread_is_cut_in_half_and_names_pages(self):
        spec = json.loads((EXAMPLES / "amagasa.spec.json").read_text(encoding="utf-8"))
        md = M.h3image_markdown(spec, self.layouts)
        self.assertIn("of page 1", md)
        self.assertIn("of page 2", md)
        self.assertIn("生成後: 中央で左右に切る", md)

    def test_spanning_panel_crosses_the_fold(self):
        spec = json.loads((EXAMPLES / "amagasa.spec.json").read_text(encoding="utf-8"))
        # 左に [キー] を2つ並べて、辞書の2か所に同時に代入する。
        spec["layout"], spec["page_turn"] = "spread-climax-8", "spread"
        # [:7] は先頭から7つ、[-1:] は最後の1つ。マイナスの番号は後ろから数える。リストの + はつなげる。
        spec["panels"] = spec["panels"][:7] + spec["panels"][-1:]
        # check は (errors, warnings) を返すので、[0] で errors を取る。
        self.assertEqual(M.check(spec, self.layouts)[0], [])
        prompt, _, _ = M.h3image_prompt(spec, self.layouts)
        self.assertIn("Panel 8 (punchline) sits across both pages over the center fold", prompt)

    def test_reference_image_uses_edit_wording(self):
        spec = load_example()
        # 最初のキャラの辞書に、キー "ref_image" を足す（あれば上書きする）。
        spec["characters"][0]["ref_image"] = "mina.png"
        prompt, _, refs = M.h3image_prompt(spec, self.layouts)
        # refs から番号だけを集めたリスト（内包表記と _）。
        self.assertEqual([n for n, _ in refs], [1])
        self.assertTrue(prompt.startswith("The character in <Picture 1> is <Subject 1>."))
        self.assertIn("<Subject 1> is partially preserved", prompt)
        self.assertIn("<Subject 1> appears on the right side", prompt)
        self.assertIn("a small fluffy orange tabby cat", prompt)  # 参照のないキャラは言葉で書く
        md = M.h3image_markdown(spec, self.layouts)
        self.assertIn("参照画像: <Picture 1> = mina.png（ミナ）", md)
        spec["characters"][1]["ref_image"] = ""
        self.assertTrue(M.h3_errors(spec, self.layouts))

    def test_edit_prompt_is_one_paragraph(self):
        spec = load_example()
        spec["characters"][0]["ref_image"] = "mina.png"
        prompt, _, _ = M.h3image_prompt(spec, self.layouts)
        self.assertNotIn("\n", prompt)  # 公式の Edit は1段落で書く
        self.assertTrue(prompt.startswith("The character in <Picture 1> is <Subject 1>."))
        # .index(A) は A が最初に出る位置。小さいほど前にある。
        self.assertLess(prompt.index("The target image"), prompt.index("Panel 1"))
        # .pop(キー) は、辞書からそのキーを取り除く。
        spec["characters"][0].pop("ref_image")
        self.assertIn("\n\n", M.h3image_prompt(spec, self.layouts)[0])  # T2I は段落を分けたまま

    def test_grid_is_written_as_rows_and_columns(self):
        # タプルの中のタプルを for で回し、name と grid の2つに分けて受け取る。
        for name, grid in (("neko-satsuei", "4 rows and 1 column"), ("zaitaku", "4 rows and 2 columns")):
            with self.subTest(example=name):
                spec = json.loads((EXAMPLES / f"{name}.spec.json").read_text(encoding="utf-8"))
                prompt, _, _ = M.h3image_prompt(spec, self.layouts)
                self.assertIn(f" The panels are laid out as {grid}.", prompt)
                # MOSS の説明文には足さない
                self.assertNotIn("rows and", M.canvas_description(spec["format"], self.layouts[spec["layout"]], 1))
        spec = json.loads((EXAMPLES / "jisui.spec.json").read_text(encoding="utf-8"))
        self.assertNotIn("laid out as", M.h3image_prompt(spec, self.layouts)[0])  # 1ページは格子でない

    def test_token_estimate_and_long_prompt_warns(self):
        self.assertEqual(M.h3_estimate_tokens("abcd"), 1)
        self.assertEqual(M.h3_estimate_tokens("abcde"), 2)          # 切り上げ
        self.assertEqual(M.h3_estimate_tokens("ねこ abc"), 3)        # 日本語2 + ASCII 4字で1
        spec = load_example()
        # 文字列 * 数 は、その回数くり返した文字列。
        spec["panels"][0]["background_en"] = "猫" * 4000
        warns = M.h3_warnings(spec, self.layouts)
        self.assertEqual(len(warns), 1)
        self.assertIn("トークン", warns[0])
        spec["panels"][0]["background_en"] = "a" * 40000
        warns = M.h3_warnings(spec, self.layouts)
        self.assertEqual(len(warns), 2)
        # str(x) は数を文字列にする。
        self.assertIn(str(M.H3_MAX_CHARS), warns[1])

    def test_token_warning_wording_depends_on_mode(self):
        spec = load_example()
        spec["panels"][0]["background_en"] = "猫" * 4000
        warns = M.h3_warnings(spec, self.layouts)
        self.assertIn("切られる", warns[0])  # T2I は公式どおり「切られる」
        spec["characters"][0]["ref_image"] = "missing.png"
        # 内包表記で、"トークン" を含む注意だけを残す。
        warns = [w for w in M.h3_warnings(spec, self.layouts) if "トークン" in w]
        self.assertEqual(len(warns), 1)
        self.assertIn("Edit", warns[0])  # Edit は上限が書かれていない
        self.assertNotIn("切られる", warns[0])

    def test_reference_image_size_checks(self):
        # テストの中でも import できる。, で区切ると1行で複数読み込める。
        # tempfile は一時フォルダを作る。zlib はここでは CRC（壊れていないか確かめる数）の計算に使う。
        import struct, tempfile, zlib

        # 関数の中の関数（2回目）。PNG の先頭（シグネチャ・IHDR・IEND）だけのバイト列を作る。
        def png(w, h):
            # struct.pack は unpack の逆で、数をバイト列に変える。B は1バイトの符号なし整数。
            ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
            # lambda を名前に入れると、小さな関数として chunk(t, d) と呼べる。バイト列も + でつなげられる。
            chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
            return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")

        # SOI → APP0 → DHT → SOF0（高さ 1500・幅 1200）→ EOI
        # ( ) で囲んで、+ でつなぐ長いバイト列を数行に分けている。b"\x00" * 9 は 0 のバイトを9個並べる。
        jpeg = (b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9
                + b"\xff\xc4" + struct.pack(">H", 4) + b"\x00\x00"
                + b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 1500, 1200, 1) + b"\x01\x11\x00"
                + b"\xff\xd9")
        # with（2回目）: ブロックを抜けると一時フォルダごと消える。as d で、フォルダのパスを文字列で受け取る。
        with tempfile.TemporaryDirectory() as d:
            # 同じ名前 d に Path を入れ直す。文字列から Path に変えて、/ でつなげるようにする。
            d = Path(d)
            # .write_bytes はバイト列を、.write_text は文字列をファイルに書く。
            (d / "thin.png").write_bytes(png(300, 2000))
            (d / "good.png").write_bytes(png(2048, 2048))
            (d / "face.jpg").write_bytes(jpeg)
            (d / "note.txt").write_text("not an image", encoding="utf-8")
            self.assertEqual(M.image_size(d / "thin.png"), (300, 2000))
            self.assertEqual(M.image_size(d / "face.jpg"), (1200, 1500))
            # assertIsNone は None か確かめる。
            self.assertIsNone(M.image_size(d / "note.txt"))
            self.assertIsNone(M.image_size(d / "missing.png"))

            spec = load_example()
            spec["characters"][0]["ref_image"] = "good.png"
            self.assertEqual(M.h3_warnings(spec, self.layouts, d), [])
            spec["characters"][0]["ref_image"] = "face.jpg"
            self.assertEqual(M.h3_warnings(spec, self.layouts, d), [])
            spec["characters"][0]["ref_image"] = "thin.png"
            warns = M.h3_warnings(spec, self.layouts, d)
            self.assertEqual(len(warns), 2)  # 4:1 を超える＋短辺が 1024 未満
            # all(...) は、ジェネレータ式の結果がすべて真なら真。
            self.assertTrue(all(w.startswith("characters[0]（ミナ）") for w in warns))
            self.assertIn("4:1", warns[0])
            self.assertIn("1024", warns[1])
            spec["characters"][0]["ref_image"] = "missing.png"
            warns = M.h3_warnings(spec, self.layouts, d)
            self.assertEqual(len(warns), 1)
            self.assertIn("見つかりません", warns[0])
            spec["characters"][0]["ref_image"] = "note.txt"  # WebP・HEIC など、大きさを読めない形式
            warns = M.h3_warnings(spec, self.layouts, d)
            self.assertEqual(len(warns), 1)
            self.assertIn("大きさを読めませんでした", warns[0])
            self.assertIn("手で確かめてください", warns[0])

            # CLI は spec のあるフォルダから ref_image を探す
            # contextlib は with で使う道具。io.StringIO は、文字列をファイルのように書きためる入れ物。
            import contextlib, io
            spec["characters"][0]["ref_image"] = "thin.png"
            # json.dumps は辞書を JSON の文字列にする。ensure_ascii=False で日本語をそのまま書く。
            (d / "spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            err = io.StringIO()
            # with に , で2つ並べると、両方を同時に使う。redirect_stderr / redirect_stdout で print の出力先を入れ物に変える。
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                # M.main([...]) は、コマンドラインの引数をリストで渡して呼ぶ。str(...) で Path を文字列にする。
                self.assertEqual(M.main(["h3image", str(d / "spec.json")]), 0)  # 注意だけで止めない
            # .getvalue() で、書きためた文字列を取り出す。
            self.assertIn("4:1", err.getvalue())

    def test_cli_rejects_out_of_range_layout(self):
        import contextlib, io, tempfile
        spec = load_example()
        spec.pop("title")
        spec["layout"] = "yonkoma-slim"
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "spec.json"
            path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(M.main(["h3image", str(path)]), 1)
                self.assertEqual(M.main(["moss", str(path)]), 0)  # MOSS はそのまま使える
            self.assertIn("H3-Image", err.getvalue())


if __name__ == "__main__":
    unittest.main()
