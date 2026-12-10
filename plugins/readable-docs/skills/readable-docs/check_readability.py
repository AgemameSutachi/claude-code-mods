"""人が読む資料の読みやすさを機械で数える。

数えるもの:
    - 本文の字数（コード・HTML のタグ・style・script・画像の代替文・表の区切り線は除く）
    - 長い文（既定で80字を超える文）
    - 括弧の中の括弧
    - 自作の言い換え語（台本・試験・控え など）。見つけた場所の前後の字と、ふつうの言葉の候補を出す
    - 内輪の言葉（作業の ID・ファイル名・snake_case の名前・長い16進）
    - 段落の長さ・題の後の冒頭の字数・図と表の数・注意書きの数・同じ文末の続き
    - 「**ラベル**: 説明」の形の箇条書き・使わない言い回し（本記事では・ことが重要 など）
    - 閉じていないコードの囲み（開きの行番号を出す）
    - 閉じた折りたたみ（<details>）の中の字数。本文の字数の目安からは除き、中が外より多く、全体が目安を超えるか中が外の3倍以上のときは知らせる
    段落・冒頭・図表・注意書きの上限は、作者のブログ（blog.sutachi.jp）でよく読まれる記事30本を測って決めた値に合わせた。

使い方:
    python check_readability.py <資料のファイル> [<ファイル> ...] [--max-chars 3000] [--max-sentence 80]

結果は「要直し」と「参考」に分けて出す。
終了コードは、すべて読めたら 0、読めないファイルが1つでもあれば 1。
"""

from __future__ import annotations

import argparse
import bisect
import html
import re
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

SUPPORTED = {".md", ".markdown", ".html", ".htm", ".txt"}

# インラインコードの代わりに置く印。言い換え語の数えには入れず、表示が崩れないようにする
CODE_MARK = "〔コード〕"


@dataclass(frozen=True)
class CoinedWord:
    """自作の言い換え語の定義。

    pattern で見つけた所のうち、excludes の語（正しい日本語の熟語）の一部であるものは数えない。
    """

    label: str
    pattern: str
    plain: str
    excludes: tuple[str, ...] = ()


COINED_WORDS: list[CoinedWord] = [
    CoinedWord("台本", r"台本", "スクリプト"),
    CoinedWord(
        "試験",
        r"試験",
        "テスト",
        (
            "入学試験",
            "資格試験",
            "国家試験",
            "臨床試験",
            "司法試験",
            "採用試験",
            "期末試験",
            "中間試験",
            "模擬試験",
            "筆記試験",
            "実技試験",
            "検定試験",
            "試験管",
            "試験官",
            "試験的",
            "試験運用",
            "試験紙",
            "試験場",
            "試験問題",
        ),
    ),
    # 動詞の「控える」（差し控える・本番を控えて・控えめ）は数えず、名詞の「控え」を数える
    CoinedWord(
        "控え",
        r"控え(?![めてたるれよまさずろ]|室|ない|なかっ|なけれ)",
        "バックアップ・記録・コピー",
        ("差し控え", "控え目"),
    ),
    CoinedWord("頁", r"頁", "ページ", ("頁岩",)),
    CoinedWord(
        "札",
        r"札",
        "ラベル・バッジ",
        (
            "札幌",
            "入札",
            "落札",
            "応札",
            "円札",
            "千円札",
            "表札",
            "値札",
            "切り札",
            "手札",
            "名札",
            "お札",
            "改札",
            "札束",
            "荷札",
            "門札",
            "守り札",
            "高札",
            "鑑札",
            "標札",
            "札所",
        ),
    ),
    CoinedWord("押しボタン", r"押しボタン", "ボタン"),
    CoinedWord("選び箱", r"選び箱", "プルダウン・選択欄"),
    CoinedWord(
        "窓",
        r"窓",
        "ウィンドウ",
        ("窓口", "出窓", "同窓", "車窓", "天窓", "窓辺", "窓枠", "窓際", "窓ガラス", "窓側", "丸窓", "高窓"),
    ),
    CoinedWord(
        "帯",
        r"帯",
        "バー",
        (
            "時間帯",
            "地帯",
            "一帯",
            "携帯",
            "包帯",
            "帯域",
            "帯電",
            "世帯",
            "所帯",
            "熱帯",
            "温帯",
            "寒帯",
            "連帯",
            "付帯",
            "附帯",
            "声帯",
            "緩衝帯",
            "帯び",
            "帯広",
            "眼帯",
            "黒帯",
            "帯同",
            "周波数帯",
            "価格帯",
            "年齢帯",
            "帯状",
            "靭帯",
            "腹帯",
            "着帯",
            "帯封",
            "帯番組",
            "帯グラフ",
        ),
    ),
    CoinedWord("道具", r"道具", "ツール", ("大道具", "小道具", "家財道具", "掃除道具", "嫁入り道具")),
    CoinedWord("打つ（コマンド）", r"(?:コマンド|命令)[をはも]?打(?!ち消)", "実行する"),
    CoinedWord(
        "起こす（プログラム）",
        r"(?:サブエージェント|エージェント|評価役|プログラム|サーバー|セッション)を?[0-9０-９一二三四五六七八九十]*[つ人本]?起こ",
        "起動する",
    ),
    CoinedWord(
        "写し",
        r"写し(?![出たてま])",
        "コピー",
        ("書き写し", "住民票の写し", "戸籍の写し", "謄本の写し", "契約書の写し"),
    ),
]

# 内輪の言葉（読み手が使わないなら本文に出さないもの）。
# \b は日本語の字も単語の一部とみなし「T-123です」を取りこぼすため、境目は英数字だけで判定する。
_L = r"(?<![A-Za-z0-9_])"
_R = r"(?![A-Za-z0-9_])"
_EXT = r"(?:py|md|json|jsonl|js|ts|html|css|ps1|bat|sh|yaml|yml|toml|ini|sqlite|csv|txt|log|xlsx|docx|pptx|pdf|png|jpg)"
INSIDER_PATTERNS: list[tuple[str, str]] = [
    ("作業の ID（T-番号など）", _L + r"(?!(?:ISO|JIS|IEC|RFC|EN|SHA|AES|MD|UTF|COVID)-)[A-Z]{1,3}-\d{2,}" + _R),
    ("ファイル名", _L + r"(?!(?:Node|Vue|Next|Nuxt|Three|Chart|D3)\.js)[A-Za-z0-9_\-]+\." + _EXT + _R),
    ("snake_case の名前", _L + r"[a-z][a-z0-9]*_[a-z0-9_]+" + _R),
    ("長い16進（ID・ハッシュ）", _L + r"(?=[0-9a-f]*[0-9])(?=[0-9a-f]*[a-f])[0-9a-f]{8,}" + _R),
]

# 文の終わり。閉じ括弧・閉じ鉤括弧が続くときは、その後ろで切る
SENTENCE_END = re.compile(r"(?<=[。！？!?])(?![」』）)！？!?])|\n")
OPEN_BRACKETS = "（("
CLOSE_BRACKETS = "）)"
LIST_MARK = re.compile(r"^(?:[-*+>•]\s+|#{1,6}\s+|\d+[.)]\s+|\|)\s*")

