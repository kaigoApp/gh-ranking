"""求人ページ（/kyujin/ と /kyujin/<番号>/）を作る。

求人は data/jobs/<番号>.json に1件ずつ書く。書き方は data/jobs/README.md、ひな形は data/jobs/_template.json。
ファイル名がそのまま URL になる（英数字とハイフンだけ。「_」で始まるファイルは読まない）。

ページには Google の求人の目印（JobPosting の構造化データ）を入れる。Google しごと検索と、
ページを読みに来る求人検索（求人ボックス・スタンバイなど）が拾える形にするため。

ジモふくは応募を受け付けない（求職者の情報を集めない）。応募は事業所へ直接してもらう。
集めると職業安定法の「特定募集情報等提供事業」になり、届出が要るため。

載せないもの（ページを作らないので、前に作ったページは公開のときに消える＝Google には 404 になる）：
- "公開": false のもの
- 掲載終了日を過ぎたもの
- 必須の項目が欠けているもの（作るときに理由を表示する）
"""

import datetime
import html
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
JOBS = ROOT / "data" / "jobs"
JST = datetime.timezone(datetime.timedelta(hours=9))
E = html.escape

KYUJIN = "kyujin/"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")

# 雇用形態 → Google の employmentType
EMPLOYMENT = {"正社員": "FULL_TIME", "契約社員": "FULL_TIME", "パート": "PART_TIME", "アルバイト": "PART_TIME",
              "業務委託": "CONTRACTOR", "派遣": "TEMPORARY"}
# 給与の区分 → Google の unitText
PAY_UNIT = {"時給": "HOUR", "日給": "DAY", "月給": "MONTH", "年俸": "YEAR"}

# 載せるのに必ず要る項目。職業安定法で、募集のときに示す労働条件（業務内容とその変更の範囲・契約期間・
# 試用期間・就業場所とその変更の範囲・労働時間・休日・賃金・社会保険・受動喫煙対策・募集者）にあわせている。
REQUIRED = ["職種", "雇用形態", "仕事内容", "業務内容の変更の範囲", "法人名", "勤務先の名前", "勤務地",
            "就業場所の変更の範囲", "給与", "勤務時間", "休憩", "時間外労働", "休日", "契約期間", "試用期間",
            "社会保険", "受動喫煙対策", "応募方法", "掲載開始日", "掲載終了日", "情報の更新日"]
ADDR_REQUIRED = ["都道府県", "市区町村", "番地"]


def _date(s):
    return datetime.date.fromisoformat(str(s))


def check(job_id, j, today):
    """載せられないときは理由を返す。載せられるときは空。"""
    if not ID_RE.match(job_id):
        return "ファイル名は英小文字・数字・ハイフンだけにしてください"
    if j.get("公開") is not True:
        return "「公開」が true ではありません（下書き）"
    miss = [k for k in REQUIRED if not j.get(k)]
    miss += [f"勤務地の{k}" for k in ADDR_REQUIRED if not (j.get("勤務地") or {}).get(k)]
    pay = j.get("給与") or {}
    if pay and (pay.get("区分") not in PAY_UNIT or not pay.get("下限")):
        miss.append("給与の区分（時給・日給・月給・年俸）と下限")
    how = j.get("応募方法") or {}
    if how and not (how.get("電話") or how.get("メール") or how.get("応募ページ")):
        miss.append("応募方法の電話・メール・応募ページのどれか")
    if j.get("雇用形態") and j["雇用形態"] not in EMPLOYMENT:
        miss.append("雇用形態（" + "・".join(EMPLOYMENT) + "のどれか）")
    if miss:
        return "足りない項目：" + "、".join(miss)
    try:
        start, end, upd = _date(j["掲載開始日"]), _date(j["掲載終了日"]), _date(j["情報の更新日"])
    except ValueError:
        return "日付は 2027-01-31 の形で書いてください"
    if start > today:
        return f"掲載開始日（{start}）がまだ来ていません"
    if end < today:
        return f"掲載終了日（{end}）を過ぎました"
    if end > start + datetime.timedelta(days=180):
        return "掲載期間は180日以内にしてください（古い求人が残らないように）"
    if upd > today:
        return "情報の更新日が未来の日付です"
    return ""


def load(today=None):
    today = today or datetime.datetime.now(JST).date()
    jobs = []
    if not JOBS.exists():
        return jobs
    for f in sorted(JOBS.glob("*.json")):
        if f.name.startswith("_"):
            continue
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except ValueError as e:
            print(f"求人 {f.name}: JSON の書き方がまちがっています（{e}）。載せません")
            continue
        why = check(f.stem, j, today)
        if why:
            print(f"求人 {f.name}: {why}。載せません")
            continue
        j["_id"] = f.stem
        jobs.append(j)
    return jobs


