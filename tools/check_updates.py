#!/usr/bin/env python3
"""自動檢查 ai-tool-library 全倉庫覆蓋範圍內各項目的上游更新。

覆蓋範圍（全倉庫）：
  1. 倉庫內全部 Markdown 檔案（更新名冊.md 本身除外）出現的 GitHub 連結；
  2. tools/extra-repos.txt 逐行所列的 owner/repo（名冊以外須監察的項目，
     例如已安裝但未入名冊的 skill 上游、用戶自家公開倉庫）。

逐一查各項目上游倉庫的最新提交與最新版本，與 tools/update-state.json
所記的上次狀態比對；有新提交或新版本者，記入 更新名冊.md 頂部。
首次見到的項目（不在舊狀態檔內）只建立基準，不記入任何條目。

檢查失敗的項目（倉庫不存在、改名、無權限或 API 出錯）會保留舊狀態；
失敗集合有變化時才在更新名冊記一筆，避免每日重複洗版。
全部項目都查不到時，以非零狀態退出，令工作流顯示失敗。
"""
import json
import os
import re
import sys
import urllib.request
import urllib.error
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_NAME = "更新名冊.md"
STATE_PATH = os.path.join(ROOT, "tools", "update-state.json")
EXTRA_PATH = os.path.join(ROOT, "tools", "extra-repos.txt")
FAILURES_PATH = os.path.join(ROOT, "tools", "last-failures.json")
LOG_PATH = os.path.join(ROOT, LOG_NAME)
MARKER = "<!-- 以下由程式自動加入，最新在最上 -->"
API = "https://api.github.com"
TOKEN = os.environ.get("GITHUB_TOKEN")
LINK_RE = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)")
REPO_RE = re.compile(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$")
SUBJECT_LIMIT = 60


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
    repos = {}
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in filenames:
            if not name.endswith(".md") or name == LOG_NAME:
                continue
            p = os.path.join(dirpath, name)
            try:
                text = open(p, encoding="utf-8").read()
            except OSError:
                continue
            for m in LINK_RE.finditer(text):
                key = f"{m.group(1)}/{m.group(2)}"
                repos.setdefault(key.lower(), key)
    if os.path.exists(EXTRA_PATH):
        for line in open(EXTRA_PATH, encoding="utf-8"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            m = REPO_RE.match(line)
            if not m:
                print(f"extra-repos.txt 有無效行，已略過：{line}")
                continue
            key = f"{m.group(1)}/{m.group(2)}"
            repos.setdefault(key.lower(), key)
    return sorted(repos.values(), key=str.lower)


def latest_state(full):
    commits = api_get(f"/repos/{full}/commits?per_page=1")
    if commits is None:
        return None
    sha = commits[0]["sha"] if commits else None
    cdate = commits[0]["commit"]["committer"]["date"][:10] if commits else None
    subject = ""
    if commits:
        subject = (commits[0]["commit"].get("message") or "").splitlines()[0].strip()
        subject = subject.replace("|", "/")
        if len(subject) > SUBJECT_LIMIT:
            subject = subject[:SUBJECT_LIMIT] + "…"
    rel = api_get(f"/repos/{full}/releases/latest")
    tag = rel["tag_name"] if rel else None
    rdate = rel["published_at"][:10] if rel else None
    return {"sha": sha, "commit_date": cdate, "subject": subject,
            "release": tag, "release_date": rdate}


def load_json(path):
    if os.path.exists(path):
        try:
            return json.load(open(path, encoding="utf-8"))
        except (OSError, ValueError):
            return None
    return None


def save_json(path, data):
    json.dump(data, open(path, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1, sort_keys=True)


def main():
    repos = collect_repos()
    print(f"監察項目共 {len(repos)} 個")
    old = load_json(STATE_PATH) or {}
    baseline = not old
    last_failures = load_json(FAILURES_PATH) or []
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    new_state = {}
    entries = []
    failed = []
    checked = 0
    for full in repos:
        try:
            cur = latest_state(full)
        except Exception as e:
            print(f"查不到 {full}：{e}（保留舊狀態）")
            cur = None
        if cur is None:
            failed.append(full)
            if full in old:
                new_state[full] = old[full]
            continue
        checked += 1
        new_state[full] = cur
        if baseline or full not in old:
            continue
        prev = old[full]
        changes = []
        if cur["release"] and cur["release"] != prev.get("release"):
            changes.append(f"新版本 {cur['release']}（{cur['release_date']}）")
        if cur["sha"] and cur["sha"] != prev.get("sha"):
            detail = f"新提交（最新提交日期 {cur['commit_date']}"
            if cur.get("subject"):
                detail += f"；最新提交：{cur['subject']}"
            detail += "）"
            changes.append(detail)
        if changes:
            entries.append(f"- {today} | [{full}](https://github.com/{full}) | " + "；".join(changes))
            print(f"有更新：{full} — {'；'.join(changes)}")
    notes = []
    failed_sorted = sorted(failed, key=str.lower)
    if failed_sorted != sorted(last_failures, key=str.lower):
        if failed_sorted:
            notes.append(f"- {today} | 檢查失敗（已保留舊狀態，下次再試）：{', '.join(failed_sorted)}")
            print(f"檢查失敗：{', '.join(failed_sorted)}")
        elif last_failures:
            notes.append(f"- {today} | 先前檢查失敗的項目已恢復正常。")
            print("先前檢查失敗的項目已恢復正常。")
    if (entries or notes) and os.path.exists(LOG_PATH):
        text = open(LOG_PATH, encoding="utf-8").read()
        if MARKER in text:
            block = MARKER + "\n\n" + "\n".join(entries + notes)
            text = text.replace(MARKER, block, 1)
            open(LOG_PATH, "w", encoding="utf-8").write(text)
    save_json(STATE_PATH, new_state)
    save_json(FAILURES_PATH, failed_sorted)
    print(f"完成：{'建立基準（首次）' if baseline else f'新更新 {len(entries)} 項，檢查失敗 {len(failed)} 項'}")
    if checked == 0:
        print("全部項目都查不到，退出狀態 1。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
