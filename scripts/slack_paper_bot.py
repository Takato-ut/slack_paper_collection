import datetime
import os
import json
import requests
import time
import xml.etree.ElementTree as ET

SLACK_BOT_TOKEN = os.environ["SLACK_BOT_TOKEN"]
SLACK_CHANNEL_ID = os.environ["SLACK_CHANNEL_ID"]

SLACK_POST_URL = "https://slack.com/api/chat.postMessage"
SLACK_HEADERS = {
    "Authorization": f"Bearer {SLACK_BOT_TOKEN}",
    "Content-Type": "application/json",
}
NOTION_API_KEY = os.environ["NOTION_API_KEY"]
NOTION_PARENT_PAGE_ID = os.environ["NOTION_PARENT_PAGE_ID"]

POSTED_FILE = "data/posted_papers.json"
NOTION_DB_ID_FILE = "data/notion_database_id.txt"

KEYWORDS_FILE = "data/keywords.json"
WATCH_PAPERS_FILE = "data/watch_papers.json"

SEMANTIC_SCHOLAR_API = "https://api.semanticscholar.org/graph/v1"


def load_keywords() -> list[str]:
    if not os.path.exists(KEYWORDS_FILE):
        raise FileNotFoundError(f"{KEYWORDS_FILE} が見つかりません。リポジトリに追加してください。")
    with open(KEYWORDS_FILE) as f:
        return json.load(f)


def load_watch_papers() -> list[dict]:
    if not os.path.exists(WATCH_PAPERS_FILE):
        return []
    with open(WATCH_PAPERS_FILE) as f:
        return json.load(f)

NOTION_HEADERS = {
    "Authorization": f"Bearer {NOTION_API_KEY}",
    "Content-Type": "application/json",
    "Notion-Version": "2022-06-28",
}


# ── 既投稿PMID管理 ──────────────────────────────────────────

def load_posted() -> set:
    if os.path.exists(POSTED_FILE):
        with open(POSTED_FILE) as f:
            return set(json.load(f))
    return set()


def save_posted(pmids: set) -> None:
    os.makedirs("data", exist_ok=True)
    with open(POSTED_FILE, "w") as f:
        json.dump(sorted(pmids), f, indent=2)


# ── Notionデータベース管理 ──────────────────────────────────

def load_notion_db_id() -> str | None:
    if os.path.exists(NOTION_DB_ID_FILE):
        with open(NOTION_DB_ID_FILE) as f:
            return f.read().strip() or None
    return None


def save_notion_db_id(db_id: str) -> None:
    os.makedirs("data", exist_ok=True)
    with open(NOTION_DB_ID_FILE, "w") as f:
        f.write(db_id)


def create_notion_database() -> str:
    payload = {
        "parent": {"type": "page_id", "page_id": NOTION_PARENT_PAGE_ID},
        "title": [{"type": "text", "text": {"content": "論文自動収集"}}],
        "properties": {
            "Title": {"title": {}},
            "Authors": {"rich_text": {}},
            "Journal": {"rich_text": {}},
            "Keywords": {"multi_select": {}},
            "Published": {"date": {}},
            "DOI": {"url": {}},
            "PubMed": {"url": {}},
        },
    }
    r = requests.post(
        "https://api.notion.com/v1/databases",
        headers=NOTION_HEADERS,
        json=payload,
        timeout=15,
    )
    r.raise_for_status()
    db_id = r.json()["id"]
    print(f"Notionデータベースを作成しました: {db_id}")
    return db_id


def get_or_create_notion_db() -> str:
    db_id = load_notion_db_id()
    if db_id:
        return db_id
    db_id = create_notion_database()
    save_notion_db_id(db_id)
    return db_id


# ── PubMed API ──────────────────────────────────────────────

def search_pubmed(query: str, days: int = 2, retmax: int = 20) -> list[str]:
    url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
    params = {
        "db": "pubmed",
        "term": query,
        "retmax": retmax,
        "retmode": "json",
        "sort": "date",
        "datetype": "pdat",
        "reldate": days,
    }
    r = requests.get(url, params=params, timeout=15)
    r.raise_for_status()
    return r.json()["esearchresult"]["idlist"]


