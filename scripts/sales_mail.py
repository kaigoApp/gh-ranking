"""グループホームの運営法人に「空き情報を無料で載せませんか」の案内メールを1日に少しずつ送る準備をする。

GitHub Actions（.github/workflows/sales-mail.yml）が毎日動かす。流れ：
  1. サーバー（jimofuku.jp/sales-data/）から、これまでの記録を持ってくる
       tried.json  調べた法人（法人番号 → 調べた日・見つけたアドレス。見つからなければ空）
       sent.log    送った記録（send.php が1通ごとに書く。「日付<TAB>法人番号<TAB>アドレス」）
       stop.txt    配信停止のアドレス（aki/stop.php が書く。運営者が手で足してもよい）
       key         配信停止リンクのトークンを作る鍵
  2. このスクリプトが、まだ調べていない法人のホームページ（公表データの事業所URL）を開き、
     公開されているメールアドレスを探す（トップと「お問い合わせ」のページまで。1法人2〜3ページだけ）
  3. 送る分（1日 SALES_PER_DAY 通）の文面を outbox.json に書く
  4. ワークフローが outbox.json をサーバーの send.php に渡して送る（送信はエックスサーバーから info@jimofuku.jp で）

特定電子メール法に合わせて：
  - 送り先は、法人が自分のホームページで公開しているアドレスだけ（法律の例外：営業のために公表しているアドレス）
  - そのページに「広告・営業メールお断り」などの言葉があれば送らない
  - 本文に、送信者の名前・住所・配信停止の方法・問い合わせ先を書く
  - 1法人に1回だけ送る。配信停止・掲載をやめた法人（data/exclude.json）には送らない

使い方：python scripts/sales_mail.py <記録のフォルダ>
  環境変数 SALES_PER_DAY（送る数、10）、SALES_CRAWL_MAX（1日に調べる法人の上限、120）、
  SALES_SENDER_ADDRESS（本文に書く住所。空なら送る文面を作らない）
ログは公開されるので、メールアドレスはログに出さない。
"""
import csv
import datetime
import gzip
import hashlib
import hmac
import html
import json
import os
import pathlib
import random
import re
import sys
import time
import urllib.parse
import urllib.request
import urllib.robotparser
from collections import Counter, defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent
GH = "33"
SITE = "https://jimofuku.jp"
UA = "Mozilla/5.0 (compatible; jimofuku-bot/1.0; +https://jimofuku.jp/about/)"
SENDER = "ジモふく（運営：システムM）"
CONTACT = "info@jimofuku.jp"

PER_DAY = int(os.environ.get("SALES_PER_DAY") or 10)
CRAWL_MAX = int(os.environ.get("SALES_CRAWL_MAX") or 120)
ADDRESS = (os.environ.get("SALES_SENDER_ADDRESS") or "").strip()

# 「営業メールはお断り」の書き方。ページのどこかにあれば、その法人には送らない
REFUSE = re.compile(r"(営業|広告|勧誘|宣伝|セールス|売り込み|特定電子メール|ＤＭ|DM)[^。\n]{0,20}(お断り|ご遠慮|禁止|控えて|受け付けて(い|お)りません|お受けして(い|お)りません|対応(いた)?しかね|返信(いた)?しかね|応じかね)")
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
JUNK = re.compile(r"(example\.|sentry|wixpress|\.(png|jpe?g|gif|svg|webp|css|js)$|^(no-?reply|mailer-daemon|postmaster|abuse)@|@(sample|domain|xxx|email)\.)", re.I)
CONTACT_LINK = re.compile(r"(お問い?合わ?せ|問合せ|ご相談|contact|inquiry|toiawase|otoiawase)", re.I)


def latest_gh():
    """最新時点のグループホームを、法人ごとにまとめる。"""
    path = sorted((ROOT / "data" / "slim" / GH).glob("*.csv.gz"))[-1]
    ex = json.loads((ROOT / "data" / "exclude.json").read_text(encoding="utf-8"))
    ex_off, ex_corp = set(ex.get("offices", {})), set(ex.get("corps", {}))
    corps = {}
    names = defaultdict(Counter)
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["no"] in ex_off or r["corp_key"] in ex_corp or not r["corp_key"]:
                continue
            c = corps.setdefault(r["corp_key"], dict(corp=r["corp"], urls=Counter(), offices={}))
            if r.get("url", "").startswith("http"):
                c["urls"][r["url"].strip()] += 1
            names[r["no"]][r["name"]] += 1
            c["offices"].setdefault(r["no"], r["muni"])
    for c in corps.values():
        c["offices"] = {no: (names[no].most_common(1)[0][0], muni) for no, muni in c["offices"].items()}
    return corps


