#!/usr/bin/env python3
"""自動檢查 ai-tool-library 名冊內各項目的上游更新。

讀取 README.md（收藏）與 參考名冊.md（參考）內的 GitHub 連結，
逐一查其上游倉庫的最新提交與最新版本，與 tools/update-state.json
所記的上次狀態比對；有新提交或新版本者，記入 更新名冊.md 頂部。
首次運行（無狀態檔）只建立基準，不記入任何條目。
"""
import json
import os
import re
import sys
import urllib.request
import urllib.error
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROSTER_FILES = ["README.md", "參考名冊.md"]
STATE_PATH = os.path.join(ROOT, "tools", "update-state.json")
LOG_PATH = os.path.join(ROOT, "更新名冊.md")
MARKER = "<!-- 以下由程式自動加入，最新在最上 -->"
API = "https://api.github.com"
TOKEN = os.environ.get("GITHUB_TOKEN", "")


def api_get(path):
    req = urllib.request.Request(API + path, headers={
        "User-Agent": "ai-tool-library-update-check",
        "Accept": "application/vnd.github+json",
        **({"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}),
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def collect_repos():
    repos = []
    seen = set()
    for name in ROSTER_FILES:
        p = os.path.join(ROOT, name)
        if not os.path.exists(p):
            continue
        text = open(p, encoding="utf-8").read()
        for m in re.finditer(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", text):
            key = f"{m.group(1)}/{m.group(2)}"
            if key.lower() not in seen:
                seen.add(key.lower())
                repos.append(key)
    return repos


def latest_state(full):
    commits = api_get(f"/repos/{full}/commits?per_page=1")
    sha = commits[0]["sha"] if commits else None
    cdate = commits[0]["commit"]["committer"]["date"][:10] if commits else None
    rel = api_get(f"/repos/{full}/releases/latest")
    tag = rel["tag_name"] if rel else None
    rdate = rel["published_at"][:10] if rel else None
    return {"sha": sha, "commit_date": cdate, "release": tag, "release_date": rdate}


def main():
    repos = collect_repos()
    print(f"名冊項目共 {len(repos)} 個")
    old = {}
    if os.path.exists(STATE_PATH):
        old = json.load(open(STATE_PATH, encoding="utf-8"))
    baseline = not old
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    new_state = {}
    entries = []
    for full in repos:
        try:
            cur = latest_state(full)
        except Exception as e:
            print(f"查不到 {full}：{e}（保留舊狀態）")
            if full in old:
                new_state[full] = old[full]
            continue
        new_state[full] = cur
        if baseline or full not in old:
            continue
        prev = old[full]
        changes = []
        if cur["release"] and cur["release"] != prev.get("release"):
            changes.append(f"新版本 {cur['release']}（{cur['release_date']}）")
        if cur["sha"] and cur["sha"] != prev.get("sha"):
            changes.append(f"新提交（最新提交日期 {cur['commit_date']}）")
        if changes:
            entries.append(f"- {today} | [{full}](https://github.com/{full}) | " + "；".join(changes))
            print(f"有更新：{full} — {'；'.join(changes)}")
    if entries and os.path.exists(LOG_PATH):
        text = open(LOG_PATH, encoding="utf-8").read()
        if MARKER in text:
            block = MARKER + "\n\n" + "\n".join(entries) + "\n"
            text = text.replace(MARKER, block, 1)
            open(LOG_PATH, "w", encoding="utf-8").write(text)
    json.dump(new_state, open(STATE_PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)
    print(f"完成：{'建立基準（首次）' if baseline else f'新更新 {len(entries)} 項'}")


if __name__ == "__main__":
    sys.exit(main())
