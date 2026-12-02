#!/usr/bin/env python3
"""中英文配對守門腳本。

雙語網站最容易出的錯不是翻錯，是只改了一邊。這支腳本在推上線之前檢查：
  1. 每個中文頁都有對應的英文頁，檔案真的存在
  2. 兩邊的導覽列都有語言切換，而且指到正確的對應頁
  3. 兩邊的 hreflang 三件組都在，網址正確
  4. 英文頁的相對路徑都有 ../（en/ 在子目錄，少一個 ../ 就全部 404）
  5. 中文頁改過之後，英文頁也跟著改過（用 git 最後一次 commit 時間比對）

用法：
    python3 check-lang-pairs.py            # 檢查 site/，有問題就 exit 1
    python3 check-lang-pairs.py .          # 檢查指定目錄（CI 在上線倉庫根目錄用）
    python3 check-lang-pairs.py --no-stale # 只檢查結構，不管新舊
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
# 預設檢查 site/（開發中的原始檔）。帶一個路徑參數就檢查那個目錄，
# 讓同一支腳本也能在 gh-pages 上線倉庫的 CI 裡檢查實際服務的檔案。
_args = [a for a in sys.argv[1:] if not a.startswith("--")]
SITE = os.path.abspath(_args[0]) if _args else os.path.join(ROOT, "site")
REL = os.path.relpath(SITE, ROOT)
BASE = "https://www.40-company.com"

# 中文頁 -> 英文頁。news.html 與 news/ 底下的文章刻意不做英文版
# （2026-12-02 決定：文章先只有中文，要做再加進這張表）。
PAIRS = {
    "index.html": "en/index.html",
    "about.html": "en/about.html",
    "services.html": "en/services.html",
    "cases.html": "en/cases.html",
    "contact.html": "en/contact.html",
}
NO_EN = ["news.html", "privacy.html", "data-deletion.html"]

# 結構一樣要檢查，但不比新舊：index.html 每次上架文章都會被 publish-article.py
# 改到（最新資訊區塊），而英文首頁沒有那個區塊，只有一行連到中文 news.html，
# 所以「中文比英文新」在首頁是正常的，不是漏改。
STALE_EXEMPT = {"index.html"}

errors = []
warnings = []


def read(rel):
    with open(os.path.join(SITE, rel), encoding="utf-8") as f:
        return f.read()


def git_ts(rel):
    """該檔案最後一次 commit 的時間（epoch 秒）。

    專案根目錄（Claude_40company-design）本身不是 git repo，只有 gh-pages 是，
    所以在開發端跑的時候 git log 會是空的——那時改用檔案的 mtime，
    不然新舊比對會變成靜默的 no-op，守了等於沒守。
    """
    r = subprocess.run(["git", "log", "-1", "--format=%ct", "--", os.path.join(REL, rel)],
                       cwd=ROOT, capture_output=True, text=True)
    out = r.stdout.strip()
    if out:
        return int(out)
    try:
        return int(os.path.getmtime(os.path.join(SITE, rel)))
    except OSError:
        return None


def check_pair(zh, en):
    zh_path, en_path = os.path.join(SITE, zh), os.path.join(SITE, en)
    if not os.path.exists(zh_path):
        errors.append("%s 不存在（PAIRS 表過期了？）" % zh)
        return
    if not os.path.exists(en_path):
        errors.append("%s 有中文頁，但 %s 不存在" % (zh, en))
        return

    z, e = read(zh), read(en)
    zh_url = BASE + "/" + ("" if zh == "index.html" else zh)
    en_url = BASE + "/" + (en[:-len("index.html")] if en.endswith("en/index.html") else en)

    # 2. 導覽列語言切換
    if 'class="lang" href="%s"' % en not in z:
        errors.append("%s 的導覽列沒有指向 %s 的 EN 切換" % (zh, en))
    zh_targets = ["../index.html", "../"] if zh == "index.html" else ["../" + zh]
    if not any('class="lang" href="%s"' % t in e for t in zh_targets):
        errors.append("%s 的導覽列沒有指向 %s 的中文切換" % (en, zh_targets[0]))

    # 3. hreflang 三件組
    for page, src in ((zh, z), (en, e)):
        for tag, url in (("zh-Hant", zh_url), ("en", en_url), ("x-default", zh_url)):
            needle = '<link rel="alternate" hreflang="%s" href="%s">' % (tag, url)
            if needle not in src:
                errors.append("%s 缺 hreflang %s（應為 %s）" % (page, tag, url))

    # 4. 英文頁的相對路徑
    for attr in ("href", "src"):
        for bad in re.findall(r'%s="((?:img|assets)/[^"]*|(?:colors_and_type|site)\.css[^"]*)"' % attr, e):
            errors.append("%s 的 %s=\"%s\" 少了 ../" % (en, attr, bad))

    # 5. 新舊比對。同一次改兩邊時兩個檔案的時間會差幾秒到幾分鐘，
    #    所以留 5 分鐘的寬限；差超過就是真的只改了一邊。
    if "--no-stale" not in sys.argv and zh not in STALE_EXEMPT:
        tz, te = git_ts(zh), git_ts(en)
        if tz and te and tz - te > 300:
            errors.append("%s 比 %s 新了 %d 分鐘，英文頁漏改了"
                          % (zh, en, (tz - te) // 60))


def main():
    for zh, en in PAIRS.items():
        check_pair(zh, en)

    # 英文目錄裡有沒有誰不在 PAIRS 表上（孤兒頁，連結進不去）
    en_dir = os.path.join(SITE, "en")
    if os.path.isdir(en_dir):
        listed = set(PAIRS.values())
        for name in sorted(os.listdir(en_dir)):
            if name.endswith(".html") and "en/" + name not in listed:
                warnings.append("%s/en/%s 不在 PAIRS 表上，沒有中文頁指向它" % (REL, name))

    for zh in NO_EN:
        if os.path.exists(os.path.join(SITE, zh)):
            z = read(zh)
            if 'class="lang"' not in z:
                warnings.append("%s 沒有語言切換（刻意不做英文版，但至少該有個出口）" % zh)

    for w in warnings:
        print("提醒： " + w)
    for err in errors:
        print("錯誤： " + err)
    if errors:
        print("\n%d 個錯誤，不要推上線。" % len(errors))
        return 1
    print("\n中英文配對檢查通過（%d 組）。" % len(PAIRS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
