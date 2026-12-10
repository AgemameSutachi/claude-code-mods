"""check_readability.py のテスト。"""

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "readable-docs"))

import check_readability as cr  # noqa: E402


def coined(text: str) -> dict:
    """言い換え語の数え結果（語ごとの件数）だけを返す。"""
    return {k: len(v[1]) for k, v in cr.analyze(text, 80).coined.items()}


def md(raw: str) -> cr.Extracted:
    return cr.extract_text(raw, ".md")


def html(raw: str) -> cr.Extracted:
    return cr.extract_text(raw, ".html")


# --- 言い換え語 ---------------------------------------------------------------


def test_coined_words_are_found():
    text = (
        "台本を走らせて試験を回した。控えを取った。頁の札を直した。評価役を起こした。"
        "上の帯に出す。窓を閉じた。道具を足した。コマンドを打つ。サブエージェントを2つ起こす。"
    )
    got = coined(text)
    for label in ["台本", "試験", "控え", "頁", "札", "帯", "窓", "道具", "打つ（コマンド）"]:
        assert got.get(label) == 1, label
    assert got["起こす（プログラム）"] == 2


def test_noun_hikae_forms_are_counted():
    text = "控え（コピー）を取る。自分の控えではない。控えだけ読む。控えから戻す。控えが無い。控えなしで進む。"
    assert coined(text) == {"控え": 6}
    assert coined("控え目に書く。控えないでください。") == {}


def test_dunder_name_is_kept():
    rep = cr.analyze(md("`__init__.py` を読む。__強調__ の文。"), 80)
    assert rep.insider["ファイル名"] == ["__init__.py"]


@pytest.mark.parametrize(
    "text",
    [
        "試験的に入れる。",
        "試験運用を始める。",
        "リトマス試験紙。",
        "農業試験場。",
        "試験問題を解く。",
        "帯グラフで示す。",
        "契約書の写しを出す。",
        "控えます。",
        "控えない。",
        "控えろ。",
        "控え室で待つ。",
    ],
)
def test_more_normal_words_are_not_flagged(text):
    assert coined(text) == {}


def test_sha_aes_are_not_ids():
    rep = cr.analyze("SHA-256 と AES-128 で守る。", 80)
    assert "作業の ID（T-番号など）" not in rep.insider


def test_indented_fence_in_list_is_code():
    text = md("1. 実行します。\n   ```\n   台本 試験 check_readability.py\n   ```\n   続きの文です。\n").prose
    assert "台本" not in text and "試験" not in text


def test_markdown_comment_and_bold_marks():
    text = md("<!-- 台本 -->本文の**太字**です。").prose
    assert "台本" not in text and "**" not in text
    assert "本文の太字です。" in text


def test_txt_lines_are_not_joined():
    raw = "\n".join(f"項目{i}の説明を書いた行" for i in range(10))
    rep = cr.analyze(cr.extract_text(raw, ".txt"), 80)
    assert rep.long_sentences == []


def test_quoted_word_itself_is_not_counted():
    # 語だけを鉤括弧で囲んで話題にした所は数えない。文の中で使った所は数える
    assert coined("多い順に「道具」12、「控え」8です。") == {}
    assert coined("「台本を走らせた」と書いた。") == {"台本": 1}


@pytest.mark.parametrize(
    "text",
    [
        "窓口へ送った。",
        "時間帯を選ぶ。",
        "入学試験の日。",
        "控えめに書く。",
        "名札を付けた。",
        "札幌へ行く。",
        "入札と落札。",
        "千円札を出す。",
        "表札と値札。",
        "切り札を出す。",
        "世帯の数。",
        "所帯を持つ。",
        "熱帯と温帯。",
        "連帯して進める。",
        "付帯情報を見る。",
        "緩衝帯の重み。",
        "赤みを帯びる。",
        "帯広に住む。",
        "携帯で見る。",
        "発言を差し控える。",
        "本番を控えている。",
        "臨床試験の結果。",
        "司法試験に通る。",
        "試験管を洗う。",
        "同窓会に出る。",
        "車窓から見る。",
        "窓辺の花。",
        "大道具を運ぶ。",
        "住民票の写しを出す。",
        "書き写した。",
        "命令を打ち消す。",
        "確かめた。",
        "印刷した。",
    ],
)
def test_normal_words_are_not_flagged(text):
    assert coined(text) == {}


def test_coined_hits_show_context():
    rep = cr.analyze("前の文です。Veyra の窓を閉じた。", 80)
    plain, hits = rep.coined["窓"]
    assert plain == "ウィンドウ"
    assert "Veyra の窓を閉じた" in hits[0]


# --- 内輪の言葉 ---------------------------------------------------------------


def test_insider_words_next_to_japanese():
    rep = cr.analyze("T-132です。NOW.mdを読み、run_tl を走らせた。id は a1b2c3d4e5 だった。", 80)
    assert rep.insider["作業の ID（T-番号など）"] == ["T-132"]
    assert rep.insider["ファイル名"] == ["NOW.md"]
    assert rep.insider["snake_case の名前"] == ["run_tl"]
    assert rep.insider["長い16進（ID・ハッシュ）"] == ["a1b2c3d4e5"]


def test_insider_false_positives():
    rep = cr.analyze("ISO-9001 と JIS-1234 に沿う。Node.js で動く。2026年12月9日、20261209 の記録。", 80)
    assert rep.insider == {}


def test_insider_words_inside_inline_code_are_counted():
    rep = cr.analyze(md("設定は `config.ini` と `run_tl` にある。"), 80)
    assert rep.insider["ファイル名"] == ["config.ini"]
    assert rep.insider["snake_case の名前"] == ["run_tl"]


# --- 文と括弧 -----------------------------------------------------------------


def test_long_sentence_and_nested_brackets():
    rep = cr.analyze("あ" * 81 + "。短い文です。（外（中）外）の文。", 80)
    assert len(rep.long_sentences) == 1
    assert len(rep.nested_brackets) == 1


