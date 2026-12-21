# 論文自動収集Bot / Automated Paper Collection Bot

---

## 日本語

### 概要

PubMedのキーワード検索と指定論文の引用追跡を組み合わせ、新着論文をSlackに通知しNotionに自動登録するBotです。月・水・金の朝（8:35 JST 予定。GitHub側の都合で数時間遅れることがあります）に自動実行されます。📥リアクションを付けた論文は、オープンアクセス版のPDFをスレッドに添付します。

---

### ファイル構成

```
.
├── scripts/
│   ├── slack_paper_bot.py       # 論文の収集と通知
│   ├── reaction_downloader.py   # 📥の付いた通知にPDFを添付
│   ├── oa_fetch.py              # OA版PDFの検索と取得
│   └── fix_notion_doi.py        # NotionのDOI修正（手動）
├── data/
│   ├── keywords.json            # 検索キーワード一覧
│   ├── watch_papers.json        # 引用追跡対象の論文一覧
│   ├── posted_papers.json       # 投稿済みPMID記録（自動更新）
│   └── notion_database_id.txt   # NotionデータベースID（自動生成）
└── .github/
    └── workflows/
        ├── slack_paper_bot.yml  # 収集と通知
        ├── oa_download.yml      # PDF添付
        └── fix_notion_doi.yml   # DOI修正
```

---

### キーワードの追加・変更

`data/keywords.json` を編集してください。

```json
[
  "OsHRZ",
  "iron homeostasis rice",
  "追加したいキーワード"
]
```

- PubMedの検索構文（`AND`, `OR` など）が使えます
- 例: `"iron deficiency AND Arabidopsis"`
- キーワードを削除する場合は該当行を取り除くだけです
- **カンマの付け忘れに注意してください**（最後の要素にはカンマ不要）

---

### 引用追跡論文の追加・変更

`data/watch_papers.json` を編集してください。

```json
[
  {
    "title": "Kobayashi et al. 2013 Nat. Commun.",
    "doi": "10.1038/ncomms3792"
  },
  {
    "title": "追加したい論文の識別名",
    "doi": "10.xxxx/xxxx"
  }
]
```

- `title` は通知・Notionに表示される識別名です。自由に設定できます
- `doi` はDOI（`https://doi.org/` 以降の部分）を入力してください
- 論文のDOIはPubMedのページまたはジャーナルのサイトで確認できます

---

### PDFの自動添付（📥）

Botは通知に 📥（`:inbox_tray:`）を最初から付けています。通知の親メッセージの📥を押すと、次の確認のときに処理されます（Botの📥だけの通知は処理しません）。

| Botの反応 | 意味 |
|---|---|
| ✅ とPDF | 添付できた |
| ⚠️ と返信 | OA版を取得できなかった。返信のリンクから確認する（Botの⚠️を外すと再試行） |

- 対象は過去90日の通知です。1回の実行で10件まで処理します。
- 取得元はPMCのOAデータとOpenAlexです（`UNPAYWALL_EMAIL` を登録するとUnpaywallも使います）。出版社が自動アクセスを拒むものは取得できません。
- 題名がPDFの冒頭と一致しないものは添付しません。プレプリント版はファイル名に `_preprint` が付きます。
- Slack Appの Bot Token Scopes: `chat:write`, `files:write`, `reactions:read`, `reactions:write`, `channels:history`（非公開チャンネルは `groups:history`）。変更後は再インストールが必要です。
- 定期実行（30分ごと。遅れることがあります）は、リポジトリ変数 `OA_DOWNLOAD_ENABLED` が `true` のときだけ動きます。止めるには `false` にします。
- すぐ実行するには、Actionsの `OA PDF Downloader` →「Run workflow」を使います。

---

### DOIの修正

以前の版は参考文献のDOIを登録することがありました。Actionsの `Fix Notion DOI` でNotionのDOIを直せます。`apply` をオフで実行して一覧を確認してから、オンで実行します。Slackに投稿済みのメッセージは直りません。ログは公開されます。

---

### GitHub Secretsの設定

| Secret名 | 内容 |
|---|---|
| `SLACK_BOT_TOKEN` | Slack Bot User OAuth Token（`xoxb-`で始まる） |
| `SLACK_CHANNEL_ID` | 投稿先チャンネルID（`C`で始まる） |
| `NOTION_API_KEY` | Notion Integration Token |
| `NOTION_PARENT_PAGE_ID` | データベースを作成する親ページのID |

---

### 手動実行

GitHubリポジトリの「Actions」タブ →「Slack Paper Bot」→「Run workflow」から手動実行できます。

---

### 実行スケジュールの変更

`.github/workflows/slack_paper_bot.yml` の `cron` を編集してください。

```yaml
- cron: '35 23 * * 0,2,4'  # 月・水・金 8:35 JST（月曜は土日分も収集）
```

---

