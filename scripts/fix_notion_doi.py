"""NotionデータベースのDOIを、PubMedの正しい値に直す

以前のコードは参考文献のDOIを登録することがあった。PubMedのリンクからPMIDを読み、
論文本体のDOIを引き直す。--apply を付けなければ、一覧を出すだけで何も書き換えない。
"""
import os
import re
import sys
import time
import xml.etree.ElementTree as ET

import requests

EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"


def request(method: str, url: str, **kwargs) -> requests.Response:
    for attempt in range(5):
        r = requests.request(method, url, timeout=60, **kwargs)
        if r.status_code != 429 and r.status_code < 500:
            break
        time.sleep(float(r.headers.get("Retry-After", 2 ** attempt)))
    r.raise_for_status()
    return r


def notion(method: str, path: str, body: dict) -> dict:
    headers = {
        "Authorization": f"Bearer {os.environ['NOTION_API_KEY']}",
        "Notion-Version": "2022-06-28",
    }
    time.sleep(0.35)  # Notionの上限は毎秒3回程度
    return request(method, f"https://api.notion.com/v1/{path}", headers=headers, json=body).json()


def all_pages(database_id: str):
    body = {"page_size": 100}
    while True:
        data = notion("POST", f"databases/{database_id}/query", body)
        yield from data["results"]
        if not data.get("has_more"):
            return
        body["start_cursor"] = data["next_cursor"]


def read_page(page: dict) -> tuple[str, str, str]:
    """(PMID, 今のDOI, DOI欄の型) を返す"""
    props = page["properties"]
    link = (props.get("PubMed") or props.get("URL") or {}).get("url") or ""
    pmid = re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)", link)
    doi_prop = props["DOI"]
    if doi_prop["type"] == "url":
        current = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi_prop["url"] or "")
    else:
        current = "".join(t["plain_text"] for t in doi_prop["rich_text"])
    return (pmid.group(1) if pmid else ""), current.strip(), doi_prop["type"]


def doi_value(doi: str, kind: str) -> dict:
    if kind == "url":
        return {"url": f"https://doi.org/{doi}" if doi else None}
    return {"rich_text": [{"type": "text", "text": {"content": doi}}] if doi else []}


def correct_dois(pmids: list[str]) -> dict[str, str]:
    """{PMID: 論文本体のDOI}。DOIがない論文は空文字、PubMedから取れなければ含めない"""
    result = {}
    for i in range(0, len(pmids), 100):
        r = request("POST", EFETCH, data={"db": "pubmed", "id": ",".join(pmids[i:i + 100]), "retmode": "xml"})
        for article in ET.fromstring(r.content).findall("PubmedArticle"):
            pmid = article.findtext("./MedlineCitation/PMID", "")
            doi = (article.findtext("./PubmedData/ArticleIdList/ArticleId[@IdType='doi']")
                   or article.findtext("./MedlineCitation/Article/ELocationID[@EIdType='doi']") or "")
            result[pmid] = doi.strip()
        time.sleep(0.5)
    return result


def main(apply: bool) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    rows = [(page, *read_page(page)) for page in all_pages(os.environ["NOTION_DATABASE_ID"])]
    dois = correct_dois(sorted({pmid for _, pmid, _, _ in rows if pmid}))

    changes = [(page, pmid, current, dois[pmid], kind)
               for page, pmid, current, kind in rows
               if pmid in dois and current.lower() != dois[pmid].lower()]
    skipped = sum(pmid not in dois for _, pmid, _, _ in rows)

    print(f"全 {len(rows)} 件 / 修正が必要 {len(changes)} 件 / 確認できない {skipped} 件")
    for _, pmid, current, correct, _ in changes:
        print(f"PMID {pmid}: {current or '(空)'} -> {correct or '(空)'}")

    if not apply:
        print("一覧の表示だけで、何も書き換えていません。")
        return
    for page, _, _, correct, kind in changes:
        notion("PATCH", f"pages/{page['id']}", {"properties": {"DOI": doi_value(correct, kind)}})
    print(f"{len(changes)} 件を書き換えました。")


if __name__ == "__main__":
    main(apply="--apply" in sys.argv[1:])