def yen(n):
    return f"{int(n):,}円"


def pay_text(p):
    lo, hi = p["下限"], p.get("上限")
    s = f"{p['区分']} {yen(lo)}" + (f"〜{yen(hi)}" if hi and hi != lo else "")
    return s


def addr_text(a):
    return f"{a.get('郵便番号') and '〒' + a['郵便番号'] + ' ' or ''}{a['都道府県']}{a['市区町村']}{a['番地']}"


def paras(text):
    """改行で段落と行を分ける。"""
    blocks = [b for b in re.split(r"\n\s*\n", str(text).strip()) if b.strip()]
    return "".join("<p>" + "<br>".join(E(x) for x in b.split("\n")) + "</p>" for b in blocks)


def rows(j):
    """詳しい条件の表の行（見出し, 中身の HTML。どれも <p> で囲む）。"""
    p = j["給与"]
    pay = paras(pay_text(p)) + (paras(p["補足"]) if p.get("補足") else "")
    out = [
        ("職種", paras(j["職種"])),
        ("雇用形態", paras(j["雇用形態"])),
        ("仕事内容", paras(j["仕事内容"])),
        ("業務内容の変更の範囲", paras(j["業務内容の変更の範囲"])),
        ("給与", pay),
        ("勤務地", paras(f"{j['勤務先の名前']}（{addr_text(j['勤務地'])}）")),
        ("就業場所の変更の範囲", paras(j["就業場所の変更の範囲"])),
        ("勤務時間", paras(j["勤務時間"])),
        ("休憩", paras(j["休憩"])),
        ("時間外労働", paras(j["時間外労働"])),
        ("休日", paras(j["休日"])),
        ("契約期間", paras(j["契約期間"])),
    ]
    if j.get("契約更新の上限"):
        out.append(("契約更新の上限", paras(j["契約更新の上限"])))
    out += [("試用期間", paras(j["試用期間"])), ("社会保険", paras(j["社会保険"])),
            ("受動喫煙対策", paras(j["受動喫煙対策"]))]
    for k in ("必要な資格・経験", "歓迎する資格・経験", "手当・待遇", "職場のようす"):
        if j.get(k):
            out.append((k, paras(j[k])))
    out.append(("募集している法人", paras(j["法人名"])))
    return out


def apply_html(j):
    how = j["応募方法"]
    items = []
    if how.get("電話"):
        tel = re.sub(r"[^\d+]", "", how["電話"])
        items.append(f'<li>電話：<a href="tel:{E(tel)}">{E(how["電話"])}</a>'
                     + (f'（{E(how["担当"])}）' if how.get("担当") else "")
                     + (f'　受付 {E(how["受付時間"])}' if how.get("受付時間") else "") + "</li>")
    if how.get("メール"):
        items.append(f'<li>メール：<a href="mailto:{E(how["メール"])}">{E(how["メール"])}</a></li>')
    if how.get("応募ページ"):
        items.append(f'<li>応募ページ：<a href="{E(how["応募ページ"])}" rel="nofollow">{E(how["応募ページ"])}</a></li>')
    note = paras(how["補足"]) if how.get("補足") else ""
    return (f'<section class="callout"><h2>応募・お問い合わせ</h2><p>この求人には、{E(j["法人名"])}へ直接ご連絡ください。</p>'
            f'<ul>{"".join(items)}</ul>{note}'
            '<p class="note">ジモふくは応募の受け付けや、事業所への取り次ぎはしていません。お名前などの個人情報をジモふくに送っていただく必要はありません。</p></section>')


def description_html(j):
    """Google に渡す説明文（HTML）。条件を全部入れる。"""
    return "".join(f"<p><b>{E(k)}</b></p>{v}" for k, v in rows(j))