def test_wrapped_paragraph_is_one_sentence():
    # 段落の中で折り返した1文は、つないで1文として数える
    rep = cr.analyze(md("あ" * 61 + "\n" + "い" * 61 + "。\n"), 80)
    assert len(rep.long_sentences) == 1


def test_heading_and_list_items_stay_separate():
    rep = cr.analyze(md("# " + "見" * 50 + "\n" + "本" * 50 + "。\n- " + "一" * 50 + "\n- " + "二" * 50 + "\n"), 80)
    assert rep.long_sentences == []


def test_closing_quote_stays_with_sentence():
    sents = cr.split_sentences("「行く。」と言った。次の文。")
    assert sents == ["「行く。」と言った。", "次の文。"]


def test_leading_numbers_are_kept():
    assert cr.split_sentences("2026年12月に始めた。") == ["2026年12月に始めた。"]
    assert cr.split_sentences("1. 一つ目の手順。") == ["一つ目の手順。"]


# --- Markdown の取り出し -------------------------------------------------------


def test_markdown_code_and_frontmatter_are_ignored():
    raw = "---\nname: x\ndescription: 台本\n---\n本文です。\n```\n台本 試験\n```\n~~~\n控えを取る\n~~~\n`台本` も数えない。\n"
    text = md(raw).prose
    assert "台本" not in text and "控え" not in text
    assert "本文です。" in text


def test_markdown_starting_with_rule_is_not_frontmatter():
    text = md("---\n\n本文の始まり。\n\n---\n").prose
    assert "本文の始まり。" in text


def test_markdown_link_keeps_text_and_following_sentence():
    text = md("詳しくは[説明](https://example.com/a)を見てください。次の文で台本を読む。").prose
    assert "詳しくは説明を見てください。" in text
    assert "台本" in text
    text2 = md("https://example.com/a_bを開いて台本を読む。").prose
    assert "台本" in text2


def test_markdown_table_rule_and_inline_html():
    text = md("| a | b |\n| --- | --- |\n| 一<br>二 | 三 |\n").prose
    assert "---" not in text
    assert "<br>" not in text


def test_bom_is_ignored(tmp_path, capsys):
    f = tmp_path / "a.md"
    f.write_text("---\nname: x\ndescription: 台本\n---\n本文です。\n", encoding="utf-8-sig")
    assert cr.main([str(f)]) == 0
    assert "台本" not in capsys.readouterr().out


# --- HTML の取り出し -----------------------------------------------------------


def test_html_tags_style_script_are_ignored():
    raw = "<style>.a{color:red}</style><script>var x='台本'</script><p>本文の<b>文</b>です。</p><li>次</li>"
    text = html(raw).prose
    assert "台本" not in text and "color" not in text
    assert "本文の文です。" in text


def test_html_blocks_are_separated():
    text = html("<ul><li>一つ目<li>二つ目</ul><dl><dt>用語<dd>説明</dl><p>a<p>b").prose
    lines = [ln for ln in text.split("\n") if ln.strip()]
    assert "- 一つ目" in lines and "- 二つ目" in lines and "用語" in lines and "説明" in lines


# --- 段落・冒頭・図表・注意書き・文末（作者のブログの物差し） ---------------------------


def test_long_paragraph_and_mean():
    body = "# 題\n\n" + ("あ" * 50 + "。") * 4 + "\n\n" + "短い段落です。\n\n" + "もう一つです。\n"
    rep = cr.analyze(md(body), 80)
    assert len(rep.long_paragraphs) == 1
    assert rep.paragraphs == 3


def test_paragraph_mean_over_limit(tmp_path, capsys):
    f = tmp_path / "a.md"
    f.write_text("\n\n".join(("い" * 59 + "。") * 2 for _ in range(4)), encoding="utf-8")
    cr.main([str(f)])
    assert "段落の平均が 120 字" in capsys.readouterr().out


def test_lead_chars_after_title():
    body = "# 題\n\n" + "冒" * 200 + "。\n\n" + "頭" * 150 + "。\n\n## 次の節\n\n" + "本" * 500 + "。\n"
    rep = cr.analyze(md(body), 80)
    assert rep.lead_chars == 352


def test_html_lead_and_figures_tables():
    raw = "<h1>題</h1><p>" + "冒" * 100 + "</p><h2>節</h2><table><tr><td>a</td></tr></table><img src=x><svg></svg>"
    rep = cr.analyze(html(raw), 80)
    assert rep.lead_chars == 100
    assert rep.tables == 1 and rep.figures == 2


def test_markdown_figures_and_tables():
    raw = "![図](a.png)\n\n```mermaid\ngraph TD\n```\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n"
    ex = md(raw)
    assert ex.figures == 2 and ex.tables == 1


@pytest.mark.parametrize(
    "tag, expected",
    [
        ('<svg aria-hidden="true"></svg>', 0),
        ('<svg role="presentation"></svg>', 0),
        ('<svg width="16" height="16"></svg>', 0),
        ('<svg width="24px" height="32"></svg>', 0),
        ('<img src="i.png" alt="">', 0),
        ('<svg width="16"></svg>', 1),  # 高さが無ければ大きさで判定しない
        ('<svg width="16" height="100%"></svg>', 1),
        ('<svg width="320" height="200"></svg>', 1),
        ('<img src="a.png" alt="売上の推移">', 1),
        ('<img src="a.png">', 1),
        # 大きさが 32 を超えると分かれば、飾りの印があっても図に数える
        ('<img src="chart.png" alt="" width="640" height="480">', 1),
        ('<svg aria-hidden="true" width="400"></svg>', 1),
        ('<img src="a.png" alt="a > b の図">', 1),
        ('<svg width="300" height="200" viewBox="0 0 3 2"/>', 1),
    ],
)
def test_decoration_icons_are_not_figures(tag, expected):
    assert html("<p>本文です。</p>" + tag).figures == expected
    assert md("本文です。\n\n" + tag + "\n").figures == expected


def test_self_closing_decoration_img():
    assert html('<img src="i.png" width="16" height="16"/>').figures == 0
    assert md('<img src="i.png" width="16" height="16"/>\n').figures == 0