### 検索期間の変更

`scripts/slack_paper_bot.py` の `search_pubmed()` 呼び出し部分の `days` を変更してください。

```python
pmids = search_pubmed(keyword, days=2)  # 直近2日（デフォルト）
```

---

&nbsp;

---

## English

### Overview

This bot automatically collects new papers via PubMed keyword search and citation tracking of specified papers. Results are posted to Slack and registered in Notion. It runs on Monday, Wednesday and Friday mornings (scheduled for 8:35 JST; GitHub may delay it by a few hours). When you add an 📥 reaction to a notification, the open access PDF is attached to its thread.

---

### File Structure

```
.
├── scripts/
│   ├── slack_paper_bot.py       # Collects and posts papers
│   ├── reaction_downloader.py   # Attaches PDFs to 📥 notifications
│   ├── oa_fetch.py              # Finds and downloads OA PDFs
│   └── fix_notion_doi.py        # Fixes DOIs in Notion (manual)
├── data/
│   ├── keywords.json            # Search keyword list
│   ├── watch_papers.json        # Papers to track citations for
│   ├── posted_papers.json       # Record of posted PMIDs (auto-updated)
│   └── notion_database_id.txt   # Notion database ID (auto-generated)
└── .github/
    └── workflows/
        ├── slack_paper_bot.yml  # Collection and posting
        ├── oa_download.yml      # PDF attachment
        └── fix_notion_doi.yml   # DOI fix
```

---

### Adding or Changing Keywords

Edit `data/keywords.json`.

```json
[
  "OsHRZ",
  "iron homeostasis rice",
  "your new keyword here"
]
```

- PubMed search syntax is supported (`AND`, `OR`, etc.)
- Example: `"iron deficiency AND Arabidopsis"`
- To remove a keyword, simply delete the corresponding line
- **Make sure commas are placed correctly** (no comma after the last item)

---

### Adding or Changing Citation-Tracked Papers

Edit `data/watch_papers.json`.

```json
[
  {
    "title": "Kobayashi et al. 2013 Nat. Commun.",
    "doi": "10.1038/ncomms3792"
  },
  {
    "title": "Label for the paper you want to add",
    "doi": "10.xxxx/xxxx"
  }
]
```

- `title` is a display label shown in Slack notifications and Notion. You can set it freely.
- `doi` should be the DOI string only (the part after `https://doi.org/`)
- The DOI can be found on the paper's PubMed page or the journal website

---

### PDF attachment (📥)

The bot adds 📥 (`:inbox_tray:`) to each notification. Click it on a notification (the parent message) and it is handled at the next check; the bot's own 📥 alone does nothing.

| Bot response | Meaning |
|---|---|
| ✅ and a PDF | Attached |
| ⚠️ and a reply | No OA copy could be fetched; use the link (remove the bot's ⚠️ to retry) |

- Covers notifications from the last 90 days, up to 10 per run.
- Sources are the PMC open data and OpenAlex (plus Unpaywall if `UNPAYWALL_EMAIL` is set). Publishers that block automated access cannot be fetched.
- A PDF whose first pages do not contain the title is not attached. Preprints have `_preprint` in the file name.
- Bot Token Scopes: `chat:write`, `files:write`, `reactions:read`, `reactions:write`, `channels:history` (`groups:history` for private channels). Reinstall the app after changing them.
- The schedule (every 30 minutes, possibly delayed) runs only while the repository variable `OA_DOWNLOAD_ENABLED` is `true`; set it to `false` to stop.
- To run it now: Actions →「OA PDF Downloader」→「Run workflow」.

---

### Fixing DOIs

Earlier versions could register a DOI taken from the reference list. The `Fix Notion DOI` workflow corrects Notion: run it with `apply` off, check the list, then run it with `apply` on. Messages already posted to Slack are not changed. The log is public.

---

### GitHub Secrets

| Secret | Description |
|---|---|
| `SLACK_BOT_TOKEN` | Slack Bot User OAuth Token (starts with `xoxb-`) |
| `SLACK_CHANNEL_ID` | Target channel ID (starts with `C`) |
| `NOTION_API_KEY` | Notion Integration Token |
| `NOTION_PARENT_PAGE_ID` | ID of the Notion parent page where the database will be created |

---

### Manual Execution

Go to the「Actions」tab in your GitHub repository →「Slack Paper Bot」→「Run workflow」.

---

### Changing the Schedule

Edit the `cron` expression in `.github/workflows/slack_paper_bot.yml`.

```yaml
- cron: '35 23 * * 0,2,4'  # Mon/Wed/Fri at 8:35 JST (Monday covers the weekend)
```

---

### Changing the Search Window

Edit the `days` argument in the `search_pubmed()` call in `scripts/slack_paper_bot.py`.

```python
pmids = search_pubmed(keyword, days=2)  # Last 2 days (default)
```
