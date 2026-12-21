"""DOI / PMID からオープンアクセス版PDFを探して取得する"""
import os
import re
import unicodedata
import xml.etree.ElementTree as ET

import pymupdf
import requests

MAX_BYTES = 50 * 1024 * 1024
HEADERS = {"User-Agent": "slack-paper-bot/1.0 (open access PDF fetcher)"}


class LookupFailed(Exception):
    """検索先が一時的に使えず、OA版の有無を判断できない"""


def _get_json(url: str, params: dict) -> dict | None:
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=30)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError) as e:
        raise LookupFailed(f"{url}: {type(e).__name__}") from e


PMC_BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com"


def _europepmc_record(doi: str, pmid: str) -> dict:
    query = f"EXT_ID:{pmid} AND SRC:MED" if pmid else f'DOI:"{doi}"'
    data = _get_json(
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        {"query": query, "format": "json", "resultType": "core"},
    ) or {}
    hits = data.get("resultList", {}).get("result", [])
    return hits[0] if hits else {}


def _pmc(pmcid: str) -> list[str]:
    """NCBIが自動取得向けに公開しているPMCのOAデータから、最新版のPDFを探す"""
    if not pmcid:
        return []
    try:
        r = requests.get(PMC_BUCKET + "/", params={"list-type": "2", "prefix": f"{pmcid}."},
                         headers=HEADERS, timeout=30)
        r.raise_for_status()
        keys = [e.text for e in ET.fromstring(r.content).iter() if e.tag.endswith("}Key")]
    except (requests.RequestException, ET.ParseError) as e:
        raise LookupFailed(f"PMC: {type(e).__name__}") from e
    found = [(int(m.group(1)), k) for k in keys
             if (m := re.fullmatch(rf"{pmcid}\.(\d+)/{pmcid}\.\1\.pdf", k))]
    return [f"{PMC_BUCKET}/{max(found)[1]}"] if found else []


def _openalex(doi: str) -> list[str]:
    if not doi:
        return []
    work = _get_json(f"https://api.openalex.org/works/doi:{doi}", {}) or {}
    locations = [work.get("best_oa_location")] + (work.get("locations") or [])
    return [loc["pdf_url"] for loc in locations if loc and loc.get("is_oa") and loc.get("pdf_url")]


def _unpaywall(doi: str) -> list[str]:
    email = os.environ.get("UNPAYWALL_EMAIL")  # 未設定なら使わない
    if not (doi and email):
        return []
    data = _get_json(f"https://api.unpaywall.org/v2/{doi}", {"email": email}) or {}
    locations = [data.get("best_oa_location")] + (data.get("oa_locations") or [])
    return [loc["url_for_pdf"] for loc in locations if loc and loc.get("url_for_pdf")]


def download(url: str) -> bytes | None:
    """中身がPDFのときだけ返す（ログイン画面やエラーページは捨てる）"""
    try:
        with requests.get(url, headers=HEADERS, timeout=60, stream=True) as r:
            if r.status_code != 200:
                return None
            buf = bytearray()
            for chunk in r.iter_content(65536):
                buf.extend(chunk)
                if len(buf) > MAX_BYTES:
                    return None
    except requests.RequestException:
        return None
    return bytes(buf) if buf.startswith(b"%PDF-") else None


def _letters(text: str) -> str:
    # 数字を除くのは、プレプリントの行番号が題名の途中に入るため
    return "".join(c for c in unicodedata.normalize("NFKD", text).lower() if c.isalpha())


def matches_title(pdf: bytes, title: str) -> bool:
    """冒頭2ページに題名があるか。別の論文を添付しないための確認"""
    key = _letters(title)[:40]
    if not key:
        return False
    try:
        with pymupdf.open(stream=pdf, filetype="pdf") as doc:
            head = "".join(doc[i].get_text() for i in range(min(2, len(doc))))
    except Exception:
        return False
    return key in _letters(head)


def find_pdf(doi: str, pmid: str, title: str) -> tuple[bytes | None, str]:
    """(PDF, 取得元URL) を返す。題名が一致するOA版が取れなければ (None, "")"""
    tried, errors = set(), []

    record = {}
    try:
        record = _europepmc_record(doi, pmid)
    except LookupFailed as e:
        errors.append(str(e))
    # 過去の通知には参考文献のDOIが入っていることがあるので、PMIDから引いた値を優先する
    if pmid and record.get("doi"):
        doi = record["doi"]

    for source in (lambda: _pmc(record.get("pmcid", "")),
                   lambda: _openalex(doi),
                   lambda: _unpaywall(doi)):
        try:
            urls = source()
        except LookupFailed as e:
            errors.append(str(e))
            continue
        for url in urls:
            if url in tried or not url.startswith("https://"):
                continue
            tried.add(url)
            pdf = download(url)
            if pdf and matches_title(pdf, title):
                return pdf, url
    if errors:
        raise LookupFailed("; ".join(errors))
    return None, ""