def test_table_rows_without_leading_pipe():
    raw = "前の段落です。\n\n項目 | 説明\n--- | ---\n一 | いち\n二 | に\n\n後の段落です。\n"
    ex = md(raw)
    assert ex.tables == 1
    rep = cr.analyze(ex, 80)
    assert rep.paragraphs == 2
    assert [k for k, _ in cr.classify_blocks(ex.prose)].count("table") == 3


def test_list_right_after_table_ends_table():
    ex = md("項目 | 説明\n--- | ---\n一 | いち\n- 箇条 a | b\n")
    kinds = [k for k, _ in cr.classify_blocks(ex.prose)]
    assert kinds.count("table") == 2 and kinds.count("list") == 1


def test_pipe_in_paragraph_without_rule_is_not_table():
    ex = md("a | b の形で書きます。\n")
    assert ex.tables == 0
    assert cr.analyze(ex, 80).paragraphs == 1


@pytest.mark.parametrize(
    "raw",
    [
        "> | 項目 | 説明 |\n> | --- | --- |\n> | 一 | いち |\n",
        "> 項目 | 説明\n> --- | ---\n> 一 | いち\n",
        ">> | 項目 | 説明 |\n>> |---|---|\n>> | 一 | いち |\n",
    ],
)
def test_table_inside_quote_is_table(raw):
    ex = md(raw)
    assert ex.tables == 1
    kinds = [k for k, _ in cr.classify_blocks(ex.prose)]
    assert kinds == ["table", "table"]


def test_quote_after_table_in_quote_stays_quote():
    ex = md("> | 項目 | 説明 |\n> | --- | --- |\n> | 一 | いち |\n>\n> 引用の文です。\n")
    kinds = [k for k, _ in cr.classify_blocks(ex.prose)]
    assert kinds == ["table", "table", "list"]


@pytest.mark.parametrize(
    "raw, kinds",
    [
        # 引用の外の表の直後に空き行なしで来た引用の行は、表の行ではない
        ("| a | b |\n|---|---|\n| 1 | 2 |\n> 引用 a|b を書く。\n", ["table", "table", "list"]),
        # 引用の中の表の直後の引用の外の行も、表の行ではない
        ("> | a | b |\n> |---|---|\n> | 1 | 2 |\n本文 a|b です。\n", ["table", "table", "para"]),
    ],
)
def test_table_ends_when_quote_changes(raw, kinds):
    assert [k for k, _ in cr.classify_blocks(md(raw).prose)] == kinds


def test_header_outside_quote_with_rule_inside_is_not_table():
    # 見出しの行が引用の外で区切り線が引用の中なら、見出しの行を表の行に補わない
    kinds = [k for k, _ in cr.classify_blocks(md("a | b\n> --- | ---\n> 1 | 2\n").prose)]
    assert kinds[0] == "para"


def test_many_unclosed_img_tags_are_fast():
    import time

    t = time.perf_counter()
    md("<img src=a\n" * 5000)
    assert time.perf_counter() - t < 2


@pytest.mark.parametrize(
    "raw",
    [
        "> 例です。\n>\n> ```\n> | a | b |\n> |---|---|\n> | 1 | 2 |\n> ```\n",
        ">> ~~~md\n>> a | b\n>> --- | ---\n>> ~~~\n",
    ],
)
def test_table_in_code_fence_inside_quote_is_not_table(raw):
    ex = md(raw)
    assert ex.tables == 0
    assert "table" not in [k for k, _ in cr.classify_blocks(ex.prose)]


@pytest.mark.parametrize(
    "raw",
    [
        # 外側の囲みの中に書いた「> ```」は、外側の囲みを閉じない
        "例です。\n\n```md\n> ```\n> | a | b |\n> |---|---|\n> ```\n```\n",
        "```md\n> ```\n> コードの中の行です。\n> ```\n```\n",
    ],
)
def test_quoted_fence_inside_outer_fence_is_code(raw):
    ex = md(raw)
    assert ex.tables == 0
    assert [k for k, _ in cr.classify_blocks(ex.prose)] in (["para", "code"], ["code"])


def test_code_fence_inside_quote_ends_when_quote_ends():
    # 引用の中の囲みの後の引用の外の行は、本文の段落
    ex = md("> ```\n> x\n> ```\n続きの行です。\n")
    assert cr.classify_blocks(ex.prose) == [("code", ""), ("para", "続きの行です。")]
    # 閉じないまま引用の外に出ても、そこで囲みは終わる
    ex = md("> ```\n> コード\n\n本文です。\n\n```\nコードの中です。\n```\n")
    assert cr.classify_blocks(ex.prose) == [("code", ""), ("para", "本文です。"), ("code", "")]


def test_unclosed_fence_inside_html_comment_is_ignored():
    ex = md("前です。\n<!--\n```\n-->\n\n## 見出し\n\n本文です。\n")
    assert cr.classify_blocks(ex.prose) == [("para", "前です。"), ("heading", "見出し"), ("para", "本文です。")]


def test_unclosed_comment_start_does_not_hide_fences():
    # 閉じない「<!--」の後の囲みも、コードとして外す
    ex = md("`<!--` の書き方です。\n\n```\n| a | b |\n|---|---|\n```\n")
    assert ex.tables == 0
    assert [k for k, _ in cr.classify_blocks(ex.prose)] == ["para", "code"]


@pytest.mark.parametrize(
    "raw, kinds, figures",
    [
        (
            "コメントは `<!--` で始めます。\n\n```html\n<!-- メモ -->\n<p>x</p>\n```\n\n## 見出し\n\n本文です。\n",
            ["para", "code", "heading", "para"],
            0,
        ),
        (
            "コメントは `<!--` で始めます。\n\n```mermaid\ngraph TD\nA --> B\nB --> C\n```\n\n## 見出し\n\n本文です。\n",
            ["para", "code", "heading", "para"],
            1,
        ),
    ],
)
def test_comment_start_in_inline_code_does_not_hide_fences(raw, kinds, figures):
    # インラインコードの中の「<!--」はコメントの塊を始めない
    ex = md(raw)
    assert [k for k, _ in cr.classify_blocks(ex.prose)] == kinds
    assert ex.figures == figures