# --- 段落・冒頭・図表・注意書き・文末の上限 -------------------------------------------
# 作者のブログで、よく読まれている記事30本と AI が書いた記事72本を測って決めた値に合わせた
# （2026-10-21 の測定）。
# 30本と差が出たのは段落の長さ・図の数・最初の1画面の字数・注意書きの量で、本文の字数と1文の長さは差が無かった。
PARAGRAPH_MAX_CHARS = 160  # 1段落の上限（30本は段落の平均 88.9字・自分の記事は 145.3字）
# 全体が字数の目安の内でも、折りたたみの中が外のこの倍数以上なら知らせる（外が短く、中に寄りすぎた資料）
FOLD_SKEW_RATIO = 3
PARAGRAPH_MEAN_MAX = 110  # 段落の平均（30本の第3四分位 112.6字）
LEAD_MAX_CHARS = 300  # 題の後、最初の見出しより前の文（30本の最初の1画面の本文 中央値 311字）
FIG_TABLE_PER_1000_MIN = 0.7  # 図と表の数の千字あたり（30本 中央値 0.73）
LIMITING_PER_1000_MAX = 1.1  # 注意書き・限定の言い回しの千字あたり（30本 第3四分位 1.1）
SAME_ENDING_RUN_MAX = 4  # 同じ文末がこの数を超えて続いたら直す
PER_1000_MIN_CHARS = 1000  # 千字あたりの数えは、本文がこの字数以上のときだけ当てる

# 注意書き・限定の言い回し（作者のブログの集計スクリプトと同じ語。同じ物差しで比べるため）
LIMITING_WORDS = (
    "確かめていない",
    "確認していない",
    "確かめてない",
    "確認してない",
    "記録に無い",
    "記録にない",
    "分からない",
    "わからない",
    "わかりません",
    "分かりません",
    "推測",
    "とみられる",
    "と見られる",
    "かもしれない",
    "かもしれません",
    "はず",
    "ただし",
    "なお",
    "の場合",
    "時点",
    "限り",
    "切り分けていない",
    "言えない",
    "言えません",
    "未確認",
    "不明",
)
# AI の文に多い、使わない言い回し（作者のブログの集計スクリプトの一覧から、資料にも当てはまるもの）
BANNED_PHRASES = (
    "本記事では",
    "本資料では",
    "見ていきましょう",
    "いかがでしたか",
    "参考になれば幸い",
    "ことが重要",
    "が大切だ",
    "を意識しましょう",
    "と言えるでしょう",
    "一概には言えない",
    "本質",
    "シームレス",
    "劇的に",
    "価値を最大化",
)
# 「**ラベル**: 説明」の形の箇条書き（AI の文に多い形。textlint の AI 文章ルールも拾う）
# コロンが太字の外（**名前**: 説明）でも中（**名前:** 説明）でも数える
_LABEL_BULLET_MD = re.compile(
    r"(?m)^[ \t]*(?:[-*+]|\d+[.)])[ \t]+"
    r"(?:\*\*[^*\n]+?(?:[:：]\*\*|\*\*[ \t]*[:：])|__[^\n]+?(?:[:：]__|__[ \t]*[:：]))"
)
_LABEL_BULLET_HTML = re.compile(
    r"(?is)<li\b[^>]*>\s*(?:<p\b[^>]*>\s*)?<(strong|b)\b[^>]*>[^<]+?(?:[:：]\s*</\1>|</\1>\s*[:：])"
)


@dataclass
class Report:
    """数えた結果。"""

    chars: int = 0
    long_sentences: list[str] = field(default_factory=list)
    nested_brackets: list[str] = field(default_factory=list)
    # 言い換え語ごとの（ふつうの言葉, 見つけた所の前後の字の一覧）
    coined: dict[str, tuple[str, list[str]]] = field(default_factory=dict)
    insider: dict[str, list[str]] = field(default_factory=dict)
    paragraphs: int = 0
    long_paragraphs: list[str] = field(default_factory=list)
    paragraph_mean: float = 0.0
    lead_chars: int | None = 0  # 後ろに見出しが無い資料では None
    chars_without_tables: int = 0
    figures: int = 0
    tables: int = 0
    limiting: int = 0
    same_ending_runs: list[tuple[str, int, str]] = field(default_factory=list)  # （文末, 続いた数, 最初の文）
    label_bullets: int = 0
    banned: list[tuple[str, str]] = field(default_factory=list)  # （言い回し, 前後の字）
    unclosed_fences: list[int] = field(default_factory=list)  # 閉じないコードの囲みの開きの行番号（1始まり）
    folded_chars: int = 0  # chars のうち、閉じた折りたたみの中の字数。本文の字数の目安からは除く


@dataclass
class Extracted:
    """取り出した本文。

    prose は文として数える本文（見出しは「# 」、箇条書きは「- 」、表の欄は「| 」を頭に付けた行）。
    raw_text はコードの中身も含めた字（内輪の言葉の数え用）。
    unclosed_fences は閉じないコードの囲みの開きの行番号（ファイルの1行目を1とする）。
    folded_chars は閉じた折りたたみ（open の無い <details>）の中の字数（<summary> の字は除く）。
    """

    prose: str
    raw_text: str
    figures: int = 0
    tables: int = 0
    label_bullets: int = 0
    unclosed_fences: list[int] = field(default_factory=list)
    folded_chars: int = 0


# --- HTML ------------------------------------------------------------------

_BLOCK_TAGS = {
    "p",
    "li",
    "dt",
    "dd",
    "tr",
    "td",
    "th",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "div",
    "section",
    "article",
    "header",
    "footer",
    "nav",
    "aside",
    "main",
    "summary",
    "details",
    "caption",
    "blockquote",
    "ul",
    "ol",
    "dl",
    "table",
    "thead",
    "tbody",
    "figure",
    "figcaption",
    "br",
    "hr",
}
_SKIP_TAGS = {"style", "script", "head", "title", "template", "noscript", "svg", "pre", "code"}


# この大きさ（px）以下の img・svg はアイコンとみなし、図に数えない
ICON_SIZE = 32


def _is_decoration(tag: str, attrs: dict[str, str | None]) -> bool:
    """img・svg が飾り（アイコン）かどうか。

    大きさ（px）を先に見る。幅と高さがどちらも ICON_SIZE 以下なら飾り、どちらかが ICON_SIZE を超えるなら図とする。
    大きさで決まらないときは、読み上げから外す印（aria-hidden="true"）・役割の印（role="presentation" か "none"）・
    空の代替文（img の alt=""）が付いたものを飾りとする。
    """
    sizes = []
    for key in ("width", "height"):
        m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:px)?\s*", attrs.get(key) or "")
        if m:
            sizes.append(float(m.group(1)))
    if any(s > ICON_SIZE for s in sizes):
        return False
    if len(sizes) == 2:
        return True
    if (attrs.get("aria-hidden") or "").strip().lower() == "true":
        return True
    if (attrs.get("role") or "").strip().lower() in ("presentation", "none"):
        return True
    return tag == "img" and attrs.get("alt") == ""


