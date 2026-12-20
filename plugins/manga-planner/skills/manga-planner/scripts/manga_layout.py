#!/usr/bin/env python3
"""manga-planner の設計書（spec.json）を検査し、ネーム画像と生成モデル用の下書きを作る。

使い方:
  python3 -I manga_layout.py check   spec.json
  python3 -I manga_layout.py preview spec.json --output name.svg
  python3 -I manga_layout.py moss    spec.json --output moss-draft.json
  python3 -I manga_layout.py h3image spec.json --output h3-image.md

標準ライブラリだけで動く。コマの位置は assets/layouts.json のテンプレートから決め、
吹き出しとキャラの箱はこのスクリプトが日本式の読み順（右→左、上→下）で配置する。
2ページは1枚の横長の画像として設計し、生成後に中央で左右に切る（右半分が1ページ目）。
"""
import argparse
import json
# import は別のファイル（モジュール）を読み込む。struct は、バイト列と数を変換する標準ライブラリ。
import struct
import sys
from html import escape
from pathlib import Path

LAYOUTS_PATH = Path(__file__).resolve().parent.parent / "assets" / "layouts.json"

KISHOTENKETSU = ["ki", "sho", "ten", "ketsu"]
# roles: 固定の並び（list）か、起承転結の順を守れば何コマでもよい "flow"
FORMATS = {
    "yonkoma": {"roles": KISHOTENKETSU, "label_ja": "4コマ"},
    "hachikoma": {"roles": KISHOTENKETSU * 2, "label_ja": "8コマ（4コマ×2列）"},
    "page": {"roles": "flow", "label_ja": "1ページ"},
    "spread": {"roles": "flow", "label_ja": "2ページ"},
}
PAGE_TURNS = {"spread": "見開き", "turn": "めくり"}
ROLE_EN = {"ki": "setup", "sho": "development", "ten": "twist", "ketsu": "punchline"}
ROLE_JA = {"ki": "起", "sho": "承", "ten": "転", "ketsu": "結"}
SHOT_EN = {
    "long": "long shot showing the whole place",
    "full": "full shot showing the characters head to toe",
    "medium": "medium shot from the waist up",
    "bust": "bust shot from the chest up",
    "closeup": "close-up on the face",
    "extreme-closeup": "extreme close-up on the eyes or a hand",
}
ANGLE_EN = {
    "eye-level": "eye-level angle",
    "high": "high angle looking down",
    "low": "low angle looking up",
    "birds-eye": "bird's-eye view from directly above",
    "over-shoulder": "over-the-shoulder view",
}
BALLOON_TYPES = {"normal", "whisper", "shout", "thought", "narration"}
COLORS = {"monochrome", "full-color"}

MAX_BALLOONS = 2
MAX_CAST = 2
MAX_CHARACTERS = 3
SOFT_TEXT_LIMIT = 12   # MOSS の文字描画が安定しやすい目安
HARD_TEXT_LIMIT = 25   # これを超える吹き出しは漫画として読みにくい


class SpecError(Exception):
    pass


SPREAD_PAGE_W, SPREAD_H = 1152, 1632  # 2ページ（横長1枚）の1ページ分


def load_layouts():
    """layouts.json に、1ページのテンプレートを2つ組み合わせた2ページのテンプレートを足して返す。"""
    with LAYOUTS_PATH.open(encoding="utf-8") as f:
        layouts = json.load(f)
    pages = {k: v for k, v in layouts.items() if v["format"] == "page" and v["width"] != v["height"]}
    for a, la in pages.items():
        for b, lb in pages.items():
            key = f"spread-{a[len('page-'):]}--{b[len('page-'):]}"
            if key not in layouts:
                layouts[key] = combine_pages(la, lb)
    return layouts


def combine_pages(la, lb):
    """1ページのテンプレート2つを、横長1枚の2ページ（右が1ページ目）に縮めて並べる。"""
    def scale(lay, off):
        sx, sy = SPREAD_PAGE_W / lay["width"], SPREAD_H / lay["height"]
        return [[round(x0 * sx) + off, round(y0 * sy), round(x1 * sx) + off, round(y1 * sy)]
                for x0, y0, x1, y1 in lay["pages"][0]["panels"]]
    name = lambda lay: lay["label_ja"].replace("1ページ・", "")
    note = lambda lay: lay["note_ja"].replace("。迷ったらこれ", "")
    return {
        "format": "spread", "generated": True,
        "label_ja": f"2ページ・{name(la)}＋{name(lb)}",
        "note_ja": f"1ページ目: {note(la)}／2ページ目: {note(lb)}",
        "width": 2 * SPREAD_PAGE_W, "height": SPREAD_H, "reading": "rows", "fold": True,
        "pages": [{"titles": [], "panels": scale(la, SPREAD_PAGE_W)},
                  {"titles": [], "panels": scale(lb, 0)}],
    }


def text_metrics(text):
    lines = text.split("\n")
    return max(len(line) for line in lines), len(lines)


def is_ascii(s):
    return all(ord(c) < 128 for c in s)


def panel_boxes(layout):
    """[(ページ番号, bbox), …] を読む順に返す。"""
    return [(pi, box) for pi, page in enumerate(layout["pages"]) for box in page["panels"]]


def title_slots(layout):
    return [(pi, box) for pi, page in enumerate(layout["pages"]) for box in page["titles"]]


def titles_of(spec, layout):
    """タイトル枠の数に合わせた文字列のリスト。足りなければ SpecError。"""
    slots = title_slots(layout)
    t = spec.get("title")
    if not slots:
        return []
    if isinstance(t, str) and t:
        t = [t]
    if not isinstance(t, list) or len(t) != len(slots) or not all(isinstance(s, str) and s for s in t):
        raise SpecError(f"spec: layout '{spec['layout']}' はタイトル枠が {len(slots)} つあるので、"
                        f"title を{'文字列' if len(slots) == 1 else f' {len(slots)} 個のリスト（読む順）'}で入れてください")
    return t


def role_errors(roles_spec, roles):
    """役割の並びを検査してエラー文のリストを返す。"""
    errs = []
    if isinstance(roles_spec, list):
        for i, (want, got) in enumerate(zip(roles_spec, roles)):
            if got != want:
                errs.append(f"panels[{i}]（{i + 1}コマ目）: role は '{want}'（{ROLE_JA[want]}）にしてください")
        return errs
    order = [KISHOTENKETSU.index(r) for r in roles if r in KISHOTENKETSU]
    if len(order) != len(roles):
        return errs  # 未知の役割は個別に報告済み
    if any(b < a for a, b in zip(order, order[1:])):
        errs.append("role は起→承→転→結の順に並べてください（同じ役割が続くのはよい）")
    missing = [ROLE_JA[r] for r in KISHOTENKETSU if r not in roles]
    if missing:
        errs.append(f"role に {'・'.join(missing)} がありません。起承転結をすべて1コマ以上入れてください")
    return errs


# ---------------------------------------------------------------- 検査