def test_fence_closes_only_at_same_quote_depth():
    ex = md("```\nコード1\n> ```\n残りです。\n")
    assert [k for k, _ in cr.classify_blocks(ex.prose)] == ["code"]


@pytest.mark.parametrize("raw", ["> ```x\n" * 5000, (">" * 50 + " ```x\n") * 2000, "```x\n" * 5000])
def test_many_unclosed_fences_are_fast(raw):
    import time

    t = time.perf_counter()
    md(raw)
    assert time.perf_counter() - t < 2


@pytest.mark.parametrize(
    "raw, lines",
    [
        ("本文です。\n\n```\nコード\n", [3]),
        # 前付け（front matter）の行も数えて、ファイルの行番号で示す
        ("---\ntitle: x\n---\n本文です。\n\n```\nコード\n", [6]),
        # 閉じた囲みの後の閉じない囲み。閉じない囲みの中の開きの形の行は、新しい囲みではない
        ("```\na\n```\n\n~~~\nb\n```\n", [5]),
        ("本文です。\n```", [2]),
    ],
)
def test_unclosed_fence_is_reported(raw, lines):
    assert md(raw).unclosed_fences == lines


@pytest.mark.parametrize(
    "raw",
    [
        "```\nコード\n```\n",
        "```\nコード\n```",
        # 引用の外に出て終わる囲みは閉じたものとする（CommonMark と同じ）
        "> ```\n> コード\n\n本文です。\n",
        # HTML のコメントの中の ``` は囲みではない
        "前です。\n<!--\n```\n-->\n\n本文です。\n",
        # 引用の中の囲みは、文書の終わりの改行の有無によらず報告しない
        "> ```\n> a\n> 本文です。",
        "> ```\n> a\n> 本文です。\n",
    ],
)
def test_closed_fence_is_not_reported(raw):
    assert md(raw).unclosed_fences == []


@pytest.mark.parametrize(
    "raw",
    [
        # 箇条書きの印と同じ行で開いた囲み
        "1. ```bash\n   ls\n   ```\n\n本文です。\n",
        "- ```\n  code\n  ```\n\n本文です。\n",
        "> 1. ```\n>    ls\n>    ```\n\n本文です。\n",
    ],
)
def test_fence_on_list_marker_line(raw):
    ex = md(raw)
    assert ex.unclosed_fences == []
    assert "本文です。" in ex.prose and "ls" not in ex.prose and "code" not in ex.prose


def test_indented_backticks_outside_list_are_not_fence():
    # 箇条書きの外で4字下げした ``` は字下げしたコードの中の字
    ex = md("本文です。\n\n    ```\n    例\n\n本文の続きです。\n")
    assert ex.unclosed_fences == []
    assert "本文の続きです。" in ex.prose
    # 箇条書きの中の字下げした囲みは、これまでどおり囲み
    ex = md("1. 手順です。\n\n    ```\n    台本\n    ```\n\n本文です。\n")
    assert ex.unclosed_fences == [] and "台本" not in ex.prose


@pytest.mark.parametrize(
    "raw, unclosed, kinds",
    [
        # 箇条書きの項目の中の閉じない囲みは、字下げの無い行（項目の終わり）で終わる
        ("- ```\n  code\n\n後ろの本文です。\n", [], ["code", "para"]),
        ("1. 手順です。\n   ```\n   code\n\n後ろの本文です。\n", [], ["list", "code", "para"]),
        # 項目の中身より浅い字下げの閉じの形の行は、項目を終わらせ、新しい囲みを開く
        ("1. ```\n   ls\n```\n", [3], ["code", "code"]),
        # 以下は字下げしたコード（囲みではない）。字下げしたコードは本文から外さない決めごとなので、
        # 塊の種類は比べず、囲みとして取らないことと後ろの本文が残ることだけを見る
        # 字下げしたコードの中の「- ```」
        ("本文です。\n\n    - ```\n    code\n\n後ろの本文です。\n", [], None),
        # 横線「- - -」は箇条書きではない
        ("- - -\n\n    ```\n    code\n\n後ろの本文です。\n", [], None),
        # 引用の中の箇条書きは、引用の外では続かない
        ("> - a\n\n    ```\n    code\n\n後ろの本文です。\n", [], None),
    ],
)
def test_fence_and_list_boundaries(raw, unclosed, kinds):
    ex = md(raw)
    assert ex.unclosed_fences == unclosed
    if kinds is not None:
        assert [k for k, _ in cr.classify_blocks(ex.prose)] == kinds
    else:
        assert len(cr._take_fences(raw)[1]) == 0
    assert "後ろの本文です。" in ex.prose or "後ろ" not in raw


@pytest.mark.parametrize(
    "raw, unclosed",
    [
        # 項目の中身より浅く字下げした閉じの形の行は、項目を終わらせ、文書の頭の位置で新しい囲みを開く
        ("1. ```bash\n   ls\n  ```\n\n本文です。\n", [3]),
        ("- 手順\n\n  ```bash\n  ls\n ```\n\n本文です。\n", [5]),
        # 字下げして開いた項目の中の囲みは、項目の中身の位置より浅い行（項目の終わり）で終わる
        ("- a\n  - b\n\n    ```\n    code\n  - c 本文です。\n", []),
        ("10. a\n\n    ```\n    x\n   本文です。\n", []),
        ("- a\n  ```\n  x\n 本文です。\n", []),
    ],
)
def test_fence_ends_at_item_content_column(raw, unclosed):
    assert md(raw).unclosed_fences == unclosed