def fetch(url, robots):
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https") or not p.netloc:
        return "", url
    base = f"{p.scheme}://{p.netloc}"
    if base not in robots:
        rp = urllib.robotparser.RobotFileParser(base + "/robots.txt")
        try:
            req = urllib.request.Request(base + "/robots.txt", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=10) as r:
                rp.parse(r.read(200_000).decode("utf-8", "replace").splitlines())
        except Exception:
            rp.parse([])   # robots.txt がなければ、どこでも見てよい
        robots[base] = rp
    if not robots[base].can_fetch(UA, url):
        return "", url
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ja"})
        with urllib.request.urlopen(req, timeout=15) as r:
            if "html" not in (r.headers.get("Content-Type") or "html"):
                return "", r.geturl()
            raw = r.read(1_500_000)
            cs = r.headers.get_content_charset()
            final = r.geturl()
    except Exception:
        return "", url
    if not cs:
        m = re.search(rb'charset=["\']?([A-Za-z0-9_\-]+)', raw[:3000])
        cs = m.group(1).decode() if m else "utf-8"
    try:
        return raw.decode(cs, "replace"), final
    except LookupError:
        return raw.decode("utf-8", "replace"), final


def text_of(page):
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", page)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    return html.unescape(t)


def emails_in(page):
    found = []
    for m in re.finditer(r'(?i)href=["\']mailto:([^"\'?>]+)', page):
        found.append(urllib.parse.unquote(m.group(1)).strip())
    t = text_of(page).replace("＠", "@").replace("［at］", "@").replace("[at]", "@").replace("(at)", "@").replace("（at）", "@")
    found += EMAIL.findall(t)
    out = []
    for e in found:
        e = e.strip().strip(".").lower()
        if EMAIL.fullmatch(e) and not JUNK.search(e) and e not in out:
            out.append(e)
    return out


def contact_links(page, base):
    host = urllib.parse.urlsplit(base).netloc
    links = []
    for m in re.finditer(r'(?is)<a\b[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', page):
        href, label = m.group(1), text_of(m.group(2))
        if not (CONTACT_LINK.search(label) or CONTACT_LINK.search(href)):
            continue
        u = urllib.parse.urljoin(base, href)
        if urllib.parse.urlsplit(u).netloc == host and u not in links and not u.lower().startswith("mailto:"):
            links.append(u)
    return links[:2]


def find_email(url, robots):
    """ホームページから、公開されているメールアドレスを1つ探す。お断りの言葉があれば 'refuse'。"""
    page, final = fetch(url, robots)
    if not page:
        return "", "開けない"
    pages = [page]
    for u in contact_links(page, final):
        time.sleep(1)
        p, _ = fetch(u, robots)
        if p:
            pages.append(p)
    if any(REFUSE.search(text_of(p)) for p in pages):
        return "", "お断りの記載"
    host = urllib.parse.urlsplit(final).netloc.lower().removeprefix("www.")
    cands = [e for p in pages for e in emails_in(p)]
    if not cands:
        return "", "アドレスなし"
    same = [e for e in cands if e.split("@")[1].endswith(host) or host.endswith(e.split("@")[1])]
    return (same or cands)[0], "見つかった"


def stop_token(key, email):
    return hmac.new(key.encode(), email.lower().encode(), hashlib.sha256).hexdigest()[:24]