def fetch_papers(pmids: list[str]) -> list[dict]:
    """efetch XML形式でメタデータ＋Abstractを一括取得する"""
    if not pmids:
        return []

    url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
    params = {"db": "pubmed", "id": ",".join(pmids), "retmode": "xml"}
    r = requests.get(url, params=params, timeout=30)
    r.raise_for_status()

    root = ET.fromstring(r.text)
    papers = []

    for article in root.findall(".//PubmedArticle"):
        # PMID
        pmid = article.findtext(".//PMID", "")

        # タイトル
        title_el = article.find(".//ArticleTitle")
        title = "".join(title_el.itertext()) if title_el is not None else "(タイトル不明)"

        # 著者（最大3名 + et al.）
        authors_list = []
        for author in article.findall(".//Author"):
            last = author.findtext("LastName", "")
            fore = author.findtext("ForeName", "")
            if last:
                authors_list.append(f"{last} {fore}".strip())
        authors = ", ".join(authors_list[:3])
        if len(authors_list) > 3:
            authors += " et al."

        # DOI
        doi = ""
        for id_el in article.findall("./PubmedData/ArticleIdList/ArticleId"):
            if id_el.get("IdType") == "doi":
                doi = id_el.text or ""

        # Abstract（構造化Abstract対応：BACKGROUND: 等のラベルも含める）
        # itertext() でサブ要素（<sup>, <i> 等）内のテキストも結合する
        abstract_parts = article.findall(".//AbstractText")
        abstract = " ".join(
            ((el.get("Label", "") + ": ") if el.get("Label") else "") + "".join(el.itertext())
            for el in abstract_parts
        ).strip()
        if not abstract:
            abstract = "(Abstract取得できませんでした)"

        # 出版日（YYYY-MM-DD形式に統一、取得できない場合は空文字）
        pub_date = ""
        year  = article.findtext(".//PubDate/Year", "")
        month = article.findtext(".//PubDate/Month", "")
        day   = article.findtext(".//PubDate/Day", "")
        if year:
            # 月が英語略称の場合（Jan, Feb...）を数字に変換
            month_map = {
                "Jan": "01", "Feb": "02", "Mar": "03", "Apr": "04",
                "May": "05", "Jun": "06", "Jul": "07", "Aug": "08",
                "Sep": "09", "Oct": "10", "Nov": "11", "Dec": "12",
            }
            month = month_map.get(month, month.zfill(2) if month.isdigit() else "01")
            day   = day.zfill(2) if day.isdigit() else "01"
            pub_date = f"{year}-{month}-{day}"

        # ジャーナル名
        journal = article.findtext(".//Journal/Title", "") or article.findtext(".//MedlineTA", "")

        papers.append({
            "pmid": pmid,
            "title": title,
            "authors": authors or "(著者不明)",
            "journal": journal,
            "doi": doi,
            "abstract": abstract,
            "pub_date": pub_date,
        })

    return papers


# ── 引用追跡 (Semantic Scholar) ─────────────────────────────

def get_with_retry(url: str, params: dict, retries: int = 5) -> requests.Response:
    """アクセス過多(429)とサーバーエラー(5xx)は、待ち時間を延ばしながら再試行する"""
    for attempt in range(retries):
        r = requests.get(url, params=params, timeout=30)
        if r.status_code != 429 and r.status_code < 500:
            break
        if attempt < retries - 1:
            time.sleep(5 * 2 ** attempt)
    r.raise_for_status()
    return r


def fetch_openalex_abstract(doi: str) -> str:
    """OpenAlexからAbstractを取得する（取れなければ空文字）"""
    try:
        r = get_with_retry(f"https://api.openalex.org/works/doi:{doi}", {}, retries=3)
        index = r.json().get("abstract_inverted_index") or {}
    except (requests.RequestException, ValueError):
        return ""
    # {単語: [出現位置, ...]} の形なので、位置順に並べ直す
    words = sorted((pos, word) for word, places in index.items() for pos in places)
    return " ".join(word for _, word in words)


def fetch_citing_papers(doi: str, days: int = 120) -> list[dict]:
    """指定DOIを引用していて、直近 days 日以内に出版された論文を返す"""
    if not doi:
        return []

    since = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    url = f"{SEMANTIC_SCHOLAR_API}/paper/DOI:{doi}/citations"
    fields = "title,authors,externalIds,publicationDate,journal,venue,abstract"

    recent = []
    offset = 0
    while offset is not None:
        data = get_with_retry(url, {"fields": fields, "offset": offset, "limit": 1000}).json()
        for item in data.get("data") or []:
            paper = item.get("citingPaper") or {}
            if (paper.get("publicationDate") or "") >= since and paper.get("title"):
                recent.append(paper)
        offset = data.get("next")

    # PubMed収録分はキーワード検索と同じ形式でPubMedから取得する
    pmids = [p["externalIds"]["PubMed"] for p in recent if (p.get("externalIds") or {}).get("PubMed")]
    papers = fetch_papers(pmids)
    found = {p["pmid"] for p in papers}

    # PubMedにない論文はSemantic Scholarの情報を使う
    for p in recent:
        ids = p.get("externalIds") or {}
        if ids.get("PubMed") in found or not ids.get("DOI"):
            continue
        names = [a.get("name", "") for a in p.get("authors") or []]
        authors = ", ".join(names[:3]) + (" et al." if len(names) > 3 else "")
        papers.append({
            "pmid": "",
            "title": p["title"],
            "authors": authors or "(著者不明)",
            "journal": (p.get("journal") or {}).get("name") or p.get("venue") or "",
            "doi": ids["DOI"],
            "abstract": p.get("abstract") or fetch_openalex_abstract(ids["DOI"]) or "(Abstract取得できませんでした)",
            "pub_date": p["publicationDate"],
        })

    return papers