class _TextParser(HTMLParser):
    """HTML から本文を取り出す。塊の要素の境目で改行し、地の改行は空白にする。

    見出しは「# 」（h2 なら「## 」）、箇条書きは「- 」、表の欄は「| 」を行の頭に付ける。
    箇条書きの中の p と、段落の中の br では改行しない（1つの項目・1つの段落として数えるため）。
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.prose: list[str] = []
        self.raw: list[str] = []
        self.skip_depth = 0
        self.li_depth = 0
        self.cell_depth = 0
        self.p_depth = 0
        self.figures = 0
        self.tables = 0
        # 開いている <details> ごとに、閉じた折りたたみ（open が無い）か。中の字を本文の字数の目安から除くため
        self.details_stack: list[bool] = []
        # details_stack のうち閉じた折りたたみの数（入れ子が深くても毎回数え直さないため）
        self.folded_depth = 0
        # <details> を開いた時点の summary_depth。閉じたときにそこへ戻す
        self.summary_depth_stack: list[int] = []
        self.summary_depth = 0
        self.folded_chars = 0

    def _block_break(self, tag: str) -> None:
        """塊の要素の境目の改行を入れる。

        箇条書きの項目・表の欄の中の p・div・br と、段落の中の br は空白にする（続きが別の段落にならないように）。
        """
        inside_item = self.li_depth or self.cell_depth
        if (tag in ("p", "div", "br") and inside_item) or (tag == "br" and self.p_depth):
            self.prose.append(" ")
        else:
            self.prose.append("\n")

    def handle_starttag(self, tag, attrs):
        if tag == "details":
            folded = "open" not in dict(attrs)
            self.details_stack.append(folded)
            self.folded_depth += folded
            self.summary_depth_stack.append(self.summary_depth)
        elif tag == "summary":
            self.summary_depth += 1
        if self.skip_depth == 0:
            if tag in ("img", "svg", "canvas", "video") and not _is_decoration(tag, dict(attrs)):
                self.figures += 1
            if tag == "table":
                self.tables += 1
        if self.skip_depth == 0 and tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.prose.append("\n" + "#" * int(tag[1]) + " ")
        elif self.skip_depth == 0 and tag == "li":
            self.li_depth += 1
            self.prose.append("\n- ")
        elif self.skip_depth == 0 and tag in ("td", "th"):
            self.cell_depth += 1
            self.prose.append("\n| ")
        elif tag in _SKIP_TAGS:
            self.skip_depth += 1
            if tag in ("pre", "code"):
                self.prose.append(CODE_MARK)
        elif tag in _BLOCK_TAGS:
            self._block_break(tag)
            if tag == "p":
                self.p_depth += 1

    def handle_startendtag(self, tag, attrs):
        if tag in ("img", "svg") and self.skip_depth == 0 and not _is_decoration(tag, dict(attrs)):
            self.figures += 1
        if tag in _BLOCK_TAGS:
            self._block_break(tag)

    def handle_endtag(self, tag):
        if tag == "details" and self.details_stack:
            self.folded_depth -= self.details_stack.pop()
            # </summary> を書き忘れても、折りたたみの終わりで、その中で開いた要約は終わる
            self.summary_depth = self.summary_depth_stack.pop()
        elif tag == "summary":
            self.summary_depth = max(0, self.summary_depth - 1)
        if tag in _SKIP_TAGS:
            self.skip_depth = max(0, self.skip_depth - 1)
            return
        if tag == "li":
            self.li_depth = max(0, self.li_depth - 1)
        if tag in ("td", "th"):
            self.cell_depth = max(0, self.cell_depth - 1)
        if tag == "p":
            self.p_depth = max(0, self.p_depth - 1)
        if tag in _BLOCK_TAGS:
            self._block_break(tag)

    def handle_data(self, data):
        text = re.sub(r"\s+", " ", data)
        self.raw.append(text)
        if self.skip_depth == 0:
            self.prose.append(text)
            if self.folded_depth and not self.summary_depth:
                self.folded_chars += _visible_len(text)


def _extract_html(raw: str) -> Extracted:
    p = _TextParser()
    p.feed(raw)
    p.close()
    lines = [ln.strip() for ln in "".join(p.prose).split("\n")]
    return Extracted(
        prose="\n".join(ln for ln in lines if ln and not re.fullmatch(r"#+|-|\|", ln)),
        raw_text=" ".join(p.raw),
        figures=p.figures,
        tables=p.tables,
        label_bullets=len(_LABEL_BULLET_HTML.findall(raw)),
        folded_chars=p.folded_chars,
    )


# --- Markdown / テキスト -----------------------------------------------------

_FRONT_MATTER = re.compile(r"\A---\n(?:[A-Za-z_][\w-]*:.*\n|[ \t].*\n)+---\n")
# コードの囲みの開きの行と閉じの行。字下げした囲み（箇条書きの中）と、引用（>）の中の囲みも見る
# 開きの行は、箇条書きの印と同じ行（「1. ```」「- ```」）に書いたものも見る。group(2) は字下げ
_FENCE_OPEN = re.compile(r"^((?:[ \t]*>)*)([ \t]*)((?:(?:[-*+]|\d{1,9}[.)])[ \t]+)*)(`{3,}|~{3,})")
# 箇条書きの項目の行（引用の印の後）
_LIST_ITEM = re.compile(r"[ \t]*(?:[-*+]|\d{1,9}[.)])(?:[ \t]|$)")
# 箇条書きの項目の行の頭（字下げ・印・後ろの空白）。この幅が項目の中身の始まる位置
_LIST_ITEM_HEAD = re.compile(r"[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]*")
_FENCE_CLOSE = re.compile(r"^((?:[ \t]*>)*)[ \t]*(`{3,}|~{3,})[ \t]*$")
# HTML のコメントの塊の始まり（行の頭の「<!--」）
_COMMENT_START = re.compile(r"^[ \t]{0,3}(?:>[ \t]?)*<!--")
# 図を描くコードの囲み（引用の中のものも含む）
_DIAGRAM_FENCE = re.compile(r"[\s>]*(`{3,}|~{3,})\s*(mermaid|plantuml|dot|graphviz)")
_HTML_COMMENT = re.compile(r"(?s)<!--.*?-->")
_INLINE_CODE = re.compile(r"(`+)(.+?)\1")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)\s]*(?:\s+\"[^\"]*\")?\)")
_URL = re.compile(r"https?://[\x21-\x27\x2a-\x7e]+")
# 表の区切り線。横線（---）と見分けるため「|」を1つ以上含む行だけにする
_TABLE_RULE = re.compile(r"(?m)^(?=[^\n]*\|)\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")
# 横線と、下線で書く見出し（setext）の下線
_HR = re.compile(r"(?m)^[ \t]*(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,}|=+)[ \t]*$")
# 画像。パスの中の括弧（a(1).png）も1段まで許す
_IMAGE = re.compile(r"!\[[^\]]*\]\((?:[^()\n]|\([^()\n]*\))*\)")
# 行頭の塊のタグだけを段落の区切りにする（文の途中のタグで文を切らない）
_HTML_BLOCK = re.compile(r"(?im)^[ \t]*</?(?:p|div|ul|ol|li|h[1-6]|table|tr|section|details|summary|figure)\b[^>]*>")
# Markdown の中に書いた HTML の塊（要約の箱・表など）。HTML の解析器に通して、箇条書きと表の欄を見分ける。
# CommonMark では HTML の塊は空き行で終わり、空き行の後は Markdown として読まれる。そのため、中に空き行が
# 無い塊だけを解析器に通す（空き行を含む <details> などは、タグだけ外して中身を Markdown として読む）。
# 塊は「行頭の開きタグから、空き行より前にある最初の同じ名前の閉じタグ（行末にあるもの）まで」。
# 1つの正規表現で探すと、閉じない開きタグが空き行無しに何千も並んだとき、開きごとに段落の終わりまで
# 探し直して遅くなるので、開き・閉じ・空き行の位置を先に集めて二分探索で組み合わせる（_md_html_blocks）
_MD_HTML_TAGS = "ul|ol|table|dl|div|details|figure|section"
_MD_HTML_OPEN = re.compile(rf"(?im)^[ \t]*<({_MD_HTML_TAGS})\b")
_MD_HTML_CLOSE = re.compile(rf"(?im)</({_MD_HTML_TAGS})>[ \t]*$")
# 空き行の始まりの改行。重なる空き行（改行が3つ続くなど）も1つずつ拾うよう、先読みで書く
_BLANK_LINE_START = re.compile(r"\n(?=[ \t]*\n)")
# HTML の箱の中の箇条書きの印。冒頭の字数には数えない（要約の箱は、図と同じ見た目の部品として扱う）
BOX_ITEM = "•"


def _indent_width(line: str) -> int:
    """行の頭の字下げの幅（タブは4字の位置まで）。"""
    return len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip(" "))


def _take_fences(raw: str) -> tuple[str, list[str], list[int]]:
    """コードの囲みを1行のコードの印に置き換え、（置き換えた本文, 囲みの中身の一覧, 閉じない囲みの開きの行）を返す。

    閉じない囲みの開きの行は、raw の何行目か（0始まり）。

    行を上から1回だけ読む（閉じない囲みが多くても遅くならない）。CommonMark と同じく:
    - 閉じの行は、開きと同じ字（` か ~）で同じ数以上・後ろに字が無く・引用の深さ（> の数）が開きと同じ行。
      外側の囲みの中に書いた「> ```」は、深さが違うので中身として読む。
    - 引用の中の囲みは、引用の深さが浅くなった所（引用の外に出た所）で終わる。
    - 閉じない囲みは、文書の終わりまでコード。引用の中の囲みは引用の終わりまで、箇条書きの項目の中の囲みは
      項目の終わりまでなので、閉じないとは言わない。
    - 箇条書きの外で4字以上字下げした ``` は、字下げしたコードの中の字で、囲みではない。
    """
    lines = raw.split("\n")
    out: list[str] = []
    fences: list[str] = []
    unclosed: list[int] = []
    # 「-->」のある最後の行。これより後の「<!--」は閉じないので、コメントとして扱わない
    last_close = max((n for n, ln in enumerate(lines) if "-->" in ln), default=-1)
    in_list = False  # 箇条書きの中か（字下げした続きの行も含む）
    left_item = False  # 直前の囲みが、箇条書きの項目の終わりで終わったか
    item_content = 0  # 直前の箇条書きの項目の、中身の始まる位置（印と後ろの空白の幅）
    prev_quote = 0
    i = 0
    while i < len(lines):
        body = _QUOTE_PREFIX.sub("", lines[i])
        quote = lines[i][: len(lines[i]) - len(body)].count(">")
        if quote != prev_quote:
            in_list = False  # 引用に入った・出たときは、箇条書きも終わる
        prev_quote = quote
        # 引用の印の後の字下げ（「> 」の空白1字は印の一部）
        indent = _indent_width(body)
        if _LIST_ITEM.match(body) and not _HR.match(body) and (in_list or indent < 4):
            in_list = True
            item_content = len(_LIST_ITEM_HEAD.match(body).group(0).expandtabs(4))
        elif left_item or (body.strip() and not indent):
            # 項目の終わりで囲みが終わった行（項目の中身より浅い字下げの行）は、もう項目の中ではない
            in_list = False
        left_item = False
        # HTML のコメントの中は囲みを探さない（コメントの中の閉じない ``` で後ろが全部コードにならないように）。
        # CommonMark と同じく、コメントの塊は行の頭（引用の印の後も含む）の「<!--」で始まるものだけ。
        # 行の途中やインラインコードの中の「<!--」は塊を始めない
        c = _COMMENT_START.match(lines[i])
        k = c.end() - 4 if c else -1
        if k != -1 and "-->" not in lines[i][k + 4 :] and i < last_close:
            while i < len(lines):
                out.append(lines[i])
                i += 1
                if "-->" in lines[i - 1][k + 4 :]:
                    break
                k = -4  # 2行目からは行の頭から「-->」を探す
            continue
        m = _FENCE_OPEN.match(lines[i])
        # ` の囲みの開きの行の続き（言語名など）に ` があるものは、囲みではない
        indented_code = bool(m) and not in_list and indent >= 4
        if not m or indented_code or (m.group(4)[0] == "`" and "`" in lines[i][m.end() :]):
            out.append(lines[i])
            i += 1
            continue
        depth = m.group(1).count(">")
        fence = m.group(4)
        # 箇条書きの項目の中の囲みは、項目の中身より浅い字下げの行（項目の終わり）で終わる。
        # 印と同じ行で開いたものは印の後ろの位置、字下げして開いたものは直前の項目の中身の位置
        # （囲みの字下げのほうが浅ければその字下げ）より浅い行を、項目の終わりとみなす
        if m.group(3):
            item_indent = indent + len(m.group(3).expandtabs(4))
        else:
            item_indent = min(indent, item_content) if in_list and indent else 0
        j = i + 1
        closed = False
        while j < len(lines):
            line_depth = len(re.match(r"(?:[ \t]*>)*", lines[j]).group(0).replace(" ", "").replace("\t", ""))
            if depth and line_depth < depth:
                closed = True
                break  # 引用の外に出たので、囲みはここで終わる（この行は囲みに入れない）
            # 開きと同じ深さの引用の印だけを外す（コードの中の「> /dev/null」の「>」は中身の字）
            bj = re.sub(r"^(?:[ \t]*>[ \t]?){%d}" % depth, "", lines[j]) if depth else lines[j]
            if item_indent and bj.strip() and _indent_width(bj) < item_indent:
                closed = True
                left_item = True
                break  # 箇条書きの項目が終わったので、囲みもここで終わる
            c = _FENCE_CLOSE.match(lines[j])
            if c and c.group(1).count(">") == depth and c.group(2)[0] == fence[0] and len(c.group(2)) >= len(fence):
                j += 1
                closed = True
                break
            j += 1
        if not closed and not depth:
            unclosed.append(i)
        fences.append("\n".join(lines[i:j]))
        out.append(CODE_MARK)
        i = j
    return "\n".join(out), fences, unclosed