def check(spec, layouts):
    """(errors, warnings) を返す。errors が空なら変換してよい。"""
    errors, warnings = [], []

    def need(obj, key, where):
        v = obj.get(key) if isinstance(obj, dict) else None
        if v in (None, "", []):
            errors.append(f"{where}: {key} がありません")
        return v

    fmt = need(spec, "format", "spec")
    layout_id = need(spec, "layout", "spec")
    if fmt and fmt not in FORMATS:
        errors.append(f"spec: format '{fmt}' には未対応です（対応: {', '.join(FORMATS)}）")
    layout = layouts.get(layout_id) if layout_id else None
    if layout_id and layout is None:
        errors.append(f"spec: layout '{layout_id}' がありません（候補: {', '.join(layouts)}）")
    if layout and fmt and layout["format"] != fmt:
        errors.append(f"spec: layout '{layout_id}' は format '{layout['format']}' 用です")

    if fmt == "spread" and spec.get("page_turn", "spread") not in PAGE_TURNS:
        errors.append(f"spec: page_turn は {', '.join(PAGE_TURNS)} のどれかにしてください")
    color = spec.get("color", "monochrome")
    if color not in COLORS:
        errors.append(f"spec: color は {sorted(COLORS)} のどれかにしてください")
    style = need(spec, "style_en", "spec")
    if style and not is_ascii(style):
        warnings.append("spec: style_en に英語以外が混じっています（生成モデルには英語が安定）")

    if layout:
        try:
            titles_of(spec, layout)
        except SpecError as e:
            errors.append(str(e))
        if not title_slots(layout) and spec.get("title"):
            warnings.append(f"spec: layout '{layout_id}' にはタイトル枠がないので title は描かれません")

    chars = spec.get("characters") or []
    if not chars:
        errors.append("spec: characters が空です（1人以上必要）")
    if len(chars) > MAX_CHARACTERS:
        errors.append(f"spec: 登場人物は {MAX_CHARACTERS} 人までにしてください（多いと描き分けが崩れます）")
    ids = set()
    for i, c in enumerate(chars):
        where = f"characters[{i}]"
        cid = need(c, "id", where)
        need(c, "name", where)
        look = need(c, "look_en", where)
        if cid in ids:
            errors.append(f"{where}: id '{cid}' が重複しています")
        ids.add(cid)
        if look and not is_ascii(look):
            warnings.append(f"{where}: look_en に英語以外が混じっています")

    panels = spec.get("panels") or []
    boxes = panel_boxes(layout) if layout else []
    if layout and len(panels) != len(boxes):
        errors.append(f"spec: panels は {len(boxes)} コマ必要です（今は {len(panels)} コマ）")
    for i, p in enumerate(panels):
        where = f"panels[{i}]（{i + 1}コマ目）"
        if not isinstance(p, dict):
            errors.append(f"{where}: オブジェクトではありません")
            continue
        role = need(p, "role", where)
        if role and role not in KISHOTENKETSU:
            errors.append(f"{where}: role '{role}' は未知です（{', '.join(KISHOTENKETSU)}）")
        need(p, "beat_ja", where)
        shot = need(p, "shot", where)
        if shot and shot not in SHOT_EN:
            errors.append(f"{where}: shot '{shot}' は未知です（{', '.join(SHOT_EN)}）")
        angle = p.get("angle", "eye-level")
        if angle not in ANGLE_EN:
            errors.append(f"{where}: angle '{angle}' は未知です（{', '.join(ANGLE_EN)}）")
        bg = p.get("background_en", "")
        if bg and not is_ascii(bg):
            warnings.append(f"{where}: background_en に英語以外が混じっています")
        if role == "ki" and not bg:
            warnings.append(f"{where}: 起のコマは場所を見せたいので background_en を書くのがおすすめです")

        cast = p.get("cast") or []
        if len(cast) > MAX_CAST:
            errors.append(f"{where}: 1コマのキャラは {MAX_CAST} 人までにしてください")
        for j, m in enumerate(cast):
            if m.get("id") not in ids:
                errors.append(f"{where}: cast[{j}] の id '{m.get('id')}' が characters にありません")
            acting = need(m, "acting_en", f"{where} cast[{j}]")
            if acting and not is_ascii(acting):
                warnings.append(f"{where} cast[{j}]: acting_en に英語以外が混じっています")
        cast_ids = [m.get("id") for m in cast]

        balloons = p.get("balloons") or []
        if len(balloons) > MAX_BALLOONS:
            errors.append(f"{where}: 吹き出しは {MAX_BALLOONS} つまでにしてください（コマを分けるか台詞を削る）")
        for j, b in enumerate(balloons):
            bw = f"{where} balloons[{j}]"
            btype = b.get("type", "normal")
            if btype not in BALLOON_TYPES:
                errors.append(f"{bw}: type '{btype}' は未知です（{', '.join(sorted(BALLOON_TYPES))}）")
            text = need(b, "text", bw)
            if btype != "narration" and b.get("speaker") not in cast_ids:
                errors.append(f"{bw}: speaker '{b.get('speaker')}' がこのコマの cast にいません")
            if text:
                longest, _ = text_metrics(text)
                total = len(text.replace("\n", ""))
                if total > HARD_TEXT_LIMIT:
                    errors.append(f"{bw}: 台詞が {total} 字あります。{HARD_TEXT_LIMIT} 字以内にするか吹き出しを分けてください")
                elif longest > SOFT_TEXT_LIMIT:
                    warnings.append(f"{bw}: 1行 {longest} 字。{SOFT_TEXT_LIMIT} 字以内にするか \\n で改行すると崩れにくくなります")
        if role == "ketsu" and len(balloons) > 1:
            warnings.append(f"{where}: オチのコマの台詞は1つに絞ると決まりやすいです")
        for j, s in enumerate(p.get("sfx") or []):
            need(s, "text", f"{where} sfx[{j}]")

    valid_panels = [p for p in panels if isinstance(p, dict)]
    if fmt in FORMATS and len(valid_panels) == len(panels) == len(boxes) and boxes:
        errors.extend(role_errors(FORMATS[fmt]["roles"], [p.get("role") for p in panels]))
        warnings.extend(direction_warnings(panels))
        if FORMATS[fmt]["roles"] == "flow":
            for pi in range(len(layout["pages"])):
                idx = [k for k, (bp, _) in enumerate(boxes) if bp == pi]
                warnings.extend(big_panel_warnings([panels[k] for k in idx], [boxes[k] for k in idx], idx[0]))
        if fmt == "spread":
            warnings.extend(page_turn_warnings(spec, panels, boxes))
            if spec.get("page_turn", "spread") == "turn" and spanning_panels(layout):
                errors.append(f"spec: layout '{layout_id}' にはページをまたぐコマがあるので、"
                              "page_turn は spread（見開き）にしてください（めくりでは2ページが同時に見えません）")

    if not errors and layout:
        try:
            place(spec, layout)
        except SpecError as e:
            errors.append(str(e))
    return errors, warnings


def direction_warnings(panels):
    """起承転結の区切りごとに、転の絵が単調でないかを見る。"""
    warnings = []
    shots = [(p.get("shot"), p.get("angle", "eye-level")) for p in panels]
    if len(set(shots)) == 1:
        warnings.append("全コマが同じショット・アングルです。転かオチで寄るか角度を変えると単調になりません")
        return warnings
    for i, p in enumerate(panels):
        if p.get("role") == "ten" and (i == 0 or panels[i - 1].get("role") != "ten"):
            before = [shots[k] for k in range(i) if panels[k].get("role") in ("ki", "sho")
                      and k >= i - 2]
            if shots[i] in before:
                warnings.append(f"{i + 1}コマ目（転の最初）が直前のコマと同じショット・アングルです。"
                                "絵を大きく変えると意外さが伝わります")
    return warnings


def spanning_panels(layout):
    """折り目（中央）をまたぐコマの番号のリスト。"""
    if not layout.get("fold"):
        return []
    mid = layout["width"] / 2
    return [i for i, (_, b) in enumerate(panel_boxes(layout)) if b[0] < mid < b[2]]


def page_turn_warnings(spec, panels, boxes):
    """2ページで、見開き・めくりの効果を生かせているかを見る。"""
    mode = spec.get("page_turn", "spread")
    pages = [bp for bp, _ in boxes]
    first_p2 = pages.index(1)
    if mode == "turn" and panels[first_p2].get("role") not in ("ten", "ketsu"):
        return ["めくりの場合、2ページ目の最初のコマに転（意外な展開）を置くと、めくった瞬間に驚かせられます。"
                "1ページ目の最後は「引き」（続きが気になる場面）にします"]
    if mode == "spread" and any(p.get("role") == "ketsu" for p in panels[:first_p2]):
        return ["見開きでは2ページが同時に目に入るので、結（オチ）は2ページ目の最後のコマだけに置くと先に見えにくくなります"]
    return []