def make_mail(c, email, key):
    offs = sorted(c["offices"].items(), key=lambda kv: kv[1][1])
    first_no, (first_name, _) = offs[0]
    lines = [f"・{n}（{m}）\n  {SITE}/f/{no}/" for no, (n, m) in offs[:5]]
    if len(offs) > 5:
        lines.append(f"・ほか{len(offs) - 5}か所")
    stop = f"{SITE}/aki/stop.php?e={urllib.parse.quote(email)}&t={stop_token(key, email)}"
    subject = f"【ジモふく】{first_name}の空き情報を無料で掲載できます"
    body = f"""{c['corp']}
グループホームご担当者様

突然のご連絡失礼いたします。
障がい福祉の事業所をさがせるサイト「ジモふく」（{SITE}/）を運営しております、システムMと申します。

ジモふくでは、国の公表データ（WAM NET）をもとに全国のグループホームをご紹介しており、貴法人の次のホームも掲載しております。

{chr(10).join(lines)}

このたび、グループホームの「空き情報」を無料で載せられるようにいたしました。
空いているお部屋の数や、入居できる方（性別・障がいの種類）、体験入居の可否などを入力いただくと、ホームのページに表示されます。市区町村ごとの一覧では「空きあり」の印がつき、先頭に並びます。

・費用はかかりません。会員登録もいりません
・入力は1〜2分ほどです。満室になったら「満室」に変えられます
・なりすまし防止のため、はじめての掲載の前に、公表されているお電話番号へ確認のお電話を差し上げることがあります

▼ 空き情報を載せる（{first_name}）
{SITE}/aki/?f={first_no}

ほかのホームは、各ホームのページにある「空き情報を載せませんか」からお進みください。
入居先をさがしているご家族や相談支援専門員の方の目にとまるきっかけになれば幸いです。

このご案内は、貴法人に一度だけお送りしております。
どうぞよろしくお願いいたします。

──────────────────
送信者：{SENDER}
住所：{ADDRESS}
お問い合わせ：{CONTACT}（このメールへの返信でも届きます）
　　　　　　　{SITE}/contact/

このメールは、貴法人のホームページで公開されているメールアドレスにお送りしています。
今後ジモふくからのご案内が不要な場合は、下のリンクを開いて「配信を停止する」を押してください。このメールに「配信停止」とご返信いただいても止めます。
{stop}
──────────────────
"""
    return dict(corp_key=None, to=email, subject=subject, body=body, unsub=stop)


def main():
    d = pathlib.Path(sys.argv[1])
    tried = json.loads((d / "tried.json").read_text(encoding="utf-8")) if (d / "tried.json").exists() else {}
    sent_emails, sent_corps = set(), set()
    if (d / "sent.log").exists():
        for line in (d / "sent.log").read_text(encoding="utf-8").splitlines():
            p = line.split("\t")
            if len(p) >= 3:
                sent_corps.add(p[1])
                sent_emails.add(p[2].lower())
    stops = set()
    if (d / "stop.txt").exists():
        stops = {s.strip().lower() for s in (d / "stop.txt").read_text(encoding="utf-8").splitlines() if s.strip()}
    key = (d / "key").read_text(encoding="utf-8").strip() if (d / "key").exists() else ""

    corps = latest_gh()
    today = datetime.date.today().isoformat()
    # 法人番号から決まる順番で回る（毎回同じ順。地域が偏らないよう混ぜる）
    order = sorted((k for k, c in corps.items() if c["urls"]), key=lambda k: hashlib.sha256(k.encode()).hexdigest())

    def ready():
        return [k for k in order if tried.get(k, {}).get("email") and k not in sent_corps
                and tried[k]["email"] not in sent_emails and tried[k]["email"] not in stops]

    robots, crawled, why = {}, 0, Counter()
    queue = [k for k in order if k not in tried and k not in sent_corps]
    random.Random(today).shuffle(queue)  # その日に調べる法人は毎日変える
    while len(ready()) < PER_DAY * 3 and queue and crawled < CRAWL_MAX:
        k = queue.pop()
        url = corps[k]["urls"].most_common(1)[0][0]
        email, reason = find_email(url, robots)
        tried[k] = dict(t=today, email=email, why=reason)
        why[reason] += 1
        crawled += 1
        time.sleep(1)
    (d / "tried.json").write_text(json.dumps(tried, ensure_ascii=False, indent=0), encoding="utf-8")

    total_url = len(order)
    found = sum(1 for v in tried.values() if v.get("email"))
    print(f"GHの法人：{len(corps):,}（ホームページあり {total_url:,}）")
    print(f"きょう調べた法人：{crawled}（{dict(why)}）")
    print(f"これまでに調べた法人：{len(tried):,}、アドレスが見つかった法人：{found:,}、送った法人：{len(sent_corps):,}、配信停止：{len(stops):,}")

    out = []
    if not ADDRESS:
        print("送信者の住所（SALES_SENDER_ADDRESS）が未登録なので、送る文面は作りません")
    elif not key:
        print("配信停止の鍵（key）がないので、送る文面は作りません")
    else:
        for k in ready()[:PER_DAY]:
            m = make_mail(corps[k], tried[k]["email"], key)
            m["corp_key"] = k
            out.append(m)
            print(f"送る予定：{corps[k]['corp']}（{len(corps[k]['offices'])}か所）")
    (d / "outbox.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