def _md_html_blocks(raw: str) -> list[tuple[int, int]]:
    """Markdown の中の HTML の塊の範囲（始まり, 終わり）を、前から重ならないように返す。

    開きタグの後ろで最初の空き行より前に、同じ名前の閉じタグ（大小は問わない・後ろは行末まで空白だけ）が
    あれば、最初のその閉じタグまでを1つの塊とする。無ければ、その開きタグは塊にならない。
    """
    blanks = [m.start() for m in _BLANK_LINE_START.finditer(raw)]
    closes: dict[str, list[re.Match]] = {}
    for m in _MD_HTML_CLOSE.finditer(raw):
        closes.setdefault(m.group(1).lower(), []).append(m)
    close_starts = {tag: [m.start() for m in ms] for tag, ms in closes.items()}
    blocks: list[tuple[int, int]] = []
    pos = 0
    for m in _MD_HTML_OPEN.finditer(raw):
        if m.start() < pos:
            continue
        tag = m.group(1).lower()
        starts = close_starts.get(tag)
        if not starts:
            continue
        i = bisect.bisect_left(starts, m.end())
        b = bisect.bisect_left(blanks, m.end())
        limit = blanks[b] if b < len(blanks) else len(raw)
        if i < len(starts) and starts[i] < limit:
            pos = closes[tag][i].end()
            blocks.append((m.start(), pos))
    return blocks


def _html_block_to_lines(block: str) -> str:
    """Markdown の中の HTML の塊を、本文の行に置き換える。箇条書きの項目には BOX_ITEM の印を付ける。"""
    p = _TextParser()
    p.feed(block)
    p.close()
    lines = []
    for ln in "".join(p.prose).split("\n"):
        ln = ln.strip()
        if not ln or re.fullmatch(r"#+|-|\|", ln):
            continue
        lines.append(BOX_ITEM + " " + ln[2:] if ln.startswith("- ") else ln)
    # 行の間は空き行にする。改行1つだと、要約（<summary>）と中身のように別の塊の行が1つの段落につながる
    # （HTML のファイルを数えるときと同じく、塊の境目ごとに別の行として数える）
    return "\n\n" + "\n\n".join(lines) + "\n\n"