def job_ld(j, url):
    a, p = j["勤務地"], j["給与"]
    value = {"@type": "QuantitativeValue", "unitText": PAY_UNIT[p["区分"]]}
    if p.get("上限") and p["上限"] != p["下限"]:
        value.update(minValue=p["下限"], maxValue=p["上限"])
    else:
        value["value"] = p["下限"]
    org = {"@type": "Organization", "name": j["法人名"]}
    if j.get("法人のホームページ"):
        org["sameAs"] = j["法人のホームページ"]
    address = {"@type": "PostalAddress", "addressCountry": "JP", "addressRegion": a["都道府県"],
               "addressLocality": a["市区町村"], "streetAddress": a["番地"]}
    if a.get("郵便番号"):
        address["postalCode"] = a["郵便番号"]
    data = {
        "@context": "https://schema.org/", "@type": "JobPosting",
        "title": j["職種"],
        "description": description_html(j),
        "datePosted": str(j["掲載開始日"]),
        "validThrough": f"{j['掲載終了日']}T23:59:59+09:00",
        "employmentType": EMPLOYMENT[j["雇用形態"]],
        "hiringOrganization": org,
        "jobLocation": {"@type": "Place", "address": address},
        "baseSalary": {"@type": "MonetaryAmount", "currency": "JPY", "value": value},
        "identifier": {"@type": "PropertyValue", "name": j["法人名"], "value": j["_id"]},
        "directApply": False,
        "url": url,
    }
    return '<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def build(page, crumbs, fac_path, site_url, site_name, today=None):
    """build.py から呼ぶ。page と crumbs は build.py の関数をそのまま受け取る。求人が1件もなければ何も作らない。"""
    jobs = load(today)
    if not jobs:
        print("求人ページ: 載せる求人はありません")
        return 0
    jobs.sort(key=lambda j: (j["勤務地"]["都道府県"], j["勤務地"]["市区町村"], str(j["情報の更新日"])), reverse=False)

    # ---------- 1件ずつのページ
    for j in jobs:
        path = f"{KYUJIN}{j['_id']}/"
        rel = "../../"
        a = j["勤務地"]
        place = a["市区町村"]
        title = f"{j['職種']}（{j['雇用形態']}）{j['勤務先の名前']}｜{a['都道府県']}{place}の求人"
        desc = (f"{a['都道府県']}{place}の{j['勤務先の名前']}の求人です。{j['職種']}・{j['雇用形態']}、"
                f"{pay_text(j['給与'])}。応募は{j['法人名']}へ直接。")
        fac = fac_path(j["事業所番号"]) if j.get("事業所番号") else None
        fac_link = f'<p><a href="{rel}{fac}">{E(j["勤務先の名前"])}の事業所ページを見る</a></p>' if fac else ""
        hero = f"""<div>
  {crumbs(rel, [("福祉の求人", rel + KYUJIN), (j['職種'], None)])}
  <div class="eyebrow" style="margin-top:12px">{E(a['都道府県'] + place)}・{E(j['雇用形態'])}</div>
  <h1>{E(j['職種'])}</h1>
  <p class="lede">{E(j['勤務先の名前'])}（{E(j['法人名'])}）・{E(pay_text(j['給与']))}</p>
</div>"""
        table = "".join(f'<tr><th scope="row">{E(k)}</th><td>{v}</td></tr>' for k, v in rows(j))
        body = f"""{job_ld(j, site_url + '/' + path)}
{apply_html(j)}
<section><h2>募集の条件</h2>
<div class="table-wrap"><table class="info"><tbody>{table}</tbody></table></div>
<p class="note">情報の更新日：{E(str(j['情報の更新日']))}　掲載終了日：{E(str(j['掲載終了日']))}。内容は募集している法人から受け取ったもので、{E(site_name)}が雇用を約束するものではありません。条件は応募の前に法人へご確認ください。</p>
{fac_link}</section>
<section><h2>この求人について</h2>
<p>まちがいや、すでに募集が終わっているなどお気づきのことがあれば、<a href="{rel}contact/">お問い合わせ</a>からお知らせください。確かめて直すか、取り下げます。</p></section>"""
        page(path, title, desc, hero, body)

    # ---------- 一覧
    rel = "../"
    items = []
    for j in jobs:
        a = j["勤務地"]
        items.append(f'<li><a href="{j["_id"]}/"><b>{E(j["職種"])}</b></a>'
                     f'<span>{E(j["勤務先の名前"])}・{E(a["都道府県"] + a["市区町村"])}・{E(j["雇用形態"])}・{E(pay_text(j["給与"]))}</span>'
                     f'<span class="note">更新 {E(str(j["情報の更新日"]))}</span></li>')
    hero = f"""<div>
  {crumbs(rel, [("福祉の求人", None)])}
  <h1>障害福祉の求人</h1>
  <p class="lede">障害福祉の事業所の求人を載せています。応募は、それぞれの事業所へ直接どうぞ。</p>
</div>"""
    body = f"""<section><h2>いま載っている求人（{len(jobs)}件）</h2>
<ul class="kyujin-list">{"".join(items)}</ul></section>
<section><h2>事業所の方へ</h2>
<p>障害福祉の事業所の求人を、{E(site_name)}に無料で載せられます。<a href="{rel}contact/">お問い合わせ</a>からご連絡ください。</p>
<p class="note">{E(site_name)}は求人の情報を載せるだけで、応募の受け付けや、事業所への取り次ぎ・あっせんはしていません。</p></section>"""
    page(KYUJIN, "障害福祉の求人", f"障害福祉の事業所の求人{len(jobs)}件。グループホームの世話人・生活支援員など。応募は事業所へ直接。", hero, body)
    print(f"求人ページ: {len(jobs)}件")
    return len(jobs)
