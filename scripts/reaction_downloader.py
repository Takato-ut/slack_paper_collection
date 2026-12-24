"""📥 リアクションが付いた論文通知のスレッドに、OA版PDFを添付する

処理した通知にはBot自身がリアクションを付けるので、記録ファイルは不要。
  ✅ 添付した / ⚠️ OA版を取得できなかった（どちらも付いた通知は再処理しない）
"""
import html
import os
import re
import time

import requests

from oa_fetch import LookupFailed, find_pdf

SLACK_BOT_TOKEN = os.environ["SLACK_BOT_TOKEN"]
SLACK_CHANNEL_ID = os.environ["SLACK_CHANNEL_ID"]

TRIGGER = "inbox_tray"
DONE = "white_check_mark"
UNAVAILABLE = "warning"
LOOKBACK_DAYS = 90
MAX_PER_RUN = 10


def slack(method: str, **params) -> dict:
    for _ in range(3):
        r = requests.post(
            f"https://slack.com/api/{method}",
            headers={"Authorization": f"Bearer {SLACK_BOT_TOKEN}"},
            data=params,
            timeout=30,
        )
        if r.status_code != 429:
            break
        time.sleep(int(r.headers.get("Retry-After", 30)))
    r.raise_for_status()
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Slack API エラー ({method}): {data.get('error')}")
    return data


def pending_messages(bot_user_id: str) -> list[dict]:
    """誰かが📥を押していて、まだ処理していないBot自身の通知"""
    found, cursor = [], ""
    oldest = time.time() - LOOKBACK_DAYS * 86400
    while True:
        data = slack("conversations.history", channel=SLACK_CHANNEL_ID,
                     oldest=f"{oldest:.6f}", limit=200, cursor=cursor)
        for msg in data.get("messages", []):
            if msg.get("user") != bot_user_id:
                continue
            reactions = {r["name"]: r.get("users", []) for r in msg.get("reactions", [])}
            handled = any(bot_user_id in reactions.get(name, []) for name in (DONE, UNAVAILABLE))
            # Botが最初に付けた📥は数えない
            requested = any(user != bot_user_id for user in reactions.get(TRIGGER, []))
            if requested and not handled:
                found.append(msg)
        cursor = data.get("response_metadata", {}).get("next_cursor", "")
        if not cursor:
            return found


def paper_ids(msg: dict) -> tuple[str, str]:
    """通知本文から (DOI, PMID) を読み取る"""
    texts = []
    for block in msg.get("blocks", []):
        texts.append(block.get("text", {}).get("text", ""))
        texts += [e.get("text", "") for e in block.get("elements", []) if isinstance(e.get("text"), str)]
    body = html.unescape("\n".join(texts))
    pmid = re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)", body)
    doi = re.search(r"(?:DOI: |doi\.org/)<?(?:https?://(?:dx\.)?doi\.org/)?(10\.\d{4,9}/[^\s|>]+)", body)
    return (doi.group(1) if doi else ""), (pmid.group(1) if pmid else "")


def paper_title(msg: dict) -> str:
    """通知の1ブロック目 *<URL|題名>* から題名を取り出す"""
    blocks = msg.get("blocks") or [{}]
    line = blocks[0].get("text", {}).get("text", "").split("*\n")[0]
    line = re.sub(r"^\*(<[^|>]*\|)?", "", line)
    return html.unescape(re.sub(r">?\*?$", "", line))


def upload_pdf(pdf: bytes, filename: str, thread_ts: str) -> None:
    info = slack("files.getUploadURLExternal", filename=filename, length=len(pdf))
    requests.post(info["upload_url"], data=pdf, timeout=120).raise_for_status()
    slack("files.completeUploadExternal",
          files=f'[{{"id":"{info["file_id"]}","title":"{filename}"}}]',
          channel_id=SLACK_CHANNEL_ID, thread_ts=thread_ts)


def process(msg: dict) -> None:
    ts = msg["ts"]
    doi, pmid = paper_ids(msg)
    if not (doi or pmid):
        return
    pdf, source = find_pdf(doi, pmid, paper_title(msg))
    if pdf:
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", pmid or doi) 
        if re.search(r"//www\.(biorxiv|medrxiv|researchsquare)\.", source):
            name += "_preprint"  # 出版版ではないことをファイル名で示す
        name += ".pdf"
        upload_pdf(pdf, name, ts)
        slack("reactions.add", channel=SLACK_CHANNEL_ID, timestamp=ts, name=DONE)
        print(f"添付: {pmid or doi} ({source})")
    else:
        link = f"https://doi.org/{doi}" if doi else f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
        slack("chat.postMessage", channel=SLACK_CHANNEL_ID, thread_ts=ts,
              text=f"OA版のPDFを自動取得できませんでした。こちらから確認してください: {link}")
        slack("reactions.add", channel=SLACK_CHANNEL_ID, timestamp=ts, name=UNAVAILABLE)
        print(f"取得不可: {pmid or doi}")


def main() -> None:
    bot_user_id = slack("auth.test")["user_id"]
    messages = pending_messages(bot_user_id)
    print(f"対象: {len(messages)} 件")
    failed = 0
    for msg in messages[:MAX_PER_RUN]:
        try:
            process(msg)
        except (LookupFailed, requests.RequestException, RuntimeError) as e:
            # 印を付けないので次回もう一度試す
            failed += 1
            print(f"::warning::PDFの処理に失敗しました ({msg['ts']}): {e}")
    if failed and failed == len(messages[:MAX_PER_RUN]):
        raise SystemExit("すべての処理に失敗しました")


if __name__ == "__main__":
    main()