# Markdown の中に書いた img・svg の開きタグ
# 属性の値の中の「>」でタグを切らないよう、「=」の直後の引用符の中は読み飛ばす。
# 引用符で囲まない値の中の「'」（alt=it's）は、ただの字として読む。
# 閉じない「<img」が多いと探すのが遅くなるので、引用符の外では次の「<」で探すのをやめる
_HTML_FIGURE_TAG = re.compile(r"""(?i)<(?:img|svg)\b(?:=\s*"[^"]*"|=\s*'[^']*'|=(?!\s*["'])|[^<>=])*>""")


def _count_html_figures(tag: str) -> int:
    """img・svg の開きタグ1つを HTML の解析器に通し、図に数えるなら 1、飾りなら 0 を返す。"""
    p = _TextParser()
    p.feed(tag)
    p.close()
    return p.figures


# 表を終わらせる塊の始まり（箇条書き・番号の箇条書き・見出し・引用）
_BLOCK_START = re.compile(r"^[ \t]*(?:[-*+]\s|\d+[.)]\s|#{1,6}\s|>)")
# 引用の印（> を重ねたものも含む）
_QUOTE_PREFIX = re.compile(r"^[ \t]*(?:>[ \t]?)+")


def _as_table_row(body: str) -> str:
    """表の行を、先頭に「|」の付いた形にする。"""
    body = body.lstrip()
    return body if body.startswith("|") else "| " + body


def _mark_table_rows(raw: str) -> tuple[str, int]:
    """表の行を、先頭に「|」の付いた引用の印の無い形にそろえ、表の数と一緒に返す。

    GFM の表は行の頭と末尾の「|」を省ける。そのままだと表の行が段落として数えられるため、
    区切り線の上の行（見出しの行）と、区切り線に続き「|」を含む行に「|」を補う。
    引用（>）の中の表も、引用の印を外して表として数える（外さないと箇条書きに数えられる）。
    空き行か、箇条書き・見出し・引用の行が来たら表は終わる。引用の中かどうかが変わったときも終わる
    （引用の中の表の後の引用の外の行・引用の外の表の後の引用の行は、表の行ではない）。
    表に数えるのは、すぐ上に「|」を含む表の1行目（見出しの行）がある区切り線だけ（GFM と同じ）。
    表の中に来た区切り線の形の行は、新しい表ではなく表の行として扱う。
    """
    lines = raw.split("\n")
    in_table = False
    table_quote = ""
    tables = 0
    for i, line in enumerate(lines):
        m = _QUOTE_PREFIX.match(line)
        quote = m.group(0).replace(" ", "").replace("\t", "") if m else ""
        body = line[m.end() :] if m else line
        if in_table and quote == table_quote and body.strip() and "|" in body and not _BLOCK_START.match(body):
            lines[i] = _as_table_row(body)
        elif _TABLE_RULE.fullmatch(body):
            pm = _QUOTE_PREFIX.match(lines[i - 1]) if i > 0 else None
            prev_quote = pm.group(0).replace(" ", "").replace("\t", "") if pm else ""
            prev = lines[i - 1][pm.end() :] if pm else (lines[i - 1] if i > 0 else "")
            if "|" in prev and prev_quote == quote:
                lines[i - 1] = _as_table_row(prev)
                lines[i] = body
                in_table = True
                table_quote = quote
                tables += 1
            else:
                # 表の1行目の無い区切り線は表ではない（後で区切り線の形の行としてまとめて外す）
                in_table = False
        else:
            in_table = False
    return "\n".join(lines), tables


_DETAILS_TAG = re.compile(r"(?i)<(/?)details(?=[\s/>])([^>]*)>")
# 属性の名前としての open（値の中の "open" には当てない）
_OPEN_ATTR = re.compile(r"""(?i)(?:^|\s)open(?=\s|=|/|$)(?=(?:[^"']|"[^"]*"|'[^']*')*$)""")
_SUMMARY_OPEN = re.compile(r"(?i)<summary\b[^>]*>")
_SUMMARY_CLOSE = re.compile(r"(?i)</summary\s*>")


def _strip_summaries(text: str) -> str:
    """<summary> から、その後ろで最初の </summary> までを外す（閉じない <summary> はそのまま残す）。

    1つの正規表現で .*? と書くと、閉じない <summary> ごとに文書の終わりまで探し直して遅くなるので、
    閉じの位置を先に集めて二分探索で組み合わせる。
    """
    closes = list(_SUMMARY_CLOSE.finditer(text))
    close_starts = [m.start() for m in closes]
    parts: list[str] = []
    pos = 0
    while True:
        m = _SUMMARY_OPEN.search(text, pos)
        if not m:
            break
        i = bisect.bisect_left(close_starts, m.end())
        if i == len(closes):
            # この後ろに閉じが無ければ、後ろの開きにも閉じは無い
            break
        parts.append(text[pos : m.start()])
        pos = closes[i].end()
    return "".join(parts) + text[pos:]


def _folded_chars_markdown(raw: str) -> int:
    """閉じた折りたたみ（open の無い <details>）の中の字数を数える。

    raw はコードの囲みと HTML のコメントを外した後の本文。インラインコードの中のタグは見ない。
    閉じない <details> は、ブラウザと同じく文書の終わりまでを中とみなす。
    """
    masked = _INLINE_CODE.sub(lambda m: " " * len(m.group(0)), raw)
    regions: list[tuple[int, int]] = []
    stack: list[bool] = []  # 開いている <details> ごとに、閉じた折りたたみか
    folded_depth = 0  # stack のうち閉じた折りたたみの数
    start = 0
    for m in _DETAILS_TAG.finditer(masked):
        if not m.group(1):
            folded = not _OPEN_ATTR.search(m.group(2))
            if folded and not folded_depth:
                start = m.end()
            stack.append(folded)
            folded_depth += folded
        elif stack:
            # 外側に閉じた折りたたみが無い、閉じた折りたたみが終わった所で1つの範囲にする
            if stack.pop():
                folded_depth -= 1
                if not folded_depth:
                    regions.append((start, m.start()))
    if folded_depth:
        regions.append((start, len(masked)))
    total = 0
    for a, b in regions:
        inner = _strip_summaries(masked[a:b])
        # 中の折りたたみは外側の範囲に含めて数え済みなので、中では数えない（再帰を1段で止める）
        prose = _extract_markdown(inner, count_folds=False).prose
        total += sum(_visible_len(t) for k, t in classify_blocks(prose) if k != "code")
    return total