def test_gt_inside_list_fence_does_not_end_item():
    # 囲みの中の「> /dev/null」の「>」は引用の印ではない（項目を終わらせない）
    raw = "1. 手順です。\n   ```\n   ls \\\n     > /dev/null\n   ```\n   続きです。\n\n後ろの本文です。\n"
    ex = md(raw)
    assert ex.unclosed_fences == []
    assert len(cr._take_fences(raw)[1]) == 1
    assert "/dev/null" not in ex.prose and "続きです。" in ex.prose and "後ろの本文です。" in ex.prose


def test_fence_after_quote_marker_space():
    # 「>」の後の空白1字は引用の印の一部なので、「>    ```」は字下げ3字の囲み
    ex = md("> 本文です。\n>\n>    ```\n>    コードの中です。\n>    ```\n")
    assert "コードの中です" not in ex.prose


def test_unclosed_fence_with_no_prose_before(tmp_path, capsys):
    f = tmp_path / "a.md"
    f.write_text("```\ncode\n\n# 題\n\n本文です。\n", encoding="utf-8")
    cr.main([str(f)])
    out = capsys.readouterr().out
    assert "閉じていない囲みより前に本文が無い" in out
    assert "JavaScript" not in out


def test_unclosed_fence_warning_in_output(tmp_path, capsys):
    f = tmp_path / "a.md"
    f.write_text("# 題\n\n本文です。\n\n```\nコード\n\n## 次の節\n\n残りの本文です。\n", encoding="utf-8")
    assert cr.main([str(f)]) == 0
    out = capsys.readouterr().out
    assert "閉じていないコードの囲み（コードブロック）があります（5行目で開いたもの）" in out
    # 1行目は直し方で終わり、理由と原因の2択は後ろの行に分ける
    first = next(ln for ln in out.splitlines() if "閉じていないコードの囲み" in ln)
    assert first.endswith("もう一度数えてください。")
    assert "（1）" not in first and "（2）" not in first
    # 2択は「原因は次のどちらかです」の項目より1段深く置く
    lines = out.splitlines()
    cause = next(i for i, ln in enumerate(lines) if "原因は次のどちらか" in ln)
    choice = lines[cause + 2]
    assert choice.lstrip().startswith("（2）")
    assert len(choice) - len(choice.lstrip()) > len(lines[cause]) - len(lines[cause].lstrip())
    # 閉じた囲みだけの資料では出ない
    f.write_text("# 題\n\n本文です。\n\n```\nコード\n```\n", encoding="utf-8")
    cr.main([str(f)])
    assert "閉じていない" not in capsys.readouterr().out


def test_diagram_fence_inside_quote_is_figure():
    assert md("> ```mermaid\n> graph TD; A-->B\n> ```\n").figures == 1


@pytest.mark.parametrize(
    "raw",
    [
        "前の段落です。\n\n|---|---|\n| 1 | 2 |\n",
        "> 引用です。\n>\n> --- | ---\n",
        "本文です。\n\n:---:|---\n",
    ],
)
def test_rule_without_header_is_not_table(raw):
    assert md(raw).tables == 0


def test_rule_shaped_row_inside_table_is_not_new_table():
    ex = md("| a | b |\n|---|---|\n|---|---|\n| 1 | 2 |\n")
    assert ex.tables == 1


def test_hr_inside_quote_is_not_table():
    ex = md("> 引用です。\n> ---\n")
    assert ex.tables == 0


@pytest.mark.parametrize(
    "raw, expected",
    [
        # 引用符で囲まない値に「'」が1つだけあっても、後ろの img を数え落とさない
        ("<img src=a.png alt=it's>\n\n<img src=b.png>\n\n文の 'だけ' です。\n", 2),
        ('<img src=a.png alt=say"hi>\n\n<img src=b.png>\n', 2),
        # 引用符で囲んだ値の中の「>」と「'」はタグを切らない
        ("<img src=\"a.png\" alt=\"it's a > b\">\n\n<img src='b.png' alt='x > y'>\n", 2),
        ("<img src = \"a.png\" alt = ''>\n", 0),
    ],
)
def test_html_figure_tag_with_stray_quote(raw, expected):
    assert md(raw).figures == expected


def test_no_visuals_in_long_doc(tmp_path, capsys):
    f = tmp_path / "a.md"
    f.write_text("\n\n".join("文です。" * 10 for _ in range(30)), encoding="utf-8")
    cr.main([str(f)])
    assert "図も表もありません" in capsys.readouterr().out


def test_same_ending_run():
    paras = ["一つ目をしました。二つ目をしました。三つ目をしました。四つ目をしました。五つ目をしました。"]
    rep = cr.analyze(md(paras[0]), 80)
    assert rep.same_ending_runs and rep.same_ending_runs[0][1] == 5
    rep2 = cr.analyze(md("一つ目をしました。二つ目です。三つ目をしました。四つ目をしました。"), 80)
    assert rep2.same_ending_runs == []


def test_label_bullets_md_and_html():
    assert md("- **速さ**: とても速い\n- **安全**：安全\n- ふつうの項目\n").label_bullets == 2
    assert html("<ul><li><strong>速さ</strong>: 速い</li><li>ふつう</li></ul>").label_bullets == 1


def test_banned_phrases_and_limiting():
    rep = cr.analyze("本記事では、ことが重要です。ただし、なお、はずです。", 80)
    assert [p for p, _ in rep.banned] == ["本記事では", "ことが重要"]
    assert rep.limiting == 3


# --- 評価で見つかった穴（2026-12-09） ---------------------------------------------


def test_image_alt_text_is_not_a_paragraph():
    rep = cr.analyze(md("# 題\n\n![" + "い" * 200 + "](a.png)\n\n本文です。\n"), 80)
    assert rep.long_paragraphs == [] and rep.long_sentences == []
    assert rep.figures == 1


def test_lead_is_zero_when_section_follows_title():
    rep = cr.analyze(md("# 題\n\n## 節\n\n" + ("う" * 179 + "。\n\n") * 3), 80)
    assert rep.lead_chars == 0


def test_lead_is_none_without_following_heading():
    rep = cr.analyze(md("# 題\n\n" + "本文です。" * 100 + "\n"), 80)
    assert rep.lead_chars is None