# ── 通知・登録 ──────────────────────────────────────────────

def add_download_button(ts: str) -> None:
    """押すだけでPDFを依頼できるように、📥を最初から付けておく（失敗しても通知は続ける）"""
    try:
        r = requests.post(
            "https://slack.com/api/reactions.add",
            headers=SLACK_HEADERS,
            json={"channel": SLACK_CHANNEL_ID, "timestamp": ts, "name": "inbox_tray"},
            timeout=10,
        )
        r.raise_for_status()
        data = r.json()
        if not data.get("ok"):
            print(f"::warning::📥を付けられませんでした: {data.get('error')}")
    except requests.RequestException as e:
        print(f"::warning::📥を付けられませんでした: {e}")


def post_to_slack(paper: dict, cite_sources: list[str] | None = None) -> None:
    """メインメッセージを投稿し、Abstractをスレッドに投稿する"""
    pubmed_url = f"https://pubmed.ncbi.nlm.nih.gov/{paper['pmid']}/" if paper["pmid"] else ""
    doi_text = f"DOI: {paper['doi']}  |  " if paper["doi"] else ""
    link_text = f"<{pubmed_url}|PubMedで開く>" if pubmed_url else (f"https://doi.org/{paper['doi']}" if paper["doi"] else "")

    title_line = f"*<{pubmed_url}|{paper['title']}>*" if pubmed_url else f"*{paper['title']}*"
    # 古い引用元の名前は親メッセージに出さず、スレッドに書く
    cite_line = "\n📎 引用追跡で検出" if cite_sources else ""

    # ── メインメッセージ ──
    main_blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"{title_line}{cite_line}",
            },
        },
        {
            "type": "context",
            "elements": [
                {"type": "mrkdwn", "text": f"👤 {paper['authors']}"},
            ],
        },
        {
            "type": "context",
            "elements": [
                {"type": "mrkdwn", "text": f"{doi_text}{link_text}"},
            ],
        },
        {"type": "divider"},
    ]

    r = requests.post(
        SLACK_POST_URL,
        headers=SLACK_HEADERS,
        json={"channel": SLACK_CHANNEL_ID, "blocks": main_blocks},
        timeout=10,
    )
    r.raise_for_status()
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Slack API エラー: {data.get('error')}")

    add_download_button(data["ts"])

    # ── スレッドに引用元とAbstractを投稿 ──
    abstract = paper.get("abstract", "")
    if not abstract or abstract == "(Abstract取得できませんでした)":
        abstract = "取得できませんでした。リンク先で確認してください。"
    reply = f"*Abstract*\n{abstract}"
    if cite_sources:
        listed = "\n".join(f"• _{source}_" for source in cite_sources)
        reply = f"📎 この論文が引用している論文:\n{listed}\n\n{reply}"
    r = requests.post(
        SLACK_POST_URL,
        headers=SLACK_HEADERS,
        json={"channel": SLACK_CHANNEL_ID, "thread_ts": data["ts"], "text": reply},
        timeout=10,
    )
    r.raise_for_status()
    if not r.json().get("ok"):
        print(f"::warning::Abstractを投稿できませんでした: {r.json().get('error')}")