def _extract_markdown(raw: str, count_folds: bool = True) -> Extracted:
    raw = raw.replace("\r\n", "\n")
    fm = _FRONT_MATTER.match(raw)
    # 外した前付け（front matter）の行の数。閉じない囲みの行番号をファイルの行番号に戻すのに使う
    fm_lines = fm.group(0).count("\n") if fm else 0
    raw = raw[fm.end() :] if fm else raw
    raw, fences, unclosed = _take_fences(raw)
    raw = _HTML_COMMENT.sub("", raw)
    folded_chars = _folded_chars_markdown(raw) if count_folds else 0
    # 図: 画像・埋め込みの img/svg・図を描くコードの囲み（mermaid など）。コードの中の画像は数えない
    no_code = _INLINE_CODE.sub("", raw)
    figures = len(_IMAGE.findall(no_code)) + sum(_count_html_figures(t) for t in _HTML_FIGURE_TAG.findall(no_code))
    figures += sum(1 for f in fences if _DIAGRAM_FENCE.match(f))
    raw, tables = _mark_table_rows(raw)
    label_bullets = len(_LABEL_BULLET_MD.findall(raw))
    blocks = _md_html_blocks(raw)
    parts: list[str] = []
    prev = 0
    for a, b in blocks:
        block = raw[a:b]
        tables += len(re.findall(r"(?i)<table\b", block))
        label_bullets += len(_LABEL_BULLET_HTML.findall(block))
        parts += [raw[prev:a], _html_block_to_lines(block)]
        prev = b
    raw = "".join(parts) + raw[prev:]
    raw = _TABLE_RULE.sub("", raw)
    # 下線で書く見出し（setext）は、見出しの印に置き換える
    # コードの印の行の下の横線は見出しの下線ではないので除く。
    # 空白でない字を含む行は先読みで確かめる（[^\n]*\S[^\n]* と書くと、長い1行で手戻りが字数の2乗になる）
    raw = re.sub(r"(?m)^(?![ \t]*(?:[-*+>#|]|〔コード〕))(?=[^\n]*\S)([^\n]+)\n=+[ \t]*$", r"# \1", raw)
    raw = re.sub(r"(?m)^(?![ \t]*(?:[-*+>#|]|〔コード〕))(?=[^\n]*\S)([^\n]+)\n-{3,}[ \t]*$", r"## \1", raw)
    raw = _HR.sub("", raw)
    # 画像の代替文は本文として読まれないので外す（段落や字数に入れない）
    raw = _IMAGE.sub("", raw)
    raw = _LINK.sub(lambda m: m.group(1), raw)
    raw = _URL.sub("", raw)
    # Markdown の中の HTML: 塊の要素と <br> は改行、ほかのタグは外す
    raw = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    raw = _HTML_BLOCK.sub("\n\n", raw)
    raw = re.sub(r"</?[A-Za-z][^>]*>", "", raw)
    raw = html.unescape(raw)
    raw_text = _INLINE_CODE.sub(lambda m: m.group(2), raw) + "\n" + "\n".join(fences)
    prose = _INLINE_CODE.sub(CODE_MARK, raw)
    # 太字の印は字数に入れない。コードを印に替えた後の本文だけにかけ、__init__ のような名前を壊さない
    prose = re.sub(r"\*\*(.+?)\*\*", r"\1", prose)
    prose = re.sub(r"(?<![A-Za-z0-9])__(?=\S)(.+?)(?<=\S)__(?![A-Za-z0-9])", r"\1", prose)
    return Extracted(
        prose=_join_paragraph_lines(prose),
        raw_text=raw_text,
        figures=figures,
        tables=tables,
        label_bullets=label_bullets,
        unclosed_fences=[n + fm_lines + 1 for n in unclosed],
        folded_chars=folded_chars,
    )


def _join_paragraph_lines(text: str) -> str:
    """段落の中で折り返した行をつなぐ。空行・見出し・箇条書き・表・引用の行は別の行として残す。"""
    out: list[str] = []
    for line in text.split("\n"):
        s = line.strip()
        if re.fullmatch(r">+", s):
            s = ""  # 引用の中の空き行は段落の区切り
        starts_block = not s or LIST_MARK.match(s) or s == CODE_MARK
        prev_is_whole_line = bool(out) and (out[-1].startswith(("|", "#")) or out[-1] == CODE_MARK)
        if out and out[-1] and not starts_block and not prev_is_whole_line:
            out[-1] += s
        else:
            out.append(s)
    return "\n".join(ln for ln in out if ln)


def extract_text(raw: str, suffix: str) -> Extracted:
    """ファイルの中身から、読み手が読む本文を取り出す。"""
    if suffix in (".html", ".htm"):
        return _extract_html(raw)
    if suffix == ".txt":
        # ただの文字のファイルは、1行を1つのまとまりとして扱い、行をつながない
        text = raw.replace("\r\n", "\n")
        return Extracted(prose=text, raw_text=text)
    return _extract_markdown(raw)


# --- 数える ------------------------------------------------------------------


def split_sentences(text: str) -> list[str]:
    """本文を文に分ける。表の行は欄ごとに1文とみなす。"""
    out: list[str] = []
    for chunk in SENTENCE_END.split(text):
        for cell in chunk.split("|"):
            s = LIST_MARK.sub("", cell.strip()).strip()
            if s and s != CODE_MARK:
                out.append(s)
    return out


def has_nested_bracket(sentence: str) -> bool:
    """括弧の中にさらに括弧があるか。"""
    depth = 0
    for ch in sentence:
        if ch in OPEN_BRACKETS:
            depth += 1
            if depth >= 2:
                return True
        elif ch in CLOSE_BRACKETS:
            depth = max(0, depth - 1)
    return False


def _is_excluded(text: str, start: int, end: int, excludes: tuple[str, ...]) -> bool:
    """見つけた所 [start, end) が、除外する熟語の一部かどうか。"""
    word = text[start:end]
    for ex in excludes:
        k = ex.find(word[:1])
        while k != -1:
            s = start - k
            if s >= 0 and text[s : s + len(ex)] == ex:
                return True
            k = ex.find(word[:1], k + 1)
    return False


def _context(text: str, start: int, end: int, width: int = 12) -> str:
    """見つけた所の前後の字を返す。"""
    a = max(0, start - width)
    b = min(len(text), end + width)
    snippet = text[a:b].replace("\n", " ")
    return ("…" if a > 0 else "") + snippet + ("…" if b < len(text) else "")


def find_coined(text: str) -> dict[str, tuple[str, list[str]]]:
    """言い換え語を探し、語ごとに（ふつうの言葉, 見つけた所の前後の字）を返す。"""
    found: dict[str, tuple[str, list[str]]] = {}
    for w in COINED_WORDS:
        hits = []
        for m in re.finditer(w.pattern, text):
            # 「台本」のように語だけを鉤括弧で囲んだ所は、語そのものを話題にしているので数えない
            quoted = text[m.start() - 1 : m.start()] == "「" and text[m.end() : m.end() + 1] == "」"
            if not quoted and not _is_excluded(text, m.start(), m.end(), w.excludes):
                hits.append(_context(text, m.start(), m.end()))
        if hits:
            found[w.label] = (w.plain, hits)
    return found


_CAPTION = re.compile(r"^[*_]?(?:図|表)\s*\d+[:：]")


def classify_blocks(prose: str) -> list[tuple[str, str]]:
    """本文の行を（種類, 中身）に分ける。

    種類は title（# 1つの見出し）・heading（## の見出し）・subheading（### 以下）・list・boxlist（HTML の箱の中の
    箇条書き）・table・caption（図や表の説明）・code・para。
    """
    blocks: list[tuple[str, str]] = []
    for line in prose.split("\n"):
        s = line.strip()
        if not s or re.fullmatch(r">+", s):
            continue
        if s == CODE_MARK:
            blocks.append(("code", ""))
        elif re.match(r"#\s", s):
            blocks.append(("title", LIST_MARK.sub("", s)))
        elif re.match(r"##\s", s):
            blocks.append(("heading", LIST_MARK.sub("", s)))
        elif re.match(r"#{3,6}\s", s):
            blocks.append(("subheading", LIST_MARK.sub("", s)))
        elif s.startswith("|"):
            blocks.append(("table", s.replace("|", " ")))
        elif s.startswith(BOX_ITEM + " "):
            blocks.append(("boxlist", LIST_MARK.sub("", s)))
        elif LIST_MARK.match(s):
            blocks.append(("list", LIST_MARK.sub("", s)))
        elif _CAPTION.match(s):
            blocks.append(("caption", s))
        else:
            blocks.append(("para", s))
    return blocks


def _is_heading(kind: str) -> bool:
    return kind in ("title", "heading", "subheading")


def _visible_len(text: str) -> int:
    """空白とコードの印を除いた字数。"""
    return len(re.sub(r"\s", "", text.replace(CODE_MARK, "")))


def ending_of(sentence: str) -> str:
    """文末の形（句点の前の2字）。作者のブログの集計スクリプトと同じ数え方。

    3字で比べる案も試したが、「必要です。不要です。」「止めます。消します。」の連続を拾えなくなった。
    2字で数えても、ふつうに書いた資料（ブログの記事・説明ページ・README）はほとんど当たらなかった（2026-12-09）。
    """
    s = re.sub(r"[」）)』]+$", "", sentence.rstrip("。！？!?"))
    return s[-2:] if len(s) >= 2 else s


