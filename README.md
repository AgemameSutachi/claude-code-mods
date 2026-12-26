# Claude Code の mod・スキル・フック（sutachi-mods）

Claude Code の mod・スキル・フックを、plugin としてまとめて置いているマーケットプレイスです。
どれも個別に入れられます。

| 名前 | 種類 | 動く環境 | 何をするか |
| --- | --- | --- | --- |
| [file-browser](#mod-file-browser-と-session-memo) | mod | Windows の Claude Desktop | 作業ディレクトリのファイルをペインに一覧する |
| [session-memo](#mod-file-browser-と-session-memo) | mod | Windows の Claude Desktop | セッションごとのメモを1枚持つ |
| [readable-docs](#スキル-readable-docs) | スキル | どこでも | 人が読む資料を読みやすく書く決まりと、読みやすさを数えるスクリプト |
| [language-guard](#フック-language-guard) | フック | Claude Code 2.1.295 以降と Python 3.8 以降。Windows では Git Bash も（確かめたのは Linux だけ） | 英語や中国語で出た返答を見つけて、日本語で書き直させる |

入れるときは、最初にマーケットプレイスを1回足してから、使いたいものを入れます。

```
/plugin marketplace add AgemameSutachi/claude-code-mods
/plugin install <名前>@sutachi-mods
```

## mod: file-browser と session-memo

Windows 版の Claude Desktop（Code タブ）で使う、Claude Code の mod（plugin の中で動く hooks module）です。
作った経緯と使ってみた感想は、ブログの記事に書きました: https://blog.sutachi.jp/posts/claude-code-mods-file-browser-session-memo/

| mod | 何をするか | 入口 |
| --- | --- | --- |
| **file-browser** | 作業ディレクトリのファイルを木の形でペインに出します。フォルダは押すと開閉し、文字のファイル（.md・.txt・.csv・.json・.py など）はプレビューのペインで中身を見られます。それ以外のファイルは既定のアプリで開きます。各行の `@` を押すと、入力欄に `@<相対パス>` が入ります（送信はしません）。 | `/files`・入力欄の上の帯の「ファイル一覧」 |
| **session-memo** | セッションごとにメモを1枚持てます。「メモを編集」を押すとメモ帳で開き、保存すると中身のある先頭の1行が入力欄の上の帯に出ます。`/memo <文>` と打てば、メモ帳を開かずに1行足せます。同じフォルダで前に使ったセッションのメモも開けます。 | `/memo`・帯の「メモを編集」 |

### 動く環境

- **Windows 版の Claude Desktop（Code タブ）を前提にしています。** 外部のアプリは `explorer.exe` と `notepad.exe` で開きます。
- mod を読み込める版の Claude Code が要ります（2.1.288 の型で書きました）。版は `claude --version` で確かめられます。これより古い版で動くかは確かめていません。
- 組織の設定で `allowManagedModsOnly` が有効だと、ここから入れた mod は読み込まれません。GitHub から入れた plugin は、利用者自身の mod として扱われるためです。

### 入れ方

```
/plugin marketplace add AgemameSutachi/claude-code-mods
/plugin install file-browser@sutachi-mods
/plugin install session-memo@sutachi-mods
```

入れたら、Claude Code を開き直してください。

### 消し方

```
/plugin uninstall file-browser@sutachi-mods
/plugin uninstall session-memo@sutachi-mods
/plugin marketplace remove sutachi-mods
```

session-memo のメモの実体（`~/.claude/session-memo/` の下の `.txt`）は、mod を消しても残ります。要らなければ、そのフォルダを手で消してください。

### 何をして、何をしないか

- 使うイベントは `session.start`（コマンドの登録）・`command.run`・`ui.render`（帯とペイン）だけです。道具の実行や許可に関わるイベントは使いません。
- **file-browser** はファイルを読むだけで、書き込みはしません。作業ディレクトリの外を指すもの（リンクの行き先を含む）は、開きも展開もしません（リンクの行そのものは一覧に出ます）。外部のアプリは、`explorer.exe` にパスを1つ渡す形でだけ起動します（シェルは通しません）。
- **session-memo** がファイルを書くのは、メモの置き場（`~/.claude/session-memo/<セッション id>.txt`）の下だけです。作業ディレクトリには書きません。外部のアプリは、`notepad.exe` にメモのパスを1つ渡す形でだけ起動します。

### 分かっている限界

- file-browser が1つのフォルダに出すのは 300 件まで、木全体では 600 行までです。プレビューで出すのは先頭の 90,000 字までです。
- 空白を含む名前のファイルは `@` 参照にできません（書き方を確かめていないため）。
- session-memo のメモ帳は、セッションを閉じると一緒に閉じることがあります。書いたら保存してください。
- session-memo は、環境変数 `USERPROFILE` も `HOME` も取れないとメモを置けません（帯に「家のフォルダが分からないのでメモを置けません」と出ます）。

### 謝辞

session-memo は、zenn で公開されている session-memo（yesodco さん・2026-10-06）の着想を借りました。コードは借りていません。

## スキル: readable-docs

AI が書いた資料の「見づらい」「情報量が多すぎる」「AI っぽい言い回し」を防ぐためのスキルです。
報告書・説明ページ・README・Web ページなど、人が読むものを書くときと直すときに Claude が読みます。チャットの返答は対象外です。

| ファイル | 中身 |
| --- | --- |
| `SKILL.md` | 書き方の決まり。書く前に決める4つ・並べる順番と資料の種類ごとの型・量・言葉・文・書式・書いた後の手順 |
| `check_readability.py` | 資料（.md・.html・.txt）の読みやすさを数えるスクリプト。字数・長い文・段落・冒頭の字数・図と表・言い換え語など12種類 |
| `checklist.md` | 評価役（レビューする AI）に1つずつ当てさせる38項目。各項目に、元になった読み手の不満の原文を添えた |
| `examples.md` | 直す前と直した後を並べた例の記録 |
| `background.md` | 決まりの根拠。読み手の不満・よく読まれる記事と比べた数字・既存の文章の指針と研究 |

### 入れ方

```
/plugin marketplace add AgemameSutachi/claude-code-mods
/plugin install readable-docs@sutachi-mods
```

入れたら、Claude Code を開き直してください。資料を作る依頼（「報告書にまとめて」「説明ページを作って」など）で、Claude がスキルを読みます。

### スクリプトを単独で使う

plugin として入れただけなら、スクリプトは Claude がスキルの手順の中で実行します。自分で実行する必要はありません。
自分で使うときは、このリポジトリを clone し、リポジトリの根で次のように実行します。標準ライブラリだけで動きます（Python 3.11 で確かめました）。

```
python plugins/readable-docs/skills/readable-docs/check_readability.py <資料のファイル>
```

結果は「要直し」と「参考」に分かれて出ます。ブログの記事のような長い読み物は、`--max-chars 8000` を付けて数えます。
テストも、リポジトリの根で `python -m pytest plugins/readable-docs/tests` と実行します（pytest が要ります・116件）。

### 決まりの元

決まりの多くは、公用文作成の考え方（文化審議会）・やさしい日本語のガイドライン・米英の平易な言葉の指針・Google と Microsoft の文章の決まりなど、18の方式に共通するものです。
段落・冒頭・図表の目安は、作者のブログ（blog.sutachi.jp）で、よく読まれる記事30本と AI が書いた記事72本を測って比べた数字から取りました。詳しくは `background.md` にあります。

## フック: language-guard

Claude Code に「日本語で答えて」と頼んでも、返答が英語や中国語で出ることがあります。language-guard は、最後の返答に日本語でない文があれば、Claude に日本語で書き直させるフックです。フックは、決まった時点で Claude Code が動かすスクリプトです。

Claude が止まる直前に見つけて、停止を差し戻します。ツール呼び出しの合間の文は、既定では書き直させず、念押しだけを送ります（設定で対象に入れられます）。一度画面に出た文は消えず、書き直した返答がその後に続けて出ます。
英語の下書きを頼んだときも、コードブロックや引用に入っていなければ止めます。

### 入れ方

前に公開した language-hook を入れている人は、先に古い方を消してください（[消し方](plugins/language-guard/README.md#前の版の-language-hook-を入れている場合)）。両方が入っていると、同じ文で二重に書き直させることがあります。
Windows では Git Bash（Git for Windows に入っています）も要ります。

```
/plugin marketplace add AgemameSutachi/claude-code-mods
/plugin install language-guard@sutachi-mods
```

入れたら、Claude Code を開き直してください。

設定・記録に残るもの・消し方・分かっている限界は、[language-guard の説明](plugins/language-guard/README.md)にあります。動作を確かめたのは、Linux でフックを直接動かしたときだけです。

## ライセンス

MIT（[LICENSE](LICENSE)）