def big_panel_warnings(panels, boxes, offset=0):
    """コマの大きさがそろっていないページで、大ゴマを承に使っていないかを見る。"""
    areas = [(b[2] - b[0]) * (b[3] - b[1]) for _, b in boxes]
    if max(areas) < min(areas) * 1.5:
        return []
    big = max(range(len(areas)), key=areas.__getitem__)
    if panels[big].get("role") == "sho":
        return [f"{big + 1 + offset}コマ目は一番大きいコマ（大ゴマ）ですが、役割が承です。"
                "大ゴマは起（場所や登場）・転（山場）・結（オチ）に使うと効きます"]
    return []


# ---------------------------------------------------------------- 配置

def place(spec, layout):
    """コマごとに、ページ番号と吹き出し・キャラ・擬音の箱（ページ内の絶対座標）を返す。"""
    chars = {c["id"]: c for c in spec["characters"]}
    result = []
    for i, (p, (page, box)) in enumerate(zip(spec["panels"], panel_boxes(layout))):
        x0, y0, x1, y1 = box
        pw, ph = x1 - x0, y1 - y0
        inset = round(min(pw, ph) * 0.04)
        fs = max(16, round(min(pw, ph * 1.6) * 0.045))
        pad = round(fs * 0.8)
        inner = pw - 2 * inset

        # 吹き出し: 上端に、右から左へ並べる（日本式の読み順）
        balloons = []
        right = x1 - inset
        band_bottom = y0 + inset
        for b in p.get("balloons") or []:
            longest, lines = text_metrics(b["text"])
            # 楕円に内接させるため、文字の箱を約1.4倍に広げる
            w = round((longest * fs + pad) * 1.4)
            h = round((lines * fs * 1.3 + pad) * 1.4)
            if w > inner * 0.9:
                raise SpecError(
                    f"panels[{i}]（{i + 1}コマ目）: 「{b['text']}」が1行に長すぎてコマに収まりません。\\n で改行してください")
            left = right - w
            if left < x0 + inset:
                raise SpecError(
                    f"panels[{i}]（{i + 1}コマ目）: 吹き出しが横に並びきりません。台詞を短くするか改行してください")
            if y0 + inset + h > y0 + ph * 0.6:
                raise SpecError(
                    f"panels[{i}]（{i + 1}コマ目）: 「{b['text']}」が縦に長すぎてコマに収まりません。行を減らしてください")
            bb = [left, y0 + inset, right, y0 + inset + h]
            balloons.append({"balloon": b, "bbox": bb, "font": fs})
            band_bottom = max(band_bottom, bb[3])
            right = left - inset

        # キャラ: 吹き出しの下。最初に話す人を右に置く
        cast = list(p.get("cast") or [])
        speakers = [b["speaker"] for b in p.get("balloons") or [] if b.get("speaker")]
        order = {sid: k for k, sid in enumerate(speakers)}
        cast.sort(key=lambda m: order.get(m["id"], len(order)))
        top = max(band_bottom + inset // 2, y0 + round(ph * 0.18))
        bottom = y1 - inset
        figures = []
        n = len(cast)
        slot_w = (pw - 2 * inset) / max(n, 1)
        for k, m in enumerate(cast):
            r = x1 - inset - k * slot_w
            l = r - slot_w
            side = None if n == 1 else ("right" if k == 0 else "left")
            figures.append({"member": m, "character": chars[m["id"]], "side": side,
                            "bbox": [round(l), top, round(r), bottom]})

        side_of = {f["member"]["id"]: f["side"] for f in figures}
        for bl in balloons:
            bl["speaker_side"] = side_of.get(bl["balloon"].get("speaker"))

        # 擬音: 左の中ほどに重ねる（左は最後に読む位置なので、余韻の音に向く）
        sfx = []
        for k, s in enumerate(p.get("sfx") or []):
            sw, sh = round(pw * 0.32), round(ph * 0.16)
            sy = y0 + round(ph * 0.55) + k * (sh + inset)
            sfx.append({"sfx": s, "bbox": [x0 + inset, sy, x0 + inset + sw, sy + sh]})

        result.append({"index": i, "page": page, "panel": p, "bbox": box,
                       "balloons": balloons, "figures": figures, "sfx": sfx})
    return result


# ---------------------------------------------------------------- MOSS 下書き

BALLOON_CAPTION = {
    "normal": "White oval speech bubble with a thin black outline{tail}, containing black Japanese manga lettering.",
    "whisper": "Small white speech bubble with a dotted outline indicating whispering{tail}, containing black Japanese manga lettering.",
    "shout": "Large spiky shout-style speech bubble with a jagged black outline{tail}, containing bold black Japanese manga lettering.",
    "thought": "Cloud-shaped thought bubble with small trailing circles{tail}, containing black Japanese manga lettering.",
    "narration": "Rectangular narration box with a thin black border and white fill, containing black Japanese manga lettering.",
}


def canvas_description(fmt, layout, n_titles):
    """summary.caption の最初の文（画像全体の体裁と読み順）。"""
    if fmt == "yonkoma" and layout["width"] > layout["height"]:
        return ("A horizontal four-panel Japanese yonkoma comic strip on a white banner, four equal panels "
                "placed side by side and separated by clean white gutters. Panels read from right to left.")
    if fmt == "yonkoma":
        return ("A vertical four-panel Japanese yonkoma comic strip on a white page"
                + (", with a short title at the top and" if n_titles else ", with")
                + " four equal stacked horizontal panels separated by clean white gutters. "
                "Panels read from top to bottom.")
    if fmt == "hachikoma":
        return ("Two vertical four-panel Japanese yonkoma comic strips placed side by side on one white page"
                + (", each with a short title at the top" if n_titles else "")
                + ", eight equal panels in total separated by clean white gutters. "
                "Read the right strip first from top to bottom, then the left strip from top to bottom.")
    if fmt == "page":
        n = len(panel_boxes(layout))
        shape = "square " if layout["width"] == layout["height"] else ""
        return (f"A single {shape}Japanese manga page with {n} panels of varied sizes separated by clean white gutters, "
                "with wider gutters between rows. Panels read right to left within a row, rows top to bottom.")
    if fmt == "spread":
        span = (" One large panel spans across both pages, crossing the center fold."
                if spanning_panels(layout) else
                " No panel crosses the center fold.")
        return ("A two-page Japanese manga spread drawn as one wide image: the right half is page 1 and "
                "the left half is page 2, divided by a white vertical gutter at the center fold, "
                "each page with its own white margins and panels of varied sizes." + span +
                " Read the right page first, then the left page; within each page, panels read right to left "
                "within a row and rows top to bottom.")
    raise SpecError(f"format '{fmt}' の説明文がありません")


META = {
    "yonkoma": ["yonkoma", "4-panel manga", "comic strip", "manga"],
    "hachikoma": ["yonkoma", "4-panel manga", "comic strip", "manga"],
    "page": ["manga", "manga page", "comic"],
    "spread": ["manga", "two-page spread", "comic"],
}


def moss_draft(spec, layouts):
    """MOSS の編集用ドラフトを返す。2ページも1枚の画像として作り、生成後に中央で切る。"""
    layout = layouts[spec["layout"]]
    placed = place(spec, layout)
    titles = titles_of(spec, layout)
    color = spec.get("color", "monochrome")
    looks = "; ".join(c["look_en"].rstrip(".") for c in spec["characters"])
    meta = list(META.get(spec["format"], ["manga"])) + (["full color"] if color == "full-color" else [])
    caption = (
        f"{canvas_description(spec['format'], layout, len(titles))} "
        f"{spec['style_en'].rstrip('.')}. "
        f"{'Black and white with gray screentone' if color == 'monochrome' else 'Full color'}. "
        f"Consistent character design across all panels: {looks}. "
        f"Speech bubbles are white with thin black outlines, "
        f"contain short Japanese manga lettering and read from right to left within each panel."
    )
    items = []
    for (_, box), text in zip(title_slots(layout), titles):
        items.append({"label": "text",
                      "caption": "Bold black Japanese comic title lettering, centered, with no backing panel.",
                      "text": text, "bbox": box})
    for pl in placed:
        items.extend(panel_items(pl["index"] + 1, pl))
    return {
        "width": layout["width"], "height": layout["height"],
        "bbox_coord_space": "abs", "bbox_format": "xyxy",
        "summary": {"meta": meta, "canvas": "multi_panel", "caption": caption},
        "items": items,
    }


def panel_items(n, pl):
    p = pl["panel"]
    items = []
    cap = ", ".join([f"Panel {n} ({ROLE_EN[p['role']]}): a rectangular manga panel with a thick black border",
                     SHOT_EN[p["shot"]], ANGLE_EN[p.get("angle", "eye-level")]]) + "."
    for extra in (p.get("background_en"), p.get("effects_en")):
        if extra:
            cap += " " + extra.rstrip(".") + "."
    items.append({"label": "object", "caption": cap, "bbox": pl["bbox"]})
    for f in pl["figures"]:
        where = f" on the {f['side']} side of the panel" if f["side"] else ""
        items.append({"label": "character",
                      "caption": f"{f['character']['look_en'].rstrip('.')}{where}, "
                                 f"{f['member']['acting_en'].rstrip('.')}.",
                      "bbox": f["bbox"]})
    for bl in pl["balloons"]:
        b = bl["balloon"]
        btype = b.get("type", "normal")
        if btype == "narration":
            tail = ""
        elif bl["speaker_side"]:
            tail = f" and a tail pointing to the character on the {bl['speaker_side']}"
        else:
            tail = " and a tail pointing to the speaker"
        items.append({"label": "text", "caption": BALLOON_CAPTION[btype].format(tail=tail),
                      "text": b["text"], "bbox": bl["bbox"]})
    for s in pl["sfx"]:
        items.append({"label": "text",
                      "caption": s["sfx"].get("caption_en")
                      or "Bold hand-drawn Japanese sound effect lettering, slightly tilted, with no bubble.",
                      "text": s["sfx"]["text"], "bbox": s["bbox"]})
    return items


# ---------------------------------------------------------------- H3-Image プロンプト

# 名前 = 値 は代入。大文字だけの名前は「変えない値（定数）」という慣習。* はかけ算。
# 行の途中の # から行末まではコメントで、実行されない。
H3_PIXELS = 4096 * 4096        # minimax-h3-image-prompt-craft の推奨（16MP）
# a, b = x, y は、右の値を左の名前に順に入れる（一度に2つ代入）。
# / は割り算で、結果は小数（float）になる。
H3_RATIO_MIN, H3_RATIO_MAX = 1 / 3, 3
# ここから下も同じ形の代入（定数）が続く。
H3_TOKEN_LIMIT = 4096          # 公式 API: T2I（disable_prompt_enhanced=true）では先頭の約 4096 トークンだけ使われる
H3_SOFT_TOKENS = 3600          # 見積もりの誤差を見込んだ目安
H3_MAX_CHARS = 32000           # 公式 API: prompt は 32,000 字まで
H3_MAX_REFS = 16               # 参照画像の上限
H3_REF_MIN, H3_REF_MAX = 128, 8192   # 公式 API: 参照画像の1辺
H3_REF_RATIO = 4               # 公式 API: 参照画像の長辺:短辺は 4:1 まで
H3_REF_SHORT, H3_REF_SHORT_ID = 1024, 2048  # ComfyUI チュートリアル: 短辺の目安（顔を似せたいなら 2048）
# { キー: 値, ... } は辞書（キーから値を引く表）。H3_GRID["yonkoma"] のように [キー] で値を取り出す。
H3_GRID = {"yonkoma": "4 rows and 1 column", "hachikoma": "4 rows and 2 columns"}  # 公式: 格子は行と列で書く

# 辞書は { の後で改行して、1行に1組ずつ書いてもよい。最後の } で閉じる。
BALLOON_H3 = {
    "normal": "a white oval speech bubble with a thin black outline",
    "whisper": "a small white speech bubble with a dotted outline for whispering",
    "shout": "a large spiky shout-style speech bubble with a jagged black outline",
    "thought": "a cloud-shaped thought bubble with small trailing circles",
    "narration": "a rectangular narration box with a thin black border and white fill",
}


# def は関数の定義。( ) の中が引数で、: の後ろの字下げした行が中身。
# すぐ下の """...""" はドキュメント文字列（docstring）。関数の説明で、help() などで読める。
def ratio_label(w, h):
    """幅:高さを短い整数比で返す。きれいに割れなければ近い小さな比に「約」を付ける。"""
    # 関数の中でも import できる。from A import B は、A の中の B だけを取り込み、B と短く書けるようにする。
    # gcd は最大公約数を返す関数。
    from math import gcd
    g = gcd(w, h)
    # // は割り算の商（小数点以下を切り捨てた整数）。
    a, b = w // g, h // g
    # if 条件: は、条件が真のときだけ字下げした行を動かす。max は一番大きい値を返す。<= は「以下」。
    if max(a, b) <= 32:
        # return は値を返して関数を抜ける。f"..." は f文字列で、{ } の中の式の値を埋め込む。
        return f"{a}:{b}"
    r = w / h
    # min(並び, key=関数) は、関数で測った値が一番小さい要素を返す。key= のように名前を付けて渡す引数をキーワード引数という。
    # ((x, y) for x in ... for y in ...) はジェネレータ式。for を2つ重ねて、x と y のすべての組を順に作る。
    # (x, y) はタプル（変えられない並び）。range(1, 11) は 1 から 10 まで（終わりの 11 は含まない）。
    # lambda t: 式 は名前のない小さな関数。t[0] は t の 0 番目（最初）の要素。abs は絶対値。
    best = min(((x, y) for x in range(1, 11) for y in range(1, 11)), key=lambda t: abs(t[0] / t[1] - r))
    return f"約 {best[0]}:{best[1]}"


def h3_size_errors(layout_id, layout, layouts):
    """H3-Image の縦横比（1:3〜3:1）に入らないテンプレートならエラー文を返す。"""
    # layout["width"] は、辞書 layout からキー "width" の値を取り出す。
    r = layout["width"] / layout["height"]
    # a <= r <= b のように比べる式はつなげて書ける。「a <= r かつ r <= b」と同じ。
    if H3_RATIO_MIN <= r <= H3_RATIO_MAX:
        # [] は空のリスト（変えられる並び）。
        return []
    # [式 for k, v in ... if 条件] はリスト内包表記。条件に合う要素だけで新しいリストを作る。
    # .items() は辞書の (キー, 値) の組を順に返す。k, v で2つに分けて受け取る。
    # .get("generated") は、キーが無ければ None を返す（[ ] だとエラーになる）。
    # not は真偽を逆にする。and は「両方とも真なら真」。
    # ( ) や [ ] の中なら、式の途中で改行してよい。
    near = [k for k, v in layouts.items() if v["format"] == layout["format"] and not v.get("generated")
            and H3_RATIO_MIN <= v["width"] / v["height"] <= H3_RATIO_MAX]
    # 文字列を2つ並べると、間に + が無くても1つにつながる。ここでは長い文を2行に分けるために使う。
    # f"..." の { } の中の文字列は、外側と違う ' で囲む（同じ " は Python 3.12 より前では使えない）。
    # ', '.join(near) は near の要素を ", " でつないだ文字列。A or B は、A が空なら B になる。
    return [f"spec: layout '{layout_id}' は縦横比 {ratio_label(layout['width'], layout['height'])} で、"
            f"H3-Image の 1:3〜3:1 に入りません（候補: {', '.join(near) or 'なし'}）"]


def h3_size(layout):
    """テンプレートの縦横比のまま約16MP・両辺32の倍数。折り目があれば幅を64の倍数にして左右を同じ幅にする。"""
    w, h = layout["width"], layout["height"]
    r = w / h
    # ** はべき乗。** 0.5 は平方根。
    H = (H3_PIXELS / r) ** 0.5
    # x if 条件 else y は、条件が真なら x、偽なら y になる式。
    # get の結果が None（キーが無い）なら、偽として扱われる。
    wstep = 64 if layout.get("fold") else 32
    # return a, b のように , で区切ると、タプル (a, b) を返す。
    # round は四捨五入して整数にする（ちょうど .5 のときは偶数のほうに丸める）。
    return round(H * r / wstep) * wstep, round(H / 32) * 32


def where_en(box, area):
    """area（ページの範囲）の中で box がどこにあり、どれくらいの大きさかを英語で返す。"""
    # area は4つの値のタプル。左に名前を4つ並べると、順に分けて受け取る（アンパック）。
    ax0, ay0, ax1, ay1 = area
    x0, y0, x1, y1 = box
    wf, hf = (x1 - x0) / (ax1 - ax0), (y1 - y0) / (ay1 - ay0)
    cx, cy = ((x0 + x1) / 2 - ax0) / (ax1 - ax0), ((y0 + y1) / 2 - ay0) / (ay1 - ay0)
    # if と else: を組にすると、条件が偽のときは else: の下を動かす。> は「より大きい」。
    if hf > 0.8:
        v = ""
    else:
        # x if A else y if B else z は条件をつなげた形。左から順に調べ、最初に真になったところの値になる。
        v = ("top" if cy < 0.2 else "upper" if cy < 0.4 else "middle" if cy < 0.6
             else "lower" if cy < 0.8 else "bottom")
    if wf > 0.8:
        # in は「並びの中にあるか」。("top", "middle", "bottom") はタプル。
        part = v if v in ("top", "middle", "bottom") else f"{v} part"
        # 空の文字列 "" は偽として扱われる。v が空なら else の後ろの値になる。
        pos = f"across the full width at the {part}" if v else "filling the whole area"
    else:
        # if else の式は ( ) で囲むと入れ子にできる。
        hpos = "right" if cx > 0.6 else ("left" if cx < 0.4 else "center")
        pos = f"at the {v} {hpos}" if v else f"at the {hpos}, running the full height"
    # f文字列の { } には、計算や関数の呼び出し（round(wf * 100)）も書ける。
    return f"{pos}, about {round(wf * 100)}% of the width and {round(hf * 100)}% of the height"


def in_panel_en(box, panel):
    """コマの中の位置（吹き出し・擬音用）。"""
    px0, py0, px1, py1 = panel
    x0, y0, x1, y1 = box
    cx = ((x0 + x1) / 2 - px0) / (px1 - px0)
    cy = ((y0 + y1) / 2 - py0) / (py1 - py0)
    h = "right" if cx > 0.6 else ("left" if cx < 0.4 else "center")
    v = "upper" if cy < 0.4 else ("lower" if cy > 0.6 else "middle")
    # == は「等しいか」を比べる（= は代入）。
    return f"{h} side of the panel" if v == "middle" else f"{v} {h} of the panel"


def page_areas(layout):
    """ページごとの範囲。2ページは右半分が1ページ目。"""
    W, H = layout["width"], layout["height"]
    # if の条件に値をそのまま書くと、None・0・空なら偽、それ以外は真として扱われる。
    if layout.get("fold"):
        # [(...), (...)] はタプルを並べたリスト。
        return [(W // 2, 0, W, H), (0, 0, W // 2, H)]
    return [(0, 0, W, H)]


def quote(text):
    """画面に出る文字を引用符で囲む。改行があれば行ごとに囲み、行の順を言葉で伝える。"""
    # .split("\n") は、文字列を改行で区切ってリストにする。\n は改行を表す書き方。
    lines = text.split("\n")
    # len は長さ（要素の数）。
    if len(lines) == 1:
        # ' で囲んだ f文字列。中の " は、そのまま文字として出る。
        return f'"{text}"'
    # ", then ".join(...) は ", then " で要素をつなぐ。join の ( ) にはジェネレータ式をそのまま渡せる。
    # 文字列どうしの + は、つなげる。
    return f"in {len(lines)} lines: " + ", then ".join(f'"{s}"' for s in lines)


def h3_refs(spec):
    """参照画像（characters[].ref_image）を渡す順に返す。[(Picture番号, character), …]"""
    # リスト内包表記（2回目）。ref_image があるキャラだけを集める。
    refs = [c for c in spec["characters"] if c.get("ref_image")]
    # enumerate は (番号, 要素) の組を 0 から順に返す。k + 1 で 1 から数える。
    return [(k + 1, c) for k, c in enumerate(refs)]


def h3image_prompt(spec, layouts):
    """MiniMax-H3-Image 用の英文プロンプトを返す。(prompt, (width, height), refs)"""
    # [ ] を重ねて、spec の "layout" の値をキーにして layouts から引く。
    layout = layouts[spec["layout"]]
    placed = place(spec, layout)
    titles = titles_of(spec, layout)
    # .get(キー, 既定値) は、キーが無ければ既定値を返す。
    color = spec.get("color", "monochrome")
    refs = h3_refs(spec)
    # {キー: 値 for ...} は辞書内包表記。キャラの id から "<Subject 1>" などを引く表を作る。
    subject = {c["id"]: f"<Subject {n}>" for n, c in refs}
    areas = page_areas(layout)
    # set は集合（重なりのない値の集まり）。in で「含むか」を速く調べられる。
    spans = set(spanning_panels(layout))

    # 関数の中にも def で関数を作れる。中の関数は、外の関数の名前（spec や subject）をそのまま使える。
    def who(cid):
        # next(ジェネレータ式) は、条件に合う最初の1つを返す。見つからないと StopIteration というエラーになる。
        c = next(c for c in spec["characters"] if c["id"] == cid)
        # .rstrip(".") は右端の "." を取り除く。A or B（2回目）: A が None なら B。
        return subject.get(cid) or c["look_en"].rstrip(".")

    paras = []
    # 1. 参照の定義と関係（参照画像があるときだけ。H3 の Edit の書き方）
    # 空のリストは偽、要素があれば真。
    if refs:
        # _ は「使わない値」を受け取る名前の慣習。(n, c) の c を使わないので _ にしている。
        defs = " ".join(f"The character in <Picture {n}> is <Subject {n}>." for n, _ in refs)
        # 関数の ( ) の中で改行してよい。2行の文字列はつながって1つになる（2回目）。
        rel = " ".join(
            f"<Subject {n}> is partially preserved; their face, hairstyle, hair color and outfit remain "
            f"while their pose, expression, scale and placement change in each panel." for n, _ in refs)
        # .append(x) は、リストの最後に x を足す。
        paras.append(f"{defs} The target image is a new Japanese manga artwork featuring the referenced characters. {rel}")

    # 2. 何の画像か・全体のレイアウト（格子なら行と列の数も書く）
    head = canvas_description(spec["format"], layout, len(titles))
    # キーが無ければ None（2回目）。
    grid = H3_GRID.get(spec["format"])
    if spec["format"] == "yonkoma" and layout["width"] > layout["height"]:
        grid = "1 row and 4 columns"
    # None は偽として扱われる。
    if grid:
        # a += b は a = a + b の短い書き方。文字列ならつなげる。
        head += f" The panels are laid out as {grid}."
    if titles:
        slots = title_slots(layout)
        tt = []
        # for 名前 in 並び: は、並びの要素を1つずつ取り出して、字下げした行をくり返す。
        # zip(a, b) は a と b を先頭から1つずつ組にする。(pi, box), t のように入れ子で分けて受け取れる。
        for (pi, box), t in zip(slots, titles):
            if spec["format"] == "hachikoma":
                # box[0] はタプルの最初の値（左端の x）。( ) の中は if else の式（2回目）。
                at = "at the top of the " + ("right" if box[0] > layout["width"] / 2 else "left") + " strip"
            else:
                # .split(",")[0] は "," で区切った最初の部分。メソッドの結果に、そのまま [ ] を続けられる。
                at = where_en(box, areas[pi]).split(",")[0]
            tt.append(f"the title {quote(t)} in bold black lettering {at}")
        head += " The page shows " + " and ".join(tt) + ", with no backing panel."
    paras.append(head)

    # 3. 画風・色・キャラ
    # not in は「含まれないか」。辞書に in を使うと、キーを調べる。
    others = [c for c in spec["characters"] if c["id"] not in subject]
    looks = "; ".join(c["look_en"].rstrip(".") for c in others)
    # ( ) で囲んだ2行の f文字列をつなぐ。{ } の中で .rstrip を呼んだり、if else の式を書いたりしている。
    style = (f"{spec['style_en'].rstrip('.')}. "
             f"{'Black and white ink with gray screentone' if color == 'monochrome' else 'Full color'}. ")
    if looks:
        style += f"Each character keeps the same design in every panel: {looks}."
    else:
        style += "Each character keeps the same design in every panel."
    # .strip() は両端の空白を取り除く。
    paras.append(style.strip())

    # 4. コマごと（読む順）
    # for（2回目）: placed のコマを、読む順に1つずつ取り出す。
    for pl in placed:
        p = pl["panel"]
        n = pl["index"] + 1
        # 集合 spans に入っているか（2ページにまたがるコマか）。
        if pl["index"] in spans:
            full = where_en(pl["bbox"], (0, 0, layout["width"], layout["height"]))
            # .replace(A, B, 1) は、最初の1つだけ A を B に置きかえる（3つ目の引数は回数）。
            # .startswith(A) は A で始まるか。
            place_txt = (full.replace("across the full width", "across both pages over the center fold", 1)
                         if full.startswith("across the full width") else "over the center fold " + full)
        else:
            place_txt = where_en(pl["bbox"], areas[pl["page"]])
            page_txt = f" of page {pl['page'] + 1}" if len(areas) > 1 else ""
            place_txt = place_txt.replace(",", page_txt + ",", 1)
        # ROLE_EN[p['role']] のように、[ ] の中に別の辞書の値を書いて引ける。
        s = (f"Panel {n} ({ROLE_EN[p['role']]}) sits {place_txt}. It is a rectangular panel with a thick black border, "
             f"framed as a {SHOT_EN[p['shot']]}, {ANGLE_EN[p.get('angle', 'eye-level')]}.")
        # ( , ) のタプルを for でくり返す。
        for extra in (p.get("background_en"), p.get("effects_en")):
            if extra:
                s += " " + extra.rstrip(".") + "."
        for f in pl["figures"]:
            side = f" on the {f['side']} side" if f["side"] else ""
            # f["member"]["id"] は [ ] を重ねて、入れ子の辞書の奥の値を取る。
            name = who(f["member"]["id"])
            # name[0] は最初の1字、name[1:] は2字目から最後まで（スライス）。.upper() は大文字にする。
            s += f" {name[0].upper()}{name[1:]} appears{side}, {f['member']['acting_en'].rstrip('.')}."
        for bl in pl["balloons"]:
            b = bl["balloon"]
            btype = b.get("type", "normal")
            # elif は「そうでなく、もしこの条件なら」。if の後に何個でも続けられる。
            if btype == "narration":
                tail = ""
            elif bl["speaker_side"]:
                tail = f", its tail pointing to the character on the {bl['speaker_side']},"
            else:
                tail = ", its tail pointing to the speaker,"
            s += (f" At the {in_panel_en(bl['bbox'], pl['bbox'])}, {BALLOON_H3[btype]}{tail} "
                  f"contains the Japanese manga lettering {quote(b['text'])}.")
        for sx in pl["sfx"]:
            # (A or B) で caption_en が無ければ既定の文を使い、その結果に .rstrip を続ける。
            how = (sx["sfx"].get("caption_en") or "bold hand-drawn Japanese lettering, slightly tilted, "
                   "with no bubble").rstrip(".")
            # .lower() は小文字にする。
            s += (f" At the {in_panel_en(sx['bbox'], pl['bbox'])}, the sound effect {quote(sx['sfx']['text'])} "
                  f"appears as {how[0].lower()}{how[1:]}.")
        paras.append(s)

    # 5. 文字のしめ
    paras.append("Speech bubbles read from right to left within each panel. Apart from the quoted lettering, "
                 "the image contains no other text, letters, numbers or panel numbers.")
    # 参照画像があるとき（Edit）は公式の書き方どおり1段落にする
    if refs:
        # 3つの値をタプルで返す（2回目）。改行を空白に置きかえてから、" " でつないで1段落にする。
        return " ".join(x.replace("\n", " ") for x in paras), h3_size(layout), refs
    return "\n\n".join(paras), h3_size(layout), refs


def h3_errors(spec, layouts):
    """H3-Image に変換するときだけの検査。"""
    errors = h3_size_errors(spec["layout"], layouts[spec["layout"]], layouts)
    # enumerate（2回目）: 番号 i と要素 c を受け取る。
    for i, c in enumerate(spec["characters"]):
        ref = c.get("ref_image")
        # is not None は「None ではないか」。None と比べるときは == ではなく is を使う慣習。
        # isinstance(x, str) は x が文字列か調べる。
        if ref is not None and not (isinstance(ref, str) and ref):
            errors.append(f"characters[{i}]: ref_image は画像ファイルのパス（文字列）にしてください")
    if len(h3_refs(spec)) > H3_MAX_REFS:
        errors.append(f"spec: 参照画像は {H3_MAX_REFS} 枚までです")
    return errors


def h3_estimate_tokens(text):
    """トークン数の見積もり。ASCII は4字で1トークン、日本語など ASCII 以外は1字1トークンと数え、切り上げる。"""
    # sum(1 for ...) は、条件に合うたびに 1 を足して数を数える。
    # ord(ch) は文字の番号（Unicode のコードポイント）。128 未満が ASCII。
    n_ascii = sum(1 for ch in text if ord(ch) < 128)
    # -(-a // b) は a / b の切り上げ。// は小さいほうへ切り捨てるので、符号を2回変えると切り上げになる。
    return -(-n_ascii // 4) + (len(text) - n_ascii)


def image_size(path):
    """PNG・JPEG の (幅, 高さ) を返す。見つからない・読めない・ほかの形式なら None。"""
    # try: の中でエラー（例外）が起きると、下の except: に飛ぶ。
    try:
        # with 式 as f: は、ブロックを抜けると自動で後かたづけ（ここではファイルを閉じる）をする。
        # open(path, "rb") は、ファイルをバイナリ（バイト列）で読むために開く。
        with open(path, "rb") as f:
            # .read(24) は24バイト読む。結果はバイト列（bytes）。
            head = f.read(24)
            # b"..." はバイト列の書き方。\x89 は16進で 89 の1バイト。\r と \n は改行に使う制御文字。
            # head[:8] は先頭から8バイト、head[12:16] は 12〜15 バイト目（スライス。終わりの番号は含まない）。
            if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                # struct.unpack(形式, バイト列) は、バイト列を数に変えてタプルで返す。
                # ">II" の > は大きい桁が先（ビッグエンディアン）、I は4バイトの符号なし整数。I が2つで2つの数。
                w, h = struct.unpack(">II", head[16:24])
                # 0 は偽なので、w と h がどちらも 0 でないときだけ (w, h) を返す。
                return (w, h) if w and h else None
            # != は「等しくないか」。
            if head[:2] != b"\xff\xd8":
                return None
            # .seek(2) は、読む位置をファイルの先頭から2バイト目に移す。
            f.seek(2)
            # while 条件: は、条件が真のあいだくり返す。while True: は return などで抜けるまで続く。
            while True:  # JPEG はマーカーを順にたどって SOF（大きさの入った区切り）を探す
                c = f.read(1)
                # 空のバイト列（ファイルの終わり）は偽。not c で「もう読めない」を調べる。
                if not c:
                    return None
                if c != b"\xff":
                    # continue は、くり返しの残りを飛ばして次の回へ進む。
                    continue
                m = f.read(1)
                # while（2回目）: \xff が続くあいだ読み飛ばす。
                while m == b"\xff":
                    m = f.read(1)
                if not m:
                    return None
                # バイト列に [0] を付けると、その1バイトが整数（0〜255）で取れる。
                m = m[0]
                # 0x01 のように 0x で始まる数は16進数。
                if m in (0x01, 0xD8) or 0xD0 <= m <= 0xD7:  # 長さを持たないマーカー
                    continue
                if m in (0xD9, 0xDA):  # 画像の終わり・画像データの始まり。SOF がなかった
                    return None
                seg = f.read(2)
                if len(seg) < 2:
                    return None
                # H は2バイトの符号なし整数。unpack はタプルを返すので、[0] で中の数を取る。
                n = struct.unpack(">H", seg)[0]
                if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):  # SOF0〜SOF15（DHT・JPG・DAC を除く）
                    data = f.read(5)
                    if len(data) < 5:
                        return None
                    # data[1:5] は 1〜4 バイト目。H が2つで、高さ・幅の順に2つの数を取る。
                    h, w = struct.unpack(">HH", data[1:5])
                    return (w, h) if w and h else None
                if n < 2:
                    return None
                # .seek の2つ目の引数 1 は、「今の位置から」進めるという意味。
                f.seek(n - 2, 1)
    # except (A, B): は、A か B のエラーが起きたときに動く。OSError はファイルを開く・読むときのエラー。
    except (OSError, ValueError):
        return None


# base_dir=None は既定値つきの引数。呼ぶときに省くと None になる。
def h3_warnings(spec, layouts, base_dir=None):
    """H3-Image に変換するときの注意。base_dir は ref_image の相対パスの基準（spec のあるフォルダ）。"""
    # 3つ返ってくるうち、prompt だけ使う。残りは _ で受けて使わない（2回目）。
    prompt, _, _ = h3image_prompt(spec, layouts)
    warnings = []
    tokens = h3_estimate_tokens(prompt)
    if tokens > H3_SOFT_TOKENS:
        # 参照画像のリストが空でなければ真（参照画像つき＝Edit）。
        if h3_refs(spec):
            # ( ) の中で2行の文字列をつなぐ。1行目は f文字列、2行目は { } の無いふつうの文字列。
            warnings.append(f"H3-Image のプロンプトが約 {tokens} トークンあります（見積もり）。参照画像つき（Edit）の上限は"
                            "公式に書かれていませんが、長いプロンプトは崩れやすいので、acting_en や background_en を短くすると安全です")
        else:
            warnings.append(f"H3-Image のプロンプトが約 {tokens} トークンあります（見積もり）。先頭の約 {H3_TOKEN_LIMIT} "
                            "トークンより後ろは切られるので、acting_en や background_en を短くすると安全です")
    if len(prompt) > H3_MAX_CHARS:
        warnings.append(f"H3-Image のプロンプトが {len(prompt)} 字あります。MiniMax API は {H3_MAX_CHARS} 字を超えると受け付けません")
    # Path(...) はファイルのパスを表す型（pathlib）。base_dir が無ければ今のフォルダ "." にする。
    base = Path(base_dir) if base_dir else Path(".")
    for i, c in enumerate(spec["characters"]):
        ref = c.get("ref_image")
        # continue（2回目）: ref_image が無いキャラは飛ばす。
        if not ref:
            continue
        who = f"characters[{i}]（{c['name']}）"
        # Path に / を使うと、パスをつなげる（割り算ではない）。
        path = base / ref
        size = image_size(path)
        # is None は「None か」を調べる。
        if size is None:
            # .exists() は、そのパスにファイルやフォルダがあるか。
            if not path.exists():
                warnings.append(f"{who}: ref_image '{ref}' が見つかりません。ComfyUI の input フォルダからのパスなら、このままで構いません")
            else:
                warnings.append(f"{who}: ref_image '{ref}' の大きさを読めませんでした（調べられるのは PNG と JPEG だけです）。"
                                f"1辺 {H3_REF_MIN}〜{H3_REF_MAX} px、長辺:短辺 {H3_REF_RATIO}:1 まで、"
                                f"短辺 {H3_REF_SHORT} px 以上かを手で確かめてください")
            continue
        w, h = size
        # long_ の最後の _ は名前の一部（ほかの名前と区別するための慣習）。min と max で短い辺と長い辺を出す。
        short, long_ = min(w, h), max(w, h)
        # or（2回目）: どちらかが真なら真。
        if short < H3_REF_MIN or long_ > H3_REF_MAX:
            warnings.append(f"{who}: 参照画像が {w}x{h} です。MiniMax API は1辺 {H3_REF_MIN}〜{H3_REF_MAX} px までです")
        if long_ > H3_REF_RATIO * short:
            # {long_ / short:.1f} の : の後ろは書式。.1f は小数点以下1桁で表す。
            warnings.append(f"{who}: 参照画像の長辺:短辺が {long_ / short:.1f}:1 です。MiniMax API は {H3_REF_RATIO}:1 までです")
        if short < H3_REF_SHORT:
            warnings.append(f"{who}: 参照画像の短辺が {short} px です。{H3_REF_SHORT} px 以上"
                            f"（顔を似せたいなら {H3_REF_SHORT_ID} px 以上）をすすめます")
    return warnings


def h3image_markdown(spec, layouts):
    """minimax-h3-image-prompt-craft の出力形式（コードブロック＋比＋推奨サイズ）。"""
    # 形を合わせれば、入れ子のタプルもそのまま分けて受け取れる。
    prompt, (w, h), refs = h3image_prompt(spec, layouts)
    layout = layouts[spec["layout"]]
    # リストの [ ] の中でも改行してよい。
    lines = ["```text", prompt, "```", "",
             f"Aspect ratio: {ratio_label(layout['width'], layout['height'])}",
             f"推奨サイズ: {w}x{h}"]
    for n, c in refs:
        lines.append(f"参照画像: <Picture {n}> = {c['ref_image']}（{c['name']}）")
    if layout.get("fold"):
        lines.append(f"生成後: 中央で左右に切る（右半分 {w // 2}x{h} が1ページ目、左半分が2ページ目）")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- ネーム（SVG）

def text_width(text, size):
    """表示幅の目安。全角は1字、半角は0.55字として数える。"""
    return sum(0.55 if ord(c) < 128 else 1.0 for c in text) * size


def fit_text(text, width, size):
    """width に収まらなければ末尾を「…」で省略する。"""
    if text_width(text, size) <= width:
        return text
    while text and text_width(text + "…", size) > width:
        text = text[:-1]
    return text + "…"


def svg_text(x, y, text, size, anchor="middle", weight="normal", fill="#000", max_width=None):
    """文字を描く。max_width を渡すと、はみ出す分を「…」で省略し、全文をツールチップに入れる。"""
    lines = text.split("\n")
    shown = [fit_text(line, max_width, size) if max_width else line for line in lines]
    start = y - (len(lines) - 1) * size * 0.65
    out = []
    for k, line in enumerate(shown):
        out.append(f'<text x="{x:.0f}" y="{start + k * size * 1.3:.0f}" font-size="{size}" '
                   f'text-anchor="{anchor}" dominant-baseline="middle" font-weight="{weight}" '
                   f'fill="{fill}">{escape(line)}</text>')
    if shown != lines:
        return f'<g><title>{escape(text)}</title>{"".join(out)}</g>'
    return "".join(out)


def cloud_svg(cx, cy, rx, ry, tail_side):
    """心の声の雲形の吹き出し。縁に小さな円を並べ、話し手の側へ小さな丸を2つ出す。"""
    import math
    r = min(rx, ry) * 0.4
    ex, ey = rx - r * 0.5, ry - r * 0.5  # 文字の入る内側を残すため、こぶは箱の外へ少し出す
    n = max(8, round(2 * math.pi * math.sqrt((ex * ex + ey * ey) / 2) / (r * 1.5)))
    out = []
    for k in range(n):
        t = 2 * math.pi * k / n
        out.append(f'<circle cx="{cx + ex * math.cos(t):.1f}" cy="{cy + ey * math.sin(t):.1f}" r="{r:.1f}" '
                   f'fill="#fff" stroke="#000" stroke-width="2"/>')
    out.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{ex:.1f}" ry="{ey:.1f}" fill="#fff"/>')
    d = -1 if tail_side == "left" else 1
    for dx, dy, rr in ((0.45, 0.35, 0.16), (0.6, 0.7, 0.1)):
        out.append(f'<circle cx="{cx + d * rx * dx:.1f}" cy="{cy + ey + r + ry * dy:.1f}" r="{ry * rr:.1f}" '
                   f'fill="#fff" stroke="#000" stroke-width="2"/>')
    return out


def preview_svg(spec, layouts):
    layout = layouts[spec["layout"]]
    placed = place(spec, layout)
    titles = titles_of(spec, layout)
    W, H = layout["width"], layout["height"]
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="Hiragino Sans, \'Noto Sans JP\', \'Yu Gothic\', sans-serif">',
           f'<rect width="{W}" height="{H}" fill="#fff"/>']
    if layout.get("fold"):
        mid = W // 2
        out.append(f'<line x1="{mid}" y1="0" x2="{mid}" y2="{H}" stroke="#e74c3c" stroke-width="2" stroke-dasharray="14 10"/>')
        mode = PAGE_TURNS.get(spec.get("page_turn", "spread"), "")
        for pi, right in ((0, W - 16), (1, mid - 16)):
            side = "右ページ" if pi == 0 else "左ページ"
            note = f"p{pi + 1}（{side}・{mode}）" if mode == "見開き" else f"p{pi + 1}（{mode}{'前' if pi == 0 else '後'}）"
            out.append(svg_text(right, 22, note, 20, anchor="end", fill="#999"))
    for (_, box), text in zip(title_slots(layout), titles):
        x0, y0, x1, y1 = box
        out.append(svg_text((x0 + x1) / 2, (y0 + y1) / 2, text, round((y1 - y0) * 0.5), weight="bold"))
    for pl in placed:
        out.extend(panel_svg(pl))
    out.append("</svg>")
    return "\n".join(out)


def panel_svg(pl):
    out = []
    p = pl["panel"]
    i = pl["index"] + 1
    x0, y0, x1, y1 = pl["bbox"]
    out.append(f'<rect x="{x0}" y="{y0}" width="{x1 - x0}" height="{y1 - y0}" fill="none" stroke="#000" stroke-width="6"/>')
    for f in pl["figures"]:
        fx0, fy0, fx1, fy1 = f["bbox"]
        out.append(f'<rect x="{fx0}" y="{fy0}" width="{fx1 - fx0}" height="{fy1 - fy0}" fill="#f4f4f4" '
                   f'stroke="#aaa" stroke-dasharray="10 6" stroke-width="2"/>')
        fw = fx1 - fx0 - 12
        out.append(svg_text((fx0 + fx1) / 2, fy0 + 26, f["character"]["name"], 24, weight="bold", fill="#555",
                            max_width=fw))
        note = f["member"].get("acting_ja")
        if note:
            out.append(svg_text((fx0 + fx1) / 2, fy0 + 60, note, 18, fill="#777", max_width=fw))
    for bl in pl["balloons"]:
        bx0, by0, bx1, by1 = bl["bbox"]
        btype = bl["balloon"].get("type", "normal")
        cx, cy, rx, ry = (bx0 + bx1) / 2, (by0 + by1) / 2, (bx1 - bx0) / 2, (by1 - by0) / 2
        if btype == "narration":
            out.append(f'<rect x="{bx0}" y="{by0}" width="{bx1 - bx0}" height="{by1 - by0}" fill="#fff" stroke="#000" stroke-width="2"/>')
        elif btype == "thought":
            out.extend(cloud_svg(cx, cy, rx, ry, bl.get("speaker_side")))
        else:
            dash = ' stroke-dasharray="6 5"' if btype == "whisper" else ""
            width = 5 if btype == "shout" else 2
            out.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="#fff" stroke="#000" stroke-width="{width}"{dash}/>')
        out.append(svg_text(cx, cy, bl["balloon"]["text"], bl["font"],
                            weight="bold" if btype == "shout" else "normal"))
    for s in pl["sfx"]:
        sx0, sy0, sx1, sy1 = s["bbox"]
        text = s["sfx"]["text"]
        size = round(min((sy1 - sy0) * 0.45, (sx1 - sx0) / max(text_width(text, 1), 1)))
        out.append(svg_text((sx0 + sx1) / 2, (sy0 + sy1) / 2, text, size, weight="bold", fill="#c0392b"))
    label = f"{i} {ROLE_JA[p['role']]}｜{p['shot']} / {p.get('angle', 'eye-level')}｜{p.get('beat_ja', '')}"
    out.append(f'<rect x="{x0 + 3}" y="{y1 - 34}" width="{x1 - x0 - 6}" height="31" fill="#fff" fill-opacity="0.85"/>')
    out.append(svg_text(x0 + 12, y1 - 18, label, 17, anchor="start", fill="#666", max_width=x1 - x0 - 24))
    return out


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    # add_argument はコマンドラインの引数を登録する。choices= に並べた値だけを受け付ける（"h3image" を足した）。
    ap.add_argument("command", choices=["check", "preview", "moss", "h3image"])
    ap.add_argument("spec")
    ap.add_argument("--output", "-o")
    args = ap.parse_args(argv)

    with open(args.spec, encoding="utf-8") as f:
        spec = json.load(f)
    layouts = load_layouts()
    errors, warnings = check(spec, layouts)
    # not errors は「エラーのリストが空なら」。h3image のときだけ、H3-Image 用の検査を足す。
    if args.command == "h3image" and not errors:
        # .extend(リスト) は、リストの要素をまとめて最後に足す（append は1つだけ足す）。
        errors.extend(h3_errors(spec, layouts))
        if not errors:
            # Path(args.spec).parent は spec.json のあるフォルダ。ref_image の相対パスをそこから探す。
            warnings.extend(h3_warnings(spec, layouts, Path(args.spec).parent))
    for w in warnings:
        print(f"注意: {w}", file=sys.stderr)
    for e in errors:
        print(f"エラー: {e}", file=sys.stderr)
    if errors:
        return 1
    if args.command == "check":
        print("OK")
        return 0

    if args.command == "preview":
        data = preview_svg(spec, layouts)
    # elif（2回目）: h3image なら H3-Image 用の Markdown を作る。
    elif args.command == "h3image":
        data = h3image_markdown(spec, layouts)
    else:
        data = json.dumps(moss_draft(spec, layouts), ensure_ascii=False, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(data, encoding="utf-8")
        print(args.output)
    else:
        sys.stdout.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