def _same_ending_runs(paras: list[str]) -> list[tuple[str, int, str]]:
    """地の文で同じ文末が続いた所を返す。"""
    sentences = [s for p in paras for s in split_sentences(p) if s.endswith(("。", "！", "？"))]
    runs: list[tuple[str, int, str]] = []
    i = 0
    while i < len(sentences):
        j = i
        while j + 1 < len(sentences) and ending_of(sentences[j + 1]) == ending_of(sentences[i]):
            j += 1
        if j - i + 1 > SAME_ENDING_RUN_MAX:
            runs.append((ending_of(sentences[i]), j - i + 1, sentences[i]))
        i = j + 1
    return runs


def _lead_chars(blocks: list[tuple[str, str]]) -> int | None:
    """題（最初の # 1つの見出し）の後、次の見出しより前にある文の字数。

    題が無ければ先頭から数える。題の前にある飾り（ナビゲーションや日付の行）は数えない。
    後ろに見出しが1つも無い資料では、冒頭と本文の区切りが無いので None を返す。
    """
    start = next((i + 1 for i, (k, _) in enumerate(blocks) if k == "title"), 0)
    total = 0
    for kind, text in blocks[start:]:
        if _is_heading(kind):
            return total
        if kind in ("para", "list"):
            total += _visible_len(text)
    return None


def _limiting_count(blocks: list[tuple[str, str]]) -> int:
    """地の文の注意書きの数。「確かめていないこと」の節は、注意書きを集める場所なので数えない。"""
    n = 0
    skip = False
    for kind, text in blocks:
        # 節の切り替えは ## 以上の見出しだけで見る（節の中の ### では切り替えない）
        if kind in ("title", "heading"):
            skip = "確かめていない" in text or "確認していない" in text
        elif kind in ("para", "list", "boxlist") and not skip:
            n += sum(text.count(w) for w in LIMITING_WORDS)
    return n


def analyze(extracted: Extracted | str, max_sentence: int) -> Report:
    """本文を数える。文字列を渡したときは、それを本文として扱う。"""
    if isinstance(extracted, str):
        extracted = Extracted(prose=extracted, raw_text=extracted)
    prose = extracted.prose
    blocks = classify_blocks(prose)
    rep = Report(chars=sum(_visible_len(t) for k, t in blocks if k != "code"))
    # 千字あたりの数えの分母。表にするほど分母が増えないよう、表の字は除く
    rep.chars_without_tables = sum(_visible_len(t) for k, t in blocks if k not in ("code", "table"))
    paras = [t for k, t in blocks if k == "para"]
    rep.paragraphs = len(paras)
    rep.long_paragraphs = [p for p in paras if _visible_len(p) > PARAGRAPH_MAX_CHARS]
    if paras:
        rep.paragraph_mean = sum(_visible_len(p) for p in paras) / len(paras)
    rep.lead_chars = _lead_chars(blocks)
    rep.figures = extracted.figures
    rep.tables = extracted.tables
    rep.label_bullets = extracted.label_bullets
    rep.unclosed_fences = extracted.unclosed_fences
    rep.folded_chars = min(extracted.folded_chars, rep.chars)
    rep.limiting = _limiting_count(blocks)
    rep.same_ending_runs = _same_ending_runs(paras)
    for phrase in BANNED_PHRASES:
        for m in re.finditer(re.escape(phrase), prose):
            rep.banned.append((phrase, _context(prose, m.start(), m.end())))
    for s in split_sentences(prose):
        if len(s) > max_sentence:
            rep.long_sentences.append(s)
        if has_nested_bracket(s):
            rep.nested_brackets.append(s)
    rep.coined = find_coined(prose)
    for label, pattern in INSIDER_PATTERNS:
        hits = sorted({m.group(0) for m in re.finditer(pattern, extracted.raw_text)})
        if hits:
            rep.insider[label] = hits
    return rep


# --- 表示 --------------------------------------------------------------------


def short(s: str, n: int = 70) -> str:
    """表示用に切り詰める。"""
    return s if len(s) <= n else s[:n] + "…"


