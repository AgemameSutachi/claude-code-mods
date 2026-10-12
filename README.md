# Claude Code mods: file-browser と session-memo

Windows 版の Claude Desktop（Code タブ）で使う、Claude Code の mod（plugin の中で動く hooks module）を2つ入れたマーケットプレイスです。
作った経緯と使ってみた感想は、ブログの記事に書きました: https://blog.sutachi.jp/posts/claude-code-mods-file-browser-session-memo/

| mod | 何をするか | 入口 |
| --- | --- | --- |
| **file-browser** | 作業ディレクトリのファイルを木の形でペインに出します。フォルダは押すと開閉し、文字のファイル（.md・.txt・.csv・.json・.py など）はプレビューのペインで中身を見られます。それ以外のファイルは既定のアプリで開きます。各行の `@` を押すと、入力欄に `@<相対パス>` が入ります（送信はしません）。 | `/files`・入力欄の上の帯の「ファイル一覧」 |
| **session-memo** | セッションごとにメモを1枚持てます。「メモを編集」を押すとメモ帳で開き、保存すると中身のある先頭の1行が入力欄の上の帯に出ます。`/memo <文>` と打てば、メモ帳を開かずに1行足せます。同じフォルダで前に使ったセッションのメモも開けます。 | `/memo`・帯の「メモを編集」 |

## 動く環境

- **Windows 版の Claude Desktop（Code タブ）を前提にしています。** 外部のアプリは `explorer.exe` と `notepad.exe` で開きます。
- mod を読み込める版の Claude Code が要ります（2.1.288 の型で書きました）。版は `claude --version` で確かめられます。これより古い版で動くかは確かめていません。
- 組織の設定で `allowManagedModsOnly` が有効だと、ここから入れた mod は読み込まれません。GitHub から入れた plugin は、利用者自身の mod として扱われるためです。

## 入れ方

```
/plugin marketplace add AgemameSutachi/claude-code-mods
/plugin install file-browser@sutachi-mods
/plugin install session-memo@sutachi-mods
```

入れたら、Claude Code を開き直してください。

## 消し方

```
/plugin uninstall file-browser@sutachi-mods
/plugin uninstall session-memo@sutachi-mods
/plugin marketplace remove sutachi-mods
```

session-memo のメモの実体（`~/.claude/session-memo/` の下の `.txt`）は、mod を消しても残ります。要らなければ、そのフォルダを手で消してください。

## 何をして、何をしないか

- 使うイベントは `session.start`（コマンドの登録）・`command.run`・`ui.render`（帯とペイン）だけです。道具の実行や許可に関わるイベントは使いません。
- **file-browser** はファイルを読むだけで、書き込みはしません。作業ディレクトリの外を指すもの（リンクの行き先を含む）は、開きも展開もしません（リンクの行そのものは一覧に出ます）。外部のアプリは、`explorer.exe` にパスを1つ渡す形でだけ起動します（シェルは通しません）。
- **session-memo** がファイルを書くのは、メモの置き場（`~/.claude/session-memo/<セッション id>.txt`）の下だけです。作業ディレクトリには書きません。外部のアプリは、`notepad.exe` にメモのパスを1つ渡す形でだけ起動します。

## 分かっている限界

- file-browser が1つのフォルダに出すのは 300 件まで、木全体では 600 行までです。プレビューで出すのは先頭の 90,000 字までです。
- 空白を含む名前のファイルは `@` 参照にできません（書き方を確かめていないため）。
- session-memo のメモ帳は、セッションを閉じると一緒に閉じることがあります。書いたら保存してください。
- session-memo は、環境変数 `USERPROFILE` も `HOME` も取れないとメモを置けません（帯に「家のフォルダが分からないのでメモを置けません」と出ます）。

## 謝辞

session-memo は、zenn で公開されている session-memo（yesodco さん・2026-10-06）の着想を借りました。コードは借りていません。

## ライセンス

MIT（[LICENSE](LICENSE)）
