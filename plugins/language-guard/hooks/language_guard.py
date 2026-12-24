#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""日本語でない文が画面に出たら、同じ内容を日本語で言い直させるフック（標準ライブラリだけで動く）。

「日本語で答えて」と指示しても、ツール呼び出しの合間の短い1文が英語や中国語で出ることがある。
出た文は取り消せないので、次のツールの前か、止まる前に見つけて言い直させる。

イベント:
    PreToolUse: 直前までの発言に日本語でない文があれば、そのツール呼び出しを断る（permissionDecision=deny）
    Stop:       最後の発言までを見て、日本語でない文があれば停止を差し戻す（decision=block）

判定（decide・純関数）:
    - 見るのは、最後の人の入力より後のアシスタントの text だけ（thinking・ツールの引数や結果は見ない）
    - コードブロック・インラインコード・Markdown のリンク・URL・引用・パス・行頭 > の引用行を除く
    - 仮名が1字でもある文は日本語とみなす（「・」と「ー」は英文にも混じるので仮名に数えない）
    - 仮名が無く漢字が10字以上で、簡体字があるか、的・了・是・在 が目立つ文は「中国語など」
    - 仮名が無く、識別子でない英単語が4語以上ある文は「英語など」
    - 一度数えた文はセッションごとに覚え、二度数えない

止め続けないための決まり:
    - 続けて断る・差し戻すのは、2つのイベントを合わせて2回まで。3回目は通す
      回数を0に戻すのは、3回目を通したときと、新しく見つかる文が無いまま止まれたときだけ
    - 覚え書き（状態）を保存できないときは断らない（同じ文で何度も止めてしまうため）
    - 判定できない・例外のときは黙って通す

設定: <設定の家>/language-guard/config.json
    {"mode": "enforce" | "shadow" | "off", "log_text": true | false}
    設定の家は、環境変数 CLAUDE_CONFIG_DIR があればその値、無ければ ~/.claude
記録: 同じフォルダの language-guard.jsonl ／ 状態: 同じフォルダの state/

使い方:
    python3 language_guard.py --self-test        自己テスト
    python3 language_guard.py --show-config      今の設定と置き場を表示する
    python3 language_guard.py --replay <会話記録.jsonl> ...   当たる文を表示する（何も書かない）