def render(path: Path, rep: Report, max_chars: int, max_sentence: int) -> str:
    """結果を人が読む文にする。"""
    must: list[str] = []
    note: list[str] = []

    if rep.unclosed_fences:
        where = "・".join(f"{n}行目" for n in rep.unclosed_fences[:5])
        more = f" ほか {len(rep.unclosed_fences) - 5} か所" if len(rep.unclosed_fences) > 5 else ""
        # 直し方を1行目に置き、理由と、閉じたつもりのときの原因は後ろの行に分ける
        must.append(
            f"閉じていないコードの囲み（コードブロック）があります（{where}{more}で開いたもの）。"
            "コードの終わりに、開きの行と同じ字（` か ~）を同じ数以上並べた行を足してから、もう一度数えてください。\n"
            "    - 表示では、そこから文書の終わりまでがコードになります。この結果の数えにも、その後ろの本文は入っていません。\n"
            "    - 閉じの行を書いたつもりなら、原因は次のどちらかです。\n"
            "      （1）前の囲みの中に ``` を書いて、そこで先に閉じた。外側の囲みの開きと閉じを ```` （4つ）にしてください。\n"
            "      （2）箇条書きの中の囲みの閉じを、開きの ``` より浅く字下げした。開きと同じ位置まで字下げしてください。"
        )

    # 折りたたみの中は、開いた人だけが読むので本文の字数の目安に入れない（言い換え語や長い文は中でも数える）
    folded_note = f"・折りたたみの中の {rep.folded_chars:,} 字は除いた" if rep.folded_chars else ""
    if rep.chars == 0 and rep.unclosed_fences:
        must.append("閉じていない囲みより前に本文が無いため、本文が0字と数えられました。")
    elif rep.chars == 0:
        must.append(
            "本文が見つかりません。JavaScript で中身を描くページや、コードだけのファイルではありませんか。"
            "その場合は、描いた後の画面で確かめてください。"
        )
    elif rep.chars - rep.folded_chars > max_chars:
        must.append(
            f"本文が {rep.chars - rep.folded_chars:,} 字あります（目安 {max_chars:,} 字{folded_note}）。"
            "読み手が判断に使わない経緯や細部を、折りたたみか別のページへ移してください。"
        )
    else:
        outside = rep.chars - rep.folded_chars
        note.append(f"本文は {outside:,} 字です（目安 {max_chars:,} 字以内{folded_note}）。")
        # 全部を折りたたみに入れると字数の目安を逃れられ、開かずに読める所に要ることが残らないことがある。
        # 中が外より多く、全体が目安を超えるか、中が外の FOLD_SKEW_RATIO 倍以上に偏るときに知らせる。
        # 細部を折りたたみへ移す直し方でも中が多くなりうるので、要直しではなく参考にする
        if rep.folded_chars > outside and (rep.chars > max_chars or rep.folded_chars >= FOLD_SKEW_RATIO * outside):
            note.append(
                f"全体 {rep.chars:,} 字のうち {rep.folded_chars:,} 字が折りたたみの中で、外は {outside:,} 字です。"
                "開かずに読める外だけで目的・結論・判断に要ることが分かるか確かめ、"
                "足りなければ外へ移してください（中には経緯や細部だけを残します）。"
            )

    if rep.long_sentences:
        lines = "\n".join(f"    - {short(s)}（{len(s)}字）" for s in rep.long_sentences[:5])
        more = f"\n    ほか {len(rep.long_sentences) - 5} 文" if len(rep.long_sentences) > 5 else ""
        must.append(
            f"{max_sentence}字を超える文が {len(rep.long_sentences)} 文あります。分けてください。\n{lines}{more}"
        )

    if rep.nested_brackets:
        lines = "\n".join(f"    - {short(s)}" for s in rep.nested_brackets[:5])
        more = f"\n    ほか {len(rep.nested_brackets) - 5} 文" if len(rep.nested_brackets) > 5 else ""
        must.append(f"括弧の中に括弧がある文が {len(rep.nested_brackets)} 文あります。\n{lines}{more}")

    if rep.long_paragraphs:
        lines = "\n".join(f"    - {short(p)}（{_visible_len(p)}字）" for p in rep.long_paragraphs[:5])
        more = f"\n    ほか {len(rep.long_paragraphs) - 5} 段落" if len(rep.long_paragraphs) > 5 else ""
        must.append(
            f"{PARAGRAPH_MAX_CHARS}字を超える段落が {len(rep.long_paragraphs)} あります。"
            f"1段落は1つの話題で2〜3文にしてください。\n{lines}{more}"
        )
    if rep.paragraphs >= 3 and rep.paragraph_mean > PARAGRAPH_MEAN_MAX:
        must.append(
            f"段落の平均が {rep.paragraph_mean:.0f} 字あります（目安 {PARAGRAPH_MEAN_MAX} 字まで）。"
            "よく読まれる記事の段落は平均 89 字ほどです。"
        )
    elif rep.paragraphs:
        note.append(f"段落は {rep.paragraphs} あり、平均 {rep.paragraph_mean:.0f} 字です。")

    if rep.lead_chars is None:
        if rep.chars >= PER_1000_MIN_CHARS:
            note.append(
                "見出しが無いか1つだけで、冒頭と本文の区切りがありません。長い資料なら、節に分けて見出しを付けてください。"
            )
    elif rep.lead_chars > LEAD_MAX_CHARS:
        must.append(
            f"題の後、最初の見出しまでの文が {rep.lead_chars} 字あります（目安 {LEAD_MAX_CHARS} 字まで）。"
            "冒頭は目的・結論・誰向けかに絞り、すぐ後に結論を表か図で置いてください。"
        )

    if rep.same_ending_runs:
        lines = "\n".join(f"    - 「{e}。」が {n} 文続く: {short(s, 40)}" for e, n, s in rep.same_ending_runs[:5])
        must.append(f"同じ文末が {SAME_ENDING_RUN_MAX + 1} 文以上続く所があります。文末を変えてください。\n{lines}")

    if rep.label_bullets:
        must.append(
            f"「太字のラベル: 説明」の形の箇条書きが {rep.label_bullets} 個あります。"
            "AI の文に多い形です。表にするか、文でつなげてください。"
        )

    if rep.banned:
        lines = "\n".join(f"    - 「{p}」: {c}" for p, c in rep.banned[:5])
        must.append(f"使わない言い回しが {len(rep.banned)} か所あります。\n{lines}")

    base = rep.chars_without_tables
    if base < PER_1000_MIN_CHARS:
        note.append(
            f"表を除いた本文が {PER_1000_MIN_CHARS:,} 字に満たないので、図と表・注意書きの千字あたりは数えていません"
            f"（図 {rep.figures}・表 {rep.tables}・注意書き {rep.limiting}）。"
        )
    else:
        visuals = rep.figures + rep.tables
        per1000 = visuals / base * 1000
        if visuals == 0:
            must.append(
                f"図も表もありません（{'折りたたみの中を含めて' if rep.folded_chars else '本文'} {rep.chars:,} 字）。比べるもの・流れ・3つ以上の並びは、表か図にしてください。"
            )
        elif per1000 < FIG_TABLE_PER_1000_MIN:
            note.append(
                f"図 {rep.figures}・表 {rep.tables} で、千字あたり {per1000:.2f} です"
                f"（よく読まれる記事の中央値 {FIG_TABLE_PER_1000_MIN}）。文だけの所を表か図にできないか見てください。"
            )
        else:
            note.append(f"図 {rep.figures}・表 {rep.tables}（千字あたり {per1000:.2f}）。")
        limiting_per1000 = rep.limiting / base * 1000
        if limiting_per1000 > LIMITING_PER_1000_MAX:
            note.append(
                f"注意書き・限定の言い回し（ただし・なお・はず・推測 など）が千字あたり {limiting_per1000:.1f} 回あります"
                f"（目安 {LIMITING_PER_1000_MAX} 回まで）。本文から外し、末尾の「確かめていないこと」にまとめてください。"
            )

    if rep.coined:
        parts = []
        for label, (plain, hits) in sorted(rep.coined.items(), key=lambda kv: -len(kv[1][1])):
            shown = "\n".join(f"        {h}" for h in hits[:3])
            more = f"\n        ほか {len(hits) - 3} か所" if len(hits) > 3 else ""
            parts.append(f"    - 「{label}」{len(hits)} か所 → {plain}\n{shown}{more}")
        must.append(
            "自作の言い換え語があります。1か所ずつ前後を読んで、ふつうの言葉に直してください。"
            "一括で置き換えないでください。熟語の一部や、文脈で正しいものはそのまま残します。\n" + "\n".join(parts)
        )

    if rep.insider:
        lines = "\n".join(
            f"    - {label}: {', '.join(hits[:5])}" + (f" ほか {len(hits) - 5} 件" if len(hits) > 5 else "")
            for label, hits in rep.insider.items()
        )
        note.append(
            "内輪の言葉が出ています。読み手が使わないなら本文から外し、使うなら何かを添えてください。\n" + lines
        )

    out = [f"■ {path}"]
    out.append("【要直し】" if must else "【要直し】なし")
    out += [f"  {i}. {m}" for i, m in enumerate(must, 1)]
    out.append("【参考】")
    out += [f"  - {n}" for n in note]
    out.append(
        "※ 機械で数えられるのは表面だけです。目的・結論・主語・データの出どころ・例の数は、"
        "チェックリスト（checklist.md）で確かめてください。"
    )
    return "\n".join(out)


def read_document(path: Path) -> str:
    """資料を読む。読めないときは、人が読む理由つきで ValueError を出す。"""
    if path.is_dir():
        raise ValueError(f"フォルダです。ファイルを指定してください（{'・'.join(sorted(SUPPORTED))}）: {path}")
    if not path.exists():
        raise ValueError(f"ファイルが見つかりません: {path}")
    if path.suffix.lower() not in SUPPORTED:
        raise ValueError(f"この形式は読めません（{'・'.join(sorted(SUPPORTED))} を読めます）: {path}")
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"UTF-8 として読めません。文字コードを UTF-8 にしてから試してください: {path}") from None
    except OSError as e:
        raise ValueError(f"ファイルを開けません（{e.strerror}）: {path}") from None


def main(argv: list[str] | None = None) -> int:
    """コマンドの入口。"""
    p = argparse.ArgumentParser(description="人が読む資料の読みやすさを機械で数えます。")
    p.add_argument("files", nargs="+", help="資料のファイル（.md・.html・.txt）")
    p.add_argument("--max-chars", type=int, default=3000, help="本文の字数の目安（既定 3000）")
    p.add_argument("--max-sentence", type=int, default=80, help="1文の字数の上限（既定 80）")
    args = p.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    status = 0
    for name in args.files:
        path = Path(name)
        try:
            raw = read_document(path)
        except ValueError as e:
            print(str(e), file=sys.stderr)
            status = 1
            continue
        rep = analyze(extract_text(raw, path.suffix.lower()), args.max_sentence)
        print(render(path, rep, args.max_chars, args.max_sentence))
        print()
    return status


if __name__ == "__main__":
    sys.exit(main())