@pytest.mark.parametrize("boundary, expected", [(300, False), (301, True)])
def test_lead_boundary(tmp_path, capsys, boundary, expected):
    f = tmp_path / "a.md"
    f.write_text("# 題\n\n" + "冒" * (boundary - 1) + "。\n\n## 節\n\n本文。\n", encoding="utf-8")
    cr.main([str(f)])
    assert ("最初の見出しまでの文が" in capsys.readouterr().out) is expected


@pytest.mark.parametrize("n, expected", [(160, 0), (161, 1)])
def test_paragraph_boundary(n, expected):
    rep = cr.analyze(md("あ" * (n - 1) + "。\n"), 200)
    assert len(rep.long_paragraphs) == expected


def test_horizontal_rule_is_not_a_table():
    ex = md("A です。\n\n---\n\nB です。\n\n***\n")
    assert ex.tables == 0
    assert "---" not in ex.prose


def test_images_in_code_are_not_figures():
    raw = "```\n![図](a.png)\n<img src=x>\n```\n\n`![図](b.png)` を書く。\n\n<!-- ![図](c.png) -->\n"
    assert md(raw).figures == 0


def test_limiting_in_unverified_section_is_not_counted():
    body = "# 題\n\n本文です。ただし注意。\n\n## 確かめていないこと\n\nただし推測。なお不明。はず。\n"
    rep = cr.analyze(md(body), 80)
    assert rep.limiting == 1


def test_per_1000_denominator_excludes_tables():
    table = "| " + "表" * 50 + " | " + "表" * 50 + " |\n| --- | --- |\n" + ("| " + "欄" * 50 + " | 値 |\n") * 10
    rep = cr.analyze(md("# 題\n\n" + "本文です。" * 250 + "\n\n" + table), 80)
    assert rep.chars_without_tables < rep.chars
    assert "|" not in "".join(t for k, t in cr.classify_blocks(md(table).prose) if k == "table")


def test_html_lead_after_h1_skips_nav():
    raw = "<nav><ul><li>トップ</li></ul></nav><h1>題</h1><p>" + "冒" * 360 + "</p><h2>節</h2><p>本文</p>"
    rep = cr.analyze(html(raw), 80)
    assert rep.lead_chars == 360


def test_html_title_tag_is_skipped():
    assert "台本" not in html("<title>台本</title><h1>題</h1><p>本文</p>").prose


def test_html_li_p_and_br_inside_paragraph():
    ex = html("<ul><li><p>" + "あ" * 50 + "</p><p>続き</p></li></ul><p>" + "い" * 90 + "<br>" + "う" * 90 + "</p>")
    blocks = cr.classify_blocks(ex.prose)
    assert [k for k, _ in blocks] == ["list", "para"]
    rep = cr.analyze(ex, 400)
    assert len(rep.long_paragraphs) == 1


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("- **名前:** 説明\n", 1),
        ("- **snake_case**: 説明\n", 1),
        ("1. **名前**：説明\n", 1),
        ("- 名前: **説明**\n", 0),
    ],
)
def test_label_bullet_forms(raw, expected):
    assert md(raw).label_bullets == expected


def test_label_bullet_html_li_p():
    assert html("<ul><li><p><strong>名前</strong>: 説明</p></li></ul>").label_bullets == 1


def test_captions_are_not_paragraphs():
    blocks = cr.classify_blocks(md("![図](a.png)\n\n*図1: " + "説" * 200 + "*\n\n本文です。\n").prose)
    assert [k for k, _ in blocks] == ["caption", "para"]


def test_same_ending_two_chars_like_blog():
    # 作者のブログと同じく句点の前の2字で比べる。「必要です。不要です。」も同じ文末として拾う
    assert cr.analyze(md("要です。不要です。大事です。必要です。同じです。"), 80).same_ending_runs[0][1] == 5
    assert cr.analyze(md("読みます。書いた。あります。できます。使います。"), 80).same_ending_runs == []


def test_markdown_html_summary_box():
    raw = (
        "# 題\n\n"
        '<ul class="summary">\n<li>' + "要" * 150 + "</li>\n<li><strong>名前:</strong> 説明</li>\n</ul>\n\n"
        "冒頭の文です。\n\n<table><tr><td>名前</td><td>値</td></tr></table>\n\n## 節\n\n本文です。\n"
    )
    ex = md(raw)
    blocks = cr.classify_blocks(ex.prose)
    kinds = [k for k, _ in blocks]
    assert kinds.count("boxlist") == 2 and kinds.count("table") == 2
    assert ex.tables == 1 and ex.label_bullets == 1
    rep = cr.analyze(ex, 400)
    assert rep.lead_chars == len("冒頭の文です。")  # 要約の箱は冒頭に数えない
    assert rep.paragraphs == 2


def test_html_cell_br_and_li_div_stay_in_item():
    ex = html("<table><tr><td>一行目<br>二行目</td></tr></table><ul><li><div>項目</div><div>続き</div></li></ul>")
    assert [k for k, _ in cr.classify_blocks(ex.prose)] == ["table", "list"]


def test_setext_headings():
    blocks = cr.classify_blocks(md("題名\n====\n\n冒頭です。\n\n節の名前\n---\n\n本文です。\n").prose)
    assert [k for k, _ in blocks] == ["title", "para", "heading", "para"]


def test_quote_blank_line_separates_paragraphs():
    text = md("> 引用の一つ目\n>\n> 引用の二つ目\n").prose
    assert ">" not in text.replace("> ", "")
    assert len([k for k, _ in cr.classify_blocks(text) if k == "list"]) == 2


def test_subheading_inside_unverified_section_keeps_skip():
    body = "# 題\n\n## 確かめていないこと\n\n### 細目\n\nただし推測。なお不明。\n"
    assert cr.analyze(md(body), 80).limiting == 0


def test_details_with_markdown_inside_keeps_blocks():
    raw = "<details>\n<summary>詳しく</summary>\n\n最初の段落です。\n\n二つ目の段落です。\n\n- 項目A\n- 項目B\n\n</details>\n"
    kinds = [k for k, _ in cr.classify_blocks(md(raw).prose)]
    assert kinds.count("para") >= 2 and kinds.count("list") == 2