"""

import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime

MODES = ("enforce", "shadow", "off")
# 続けて断る・差し戻す回数の上限（PreToolUse と Stop で共有する）
MAX_STREAK = 2
# セッションごとに覚えておく文のハッシュの数（今のターンの文は、これを超えても覚えておく）
MAX_SEEN = 400
# 状態のファイルを残す数（1セッションに1つ）
MAX_SESSIONS = 200
# 漢字だけの文を中国語かどうか調べ始める漢字の数
MIN_KANJI = 10
# 英語の文とみなす、識別子でない英単語の数
MIN_WORDS = 4
# 当たるたびに足す念押しの回数と、その上限
REMIND_STEP = 5
REMIND_CAP = 20
# 会話記録の末尾から読む量（PreToolUse はツールのたびに動くので少なくする）
STOP_TAIL = 1024 * 1024
PRE_TOOL_TAIL = 256 * 1024
# 記録がこの大きさを超えたら、末尾だけを残す
LOG_LIMIT = 2 * 1024 * 1024
LOG_KEEP = 512 * 1024

KIND_LABELS = {"en": "英語など", "zh": "中国語など"}

# 簡体字にしか無い形。日本語の字体と違い、cp932 で表せない字だけを選んだ（自己テストで確かめる）
SIMPLIFIED_ONLY = frozenset(
    "这们说对译为时应该还么经过进问题现实务动开关吗发复检认确试错码处记录运线设计让给种"
    "话样结报页项门车东长书见两边间达选择获层简单语读络视频请识调节组织头买卖钱专业义乐习归"
)
# 中国語の文に多い字。簡体字が無いときの手がかりに使う
ZH_PARTICLES = frozenset("的了是在")
# 了・是・在 を含む日本語の熟語（数える前に落とす）
_JA_PARTICLE_WORDS = re.compile(
    r"完了|終了|修了|満了|校了|読了|魅了|投了|了解|了承|了見|是正|是非|国是|是認"
    r"|現在|存在|在庫|所在|滞在|在籍|在宅|健在|潜在|不在|在来|実在|内在|散在|混在"
    r"|介在|駐在|在日|在職|在中|自在|点在|偏在"
)

# 囲みは、始まりと同じ数の記号で閉じる（4連の中に3連があってもよい）。~~~ は行頭だけを見る
_FENCE = re.compile(
    r"(`{3,}).*?(?:\1|\Z)|^[ \t]*(~{3,}).*?(?:^[ \t]*\2|\Z)", re.S | re.M
)
_INLINE = re.compile(r"`[^`\n]*`")
# リンクは題ごと落とす（出典の題は外国語のことが多い）。
# 閉じない括弧が続く行で遅くならないよう、長さに上限を付ける
_MD_LINK = re.compile(r"\[[^\[\]\n]{0,300}\]\([^)\n]{0,2048}\)")
_URL = re.compile(r"(https?|file)://\S+")
_QUOTED = re.compile(r"「[^「」]*」|『[^『』]*』|\"[^\"\n]*\"|“[^“”\n]*”")
# Windows のパスは、\ で区切られた途中の名前に空白があってもよい（\\server\share の形も含む）
_PATH = re.compile(
    r"(?:\b[A-Za-z]:[\\/]|\\\\)(?:[^\\/:*?\"<>|\n]{1,60}\\)*\S*"
    r"|(?<!\w)(?:~|\.{1,2})?/[\w.\-/~]+"
)
# 平仮名・片仮名・片仮名の拡張・半角カナ（「・」「ー」とその半角は除く）
_KANA = re.compile(
    r"[\u3040-\u309F\u30A0-\u30FA\u30FD-\u30FF\u31F0-\u31FF\uFF66-\uFF6F\uFF71-\uFF9F]"
)
_KANJI = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]")
# 識別子でない英単語（I'm や rule-name は1語。snake_case やスラッシュでつながる語は数えない）
_WORD = re.compile(
    r"(?<![\w\-/.])[A-Za-z]+(?:['’][A-Za-z]+)?(?:-[A-Za-z]+)?(?![\w\-/])"
)
_CAMEL = re.compile(r"[a-z][A-Z]")
_QUOTE_LINE = re.compile(r"^\s*>")
_SENTENCE_END = re.compile(r"(?<=[。．！？!?])|(?<=\.)(?=\s)")
_LEAD_MARK = re.compile(r"^\s*([#>*\-+|]+|\d+[.)])\s*")


# ---------------------------------------------------------------- 判定


def strip_noise(text):
    """日本語でなくてよいもの（コード・リンク・URL・引用・パス）を落とす。"""
    text = _FENCE.sub("\n", text or "")
    for pattern in (_INLINE, _MD_LINK, _URL, _QUOTED, _PATH):
        text = pattern.sub(" ", text)
    return text


def sentences(text):
    """改行・表の欄・文の終わりで切った文の並びを返す。"""
    out = []
    for line in strip_noise(text).splitlines():
        if _QUOTE_LINE.match(line):
            continue
        cells = line.split("|") if line.lstrip().startswith("|") else [line]
        for cell in cells:
            for part in _SENTENCE_END.split(_LEAD_MARK.sub("", cell)):
                part = part.strip(" \t|")
                if part:
                    out.append(part)
    return out


def english_words(sentence):
    """識別子でない英単語の並びを返す。"""
    return [word for word in _WORD.findall(sentence) if not _CAMEL.search(word)]


def looks_chinese(sentence):
    """仮名の無い漢字の多い文が、中国語らしいか。

    的 は「具体的」「技術的」のように日本語でも重なるので、1字までしか数えない。
    """
    if any(ch in SIMPLIFIED_ONLY for ch in sentence):
        return True
    rest = _JA_PARTICLE_WORDS.sub("", sentence)
    count = sum(1 for ch in rest if ch in ZH_PARTICLES and ch != "的")
    return count + min(1, rest.count("的")) >= 2


def classify(sentence):
    """文の種類を返す。"zh"・"en"・None（日本語か、判定しない文）。"""
    if _KANA.search(sentence):
        return None
    if len(_KANJI.findall(sentence)) >= MIN_KANJI and looks_chinese(sentence):
        return "zh"
    if len(english_words(sentence)) >= MIN_WORDS:
        return "en"
    return None


def digest(sentence):
    """文の短いハッシュ（二度数えないための覚え書き）。"""
    data = sentence.strip().encode("utf-8", errors="replace")
    return hashlib.sha256(data).hexdigest()[:16]


def decide(texts, seen=()):
    """新しく当たった文の並び [(文, 種類), ...] を返す（純関数）。"""
    seen = set(seen)
    found = []
    for text in texts:
        for sentence in sentences(text):
            kind = classify(sentence)
            if kind is None:
                continue
            key = digest(sentence)
            if key not in seen:
                seen.add(key)
                found.append((sentence, kind))
    return found


# ---------------------------------------------------------------- 文面


def _shown(found):
    """文面に載せる文（3つまで・各160字まで）。"""
    shown = "／".join(
        "「%s」（%s）" % (text[:160], KIND_LABELS[kind]) for text, kind in found[:3]
    )
    more = "（ほか %d 文）" % (len(found) - 3) if len(found) > 3 else ""
    return shown + more


_ESCAPE_HINT = (
    "頼まれた外国語の文・引用・エラーの写しは、コードブロックか「」に入れれば対象外です。"
    "誤検知なら、言い直さずに%sください（同じ文は二度数えません）。"
)
_STOP_HINT = _ESCAPE_HINT % "そのまま終えて"
_DENY_HINT = _ESCAPE_HINT % "同じ操作をそのままやり直して"


def stop_reason(found):
    """停止を差し戻すときの文面。"""
    return "次の文が日本語ではありませんでした: %s。" "同じ内容を日本語で書き直してください（コード・識別子・コマンドはそのままでかまいません）。%s" % (
        _shown(found),
        _STOP_HINT,
    )


def deny_reason(found):
    """ツール呼び出しを断るときの文面。"""
    return (
        "ツールの中身の問題ではありません。直前の発言に日本語でない文がありました: %s。"
        "同じ内容を日本語で書き直してから、同じ呼び出しをやり直してください"
        "（コード・識別子・コマンドはそのままでかまいません）。%s"
        % (_shown(found), _DENY_HINT)
    )


REMIND_TEXT = (
    "念押し: 少し前に日本語でない文が出ました。ツール呼び出しの合間の短い1文も含め、"
    "ユーザーに見える文はすべて日本語で書いてください。"
)


# ---------------------------------------------------------------- 会話記録


def _is_prompt(row):
    """人の入力（ターンの区切り）か。ツールの結果と、本体が足した行は区切りにしない。"""
    if row.get("type") != "user" or row.get("isMeta"):
        return False
    message = row.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return bool(content.strip())
    if isinstance(content, list):
        kinds = {item.get("type") for item in content if isinstance(item, dict)}
        return "text" in kinds and "tool_result" not in kinds
    return False


def split_turns(lines):
    """会話記録の行を (前のターンの並び, 最後の入力より後の text) に分ける。

    前のターンのうち、text が無いものは入れない。最後の入力より後に text が無ければ空を返す。
    """
    turns, current = [], []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        # サブエージェントの中のやり取りは画面に出ないので読まない
        if not isinstance(row, dict) or row.get("isSidechain") is True:
            continue
        if _is_prompt(row):
            if current:
                turns.append(current)
            current = []
            continue
        message = row.get("message")
        if row.get("type") != "assistant" or not isinstance(message, dict):
            continue
        content = message.get("content")
        for item in content if isinstance(content, list) else []:
            if isinstance(item, dict) and item.get("type") == "text":
                text = str(item.get("text") or "")
                if text.strip():
                    current.append(text)
    return turns, current


def turns_of(lines):
    """会話記録の行から、ターンごとのアシスタントの text の並びを返す。"""
    turns, current = split_turns(lines)
    return turns + [current] if current else turns


def last_turn(path, tail):
    """最後の入力より後の text の並び（無ければ空）。末尾 tail バイトだけ読む。"""
    try:
        with open(path, "rb") as handle:
            handle.seek(max(0, os.path.getsize(path) - tail))
            raw = handle.read().decode("utf-8", errors="replace")
    except (OSError, ValueError):
        return []
    # splitlines は U+2028 などでも切るので、改行だけで切る
    # 今のターンにまだ文が無いとき、前のターンの文を返さない
    return split_turns(raw.split("\n"))[1]


# ---------------------------------------------------------------- 設定・状態・記録


def base_dir():
    """設定・記録・状態を置くフォルダ。"""
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(
        os.path.expanduser("~"), ".claude"
    )
    return os.path.join(home, "language-guard")


def config_path():
    return os.path.join(base_dir(), "config.json")


def log_path():
    return os.path.join(base_dir(), "language-guard.jsonl")


def state_path(session_id):
    """セッションごとの状態のファイル。id はそのままファイル名に使わない。"""
    return os.path.join(base_dir(), "state", digest(session_id) + ".json")


def load_config():
    """設定を読む。(設定, 困りごとの説明) を返す。

    ファイルが無ければ既定（enforce）。読めない・値が違うときは、断らない shadow にする
    （off と書こうとして書き損じた人の作業を止めないため）。
    """
    cfg = {"mode": "enforce", "log_text": False}
    try:
        # メモ帳が付ける BOM があっても読めるようにする
        with open(config_path(), encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return cfg, ""
    except ValueError:
        cfg["mode"] = "shadow"
        return cfg, (
            "config.json の書き方が正しくないので shadow で動きます。"
            "かっこ・引用符・カンマと、文字コード（UTF-8）を確かめてください"
        )
    except OSError as exc:
        cfg["mode"] = "shadow"
        return cfg, (
            "config.json を開けないので shadow で動きます。"
            "ファイルを読む許可があるかを確かめてください（%s）" % type(exc).__name__
        )
    if not isinstance(data, dict):
        cfg["mode"] = "shadow"
        return cfg, "設定が {} の形ではないので shadow で動きます"
    problems = []
    mode = data.get("mode", "enforce")
    mode = mode.strip().lower() if isinstance(mode, str) else mode
    if mode in MODES:
        cfg["mode"] = mode
    else:
        cfg["mode"] = "shadow"
        problems.append("mode は enforce・shadow・off のどれかです。shadow で動きます")
    cfg["log_text"] = data.get("log_text") is True
    if not isinstance(data.get("log_text", False), bool):
        problems.append("log_text は引用符なしの true か false です。false で動きます")
    return cfg, " ／ ".join(problems)


def load_state(session_id):
    """セッションの状態を読む。壊れていれば空から始める。"""
    try:
        with open(state_path(session_id), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}

    def number(key):
        value = data.get(key)
        return value if type(value) is int and value > 0 else 0

    seen = data.get("seen")
    return {
        "seen": (
            [s for s in seen if isinstance(s, str)] if isinstance(seen, list) else []
        ),
        "streak": number("streak"),
        "remind_left": min(REMIND_CAP, number("remind_left")),
    }


def save_state(session_id, state):
    """状態を保存する。保存できたら True（一時ファイルから置き換える）。"""
    path = state_path(session_id)
    temp = "%s.%d.tmp" % (path, os.getpid())
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(state, handle)
        os.replace(temp, path)
        return True
    except OSError:
        try:
            os.remove(temp)
        except OSError:
            pass
        return False


def prune_states():
    """古いセッションの状態を消す（新しい MAX_SESSIONS 個を残す）。"""
    folder = os.path.join(base_dir(), "state")
    try:
        paths = [os.path.join(folder, n) for n in os.listdir(folder)]
        if len(paths) <= MAX_SESSIONS:
            return
        paths.sort(key=os.path.getmtime)
        for path in paths[:-MAX_SESSIONS]:
            os.remove(path)
    except OSError:
        pass


def record(row):
    """記録に1行足す。書けなくても無視する。"""
    path = log_path()
    row = dict(row, ts=datetime.now().astimezone().isoformat(timespec="seconds"))
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > LOG_LIMIT:
            with open(path, "rb") as handle:
                handle.seek(-LOG_KEEP, os.SEEK_END)
                kept = handle.read()
            with open(path, "wb") as handle:
                handle.write(kept[kept.find(b"\n") + 1 :])
        with open(path, "a", encoding="utf-8", errors="replace") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------- 本体


def remember(seen, hits, event):
    """覚えておくハッシュの並びを返す（古い順）。今のターンの文は必ず残す。

    古い分を捨てるのは停止のときだけ。ツールの前は記録の末尾を短く読むので、
    そこで捨てると、停止のときに読む文まで忘れてしまう。
    """
    current = [digest(sentence) for sentence, _ in hits]
    known = set(current)
    kept = [key for key in seen if key not in known] + current
    if event != "Stop":
        return kept
    return kept[-max(MAX_SEEN, len(current)) :]


def handle(raw, cfg, problem=""):
    """フックの入力（文字列）を受け取り、返す dict を作る。何も返さないなら None。"""
    payload = json.loads(raw)
    if not isinstance(payload, dict) or cfg["mode"] == "off":
        return None
    # サブエージェントの発言は画面に出ない。
    # agent_type は --agent で始めた主のセッションにも付くので、agent_id だけで見分ける
    if payload.get("agent_id"):
        return None
    event = payload.get("hook_event_name")
    session_id = payload.get("session_id")
    if event not in ("Stop", "PreToolUse"):
        return None
    if not (isinstance(session_id, str) and session_id):
        return None

    texts = []
    transcript = payload.get("transcript_path")
    if isinstance(transcript, str) and transcript:
        tail = PRE_TOOL_TAIL if event == "PreToolUse" else STOP_TAIL
        texts = last_turn(os.path.expanduser(transcript), tail)
    if event == "Stop":
        # 停止の時点では、最後の発言がまだ会話記録に無いことがある
        last = payload.get("last_assistant_message")
        if isinstance(last, str) and last.strip():
            texts.append(last)

    state = load_state(session_id)
    before = json.dumps(state)
    enforce = cfg["mode"] == "enforce"
    hits = decide(texts)
    known = set(state["seen"])
    found = [hit for hit in hits if digest(hit[0]) not in known]
    state["seen"] = remember(state["seen"], hits, event)
    row = {
        "event": event,
        "mode": cfg["mode"],
        "session": session_id,
        "count": len(found),
        "blocked": False,
    }
    if problem:
        row["problem"] = problem
    answer = None
    if found:
        row["kinds"] = sorted({kind for _, kind in found})
        if cfg["log_text"]:
            row["sentences"] = [text[:160] for text, _ in found[:3]]
        if enforce:
            state["remind_left"] = min(REMIND_CAP, state["remind_left"] + REMIND_STEP)
            if state["streak"] >= MAX_STREAK:
                row["passed"] = "続けて %d 回断ったので通した" % MAX_STREAK
                state["streak"] = 0
            else:
                row["blocked"] = True
                state["streak"] += 1
                if event == "Stop":
                    answer = {"decision": "block", "reason": stop_reason(found)}
                else:
                    answer = {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "deny",
                            "permissionDecisionReason": deny_reason(found),
                        }
                    }
    else:
        # ツールの前では、日本語に直っていても続けた回数を戻さない。
        # 戻すと「差し戻し→断り→日本語でツール1回」の繰り返しで、上限に届かなくなる
        if event == "Stop":
            state["streak"] = 0
        if event == "PreToolUse" and enforce and state["remind_left"] > 0:
            # 念押しだけを足す。許可の判定には口を出さない
            state["remind_left"] -= 1
            answer = {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "additionalContext": REMIND_TEXT,
                }
            }

    if json.dumps(state) != before and not save_state(session_id, state):
        # 覚えられないまま断ると、同じ文で何度も止めてしまう
        answer = None
        row["blocked"] = False
        row["problem"] = "状態を保存できないので断らなかった"
    if event == "Stop":
        prune_states()
    if event == "Stop" or found:
        record(row)
    return answer


def main():
    """標準入力を読んで判定する。どんな失敗でも終了コード 0 で終える。"""
    try:
        cfg, problem = load_config()
        raw = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
        answer = handle(raw, cfg, problem) if raw.strip() else None
        if answer:
            # Windows の標準出力の文字コードに左右されないよう、ASCII だけで書く
            sys.stdout.buffer.write(json.dumps(answer).encode("ascii"))
            sys.stdout.buffer.flush()
    except Exception as exc:
        # 記録の行には例外の名前だけを残す（中身に会話の文が入りうるため）
        try:
            record({"error": type(exc).__name__})
        except Exception:
            pass


def show_config():
    """今の設定と置き場を表示する。"""
    cfg, problem = load_config()
    print("設定ファイル: %s" % config_path())
    print("  %s" % ("あり" if os.path.exists(config_path()) else "なし（既定で動く）"))
    print("mode: %s" % cfg["mode"])
    print("log_text: %s" % ("true" if cfg["log_text"] else "false"))
    print("記録: %s" % log_path())
    if problem:
        print("注意: %s" % problem)
        return 1
    return 0


def replay(paths):
    """会話記録を読み、当たる文をターンごとに表示する（何も書かない）。"""
    total = hits = failed = 0
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="replace") as handle_:
                turns = turns_of(handle_)
        except FileNotFoundError:
            print("ファイルが見つかりません: %s" % path)
            failed = 1
            continue
        except OSError as exc:
            print("ファイルを開けません: %s（%s）" % (path, type(exc).__name__))
            failed = 1
            continue
        seen = []
        for number, texts in enumerate(turns, 1):
            total += 1
            found = decide(texts, seen)
            seen += [digest(s) for s, _ in found]
            if found:
                hits += 1
                print("%d 回目の入力の後: %s" % (number, _shown(found)))
    print(
        "Claude が文を出した入力 %d 回のうち、日本語でない文があったのは %d 回です。"
        % (total, hits)
    )
    return failed


# ---------------------------------------------------------------- 自己テスト

_EN = "Run the documentation check in the meantime."
_ZH = "我已经检查了所有文件，并修复了问题。"

# (名前, 文, 期待する種類)
_CASES = [
    ("短い英語の経過の文", "Let me check the location.", "en"),
    ("日本語の文に続く英語", "表を確かめました。" + _EN + " 次に進みます。", "en"),
    ("ファイル名を含む英語", "Update NOTES.md and commit.", "en"),
    ("英文に「・」が混じる", "Run the checks・then report back.", "en"),
    ("英文に「ー」が混じる", "Now check the results ー then commit them.", "en"),
    (
        "リンクの外の英語",
        "See [the docs](https://example.com/a) for all remaining details.",
        "en",
    ),
    ("中国語（簡体字）", _ZH, "zh"),
    ("中国語（繁体字・在と了）", "他們在會議上確認了這個結果", "zh"),
    ("表の欄の中国語", "| 1 | 我已经检查了所有文件并修复了问题 |", "zh"),
    ("日本語", "設定を直して、テストを3回実行しました。", None),
    ("識別子の多い日本語", "PreToolUse の permissionDecision を deny にします。", None),
    ("3語までの英語", "OK, see above.", None),
    ("識別子の並び", "PreToolUse permissionDecision run_case hookSpecificOutput", None),
    ("漢字だけの見出し", "## 本番環境設定変更作業手順書", None),
    ("体言止め（完了）", "- 原因調査完了、修正方針決定済", None),
    ("体言止め（現在・在庫）", "- 現在状況確認済、在庫管理表更新完了", None),
    ("体言止め（的が2つ）", "- 具体的対応方針決定、技術的課題整理済", None),
    ("コードブロック", "結果です。\n```\n" + _EN + "\n" + _ZH + "\n```", None),
    ("4連の囲みの中に3連", "````\n```\n" + _EN + "\n```\n````\n終わり", None),
    ("4連の囲みの後の英語", "````\n```\nx\n```\n````\n" + _EN, "en"),
    ("~~~ の囲み", "結果です。\n~~~\n" + _EN + "\n~~~\n終わり", None),
    ("~~~ の囲みの後の英語", "~~~\nx\n~~~\n" + _EN, "en"),
    ("行の途中の ~~~", "約 ~~~ です。\n" + _EN, "en"),
    ("インラインコード", "`" + _EN + "`", None),
    ("引用", "「" + _ZH + "」と“" + _EN + "”", None),
    ("引用行", "> " + _EN, None),
    (
        "出典のリンク",
        "- [Drive API usage limits overview](https://example.com/x)",
        None,
    ),
    ("Windows のパス", r"C:\Users\name\one\two\three.txt", None),
    ("空白のある Windows のパス", r"C:\Users\name\my project\src\main file.py", None),
    ("共有フォルダのパス", r"\\server\share\one\two", None),
    ("Windows のパスの後の英語", r"Open C:\work and check every file in D:\data", "en"),
    ("Linux のパス", "/home/name/one/two/three.txt", None),
]

# (名前, config.json の中身, 期待する mode, 注意に入る言葉)
_CONFIG_CASES = [
    ("正しい設定", '{"mode": "off", "log_text": false}', "off", ()),
    ("壊れた JSON", '{"mode": ', "shadow", ("書き方",)),
    ("log_text が文字", '{"log_text": "true"}', "enforce", ("log_text",)),
    ("2つとも違う", '{"mode": 1, "log_text": 1}', "shadow", ("mode", "log_text")),
]


def self_test():
    """判定と、フックとしての動きを確かめる。一時フォルダの外には書かない。"""
    import subprocess
    import tempfile

    failures = []

    def check(name, ok, detail=""):
        print(("合格 " if ok else "不合格 ") + name + ("" if ok else "（%s）" % detail))
        if not ok:
            failures.append(name)

    for name, text, want in _CASES:
        got = [kind for _, kind in decide([text])]
        check("判定: " + name, got == ([want] if want else []), repr(got))
    odd = [ch for ch in SIMPLIFIED_ONLY if ch.encode("cp932", "ignore")]
    check("判定: 簡体字の表に日本語の字が無い", not odd, repr(odd))
    started = time.time()
    long_texts = ["[" * 200000, "[a](" * 50000, "“" * 200000, "「" * 200000]
    long_texts += ["C:\\" + "a b\\" * 50000 + " ", "C:\\ " * 50000, "\\" * 200000]
    long_texts += ["`" * 200000, "~~~\n" * 50001, "~~~" + "\n  " * 60000]
    for text in long_texts:
        sentences(text)
    took = time.time() - started
    check("速さ: 閉じない記号が続く長い文", took < 5, "%.1f 秒" % took)

    with tempfile.TemporaryDirectory(prefix="language-guard-") as root:
        env = dict(os.environ, CLAUDE_CONFIG_DIR=root)
        transcript = os.path.join(root, "t.jsonl")
        rows = []
        session = [0]

        def ask():
            """人の入力を1つ足す。"""
            rows.append({"type": "user", "message": {"content": "頼み"}})

        def start():
            """新しいセッションを始める。"""
            rows.clear()
            session[0] += 1
            ask()

        def say(text):
            item = {"type": "text", "text": text}
            rows.append({"type": "assistant", "message": {"content": [item]}})

        def call(event, last=None):
            with open(transcript, "w", encoding="utf-8") as handle_:
                handle_.writelines(json.dumps(row) + "\n" for row in rows)
            payload = {
                "hook_event_name": event,
                "session_id": "self-test-%d" % session[0],
                "transcript_path": transcript,
                "last_assistant_message": last,
            }
            done = subprocess.run(
                [sys.executable, os.path.abspath(__file__)],
                input=json.dumps(payload).encode(),
                stdout=subprocess.PIPE,
                env=env,
                timeout=60,
            )
            out = json.loads(done.stdout) if done.stdout else {}
            inner = out.get("hookSpecificOutput", {})
            return (
                out.get("decision")
                or inner.get("permissionDecision")
                or ("remind" if inner.get("additionalContext") else None)
            )

        start()
        say(_EN)
        check("動き: 英語の後のツールを断る", call("PreToolUse") == "deny")
        check("動き: 同じ文では二度断らない", call("PreToolUse") == "remind")
        start()
        say("Now check the second file carefully.")
        check("動き: 英語で終わる停止を差し戻す", call("Stop") == "block")
        say("Then check the third file carefully.")
        check("動き: 続けて2回目も差し戻す", call("Stop") == "block")
        say("Finally check the fourth file carefully.")
        check("動き: 続けて3回目は通す", call("Stop") is None)
        say("確かめました。")
        check("動き: 日本語で終わる停止は通す", call("Stop") is None)

        # 前のターンの英文は、まだ一度も見ていない（off にしていた間など）
        start()
        say(_EN)
        ask()
        got = [call("PreToolUse"), call("Stop", "確かめました。")]
        check("動き: 前のターンの英語では止めない", got == [None, None], repr(got))

        # 覚えておく数より多い英文が1ターンに出ても、同じ文で断り続けない
        start()
        for number in range(MAX_SEEN + 100):
            say("Now check the item number %d again." % number)
        events = ["PreToolUse", "PreToolUse", "Stop", "Stop", "PreToolUse"]
        got = [call(event) for event in events]
        want = ["deny", "remind", None, None, "remind"]
        check("動き: 英文が多くても二度断らない", got == want, repr(got))

        # 大きなツールの結果が挟まり、ツールの前では英文まで読めないときも忘れない
        start()
        for number in range(MAX_SEEN + 100):
            say("Now check the item number %d again." % number)
        got = [call("PreToolUse")]
        result = {"type": "tool_result", "content": "x" * (PRE_TOOL_TAIL + 1000)}
        rows.append({"type": "user", "message": {"content": [result]}})
        say("確かめました。")
        got += [call("PreToolUse"), call("Stop")]
        want = ["deny", "remind", None]
        check("動き: 短く読んだ後の停止でも二度断らない", got == want, repr(got))

        # 停止の差し戻しとツールの前の断りが交互でも、3回目は通す
        start()
        got = []
        for number in range(2):
            say("Now check the file number %d again." % number)
            got.append(call("Stop"))
            say("Then open the file number %d again." % number)
            got.append(call("PreToolUse"))
            say("%d 番を確かめました。" % number)
            got.append(call("PreToolUse"))
        want = ["block", "deny", "remind", None, "deny", "remind"]
        check("動き: 交互でも3回目は通す", got == want, repr(got))

        # 設定の書き間違いを知らせる
        saved = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = root
        try:
            for name, body, mode, words in _CONFIG_CASES:
                with open(config_path(), "w", encoding="utf-8") as handle_:
                    handle_.write(body)
                cfg, problem = load_config()
                ok = cfg == {"mode": mode, "log_text": False}
                ok = ok and all(word in problem for word in words)
                ok = ok and bool(problem) == bool(words)
                check("設定: " + name, ok, repr((cfg, problem)))
        finally:
            if saved is None:
                del os.environ["CLAUDE_CONFIG_DIR"]
            else:
                os.environ["CLAUDE_CONFIG_DIR"] = saved

    print("不合格 %d 件" % len(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    if sys.argv[1:]:
        # Windows の画面の文字コードで表せない字があっても落とさない
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(errors="replace")
        if sys.argv[1] == "--self-test":
            sys.exit(self_test())
        if sys.argv[1] == "--show-config":
            sys.exit(show_config())
        if sys.argv[1] == "--replay" and sys.argv[2:]:
            sys.exit(replay(sys.argv[2:]))
        print("使い方: --self-test ／ --show-config ／ --replay <会話記録.jsonl> ...")
        sys.exit(2)
    main()