def add_to_notion(db_id: str, paper: dict, keywords: list[str]) -> None:
    pubmed_url = f"https://pubmed.ncbi.nlm.nih.gov/{paper['pmid']}/" if paper["pmid"] else None
    doi_url = f"https://doi.org/{paper['doi']}" if paper["doi"] else None

    abstract = paper.get("abstract", "")
    abstract_chunks = [abstract[i:i+2000] for i in range(0, len(abstract), 2000)] if abstract else []
    abstract_prop = abstract[:2000] if abstract else ""

    pub_date = paper.get("pub_date", "")

    payload = {
        "parent": {"database_id": db_id},
        "properties": {
            "Title": {
                "title": [{"text": {"content": paper["title"]}}]
            },
            "Authors": {
                "rich_text": [{"text": {"content": paper["authors"]}}]
            },
            "Journal": {
                "rich_text": [{"text": {"content": paper.get("journal", "")}}]
            },
            "Keywords": {
                "multi_select": [{"name": kw.replace(",", "")} for kw in keywords]
            },
            "Published": {"date": {"start": pub_date}} if pub_date else {"date": None},
            "DOI": {"url": doi_url},
            "PubMed": {"url": pubmed_url},
            "Abstract": {
                "rich_text": [{"text": {"content": abstract_prop}}]
            },
        },
        "children": [
            {
                "object": "block",
                "type": "heading_2",
                "heading_2": {
                    "rich_text": [{"type": "text", "text": {"content": "Abstract"}}]
                },
            },
            *[
                {
                    "object": "block",
                    "type": "paragraph",
                    "paragraph": {
                        "rich_text": [{"type": "text", "text": {"content": chunk}}]
                    },
                }
                for chunk in abstract_chunks
            ],
        ],
    }
    r = requests.post(
        "https://api.notion.com/v1/pages",
        headers=NOTION_HEADERS,
        json=payload,
        timeout=15,
    )
    r.raise_for_status()


# ── メイン ──────────────────────────────────────────────────

def main() -> None:
    posted = load_posted()
    notion_db_id = "34468fa947ec8172ac5ee77c83190d83"
    keywords = load_keywords()
    watch_papers = load_watch_papers()
    print(f"キーワード: {keywords}")

    # ── キーワード検索 ──
    # 月曜日は土日分をカバーするため3日、それ以外は2日
    days = 3 if datetime.datetime.utcnow().weekday() == 0 else 2

    pmid_to_keywords: dict[str, list[str]] = {}
    for keyword in keywords:
        print(f"検索中: {keyword}")
        pmids = search_pubmed(keyword, days=days)
        for pmid in pmids:
            pmid_to_keywords.setdefault(pmid, []).append(keyword)
        time.sleep(0.4)

    new_pmids = [p for p in pmid_to_keywords if p not in posted]
    print(f"キーワード新着: {len(new_pmids)} 件")

    # ── 引用追跡 ──
    citation_papers: list[dict] = []
    cite_sources: dict[str, list[str]] = {}  # 論文ごとの引用元（複数あればすべて残す）
    for wp in watch_papers:
        doi = wp.get("doi", "")
        label = wp.get("title", doi)
        print(f"引用追跡中: {label}")
        try:
            citing = fetch_citing_papers(doi, days=120)
        except (requests.RequestException, ET.ParseError) as e:
            # 1件の失敗で通知全体を止めず、Actionsの画面に警告を出す
            print(f"::warning::引用追跡に失敗しました: {label}: {e}")
            citing = []
        for paper in citing:
            pmid = paper["pmid"]
            # PubMed IDがある場合は重複チェック、ない場合はDOIで管理
            key = pmid if pmid else f"doi:{paper['doi']}"
            if key not in cite_sources and pmid not in new_pmids:
                if key in posted:
                    continue
                citation_papers.append(paper)
                posted.add(key)
            sources = cite_sources.setdefault(key, [])
            if label not in sources:
                sources.append(label)
        time.sleep(0.5)

    print(f"引用新着: {len(citation_papers)} 件")

    all_new = bool(new_pmids) or bool(citation_papers)
    if not all_new:
        print("通知対象の新着論文はありませんでした。")
        return

    total = len(new_pmids) + len(citation_papers)
    requests.post(
        SLACK_POST_URL,
        headers=SLACK_HEADERS,
        json={"channel": SLACK_CHANNEL_ID, "text": f"📚 *論文自動収集Bot* — 新着 {total} 件"},
        timeout=10,
    ).raise_for_status()
    time.sleep(0.5)

    # キーワードヒット論文
    if new_pmids:
        papers = fetch_papers(new_pmids)
        for paper in papers:
            sources = cite_sources.get(paper["pmid"], [])
            post_to_slack(paper, sources)
            time.sleep(0.5)
            kws = pmid_to_keywords.get(paper["pmid"], []) + [f"引用: {s}" for s in sources]
            add_to_notion(notion_db_id, paper, kws)
            time.sleep(0.5)
            posted.add(paper["pmid"])
            print(f"  完了: {paper['pmid']} / {paper['title'][:50]}")

    # 引用論文
    for paper in citation_papers:
        sources = cite_sources[paper["pmid"] or f"doi:{paper['doi']}"]
        post_to_slack(paper, sources)
        time.sleep(0.5)
        add_to_notion(notion_db_id, paper, [f"引用: {s}" for s in sources])
        time.sleep(0.5)
        print(f"  完了(引用): {paper['title'][:50]}")

    save_posted(posted)
    print(f"{total} 件を通知・登録し、記録を更新しました。")


if __name__ == "__main__":
    main()