def test_rule_after_code_is_not_heading():
    kinds = [k for k, _ in cr.classify_blocks(md("```\nx\n```\n---\n\n本文です。\n").prose)]
    assert "heading" not in kinds


def test_inline_html_tag_does_not_split_sentence():
    rep = cr.analyze(md("文の中に <div>あ</div> がある。\n"), 80)
    assert rep.paragraphs == 1


def test_image_path_with_parens():
    text = md("![代替](a(1).png) の後の文。\n").prose
    assert ".png" not in text


def test_inline_code_at_line_start_does_not_split_paragraph():
    rep = cr.analyze(md("あ" * 100 + "\n`foo` を使い、" + "い" * 80 + "。\n"), 400)
    assert rep.paragraphs == 1 and len(rep.long_paragraphs) == 1


def test_html_pre_code_head_are_skipped():
    raw = "<head><title>台本</title></head><body><pre>run_tl 台本</pre><p>本文の<code>台本</code>です。</p></body>"
    ex = html(raw)
    assert "台本" not in ex.prose
    assert "run_tl" in ex.raw_text  # 内輪の言葉の数えには残す


def test_html_source_newlines_join():
    rep = cr.analyze(html("<p>" + "あ" * 61 + "\n" + "い" * 61 + "。</p>"), 80)
    assert len(rep.long_sentences) == 1


# --- 表示とエラー ---------------------------------------------------------------


def test_render_sections(tmp_path, capsys):
    f = tmp_path / "a.md"
    f.write_text("あ。" * 2000 + "\n（外（中）外）。T-132 を見る。\n", encoding="utf-8")
    assert cr.main([str(f), "--max-chars", "3000"]) == 0
    out = capsys.readouterr().out
    must, note = out.split("【参考】")
    assert "字あります" in must
    assert "括弧の中に括弧" in must
    assert "T-132" in note


def test_empty_body_is_reported(tmp_path, capsys):
    f = tmp_path / "a.html"
    f.write_text("<div id='app'></div><script>render()</script>", encoding="utf-8")
    assert cr.main([str(f)]) == 0
    assert "本文が見つかりません" in capsys.readouterr().out


@pytest.mark.parametrize(
    "make, message",
    [
        (lambda p: p / "nothing.md", "ファイルが見つかりません"),
        (lambda p: p, "フォルダです"),
        (lambda p: (p / "a.docx").write_bytes(b"x") and p / "a.docx" or p / "a.docx", "この形式は読めません"),
        (
            lambda p: (p / "a.md").write_bytes("台本".encode("cp932")) and p / "a.md" or p / "a.md",
            "UTF-8 として読めません",
        ),
    ],
)
def test_errors_return_1_and_continue(tmp_path, capsys, make, message):
    bad = make(tmp_path)
    good = tmp_path / "ok.txt"
    good.write_text("本文です。", encoding="utf-8")
    assert cr.main([str(bad), str(good)]) == 1
    captured = capsys.readouterr()
    assert message in captured.err
    assert "ok.txt" in captured.out  # 残りのファイルも処理する


# --- 折りたたみ（本文の字数の目安から除く） -----------------------------------

FOLD_BODY = "畳んだ中で道具を使う。" * 300  # 3,300字


def test_markdown_fold_is_excluded_from_body_chars_but_words_are_counted():
    raw = f"# 題\n\n本文です。\n\n<details>\n<summary>詳しく見る</summary>\n\n{FOLD_BODY}\n\n</details>\n"
    rep = cr.analyze(md(raw), 80)
    assert rep.folded_chars == len(FOLD_BODY)
    assert rep.chars - rep.folded_chars == len("題本文です。詳しく見る")
    assert coined(md(raw).prose)["道具"] == 300  # 言い換え語は折りたたみの中でも数える


def test_markdown_fold_without_blank_lines():
    raw = f"本文です。\n\n<details><summary>詳しく</summary>{FOLD_BODY}</details>\n"
    rep = cr.analyze(md(raw), 80)
    assert rep.folded_chars == len(FOLD_BODY)


def test_html_fold_is_excluded_and_open_fold_is_not():
    closed = f"<h1>題</h1><p>本文。</p><details><summary>詳しく</summary><p>{FOLD_BODY}</p></details>"
    rep = cr.analyze(html(closed), 80)
    assert rep.folded_chars == len(FOLD_BODY)
    opened = closed.replace("<details>", "<details open>")
    assert cr.analyze(html(opened), 80).folded_chars == 0
    assert cr.analyze(md(opened), 80).folded_chars == 0


def test_nested_and_unclosed_folds():
    nested = f"<details><summary>外</summary>\n\n{FOLD_BODY}\n\n<details><summary>内</summary>\n\nいいい。\n\n</details>\n\n</details>\n"
    assert cr.analyze(md(nested), 80).folded_chars == len(FOLD_BODY) + 4
    unclosed = f"本文。\n\n<details>\n\n{FOLD_BODY}\n"
    assert cr.analyze(md(unclosed), 80).folded_chars == len(FOLD_BODY)


@pytest.mark.parametrize("unit", ["<details>\n", "<details>", "<details><summary>要約\n"])
def test_many_unclosed_details_are_fast(unit):
    # 閉じない <details>・<summary> が空き行無しに何千も並んでも、探し直しや長い1行の手戻りで遅くならない
    import time

    raw = "本文です。\n\n" + unit * 5000
    t = time.perf_counter()
    cr.analyze(md(raw), 80)
    assert time.perf_counter() - t < 3


def test_details_in_code_is_not_a_fold():
    raw = f"本文。`<details>` と書く。\n\n```\n<details>\n```\n\n{FOLD_BODY}\n"
    assert cr.analyze(md(raw), 80).folded_chars == 0


def test_render_excludes_fold_from_body_chars(tmp_path, capsys):
    f = tmp_path / "a.md"
    f.write_text(f"本文です。\n\n<details>\n<summary>詳しく</summary>\n\n{FOLD_BODY}\n\n</details>\n", encoding="utf-8")
    assert cr.main([str(f)]) == 0
    out = capsys.readouterr().out
    assert "本文が" not in out  # 本文の字数の目安を超えたとは言わない
    assert "本文は 8 字です（目安 3,000 字以内・折りたたみの中の 3,300 字は除いた）" in out
    assert "図も表もありません（折りたたみの中を含めて 3,308 字）" in out
    # 目安を超える分のほとんどを折りたたみに入れたときは、開かずに読める本文で足りるか参考として確かめさせる
    # （細部を折りたたみへ移す直し方でも出るので、要直しにはしない）
    note = out.split("【参考】")[1]
    assert "全体 3,308 字のうち 3,300 字が折りたたみの中で、外は 8 字です" in note
    # 確かめさせるだけでなく、直し方も添える
    assert "足りなければ外へ移してください" in note


def test_render_no_fold_warning_when_most_is_outside(tmp_path, capsys):
    f = tmp_path / "a.md"
    body = "本文です。" * 400  # 2,000 字
    folded = "畳んだ文です。" * 200  # 1,400 字。全体は目安を超えるが、中は外より少ない
    f.write_text(f"{body}\n\n<details>\n<summary>詳しく</summary>\n\n{folded}\n\n</details>\n", encoding="utf-8")
    cr.main([str(f)])
    out = capsys.readouterr().out
    assert "本文は 2,003 字です" in out  # 要約の「詳しく」は本文に入る
    assert "字が折りたたみの中で" not in out


def _fold_doc(outside: int, inside: int) -> str:
    """外に outside 字、閉じた折りたたみの中に inside 字ある資料（要約は無し）。"""
    return "あ" * outside + "。\n\n<details>\n\n" + "い" * inside + "。\n\n</details>\n"


@pytest.mark.parametrize(
    ("outside", "inside", "warned"),
    [
        (99, 1999, True),  # 目安の内でも、外が短く中に極端に寄ったら知らせる（外100字・中2,000字）
        (299, 899, True),  # ちょうど3倍
        (499, 999, False),  # 中が外より多くても、3倍に満たず全体が目安の内なら言わない
        (999, 499, False),  # 中が外より少ない
        (999, 2000, True),  # 3倍に満たないが、全体（3,001字）が目安を超える
        (999, 1999, False),  # 全体がちょうど目安（3,000字）で、3倍に満たない
    ],
)
def test_render_fold_skew_within_limit(tmp_path, capsys, outside, inside, warned):
    f = tmp_path / "a.md"
    f.write_text(_fold_doc(outside, inside), encoding="utf-8")
    cr.main([str(f)])
    out = capsys.readouterr().out
    assert ("字が折りたたみの中で" in out) is warned
    if warned:
        assert f"外は {outside + 1:,} 字です" in out.split("【参考】")[1]


@pytest.mark.parametrize(
    "raw",
    [
        "<details><summary>詳しい経緯</summary>\n中の段落です。\n</details>\n",
        "<details><summary>詳しい経緯</summary>中の段落です。</details>\n",
        "<details>\n<summary>詳しい経緯</summary>\n<p>中の段落です。</p>\n</details>\n",
    ],
)
def test_markdown_summary_is_not_joined_to_next_paragraph(raw):
    # 空き行の無い HTML の塊でも、要約と中身は別の段落（HTML のファイルを数えるときと同じ）
    paras = [t for k, t in cr.classify_blocks(md("前の段落。\n\n" + raw + "\n後の段落。\n").prose) if k == "para"]
    assert paras == ["前の段落。", "詳しい経緯", "中の段落です。", "後の段落。"]
    html_paras = [t for k, t in cr.classify_blocks(cr._extract_html(raw).prose) if k == "para"]
    assert html_paras == ["詳しい経緯", "中の段落です。"]


@pytest.mark.parametrize(
    "raw",
    [
        "a<summary>x</summary>b",
        "a<summary>x</summary>b<summary>y",
        "<SUMMARY class='s'>x\n</summary >b<summary>y</summary>c",
        "a<summary>x<summary>y</summary>z</summary>",
        "<summary>a",
        "",
    ],
)
def test_strip_summaries_matches_lazy_regex(raw):
    old = re.sub(r"(?is)<summary\b[^>]*>.*?</summary\s*>", "", raw)
    assert cr._strip_summaries(raw) == old


@pytest.mark.parametrize(
    "attrs, folded",
    [
        (' class="is-open"', True),
        (' title="open me"', True),
        (" open", False),
        (' OPEN class="x"', False),
        (' class="x" open=""', False),
    ],
)
def test_markdown_open_attribute_is_read_by_name(attrs, folded):
    raw = f"本文。\n\n<details{attrs}>\n\n畳んだ中の文です。\n\n</details>\n"
    assert cr.analyze(md(raw), 80).folded_chars == (9 if folded else 0)


def test_custom_element_with_details_prefix_is_not_a_fold():
    raw = "本文。\n\n<details-foo>\n\n畳んだ中の文です。\n\n</details-foo>\n"
    assert cr.analyze(md(raw), 80).folded_chars == 0


def test_html_missing_summary_close_does_not_hide_later_folds():
    raw = "<details><summary>要約<p>x</p></details>" "<details><summary>s</summary><p>畳んだ中の文です。</p></details>"
    assert cr.analyze(html(raw), 80).folded_chars == 9


def test_html_fold_inside_summary_keeps_rest_of_summary_out():
    raw = "<details><summary>要<details><summary>s</summary>x</details>約</summary><p>畳んだ中の文です。</p></details>"
    assert cr.analyze(html(raw), 80).folded_chars == 9


def test_deeply_nested_unclosed_details_does_not_crash():
    raw = "<details>" * 600 + "畳んだ中の文です。"  # 直す前は 500 段で RecursionError になった
    assert cr.analyze(md(raw), 80).folded_chars == 9
