"""data/slim/ を集計して、静的サイト一式を public/ に書き出す。

  /                         トップ（全サービスの概要、タイル地図、都道府県一覧）
  /s/<サービス>/            サービス別ランキング
  /p/<都道府県>/            都道府県ページ
  /p/<都道府県>/<市区町村>/ 市区町村ページ（事業所の一覧つき）
  /p/<都道府県>/<市区町村>/<サービス>/  市区町村 × サービスの事業所一覧
  /f/<事業所番号>/          事業所ページ（全サービス）
  /report/<時点>/           レポート（データの時点ごとに1本）
  /data/                    お仕事で使う方へ（地域のくらべ表・半年の動き・CSV ダウンロード）
  /contact/                 お問い合わせ（送信はエックスサーバーの PHP、site/contact/send.php）
  /about/                   運営者について

環境変数 SITE_URL に公開先の URL を入れると、sitemap.xml と canonical に使う。
"""
import collections
import math
import csv
import gzip
import hashlib
import html
import io
import json
import multiprocessing
import os
import pathlib
import re
import shutil
import sys
import urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from services import GROUPS, PREF_SLUGS, PREFS, SERVICES  # noqa: E402
import ogp  # noqa: E402
import story  # noqa: E402
import jobs  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
SLIM = ROOT / "data" / "slim"
ASSETS = ROOT / "site" / "assets"
ROOT_FILES = ROOT / "site" / "root"      # ファビコンなど、公開フォルダのいちばん上に置くファイル（scripts/make_icons.py で作る）
OG_SRC = ROOT / "site" / "og-src"        # シェア用画像に貼る素材（公開はしない）
OUT = ROOT / "public"
# CSS・JS を変えたとき、スマホなどに残った古いファイルが使われないよう、URL の後ろに中身から作った印（?v=）を付ける
ASSET_VER = {f.name: hashlib.md5(f.read_bytes()).hexdigest()[:8] for f in ASSETS.glob("*") if f.suffix in (".css", ".js")}
ASSET_RE = re.compile(r'(assets/)([\w.-]+\.(?:css|js))"')
SITE_URL = os.environ.get("SITE_URL", "https://kaigoapp.github.io/gh-ranking").rstrip("/")
SITE_NAME = "ジモふく"
TAGLINE = "地元の障害福祉が見つかる"
WATCH_GAPS = ["33", "46", "65", "63", "22", "52"]  # レポートで「ない市区町村」を数えるサービス
GH = "33"  # 住居数を出すのはグループホームだけ
AKI_PATH = "aki/"          # グループホームの空き情報のフォーム（送信と公開は site/aki/ の PHP）
AKI_PENDING_DAYS = 30      # 確認待ちを残す日数（site/aki/common.php の PENDING_DAYS と同じにする）
AKI_TYPES = ["身体障害", "知的障害", "精神障害", "難病"]   # common.php の TYPES と同じにする
# トップの「新しい空き情報」。中身は assets/aki.js が aki/list.php から入れる（空きありが1件もなければ出さない）
AKI_NEW = ('<section id="aki-new" class="aki-new" hidden><h2>新しい空き情報</h2>'
           '<p class="sec-sub">グループホームの事業所から届いた空き情報です（新しい順）。空き状況は変わるので、見学や入居の前に電話で確かめてください。</p>'
           '<ul class="aki-new-list"></ul></section>')
AKI_SEXES = ["男性", "女性", "男女どちらも"]                # common.php の SEXES と同じにする
AKI_PREF = {}              # 事業所番号 → 都道府県の番号（入口でさがす一覧を都道府県ごとに分ける）
AKI_GH = {}                # 事業所番号 → [名前, 都道府県と市区町村, 電話]（build_facilities が集める）
B_CODE = "46"  # 就労継続支援B型（平均工賃を出す）
GA_ID = "G-1DLDV43DSJ"  # Google アナリティクスの測定 ID（G-…）。空ならアクセス解析のタグを入れない

DESC = {
    "11": "自宅で入浴・排せつ・食事の介護や、調理・洗濯などの家事を手伝うサービス。",
    "12": "重い障害があり常に介護が必要な人に、自宅や外出先で長時間の介護を行うサービス。",
    "15": "視覚障害のある人の外出に同行し、移動の支援や情報の提供を行うサービス。",
    "13": "知的障害や精神障害により行動に著しい困難がある人の外出時に、危険を避ける支援を行うサービス。",
    "14": "常に介護が必要で意思疎通が難しい人に、複数のサービスを組み合わせて提供するサービス。",
    "21": "医療と常時の介護が必要な人に、病院で機能訓練や看護、介護を行うサービス。",
    "22": "常に介護が必要な人に、日中の介護や創作的活動・生産活動の機会を提供するサービス。",
    "24": "家族の病気などのときに、施設に短期間泊まって介護を受けられるサービス（ショートステイ）。",
    "32": "施設に入所する人に、主に夜間の介護や生活の支援を行うサービス。",
    "33": "地域の住居で共同生活を送る人に、主に夜間の相談や日常生活の援助を行うサービス（グループホーム）。",
    "61": "一人暮らしを始めた人などを定期的に訪問し、生活の相談や助言を行うサービス。",
    "41": "身体機能の維持・向上のために、一定期間リハビリなどの訓練を行うサービス。",
    "42": "生活能力の維持・向上のために、一定期間、日常生活の訓練を行うサービス。",
    "34": "住まいを提供しながら、地域生活に向けた生活能力の訓練を行うサービス。",
    "60": "一般企業への就職を目指す人に、訓練や職場探し、就職後の定着までを支援するサービス。",
    "45": "雇用契約を結んで働きながら、知識や能力を高める訓練を受けられるサービス。",
    "46": "雇用契約を結ばずに、自分のペースで生産活動などの働く機会を得られるサービス。",
    "62": "就職した人が働き続けられるよう、企業や家族との連絡調整や相談を行うサービス。",
    "63": "主に未就学の障害のある子どもに、日常生活の基本動作や集団生活への適応の支援を行うサービス。",
    "64": "肢体不自由のある子どもに、医療的な管理のもとで発達支援を行うサービス（2024年度に児童発達支援へ一元化）。",
    "65": "学校に通う障害のある子どもに、放課後や休日に生活能力の向上や交流の機会を提供するサービス。",
    "66": "外出が難しい重い障害のある子どもの自宅を訪ねて、発達支援を行うサービス。",
    "67": "保育所や学校などを訪問し、障害のある子どもが集団生活になじめるよう専門的な支援を行うサービス。",
    "68": "障害のある子どもが施設に入所し、保護や日常生活の指導を受けるサービス。",
    "69": "障害のある子どもが医療機関などに入所し、保護や日常生活の指導、治療を受けるサービス。",
    "53": "施設や病院から地域での生活に移る人に、住まい探しなどの相談や支援を行うサービス。",
    "54": "地域で一人暮らしをする人に、常時の連絡体制と緊急時の支援を行うサービス。",
    "52": "障害福祉サービスを利用する人の「サービス等利用計画」を作り、利用状況を確認するサービス。",
    "70": "障害のある子どもの通所支援の「障害児支援利用計画」を作り、利用状況を確認するサービス。",
}

PREF_ABBR = [(p[:-1] if p[-1] in "都府県" else p)[:2] for p in PREFS]

# 市区町村 × サービスのページ名に使う呼び名。正式名だけでなく、探す人がふだん検索する言葉も入れる
SEARCH_NAME = {
    "11": "居宅介護（ホームヘルプ）",
    "15": "同行援護（ガイドヘルプ）",
    "24": "短期入所（ショートステイ）",
    "33": "グループホーム（共同生活援助）",
    "45": "就労継続支援A型（A型作業所）",
    "46": "就労継続支援B型（B型作業所）",
    "52": "計画相談支援（相談支援事業所）",
    "63": "児童発達支援（児発）",
    "65": "放課後等デイサービス（放デイ）",
    "70": "障害児相談支援（相談支援事業所）",
}
KIDS = {"63", "64", "65", "66", "67", "68", "69"}
IDO_SLUG = "ido-shien"            # 移動支援のページ。WAM NET のサービスにはないので slug は SERVICES と重ならない名前
IDO_CODES = ["15", "13", "12", "11"]  # 移動支援もあわせて行うことが多い訪問系のサービス
WORK_CODES = ["60", "45", "46", "62"]  # 就労移行・A型・B型・就労定着。障がいのある方向けの就職サイトの広告を出す
A8_WORK = "4BGBN6+70FT9U+47GS+60OXE"  # A8.net の広告リンク（就職を目指す障がい者の方へ）


def job_ad(frm: str) -> str:
    """就労系のページに出す A8.net の広告。広告とわかるように「広告」と報酬のことを書く。"""
    return (f'<aside class="ad-box" aria-label="広告"><p class="ad-head"><span>一般の会社で働きたい方へ</span><span class="ad-tag">広告</span></p>'
            f'<p class="ad-link"><a href="https://px.a8.net/svt/ejp?a8mat={A8_WORK}" rel="nofollow sponsored" data-ad="{frm}">就職を目指す障がい者の方へ</a></p>'
            '<p>障がいのある方の就職・転職を手伝うサイトです。福祉の事業所を使いながら、会社で働くことを考えている方に。</p>'
            f'<img border="0" width="1" height="1" src="https://www17.a8.net/0.gif?a8mat={A8_WORK}" alt="">'
            f'<p class="note">このリンクは提携先サイトの広告です。{SITE_NAME}は紹介の報酬を受け取ることがあります。</p></aside>')


def madoguchi(mname):
    """利用の申し込み先。政令市の区と東京23区は区役所、ほかは市役所・町役場・村役場。"""
    mname = re.sub(r"^.+?郡", "", mname)
    if mname.endswith("区"):
        return f"{mname}役所"
    return mname + {"市": "役所", "町": "役場", "村": "役場"}.get(mname[-1], "役所")


def flow_html(c, mname, rel=""):
    """使い始めるまでの流れ。サービスの種類で少し変える。rel があれば、費用のめやす・見学チェックシートへの案内をつける。"""
    w = E(madoguchi(mname))
    if c in ("52", "70"):
        return (f"<p>相談支援の利用料はかかりません。事業所に電話で直接頼めるほか、{w}の障害福祉の窓口で紹介してもらうこともできます。"
                "受給者証の申請の前でも相談できます。</p>")
    if c in KIDS:
        steps = [f"{w}の障害福祉（子ども）の窓口に相談し、「通所受給者証」を申請する。医師の意見書などが要る場合があります。",
                 "障害児相談支援の事業所に「障害児支援利用計画」を作ってもらう（家族が自分で作ることもできます）。",
                 "気になる事業所を見学・体験する。空き状況はこの段階で確かめます。",
                 "受給者証が届いたら事業所と契約し、利用を始める。"]
    else:
        steps = [f"{w}の障害福祉の窓口に相談し、サービスの利用を申請する。",
                 "障害支援区分の認定調査を受ける（サービスによっては不要です）。",
                 "計画相談支援の事業所に「サービス等利用計画」を作ってもらう（自分で作ることもできます）。",
                 "受給者証が届いたら、事業所を見学して契約し、利用を始める。"]
    k = next((k for k, _, _, cs in KENGAKU if c in cs), "")
    tools = (f'<p class="flow-tools"><a href="{href(rel, HIYOU_PATH)}">費用のめやすを調べる</a>'
             f'<a href="{href(rel, KENGAKU_PATH)}{"?k=" + k if k else ""}">見学チェックシートを印刷する</a></p>') if rel else ""
    cost = ""
    if c == GH:
        cost = ('<p class="cost-note"><b>お金について：</b>グループホームは、サービス利用料（世帯の収入で月0円〜37,200円が上限）のほかに、'
                '<b>家賃・食費・光熱水費・日用品費など</b>が毎月かかります。金額はホームごとに違うので、見学のときに毎月の合計を確かめてください。'
                '生活保護・住民税がかからない世帯などは、家賃の補助（月1万円まで）があります。</p>')
    return "<ol class=\"flow\">" + "".join(f"<li>{x}</li>" for x in steps) + "</ol>" + cost + tools + "<p class=\"note\">手続きの細かい点は市区町村によって違います。くわしくは窓口でご確認ください。</p>"
def fav_btn(no, name, big=False):
    """★で事業所を保存するボタン。保存先はその人の端末の中だけ（assets/saved.js）。"""
    if big:
        return (f'<button type="button" class="act fav" data-fav="{E(no)}" data-name="{E(name)}" aria-pressed="false">'
                f'<span>あとで比べる</span><b><i aria-hidden="true">☆</i><em>保存する</em></b></button>')
    return (f'<button type="button" class="fav-s" data-fav="{E(no)}" data-name="{E(name)}" aria-pressed="false" '
            f'aria-label="{E(name)}を保存する" title="保存してあとで比べる">☆</button>')


NEW_CHIP = '<span class="chip hot">新規掲載</span>'
CORP_CHIP = '<span class="chip hot">新規参入</span>'

# トップページの「目的からさがす」。行政の分類（訪問系など）ではなく、探す人の言葉で分ける。
# (見出し, 説明, アイコンの SVG パス, サービスコード)
PURPOSES = [
    ("暮らす場所", "グループホームや入所施設、ショートステイ", "M4 11.5 12 5l8 6.5V19a1 1 0 0 1-1 1h-4.5v-5h-5v5H5a1 1 0 0 1-1-1z", ["33", "32", "24", "61", "34"]),
    ("働く・仕事の練習", "就労継続支援A型・B型、就労移行支援", "M8 7V5.5A1.5 1.5 0 0 1 9.5 4h5A1.5 1.5 0 0 1 16 5.5V7M4 8.5A1.5 1.5 0 0 1 5.5 7h13A1.5 1.5 0 0 1 20 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 17.5zM4 12.5h16", ["46", "45", "60", "62"]),
    ("日中の通い先", "生活介護、自立訓練など", "M12 4v2M12 18v2M4 12h2M18 12h2M6.3 6.3l1.4 1.4M16.3 16.3l1.4 1.4M6.3 17.7l1.4-1.4M16.3 7.7l1.4-1.4M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z", ["22", "42", "41", "21"]),
    ("子どもの支援", "放課後等デイサービス、児童発達支援", "M12 4.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5zM7 20v-5.5a5 5 0 0 1 10 0V20M5 11.5l3 2M19 11.5l-3 2", ["65", "63", "67", "66", "64", "68", "69"]),
    ("自宅での支援・外出", "ホームヘルプ、同行援護、移動の支援", "M7 20c0-3 1-5 1-7l-2-3 3-4 3 2 3-2M14 20l1-5 3-2M17 6.5a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3z", ["11", "12", "15", "13", "14"]),
    ("相談する", "サービス利用計画、地域生活の相談", "M5 6.5A1.5 1.5 0 0 1 6.5 5h11A1.5 1.5 0 0 1 19 6.5v8a1.5 1.5 0 0 1-1.5 1.5H11l-4 3.5V16h-.5A1.5 1.5 0 0 1 5 14.5zM9 10h6M9 12.5h4", ["52", "70", "53", "54"]),
]

# 12列のタイル地図での (行, 列)
TILE = {
    0: (0, 11), 1: (1, 11), 4: (2, 10), 2: (2, 11), 5: (3, 10), 3: (3, 11),
    16: (4, 7), 15: (4, 8), 14: (4, 9), 6: (4, 10),
    31: (5, 2), 30: (5, 3), 27: (5, 4), 25: (5, 5), 17: (5, 6), 20: (5, 7), 19: (5, 8),
    9: (5, 9), 8: (5, 10), 7: (5, 11),
    34: (6, 1), 33: (6, 2), 32: (6, 3), 26: (6, 4), 28: (6, 5), 24: (6, 6), 22: (6, 7),
    18: (6, 8), 10: (6, 9), 12: (6, 10), 11: (6, 11),
    40: (7, 0), 39: (7, 1), 37: (7, 2), 36: (7, 3), 29: (7, 4), 23: (7, 5), 21: (7, 7), 13: (7, 10),
    41: (8, 0), 43: (8, 1), 38: (8, 2), 35: (8, 3),
    42: (9, 0), 44: (9, 1), 45: (10, 0), 46: (2, 0),
}
assert len(TILE) == 47

REGIONS = [("北海道・東北", range(0, 7)), ("関東", range(7, 14)), ("中部", range(14, 23)), ("近畿", range(23, 30)),
           ("中国", range(30, 35)), ("四国", range(35, 39)), ("九州・沖縄", range(39, 47))]

MUNI_RE = re.compile(r"[^\s/\\?#%]{1,20}?[市区町村]")


# ---------------------------------------------------------------- 集計

def label(p: str, short=False) -> str:
    y, m = int(p[:4]), int(p[4:])
    return f"{y % 100}.{m}" if short else f"{y}年{m}月末"


def split_muni(addr_muni: str, code_pref: int):
    """「東京都八王子市」→ (12, "八王子市")。市区町村として扱えないものは名前を None にする。"""
    for i, p in enumerate(PREFS):
        if addr_muni.startswith(p):
            rest = addr_muni[len(p):]
            return i, (rest if MUNI_RE.fullmatch(rest) else None)
    return code_pref, None


# 掲載をやめてほしいと依頼があった事業所・法人（data/exclude.json）。読むときに除くので、サイトのどこにも出ない
_EXCLUDE = json.loads((ROOT / "data" / "exclude.json").read_text(encoding="utf-8"))
EXCLUDE_NOS = set(_EXCLUDE.get("offices", {}))
EXCLUDE_CORPS = set(_EXCLUDE.get("corps", {}))


def excluded(r) -> bool:
    return r["no"] in EXCLUDE_NOS or r.get("corp_key", "") in EXCLUDE_CORPS


# 国の公表データにまだ載っていない事業所を手で足す（data/additions.json）。開所したばかり・運営法人が変わったばかりなど
ADDITIONS = json.loads((ROOT / "data" / "additions.json").read_text(encoding="utf-8"))["offices"]
REPLACED = {old: no for no, a in ADDITIONS.items() for old in a.get("replaces", ())}
# 連絡をくださった事業所の無料の紹介（data/shoukai.json）。sample は見本で、SHOUKAI_SAMPLE=1 のときだけ出す
SHOUKAI = {no: x for no, x in json.loads((ROOT / "data" / "shoukai.json").read_text(encoding="utf-8"))["offices"].items()
           if x.get("ok") and (not x.get("sample") or os.environ.get("SHOUKAI_SAMPLE") == "1")}
SHOUKAI_TOP = 6   # トップに並べる数   # 前の事業所番号 → 足した事業所


def _addr_key(s: str) -> str:
    return re.sub(r"[\s\-−‐－ー―]", "", s)


def addition_rows(code: str, period: str, rows):
    """その時点・サービスのファイルに足す行。公表データに同じ番号、または同じ法人・同じ住所の行があれば足さない。"""
    have_no = {r["no"] for r in rows}
    have_addr = {(r.get("corp_key", ""), _addr_key(r["muni"] + r["addr"])) for r in rows}
    out = []
    for no, a in ADDITIONS.items():
        if code not in a["services"] or period < a["from"] or no in have_no:
            continue
        if any((a["corp_key"], _addr_key(a["muni"] + h["addr"])) in have_addr for h in a["houses"]):
            continue
        for h in a["houses"]:
            out.append(dict(no=no, pref=a["pref"], muni=a["muni"], corp_key=a["corp_key"], corp=a["corp"], name=h["name"],
                            addr=h["addr"], lat=h.get("lat", ""), lng=h.get("lng", ""), tel=a.get("tel", ""), url=a.get("url", ""),
                            cap=a.get("cap", ""), hours=a.get("hours", ""), closed=a.get("closed", ""), title=a.get("title", "")))
    return out


# 公表データの内容が古い・まちがっているとわかった事業所の訂正（事業所番号 → 項目）。
# 電話番号・ホームページの URL・事業所名・所在地（市区町村より後）と地図の位置・営業時間。
# 読むときに置きかえるので、事業所ページ・一覧・検索データ・ダウンロード用のファイルのどこにも元の値は出ない
FIXES = json.loads((ROOT / "data" / "fixes.json").read_text(encoding="utf-8"))["offices"]
FIX_FIELDS = ("tel", "url", "name", "addr", "lat", "lng", "hours")


def apply_fix(r):
    f = FIXES.get(r["no"])
    if f:
        for k in FIX_FIELDS:
            if k in f:
                r[k] = f[k]
    return r


def read_slim(path: pathlib.Path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        rows = [apply_fix(r) for r in csv.DictReader(f) if not excluded(r)]
    yield from rows
    yield from addition_rows(path.parent.name, path.name[:6], rows)


CORP_FORMS = ["株式会社", "社会福祉法人", "合同会社", "特定非営利活動法人", "一般社団法人", "医療法人", "有限会社"]


def corp_form(name: str) -> str:
    """運営法人の種類を法人名に含まれる言葉で分ける（おおよそ）。"""
    return next((k for k in CORP_FORMS if k in name), "その他")


def summarize(path: pathlib.Path, keep: bool):
    """1サービス・1時点のファイルを読み、事業所単位にまとめる。"""
    offices = {}
    for r in read_slim(path):
        pi, mname = split_muni(r["muni"], int(r["pref"]))
        o = offices.get(r["no"])
        if o is None:
            o = offices[r["no"]] = dict(p=pi, corp_key=r["corp_key"], corp=r["corp"], name=r["name"],
                                        rows=0, munis={}, houses=[], tel="", url="", cap="", hours="", closed="", title=r.get("title", ""))
        o["rows"] += 1
        if mname:
            mk = (pi, mname)
            if mk not in o["munis"]:
                o["munis"][mk] = (r["name"], r["addr"])
        if keep:
            o["houses"].append((r["name"], r["muni"], r["addr"], r.get("lat", ""), r.get("lng", "")))
            o["tel"] = o["tel"] or r.get("tel", "")
            o["url"] = o["url"] or r.get("url", "")
            for k in ("cap", "hours", "closed"):
                o[k] = o[k] or (r.get(k) or "")
    pref = collections.Counter(o["p"] for o in offices.values())
    muni = collections.Counter(mk for o in offices.values() for mk in o["munis"])
    rows = sum(o["rows"] for o in offices.values())
    ctype = collections.Counter(corp_form(o["corp"]) for o in offices.values())
    return dict(n=len(offices), rows=rows, pref=pref, muni=muni, ctype=ctype, offices=offices if keep else None,
                nos={no: o["rows"] for no, o in offices.items()})



# 就労継続支援B型の平均工賃（月額）。都道府県の「工賃実績」の公表資料から scripts/parse_kouchin.py が作る（事業所番号 → 金額など）
KOUCHIN_PREF = {"hokkaido": "北海道", "miyagi": "宮城県", "chiba": "千葉県", "tokyo": "東京都", "kanagawa": "神奈川県",
                "niigata": "新潟県", "shizuoka": "静岡県", "kyoto": "京都府", "osaka": "大阪府", "hyogo": "兵庫県",
                "hiroshima": "広島県", "fukuoka": "福岡県", "kumamoto": "熊本県", "aichi": "愛知県"}


def load_kouchin():
    path = ROOT / "data" / "kouchin" / "kouchin.csv"
    if not path.exists():
        return {}, {}
    urls = {}
    for line in (ROOT / "data" / "kouchin" / "urls.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            k, u = line.split()
            urls[k] = u
    with path.open(encoding="utf-8") as f:
        return {r["no"]: dict(yen=int(r["yen"]), src=r["src"], year=r["year"]) for r in csv.DictReader(f)}, urls


KOUCHIN, KOUCHIN_URLS = load_kouchin()
KOUCHIN_N = collections.Counter(k["src"] for k in KOUCHIN.values())   # 資料（都道府県）ごとの事業所数。30か所以上なら工賃のページを作る


def kouchin_link(rel, src, text):
    """都道府県の工賃のページ（report/kouchin/<県>/）へのリンク。ページを作らない県は空。"""
    if KOUCHIN_N.get(src, 0) < 30 or src not in KOUCHIN_PREF:
        return ""
    return f'<a href="{href(rel, f"report/kouchin/{src}/")}">{E(text)}</a>'


def wage_text(no):
    """一覧に出す短い文。「平均工賃 月2万3,294円（令和6年度）」"""
    k = KOUCHIN.get(no)
    return f"平均工賃 月{k['yen']:,}円（{k['year']}）" if k else ""

# 東京都の福祉サービス第三者評価を受けた事業所。scripts/fetch_hyoka.py が とうきょう福祉ナビゲーション の検索結果を取り、
# scripts/parse_hyoka.py が事業所名・電話・法人名で WAM NET の事業所番号に結びつける（data/hyoka/matched.csv）。
# 評価の点数や文章は載せず、受けた年度と公式の評価結果ページへのリンクだけを出す。
from hyoka_link import hyoka_url  # noqa: E402  福ナビの評価結果ページへのリンク
HYOKA_TOP = "https://www.fukunavi.or.jp/fukunavi/hyoka/hyokatop.htm"


def load_hyoka():
    """事業所番号 → [{c: WAM のサービス番号, year, svcname, url}]"""
    path = ROOT / "data" / "hyoka" / "matched.csv"
    out = collections.defaultdict(list)
    if not path.exists():
        return out
    with path.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            url = hyoka_url(r["hyk_id"], r["svc"], r["fno"])
            out[r["no"]].append(dict(c=r["c"], year=r["year"], svcname=r["svcname"], url=url))
    return out


HYOKA = load_hyoka()


def hyoka_for(no, c=None):
    """その事業所（c があればそのサービス）の第三者評価。いちばん新しい年度のものを先に。"""
    hs = [h for h in HYOKA.get(no, []) if c is None or c == h["c"]]
    return sorted(hs, key=lambda h: int(re.sub(r"\D", "", h["year"]) or 0), reverse=True)


def hyoka_chip(no, c):
    h = hyoka_for(no, c)
    return f'<span class="chip eval">第三者評価 {E(h[0]["year"])}</span>' if h else ""


HYOKA_NOTE = ("東京都の福祉サービス第三者評価は、事業所とは別の評価機関が、利用者へのアンケートや事業所への訪問で運営やサービスの内容を調べ、結果を公表するしくみです。"
              "障がい福祉のサービスでは、受けるかどうかを事業所が決めます。"
              "受けていないことは、サービスがよくないという意味ではありません。")


POP_PREF: dict = {}
POP_MUNI: dict = collections.defaultdict(dict)
POP_ASOF = [""]
POP_SOURCE = "人口：総務省「住民基本台帳に基づく人口、人口動態及び世帯数」"


def load_pop():
    """data/pop.csv（scripts/fetch_pop.py が作る）を読む。無ければ人口あたりの数は出さない。"""
    f = ROOT / "data" / "pop.csv"
    if not f.exists():
        return
    lines = f.read_text(encoding="utf-8").splitlines()
    if lines and lines[0].startswith("#"):
        POP_ASOF[0] = lines[0].split()[-1]
        lines = lines[1:]
    for r in csv.DictReader(lines):
        if r["pref"] not in PREFS:
            continue
        pi = PREFS.index(r["pref"])
        if r["muni"]:
            POP_MUNI[pi][r["muni"]] = int(r["pop"])
        else:
            POP_PREF[pi] = int(r["pop"])
    if not POP_PREF:  # 都道府県の行がない古い形式。政令市の区を除いて足す
        for pi, ms in POP_MUNI.items():
            POP_PREF[pi] = sum(n for m, n in ms.items() if not re.search(r"市.+区$", m))
    print(f"人口データ: {sum(len(v) for v in POP_MUNI.values()):,}市区町村（{POP_ASOF[0]}）")


def pop_of(pi, mname):
    """市区町村の人口。名前の書き方が少し違う（「八丈島八丈町」と「八丈町」など）ときは、末尾が一致する1つを使う。"""
    ms = POP_MUNI.get(pi, {})
    if mname in ms:
        return ms[mname]
    cand = [k for k in ms if mname.endswith(k) or k.endswith(mname)]
    return ms[cand[0]] if len(cand) == 1 else None


def per10k(n, pop):
    return f"{n / pop * 10000:.1f}" if pop and n is not None else ""


def load():
    files = {c: sorted((SLIM / c).glob("*.csv.gz")) for c in SERVICES if (SLIM / c).is_dir()}
    periods = sorted({f.name[:6] for fs in files.values() for f in fs})
    if len(periods) < 2:
        raise SystemExit("2時点以上のデータが必要です")
    latest, prev = periods[-1], periods[-2]
    year_ago = periods[-3] if len(periods) >= 3 else periods[0]
    S = {}
    for code, fs in files.items():
        have = {f.name[:6]: f for f in fs}
        if latest not in have:
            print(f"{code} {SERVICES[code][0]}: 最新時点のデータがないので除外")
            continue
        per = {}
        for p in periods:
            if p in have:
                per[p] = summarize(have[p], keep=p in (latest, prev))
        S[code] = per
        print(f"{code} {SERVICES[code][0]}: " + " ".join(f"{p}={per[p]['n']}" for p in per))
    return periods, latest, prev, year_ago, S


# ---------------------------------------------------------------- 部品

E = html.escape


def fmt(n) -> str:
    return f"{n:,}"


def delta(d, cls="") -> str:
    k = "up" if d > 0 else "down" if d < 0 else "zero"
    s = f"+{d:,}" if d > 0 else f"−{-d:,}" if d < 0 else "±0"
    return f'<span class="d {k} {cls}">{s}</span>'


def pct(cur, base):
    return None if not base else (cur - base) / base * 100


def spark(vals, w=72, h=26) -> str:
    v = [x for x in vals if x is not None]
    if len(v) < 3:
        return ""
    lo, hi = min(v), max(v)
    pts = []
    for i, x in enumerate(v):
        px = 2 + i / (len(v) - 1) * (w - 4)
        py = h - 3 - (x - lo) / ((hi - lo) or 1) * (h - 7)
        pts.append((px, py))
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"2,{h - 1} " + line + f" {w - 2},{h - 1}"
    lx, ly = pts[-1]
    return (f'<svg viewBox="0 0 {w} {h}" aria-hidden="true"><polygon class="spark-area" points="{area}"/>'
            f'<polyline class="spark-line" points="{line}"/><circle class="spark-dot" cx="{lx:.1f}" cy="{ly:.1f}" r="2.4"/></svg>')


def trend_chart(periods, vals, unit="件") -> str:
    pairs = [(p, v) for p, v in zip(periods, vals) if v is not None]
    if len(pairs) < 2:
        return ""
    W, H, pt, pb = 480, 210, 26, 28
    mx = max(v for _, v in pairs)
    slot = W / len(pairs)
    bw = min(30, slot * 0.62)
    out = []
    for i, (p, v) in enumerate(pairs):
        x = slot * i + (slot - bw) / 2
        bh = (H - pt - pb) * (v / mx if mx else 0)
        y = H - pb - bh
        last = i == len(pairs) - 1
        out.append(f'<rect class="b{" last" if last else ""}" x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2"/>')
        if i in (0, len(pairs) - 1):
            out.append(f'<text class="v" x="{x + bw / 2:.1f}" y="{y - 6:.1f}" text-anchor="middle">{v:,}</text>')
        if len(pairs) <= 8 or i % 2 == (len(pairs) - 1) % 2:
            out.append(f'<text class="ax" x="{x + bw / 2:.1f}" y="{H - 9}" text-anchor="middle">{label(p, True)}</text>')
    out.append(f'<line class="base" x1="0" x2="{W}" y1="{H - pb}" y2="{H - pb}"/>')
    first, lastv = pairs[0][1], pairs[-1][1]
    alt = f"{label(pairs[0][0])}の{first:,}{unit}から{label(pairs[-1][0])}の{lastv:,}{unit}への推移"
    return f'<div class="chart"><svg viewBox="0 0 {W} {H}" role="img" aria-label="{E(alt)}">{"".join(out)}</svg></div>'


def tilemap(values: dict, links: dict, titles: dict, caption: str, legend_lo: str, legend_hi: str) -> str:
    vs = [v for v in values.values() if v is not None]
    lo, hi = (min(vs), max(vs)) if vs else (0, 1)
    cells = []
    for pi in range(47):
        r, c = TILE[pi]
        v = values.get(pi)
        t = 8 if v is None else 8 + 92 * ((v - lo) / ((hi - lo) or 1))
        cls = ' class="hi"' if t > 58 else ""
        cells.append(f'<a href="{links[pi]}"{cls} style="grid-area:{r + 1}/{c + 1};--t:{t:.0f}%" '
                     f'title="{E(titles[pi])}" aria-label="{E(titles[pi])}">{PREF_ABBR[pi]}</a>')
    return (f'<figure class="tilemap" style="margin:0"><div class="grid">{"".join(cells)}</div>'
            f'<div class="legend"><span>{E(legend_lo)}</span><span class="ramp"></span><span>{E(legend_hi)}</span></div>'
            f'<figcaption class="cap">{E(caption)}</figcaption></figure>')


SEARCH_FORM = """<form class="search" id="search" role="search">
  <label for="q">施設名・法人名・市区町村名でさがす</label>
  <div class="field"><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="6" fill="none" stroke="currentColor" stroke-width="2"/><path d="M13 13l5 5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
  <input id="q" type="search" placeholder="例：江別市、フレンド" autocomplete="off" enterkeyhint="search"></div>
  <p class="status" aria-live="polite"></p>
  <ul class="results"></ul>
</form>"""


LOGO = ('<svg viewBox="0 0 32 32" aria-hidden="true"><path d="M16 2C9.4 2 4 7.3 4 13.9 4 22.6 16 30 16 30s12-7.4 12-16.1C28 7.3 22.6 2 16 2z" fill="var(--brand)"/>'
        '<path d="M10 15.2 16 10l6 5.2V21a1 1 0 0 1-1 1h-3.2v-4h-3.6v4H11a1 1 0 0 1-1-1z" fill="var(--on-brand)"/>'
        '<circle cx="23.5" cy="6.5" r="3.5" fill="var(--sun)"/></svg>')


def page(path: str, title: str, desc: str, hero: str, body: str, scripts: str = "", split=False, og: str = "og/top.png", noindex=False, band: str = "", ld_extra=None) -> None:
    """path は public/ からの相対パス（"s/group-home/" など、末尾スラッシュ）。og はシェア用画像の public/ からのパス。
    noindex のページ（保存した事業所など、人ごとに中身が変わるページ）は検索に出さず、sitemap にも入れない。
    ld_extra はパンくずのほかに入れる構造化データ（dict）。"""
    depth = path.count("/")
    rel = "../" * depth
    canonical = SITE_URL + "/" + urllib.parse.quote(path)
    full_title = title if title.startswith(SITE_NAME) else f"{title}｜{SITE_NAME}"
    ld = breadcrumb_ld(hero, canonical) if path else website_ld()
    if ld_extra:
        ld += '\n<script type="application/ld+json">' + json.dumps(ld_extra, ensure_ascii=False).replace("</", "<\\/") + "</script>"
    doc = f"""<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{E(full_title)}</title>
<meta name="description" content="{E(desc)}">
<link rel="canonical" href="{E(canonical)}">{'\n<meta name="robots" content="noindex">' if noindex else ""}
<meta property="og:title" content="{E(full_title)}">
<meta property="og:description" content="{E(desc)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:url" content="{E(canonical)}">{OG_META.format(url=E(SITE_URL + "/" + urllib.parse.quote(og))) if ogp.ENABLED and og else ""}
<meta name="theme-color" content="#0c4746">
<link rel="icon" href="{rel}favicon.ico" sizes="48x48">
<link rel="icon" href="{rel}favicon.svg" type="image/svg+xml">
<link rel="icon" href="{rel}icon-192.png" type="image/png" sizes="192x192">
<link rel="apple-touch-icon" href="{rel}apple-touch-icon.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=BIZ+UDPGothic:wght@400;700&family=Barlow+Semi+Condensed:wght@600;700&family=Zen+Maru+Gothic:wght@700;900&family=Noto+Sans+JP:wght@900&display=swap">
<link rel="stylesheet" href="{rel}assets/site.css">{ld}{GA_TAG.format(id=GA_ID) if GA_ID else ""}
</head>
<body>
<header class="site-head"><div class="container">
  <a class="brand" href="{rel or './'}">{LOGO}<span class="wm">{SITE_NAME}</span><span class="tag">{TAGLINE}</span></a>
  <nav class="site-nav" aria-label="サイト内"><a href="{rel}#purpose">目的からさがす</a><a href="{rel}#prefs">地域からさがす</a><a href="{rel}data/">データ</a><a class="news" href="{rel}news/">ニュース</a><a class="rep" href="{rel}report/area/"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 2.5h7l3.5 3.5v11.5h-10.5z M12 2.5v3.5h3.5 M7.5 10h5 M7.5 13h5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>地域レポート</a><a class="find" href="{rel or './'}#search"><svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="6" fill="none" stroke="currentColor" stroke-width="2.2"/><path d="M13 13l5 5" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>さがす</a></nav>
</div></header>
<div class="band{' ' + band if band else ''}"><div class="hero{' split' if split else ''}"><div class="container">{hero}</div></div></div>
<main><div class="container">{body}</div></main>
<footer class="site-foot"><div class="container">
  <div class="foot-brand">{LOGO}<div><b>{SITE_NAME}</b><span>{TAGLINE}。全国の障害福祉サービスの事業所を、国の公表データからまとめています。</span></div></div>
  <div>出典：独立行政法人福祉医療機構 <a href="https://www.wam.go.jp/content/wamnet/pcpub/top/sfkopendata/">WAM NET「障害福祉サービス等情報公表システムデータのオープンデータ」</a>を加工して作成。最新データ：{E(LATEST_LABEL)}時点。</div>
  <div><a href="{rel}{AKI_PATH}">グループホームの空き情報を載せる（無料）</a>　<a href="{rel}about/">運営者について</a>　<a href="{rel}report/">レポート</a>　<a href="{rel}news/">障害福祉のニュース</a>　<a href="{rel}contact/">お問い合わせ</a>　<a href="{rel}privacy/">プライバシーとアクセス解析について</a></div>
  <div>事業所数は事業所番号の数です。1つの事業所が複数のサービスを行う場合は、サービスごとに数えています（延べ数）。新規掲載・掲載終了は公表システムへの掲載の有無で判定しており、実際の開設・廃止日とは一致しない場合があります。</div>
</div></footer>
<a class="saved-fab noprint" id="saved-fab" href="{rel}saved/" hidden><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 1.8l2.5 5.2 5.7.8-4.1 4 1 5.6L10 14.7l-5.1 2.7 1-5.6-4.1-4 5.7-.8z" fill="currentColor"/></svg>保存した事業所<b id="saved-n">0</b></a>
<script src="{rel}assets/saved.js" defer></script>
{scripts}
</body>
</html>
"""
    dest = OUT / path / "index.html" if path else OUT / "index.html"
    dest.parent.mkdir(parents=True, exist_ok=True)
    doc = ASSET_RE.sub(lambda m: f'{m[1]}{m[2]}?v={ASSET_VER[m[2]]}"' if m[2] in ASSET_VER else m[0], doc)
    dest.write_text(doc, encoding="utf-8")
    if not noindex:
        PAGES.append(path)


SITE_ALT_NAMES = ["じもふく", "ジモフク", "jimofuku"]


def website_ld() -> str:
    """トップページに「このサイトの名前は ジモふく」と Google に伝える目印（構造化データ）。
    「ジモふく」は Google にとって新しい言葉で、ジモティーなど似た言葉に読み替えられやすいので、読み方や別の書き方も添える。"""
    data = {"@context": "https://schema.org", "@type": "WebSite", "name": SITE_NAME,
            "alternateName": SITE_ALT_NAMES, "url": SITE_URL + "/", "inLanguage": "ja"}
    return '\n<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def fac_ld(name, corp, pref, h0, tel, url, labels):
    """事業所ページの主役（この事業所）を Google に伝える目印（構造化データ）。ページに出ている名前・所在地・電話・地図の位置だけを書く。"""
    addr = h0[1] + h0[2]
    data = {"@context": "https://schema.org", "@type": "LocalBusiness", "name": name, "description": f"{labels}の事業所（運営：{corp}）",
            "address": {"@type": "PostalAddress", "addressCountry": "JP", "addressRegion": pref,
                        "streetAddress": addr.removeprefix(pref)} if addr else pref,
            "parentOrganization": {"@type": "Organization", "name": corp}}
    if tel:
        data["telephone"] = tel
    if h0[3] and h0[4]:
        try:
            data["geo"] = {"@type": "GeoCoordinates", "latitude": float(h0[3]), "longitude": float(h0[4])}
        except ValueError:
            pass
    if url:
        data["sameAs"] = url
    return data


def breadcrumb_ld(hero: str, canonical: str) -> str:
    """パンくずを Google 向けの目印（構造化データ）にする。検索結果に「全国 › 県 › 市区町村」と出やすくなる。"""
    m = re.search(r'<nav class="crumbs"[^>]*>(.*?)</nav>', hero)
    if not m:
        return ""
    items = []
    for h, a, b in re.findall(r'<a href="([^"]*)">([^<]*)</a>|<span>([^<]*)</span>', m.group(1)):
        name = html.unescape(a or b)
        items.append({"@type": "ListItem", "position": len(items) + 1, "name": name,
                      "item": urllib.parse.urljoin(canonical, html.unescape(h)) if h else canonical})
    data = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": items}
    return '\n<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def crumbs(rel: str, items) -> str:
    parts = [f'<a href="{rel or "./"}">全国</a>']
    for name, href in items:
        parts.append('<span aria-hidden="true">›</span>')
        parts.append(f'<a href="{href}">{E(name)}</a>' if href else f"<span>{E(name)}</span>")
    return f'<nav class="crumbs" aria-label="パンくず">{"".join(parts)}</nav>'


def muni_path(pi, name):
    return f"p/{PREF_SLUGS[pi]}/{name}/"


FAC_PAGES: set = set()    # 事業所ページを作る事業所番号（最新時点に載っている全サービスの事業所）


def fac_path(no):
    """事業所ページ。事業所番号は英数字だけのはずだが、念のため確かめる。"""
    return f"f/{no}/" if no in FAC_PAGES else None


def ms_path(pi, name, code):
    """市区町村 × サービスのページ。"""
    return f"{muni_path(pi, name)}{SERVICES[code][2]}/"


def display_name(o):
    """グループホームは住居ごとに名前が違うことがあるので、いちばん多い名前を事業所名にする。"""
    if o.get("title"):   # 手で足した事業所（data/additions.json）は、住居名ではなく事業所名を出す
        return o["title"]
    names = [h[0] for h in o["houses"]] or [o["name"]]
    return collections.Counter(names).most_common(1)[0][0]


def ps_path(pi, code):
    """都道府県 × サービスのページ。市区町村名は「市区町村」で終わるので s とは重ならない。"""
    return f"p/{PREF_SLUGS[pi]}/s/{SERVICES[code][2]}/"


def href(rel, path):
    return rel + urllib.parse.quote(path)


# ---------------------------------------------------------------- ページ

PAGES: list[str] = []
OG_JOBS: dict = {}        # シェア用画像のパス → 画像に書く内容
# 地域レポートへの案内（data-cta のあるリンク）が押されたら report_cta として、どの入口からかを記録する
# 広告（data-ad のあるリンク）が押されたら ad_click として、どのページの種類からかを記録する
GA_TAG = """
<script async src="https://www.googletagmanager.com/gtag/js?id={id}"></script>
<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments);}}gtag('js',new Date());gtag('config','{id}');
document.addEventListener('click',function(e){{var a=e.target.closest&&e.target.closest('a[data-cta]');if(a)gtag('event','report_cta',{{cta_from:a.getAttribute('data-cta'),link_url:a.href,transport_type:'beacon'}});}});
document.addEventListener('click',function(e){{var a=e.target.closest&&e.target.closest('a[data-ad]');if(a)gtag('event','ad_click',{{ad_from:a.getAttribute('data-ad'),transport_type:'beacon'}});}});</script>"""
OG_META = """
<meta property="og:image" content="{url}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">"""


def og_image(key: str, eyebrow: str, title: str, number=None, unit="", lines=(), pic=None) -> str:
    """シェア用画像を予約して、そのパスを返す。画像はページを全部作ったあとにまとめて描く。pic は右側に置く画像。"""
    path = f"og/{key}.png"
    OG_JOBS[path] = (eyebrow, title, number, unit, tuple(lines), f"jimofuku.jp　{LATEST_LABEL}時点　国の公表データから", pic)
    return path


def muni_og(pi, name):
    return f"og/m/{PREF_SLUGS[pi]}/{name}.png"


def _draw_og(job):
    path, (eyebrow, title, number, unit, lines, foot, pic) = job
    ogp.make(OUT / path, eyebrow, title, number, unit, lines, foot, pic)


def draw_og_images():
    if not ogp.ENABLED:
        print("シェア用画像：Pillow かフォントがないので作りません")
        return
    with multiprocessing.Pool() as pool:
        pool.map(_draw_og, sorted(OG_JOBS.items()), chunksize=32)
    print(f"シェア用画像: {len(OG_JOBS):,}")
CORP_PAGES: set = set()   # 法人ページを作る法人番号
CORP_MIN = 3              # 最新時点でこの数以上の事業所を運営する法人だけページを作る


def corp_path(k):
    return f"c/{k}/" if k in CORP_PAGES else None


def corp_link(rel, k, name):
    cp = corp_path(k)
    return f'<a href="{href(rel, cp)}">{E(name)}</a>' if cp else E(name)


def matome_path(pi, name):
    """市区町村の「まとめ1枚」（お仕事で使う方へ）。"""
    return f"data/{PREF_SLUGS[pi]}/{name}/"
FRESH: dict = {}          # グループホームの事業所番号 → 初掲載の時点（直近1年のもの）
FRESH_LATEST = [""]


def fresh_chip(no):
    p = FRESH.get(no)
    if not p:
        return ""
    if p == FRESH_LATEST[0]:
        return '<span class="chip hot">半年以内に新規掲載</span>'
    return '<span class="chip">1年以内に新規掲載</span>'


LATEST_LABEL = ""


def build():
    global LATEST_LABEL
    periods, latest, prev, year_ago, S = load()
    load_pop()
    LATEST_LABEL = label(latest)
    codes = [c for _, cs in GROUPS for c in cs if c in S]

    def n_at(c, p):
        return S[c][p]["n"] if p in S[c] else None

    def pref_at(c, p, pi):
        return S[c][p]["pref"].get(pi, 0) if p in S[c] else None

    def muni_at(c, p, mk):
        return S[c][p]["muni"].get(mk, 0) if p in S[c] else None

    def sum_known(vals):
        v = [x for x in vals if x is not None]
        return sum(v) if v else None

    total_series = [sum_known(n_at(c, p) for c in codes) for p in periods]
    pref_total = {p: collections.Counter() for p in periods}
    muni_total = {p: collections.Counter() for p in periods}
    for c in codes:
        for p, s in S[c].items():
            pref_total[p].update(s["pref"])
            muni_total[p].update(s["muni"])
    all_munis = sorted({mk for c in codes for mk in S[c][latest]["muni"]})
    print(f"市区町村ページ: {len(all_munis)}")

    # 新規掲載の事業所（サービスごと）
    new_nos = {c: set(S[c][latest]["offices"]) - set(S[c][prev]["offices"]) if prev in S[c] else set() for c in codes}
    # グループホームが初めて公表データに載った時点。直近1年（2時点）に初掲載なら「最近できた」とみなす。
    # 開設したばかりの事業所は入居者を募集していることが多いので、探す人の目に入る場所に出す。
    first_seen = {}
    if GH in S:
        for p in periods:
            for no in (S[GH][p].get("nos") or ()) if p in S[GH] else ():
                first_seen.setdefault(no, p)
    recent = {latest, prev} - {periods[0]}
    FRESH.clear()
    FRESH.update({no: p for no, p in first_seen.items() if p in recent and GH in S and no in S[GH][latest]["offices"]})
    FRESH_LATEST[0] = latest
    corp_nos = collections.defaultdict(set)
    for c in codes:
        for no, o in S[c][latest]["offices"].items():
            if re.fullmatch(r"[1-9]\d{12}", o["corp_key"]):  # 法人番号の先頭はチェック用の数字で 1〜9
                corp_nos[o["corp_key"]].add(no)
    CORP_PAGES.clear()
    CORP_PAGES.update(k for k, v in corp_nos.items() if len(v) >= CORP_MIN)
    FAC_PAGES.clear()
    FAC_PAGES.update(no for c in codes for no in S[c][latest]["offices"] if re.fullmatch(r"[0-9A-Za-z]{1,20}", no))
    print(f"事業所ページ: {len(FAC_PAGES):,}")
    print(f"法人ページを作る法人: {len(CORP_PAGES):,}")
    print(f"グループホーム 1年以内に初掲載: {len(FRESH):,}")

    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ASSETS, OUT / "assets", dirs_exist_ok=True)
    shutil.copytree(ROOT_FILES, OUT, dirs_exist_ok=True)
    shutil.copytree(ROOT / "site" / "shoukai", OUT / "shoukai", dirs_exist_ok=True)   # 事業所から届いた写真（data/shoukai.json）

    # ---------- トップ
    tot, tot0 = total_series[-1], total_series[-2]
    first_i = next(i for i, v in enumerate(total_series) if v)
    ratio = tot / total_series[first_i]
    rates = {pi: pct(pref_total[latest][pi], pref_total[year_ago][pi]) for pi in range(47)}
    titles = {pi: f"{PREFS[pi]} {pref_total[latest][pi]:,}件（1年で{rates[pi]:+.1f}%）" if rates[pi] is not None else PREFS[pi] for pi in range(47)}
    links = {pi: href("", f"p/{PREF_SLUGS[pi]}/") for pi in range(47)}
    rv = [v for v in rates.values() if v is not None]
    # トップの帯：見出しがせり上がり、数字が数え上がり、下に「この1年でできたグループホーム」の数が流れる（assets/motion.js）
    n_new = sum(len(v) for v in new_nos.values())
    ticker = ""
    if GH in S and FRESH:
        fc_t = collections.Counter(S[GH][latest]["offices"][no]["p"] for no in FRESH)
        def t_items(hidden):
            att = ' tabindex="-1"' if hidden else ""
            return ('<span class="lead">この1年でできたグループホーム</span>'
                    + "".join(f'<a href="{href("", ps_path(pi, GH))}#fresh"{att}>{PREFS[pi]}<b>{fc_t[pi]:,}</b></a>' for pi in range(47) if fc_t.get(pi)))
        ticker = (f'<div class="ticker"><div class="row"><div class="set">{t_items(False)}</div>'
                  f'<div class="set" aria-hidden="true">{t_items(True)}</div></div></div>')
    hero = f"""<div class="hero-copy">
  <div class="eyebrow">全国 {len(all_munis):,} の市区町村　{len(codes)} 種類のサービス</div>
  <h1><span class="ln"><span>地元の障害福祉を、</span></span><span class="ln"><span><em>ちゃんと見つける。</em></span></span></h1>
  <p class="lede">グループホーム、就労支援、放課後等デイサービスまで。国の公表データをもとに、全国{tot:,}か所の事業所を地域とサービスからさがせます。</p>
  {SEARCH_FORM}
  <a class="map-jump" href="#map"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M2.5 5l5-2 5 2 5-2v12l-5 2-5-2-5 2z M7.5 3v12 M12.5 5v12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>地図からさがす</a>
  <a class="aki-hero-new" id="aki-hero-new" href="#aki-new" hidden></a>
  <a class="aki-hero" href="{AKI_PATH}"><span>グループホームの運営者・事業者の方へ</span><b>空き情報を無料で載せられます</b><i aria-hidden="true">→</i></a>
</div>
<div class="bignum">
  <div><b data-count="{tot}">{tot:,}</b><span>全国の事業所（延べ）</span></div>
  <div><b data-count="{len(all_munis)}">{len(all_munis):,}</b><span>市区町村</span></div>
  <div><b data-count="{n_new}">{n_new:,}</b><span>この半年に新しく載った事業所</span></div>
</div>{ticker}"""
    top_map = f"""<div class="top-map" id="map">
  <div class="map-h"><b>地図からさがす</b><span>色が濃いほど、この1年で事業所が増えた都道府県</span></div>
  {tilemap(rates, links, titles, "都道府県を押すと、その地域のページへ移ります。", f"{min(rv):+.1f}%", f"{max(rv):+.1f}%")}
</div>"""

    def icon(d):
        return f'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="{d}" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>'

    purpose_html = []
    for title, sub, ic, cs in PURPOSES:
        cs = [c for c in cs if c in S]
        if not cs:
            continue
        n = sum(S[c][latest]["n"] for c in cs)
        links_ = "".join(f'<a href="{href("", "s/" + SERVICES[c][2] + "/")}#area"><span>{E(SERVICES[c][1])}</span><span class="c">{S[c][latest]["n"]:,}</span></a>' for c in cs)
        purpose_html.append(f'<div class="purpose"><div class="ph">{icon(ic)}<div><h3>{E(title)}<span class="pn">{n:,}<small>か所</small></span></h3><p>{E(sub)}</p></div></div><div class="plinks">{links_}</div></div>')

    stats = f"""<div class="stats">
  <div><span class="v">{tot:,}</span><span class="k">掲載している事業所（延べ）</span></div>
  <div><span class="v">{delta(tot - tot0)}</span><span class="k">この半年の増減</span></div>
  <div><span class="v">{len(FRESH):,}</span><span class="k">この1年でできたグループホーム</span></div>
  <div><span class="v">{latest[:4]}<small>年</small>{int(latest[4:])}<small>月末</small></span><span class="k">最新データの時点</span></div>
</div>"""

    fresh_top = ""
    if GH in S and FRESH:
        fc = collections.Counter(S[GH][latest]["offices"][no]["p"] for no in FRESH)
        grid = "".join(f'<a href="{href("", ps_path(pi, GH))}#fresh"><span>{PREFS[pi]}</span><span class="c">{fc.get(pi, 0):,}</span></a>' for pi in range(47))
        fresh_top = (f'<section id="fresh" class="feature"><div class="feature-h"><span class="badge">NEW</span><h2>最近できたグループホーム</h2></div>'
                     f'<p class="sec-sub">この1年で新しく公表データに載ったグループホームは全国に<b>{len(FRESH):,}件</b>。できたばかりの事業所は入居者を募集していることが多く、入居先を探す手がかりになります。都道府県を選ぶと一覧が見られます。</p>'
                     f'<details class="fold" id="fresh-fold"><summary>都道府県を選ぶ<span class="c">47都道府県</span></summary><div class="pref-grid">{grid}</div></details>'
                     '<script>if(matchMedia("(min-width: 760px)").matches)document.getElementById("fresh-fold").open=true</script></section>')
    inc = sorted(all_munis, key=lambda mk: (-(muni_total[latest][mk] - muni_total[prev][mk]), -muni_total[latest][mk]))[:15]
    inc_rows = "".join(
        f'<tr><td class="r tnum">{i + 1}</td><td class="name"><a href="{href("", muni_path(*mk))}">{E(PREFS[mk[0]] + " " + mk[1])}</a></td>'
        f'<td class="n">{muni_total[latest][mk]:,}</td><td class="r">{delta(muni_total[latest][mk] - muni_total[prev][mk])}</td></tr>'
        for i, mk in enumerate(inc))
    regions = REGIONS
    prefs_html = "".join(
        f'<div class="region"><h3>{r}</h3><div class="pref-grid">'
        + "".join(f'<a href="{links[pi]}"><span>{PREFS[pi]}</span><span class="c">{pref_total[latest][pi]:,}</span></a>' for pi in rng)
        + '</div></div>' for r, rng in regions)
    body = f"""
{stats}
{AKI_NEW}
{shoukai_top(S, codes, latest)}
{news_top()}
<section id="purpose"><span id="services"></span><h2>目的からさがす</h2><p class="sec-sub">どんな支援を探しているかを選ぶと、次に地域を選べます。数字は全国の事業所数です。</p>
<div class="purposes">{"".join(purpose_html)}</div>
<p class="start-cta"><a href="{START_PATH}"><b>どのサービスを探せばいいかわからない方へ</b><span>年齢とやりたいことを選ぶだけで、探すサービスがわかります。費用のめやす・見学チェックシートもあります。</span></a></p>
<p class="start-cta"><a href="{KURASHI_DIR}"><b>住んでいる街・引っ越し先のくらしやすさ</b><span>子ども・働く・住まいなどの分野ごとに、障がい福祉の事業所がどれくらいあるかを全国とくらべて見られます。</span></a></p></section>
<a class="pro-link" href="data/"><span class="eyebrow">お仕事で使う方へ</span><b>地域ごとのくらべ表と、ダウンロードできるデータ</b><span>事業所の運営・相談支援・自治体の計画づくりに。市区町村ごとの事業所数と増え方、半年間に新しく載った事業所の一覧を、Excel で開けるファイルでも配っています。</span><i aria-hidden="true">→</i></a>
<a class="pro-link" href="report/{latest}/"><span class="eyebrow">レポート</span><b>障害福祉の事業所はどう変わったか（{E(LATEST_LABEL)}）</b><span>増え方、地域の差、入れ替わり、運営法人の変化を、国の公表データからまとめました。データが新しくなるたびに更新します。</span><i aria-hidden="true">→</i></a>
{fresh_top}
<a class="pro-link aki-link" href="{AKI_PATH}"><span class="eyebrow">グループホームの運営者・事業者の方へ（無料）</span><b>空き情報を載せませんか</b><span>空いている部屋の数や入居できる方を、ホームのページに載せられます。市区町村の一覧では「空きあり」の印つきで先頭に並びます。会員登録はいりません。</span><i aria-hidden="true">→</i></a>
<section id="prefs"><h2>地域からさがす</h2><p class="sec-sub">都道府県を選ぶと、市区町村ごとの事業所の一覧へ進めます。数字は全サービスの延べ事業所数です。</p>{top_map}<div class="regions">{prefs_html}</div></section>
<section class="data-zone"><div class="data-h"><span class="eyebrow">データで見る</span><h2>障害福祉の事業所は、いまも増えています</h2>
<p class="sec-sub">全サービスの延べ事業所数の推移。{E(label(periods[first_i]))}から<b>{ratio:.2f}倍</b>になりました。初期の数字は、公表システムへの登録が行き渡る前のため少なめに出ている可能性があります。</p></div>
{trend_chart(periods, total_series)}
<div><h3 class="sec-h">この半年で事業所が増えた市区町村</h3><p class="sec-sub">全サービスの延べ事業所数の増加数です。増減は{E(label(prev))}との比較です。</p>
<div class="table-wrap"><table><thead><tr><th class="r">順位</th><th>市区町村</th><th class="r">事業所数</th><th class="r">半年の増減</th></tr></thead><tbody>{inc_rows}</tbody></table></div></div>
</section>"""
    page("", f"{SITE_NAME}｜{TAGLINE}", f"全国の障害福祉サービス事業所（{LATEST_LABEL}時点 {tot:,}件）を、グループホーム・就労支援・放課後等デイなどサービス別、都道府県・市区町村別にさがせます。国の公表データから自動更新。",
         hero, body, '<script src="assets/search.js" defer></script><script src="assets/motion.js" defer></script><script src="assets/aki.js" defer></script>', split=True, band="motion",
         og=og_image("top", "全国の障害福祉サービス", "地元の障害福祉を、ちゃんと見つける。", tot, "か所",
                     [f"{len(codes)}種類のサービス", f"{len(all_munis):,}の市区町村", "地域と目的からさがせます"]))

    # ---------- サービス別
    for c in codes:
        name, short, slug = SERVICES[c]
        path = f"s/{slug}/"
        rel = "../../"
        ser = [n_at(c, p) for p in periods]
        cur, pv = ser[-1], ser[-2]
        ya = n_at(c, year_ago)
        fi = next(i for i, v in enumerate(ser) if v)
        L, P_ = S[c][latest], S[c].get(prev)
        rates = {pi: pct(L["pref"].get(pi, 0), pref_at(c, year_ago, pi)) for pi in range(47)}
        titles = {pi: f"{PREFS[pi]} {L['pref'].get(pi, 0):,}件" + (f"（1年で{rates[pi]:+.1f}%）" if rates[pi] is not None else "") for pi in range(47)}
        links = {pi: href(rel, ps_path(pi, c)) for pi in range(47)}
        rv = [v for v in rates.values() if v is not None] or [0]
        group = next(g for g, cs in GROUPS if c in cs)
        hero = f"""<div>
  {crumbs(rel, [(short, None)])}
  <div class="eyebrow" style="margin-top:12px">{E(group)}　{E(LATEST_LABEL)}時点</div>
  <h1>{E(name)}の事業所数ランキング</h1>
  <p class="lede">{E(DESC.get(c, ""))}</p>
  <div class="big"><div><span class="n">{cur:,}</span><span class="u">事業所</span></div>
    <div class="meta">{f'<span>半年で <b>{delta(cur - pv)}</b></span>' if pv is not None else ''}{f'<span>1年で <b>{delta(cur - ya)}</b></span>' if ya is not None and year_ago != prev else ''}{f'<span>{label(periods[fi])}の <b>{cur / ser[fi]:.2f}倍</b></span>' if fi < len(ser) - 1 else ''}</div></div>
</div>
{tilemap(rates, links, titles, f"都道府県別、1年間の事業所数の増加率。タップでその都道府県の{short}のページへ。", f"{min(rv):+.1f}%", f"{max(rv):+.1f}%")}"""
        corp_cur = collections.Counter(o["corp_key"] for o in L["offices"].values())
        corp_prev = collections.Counter(o["corp_key"] for o in P_["offices"].values()) if P_ else collections.Counter()
        cnames = {}
        for src in (P_, L):
            if src:
                for o in src["offices"].values():
                    cnames[o["corp_key"]] = o["corp"]
        corp = sorted(([cnames[k], corp_cur.get(k, 0), corp_prev.get(k, 0), href(rel, corp_path(k)) if corp_path(k) else ""] for k in set(corp_cur) | set(corp_prev)),
                      key=lambda x: -max(x[1], x[2]))
        corp = [x for x in corp if x[1] >= 5 or x[2] >= 5 or abs(x[1] - x[2]) >= 2][:300]

        def office_row(o, no=None):
            mk = next(iter(o["munis"]), None)
            fac = href(rel, fac_path(no)) if no and fac_path(no) else ""
            return [display_name(o) if o["houses"] else o["name"], o["corp"], mk[1] if mk else "",
                    o["p"], href(rel, muni_path(*mk)) if mk else "", fac]

        newl = [office_row(L["offices"][k], k) for k in sorted(new_nos[c])]
        gone = [office_row(P_["offices"][k]) for k in sorted(set(P_["offices"]) - set(L["offices"]))] if P_ else []
        munis = [[mk[1], mk[0], L["muni"].get(mk, 0), P_["muni"].get(mk, 0) if P_ else 0, href(rel, muni_path(*mk))]
                 for mk in set(L["muni"]) | (set(P_["muni"]) if P_ else set())]
        data = dict(cur=LATEST_LABEL, prev=label(prev), P=PREFS,
                    pref=[[PREFS[pi], L["pref"].get(pi, 0), P_["pref"].get(pi, 0) if P_ else 0, links[pi]] for pi in range(47)],
                    muni=munis, corp=corp, new=newl, gone=gone)
        blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        kpis = [("運営法人", len(corp_cur), "法人"), ("半年の新規掲載", len(newl), "件"), ("半年の掲載終了", len(gone), "件")]
        kpi_html = "".join(f'<div class="kpi"><span class="k">{k}</span><span class="v">{v:,}<small>{u}</small></span></div>' for k, v, u in kpis)
        siblings = [x for g, cs in GROUPS if c in cs for x in cs if x in S and x != c]
        sib = "".join(f'<a href="{href(rel, "s/" + SERVICES[x][2] + "/")}"><span>{E(SERVICES[x][1])}</span><span class="c">{S[x][latest]["n"]:,}</span></a>' for x in siblings)
        by_pref_m = collections.defaultdict(list)
        for mk, n in L["muni"].items():
            by_pref_m[mk[0]].append((mk, n))
        area = "".join(
            f'<h3 class="area-h">{E(rname)}</h3>' + "".join(
                f'<details><summary>{PREFS[pi]}<span class="c">{L["pref"].get(pi, 0):,}件</span></summary><div class="pref-grid">'
                + "".join(f'<a href="{href(rel, ms_path(*mk, c))}"><span>{E(mk[1])}</span><span class="c">{n:,}</span></a>'
                          for mk, n in sorted(by_pref_m[pi], key=lambda x: (-x[1], x[0][1])))
                + '</div></details>'
                for pi in rng if by_pref_m[pi])
            for rname, rng in REGIONS)
        body = f"""
<section id="area"><h2>{E(short)}を地域からさがす</h2><p class="sec-sub">都道府県を開いて、市区町村を選んでください。数字は事業所の数です。<a href="{href(rel, "data/near/")}?s={c}">いまいる場所や住所から、近い順にさがす</a></p>
<div class="dir area">{area}</div></section>
<section><div class="kpis">{kpi_html}</div></section>
<section><h2>ランキング</h2>
  <div class="tabs" id="rk-tabs" role="tablist" aria-label="ランキングの種類">
    <button role="tab" data-tab="pref" aria-selected="true">都道府県</button>
    <button role="tab" data-tab="muni" aria-selected="false">市区町村</button>
    <button role="tab" data-tab="corp" aria-selected="false">運営法人</button>
    <button role="tab" data-tab="new" aria-selected="false">新規掲載</button>
    <button role="tab" data-tab="gone" aria-selected="false">掲載終了</button>
  </div>
  <div class="controls">
    <div class="seg" id="rk-sort" role="group" aria-label="並び順">
      <button data-sort="count" aria-pressed="true">事業所数順</button>
      <button data-sort="inc" aria-pressed="false">増加数順</button>
      <button data-sort="dec" aria-pressed="false">減少数順</button>
    </div>
    <select id="rk-pref" aria-label="都道府県で絞り込む"><option value="-1">全国</option></select>
  </div>
  <p class="note" id="rk-note"></p>
  <ol class="rank" id="rk-list"></ol>
  <button class="more" id="rk-more" hidden>さらに表示</button>
</section>
<section><h2>全国の事業所数の推移</h2>{trend_chart(periods, ser)}</section>
{f'<section><h2>同じ分類のサービス</h2><div class="pref-grid">{sib}</div></section>' if sib else ''}"""
        scripts = f'<script id="rank-data" type="application/json">{blob}</script>\n<script src="{rel}assets/rank.js" defer></script>'
        page(path, f"{name}の事業所数ランキング（都道府県・市区町村・法人別）",
             f"{name}の事業所は全国に{cur:,}件（{LATEST_LABEL}時点）。都道府県・市区町村・運営法人別の事業所数と半年間の増減、新規掲載の事業所を毎回更新。",
             hero, body, scripts, split=True,
             og=og_image(f"s/{slug}", group, f"{name}の事業所", cur, "か所",
                         [f"半年で{cur - pv:+,}" if pv is not None else "", f"いちばん多いのは{PREFS[max(range(47), key=lambda i: L['pref'].get(i, 0))]}", "都道府県・市区町村・法人別"]))

    # ---------- 都道府県
    for pi in range(47):
        pref = PREFS[pi]
        path = f"p/{PREF_SLUGS[pi]}/"
        rel = "../../"
        ptot = [pref_total[p][pi] if any(p in S[c] for c in codes) else None for p in periods]
        cur, pv = ptot[-1], ptot[-2]
        rank = sorted(range(47), key=lambda i: -pref_total[latest][i]).index(pi) + 1
        hero = f"""<div>
  {crumbs(rel, [(pref, None)])}
  <div class="eyebrow" style="margin-top:12px">{E(LATEST_LABEL)}時点</div>
  <h1>{E(pref)}の障害福祉事業所</h1>
  <div class="big"><div><span class="n">{cur:,}</span><span class="u">事業所</span></div>
    <div class="meta"><span>半年で <b>{delta(cur - pv)}</b></span><span>全国 <b>{rank}位</b> / 47</span></div></div>
</div>"""
        rows = []
        for gname, cs in GROUPS:
            gr = []
            for c in cs:
                if c not in S:
                    continue
                ser = [pref_at(c, p, pi) for p in periods]
                v, v0 = ser[-1], ser[-2]
                nat_rank = sorted(range(47), key=lambda i: -S[c][latest]["pref"].get(i, 0)).index(pi) + 1
                gr.append(f'<tr><td class="name"><a href="{href(rel, ps_path(pi, c))}">{E(SERVICES[c][1])}</a></td>'
                          f'<td class="n">{v:,}</td><td class="r">{delta(v - v0) if v0 is not None else ""}</td>'
                          f'<td class="r tnum">{nat_rank}位</td><td>{spark(ser, 64, 22)}</td></tr>')
            if gr:
                rows.append(f'<tr class="grp"><td colspan="5">{E(gname)}</td></tr>' + "".join(gr))
        pm = sorted((mk for mk in all_munis if mk[0] == pi), key=lambda mk: -muni_total[latest][mk])
        mmax = max([muni_total[latest][mk] for mk in pm] or [1])
        top3 = ["33", "46", "65"]
        mrows = "".join(
            f'<tr><td class="name"><a href="{href(rel, muni_path(*mk))}">{E(mk[1])}</a></td><td class="n">{muni_total[latest][mk]:,}</td>'
            f'<td class="r">{delta(muni_total[latest][mk] - muni_total[prev][mk])}</td>'
            + "".join(f'<td class="r tnum">{S[c][latest]["muni"].get(mk, 0) if c in S else 0:,}</td>' for c in top3)
            + f'<td class="bar-cell"><div class="bar"><i style="width:{muni_total[latest][mk] / mmax * 100:.1f}%"></i></div></td></tr>'
            for mk in pm)
        body = f"""
<section><h2>サービス別の事業所数</h2><p class="sec-sub">サービス名を押すと、{E(pref)}内の市区町村別・法人別の内訳が見られます。増減は{E(label(prev))}との比較、順位は全国47都道府県の中での順位です。</p>
<div class="table-wrap"><table><thead><tr><th>サービス</th><th class="r">事業所数</th><th class="r">半年の増減</th><th class="r">全国順位</th><th class="r">推移</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>
<section><h2>市区町村別の事業所数</h2><p class="sec-sub">全サービスの延べ事業所数の多い順です。市区町村名から、事業所の一覧が見られます。</p>
<div class="table-wrap"><table><thead><tr><th>市区町村</th><th class="r">延べ</th><th class="r">半年</th><th class="r">GH</th><th class="r">就労B</th><th class="r">放デイ</th><th></th></tr></thead><tbody>{mrows}</tbody></table></div>
<p class="note">GH＝グループホーム（共同生活援助）、就労B＝就労継続支援B型、放デイ＝放課後等デイサービス。</p></section>
<section><h2>{E(pref)}の事業所数の推移</h2>{trend_chart(periods, ptot)}</section>"""
        ptop = sorted(((S[c][latest]["pref"].get(pi, 0), c) for c in codes), reverse=True)[:3]
        pref_og = og_image(f"p/{PREF_SLUGS[pi]}", "都道府県", f"{pref}の障害福祉", cur, "か所",
                           [f"{SERVICES[c][1]} {n:,}か所" for n, c in ptop])
        page(path, f"{pref}の障害福祉事業所数（サービス別・市区町村別）",
             f"{pref}の障害福祉サービス事業所は{cur:,}件（{LATEST_LABEL}時点、延べ）。グループホーム・就労支援・放課後等デイなどサービス別、市区町村別の事業所数と増減。",
             hero, body, og=pref_og)

    # ---------- 都道府県 × サービス
    for c in codes:
        name, short, slug = SERVICES[c]
        L, P_ = S[c][latest], S[c].get(prev)
        nat_order = sorted(range(47), key=lambda i: -L["pref"].get(i, 0))
        by_pref_cur = collections.defaultdict(list)
        for no, o in L["offices"].items():
            by_pref_cur[o["p"]].append((no, o))
        by_pref_prev = collections.defaultdict(list)
        if P_:
            for no, o in P_["offices"].items():
                by_pref_prev[o["p"]].append((no, o))
        for pi in range(47):
            pref = PREFS[pi]
            path = ps_path(pi, c)
            rel = "../../../../"
            ser = [pref_at(c, p, pi) for p in periods]
            cur, pv = ser[-1], ser[-2]
            ya = pref_at(c, year_ago, pi)
            nat_rank = nat_order.index(pi) + 1
            hero = f"""<div>
  {crumbs(rel, [(pref, href(rel, f"p/{PREF_SLUGS[pi]}/")), (short, None)])}
  <div class="eyebrow" style="margin-top:12px">{E(pref)}　{E(LATEST_LABEL)}時点</div>
  <h1>{E(pref)}の{E(name)}</h1>
  <p class="lede">{E(DESC.get(c, ""))}</p>
  <div class="big"><div><span class="n">{cur:,}</span><span class="u">事業所</span></div>
    <div class="meta">{f'<span>半年で <b>{delta(cur - pv)}</b></span>' if pv is not None else ''}{f'<span>1年で <b>{delta(cur - ya)}</b></span>' if ya is not None and year_ago != prev else ''}<span>全国 <b>{nat_rank}位</b> / 47</span></div></div>
</div>"""
            cur_offs, prev_offs = by_pref_cur[pi], by_pref_prev[pi]
            cur_nos = {no for no, _ in cur_offs}
            prev_nos = {no for no, _ in prev_offs}
            new_here = sorted(((no, o) for no, o in cur_offs if no in new_nos[c]), key=lambda x: x[1]["name"])
            gone_here = sorted(((no, o) for no, o in prev_offs if no not in cur_nos), key=lambda x: x[1]["name"])
            corp_c = collections.Counter(o["corp_key"] for _, o in cur_offs)
            corp_p = collections.Counter(o["corp_key"] for _, o in prev_offs)
            cname = {o["corp_key"]: o["corp"] for _, o in prev_offs + cur_offs}
            kpis = [("運営法人", len(corp_c), "法人"), ("半年の新規掲載", len(new_here), "件"), ("半年の掲載終了", len(gone_here), "件")]
            kpi_html = "".join(f'<div class="kpi"><span class="k">{k}</span><span class="v">{v:,}<small>{u}</small></span></div>' for k, v, u in kpis)

            mks = sorted({mk for mk in L["muni"] if mk[0] == pi} | ({mk for mk in P_["muni"] if mk[0] == pi} if P_ else set()),
                         key=lambda mk: (-L["muni"].get(mk, 0), mk[1]))
            mmax = max([L["muni"].get(mk, 0) for mk in mks] or [1]) or 1
            mrows = "".join(
                f'<tr><td class="r tnum">{i + 1}</td><td class="name"><a href="{href(rel, ms_path(*mk, c) if L["muni"].get(mk) else muni_path(*mk))}">{E(mk[1])}</a></td>'
                f'<td class="n">{L["muni"].get(mk, 0):,}</td><td class="r">{delta(L["muni"].get(mk, 0) - (P_["muni"].get(mk, 0) if P_ else 0))}</td>'
                f'<td class="bar-cell"><div class="bar"><i style="width:{L["muni"].get(mk, 0) / mmax * 100:.1f}%"></i></div></td></tr>'
                for i, mk in enumerate(mks))
            corps = sorted(set(corp_c) | set(corp_p), key=lambda k: (-corp_c.get(k, 0), cname[k]))[:20]
            crows = "".join(
                f'<tr><td class="r tnum">{i + 1}</td><td class="name">{corp_link(rel, k, cname[k])}{CORP_CHIP if not corp_p.get(k) and P_ else ""}</td>'
                f'<td class="n">{corp_c.get(k, 0):,}</td><td class="r">{delta(corp_c.get(k, 0) - corp_p.get(k, 0))}</td></tr>'
                for i, k in enumerate(corps) if corp_c.get(k, 0) >= 2 or corp_p.get(k, 0) >= 2)

            def office_li(o, fac=None):
                mk = next(iter(o["munis"]), None)
                place = f'<a href="{href(rel, muni_path(*mk))}">{E(mk[1])}</a>' if mk else ""
                nm = f'<a href="{fac}">{E(display_name(o))}</a>' if fac else E(o["name"])
                return f'<li><b>{nm}</b><span>{E(o["corp"])}{"｜" + place if place else ""}</span></li>'

            new_html = "".join(office_li(o, href(rel, fac_path(no)) if fac_path(no) else None) for no, o in new_here)
            fresh_sec = ""
            if c == GH:
                fr = sorted(((no, o) for no, o in cur_offs if no in FRESH),
                            key=lambda x: (FRESH[x[0]] != latest, next(iter(x[1]["munis"]), (0, ""))[1], display_name(x[1])))
                def fresh_li(no, o):
                    mk = next(iter(o["munis"]), None)
                    place = f'<a href="{href(rel, muni_path(*mk))}">{E(mk[1])}</a>' if mk else ""
                    fp = fac_path(no)
                    nm = f'<a href="{href(rel, fp)}">{E(display_name(o))}</a>' if fp else E(display_name(o))
                    return f'<li><b>{nm}{fresh_chip(no)}</b><span>{E(o["corp"])}{"｜" + place if place else ""}</span></li>'
                items = "".join(fresh_li(no, o) for no, o in fr)
                fresh_sec = (f'<section id="fresh"><h2>最近できた{E(pref)}のグループホーム</h2>'
                             f'<p class="sec-sub">この1年で新しく公表データに載ったグループホームです（{len(fr):,}件）。できたばかりの事業所は入居者を募集していることが多いため、入居先を探す手がかりになります。空き状況は各事業所にお問い合わせください。</p>'
                             + (f'<div class="dir"><details open><summary>1年以内に新規掲載<span class="c">{len(fr):,}件</span></summary><ul>{items}</ul></details></div>' if fr else '<p class="note">この1年で新しく載ったグループホームはありません。</p>')
                             + '</section>')
            gone_html = "".join(office_li(o) for _, o in gone_here)
            others = "".join(
                f'<a href="{href(rel, ps_path(i, c))}"><span>{PREFS[i]}</span><span class="c">{L["pref"].get(i, 0):,}</span></a>'
                for i in range(47) if i != pi)
            siblings = "".join(
                f'<a href="{href(rel, ps_path(pi, x))}"><span>{E(SERVICES[x][1])}</span><span class="c">{S[x][latest]["pref"].get(pi, 0):,}</span></a>'
                for x in codes if x != c)
            body = f"""
<section><div class="kpis">{kpi_html}</div></section>
{fresh_sec}
<section><h2>市区町村別の{E(short)}</h2><p class="sec-sub">{E(pref)}内の事業所数の多い順です。増減は{E(label(prev))}との比較です。市区町村名から、その地域の{E(short)}の一覧が見られます。</p>
{f'<div class="table-wrap"><table><thead><tr><th class="r">順位</th><th>市区町村</th><th class="r">事業所数</th><th class="r">半年の増減</th><th></th></tr></thead><tbody>{mrows}</tbody></table></div>' if mrows else '<p class="note">この都道府県には、市区町村が特定できる事業所の掲載がありません。</p>'}</section>
{f'<section><h2>{E(pref)}で{E(short)}を多く運営する法人</h2><p class="sec-sub">2事業所以上を運営する法人の上位です。</p><div class="table-wrap"><table><thead><tr><th class="r">順位</th><th>法人</th><th class="r">事業所数</th><th class="r">半年の増減</th></tr></thead><tbody>{crows}</tbody></table></div></section>' if crows else ''}
<section><h2>{"この半年の掲載終了" if c == GH else "この半年の新規掲載と掲載終了"}</h2><p class="sec-sub">{E(label(prev))}から{E(LATEST_LABEL)}までの変化です。掲載の有無で判定しているため、実際の開設・廃止日とは一致しない場合があります。</p>
<div class="dir">
  {"" if c == GH else f'<details{" open" if 0 < len(new_here) <= 30 else ""}><summary>新規掲載<span class="c">{len(new_here):,}件</span></summary>{f"<ul>{new_html}</ul>" if new_html else ""}</details>'}
  <details><summary>掲載終了<span class="c">{len(gone_here):,}件</span></summary>{f"<ul>{gone_html}</ul>" if gone_html else ""}</details>
</div></section>
<section><h2>{E(pref)}の{E(short)}の推移</h2>{trend_chart(periods, ser)}</section>
<section><h2>ほかの都道府県の{E(short)}</h2><p class="sec-sub"><a href="{href(rel, f"s/{slug}/")}">全国のランキングを見る</a></p><div class="pref-grid">{others}</div></section>
<section><h2>{E(pref)}のほかのサービス</h2><div class="pref-grid">{siblings}</div></section>"""
            page(path, f"{pref}の{name}の事業所数（市区町村別・法人別）",
                 f"{pref}の{name}の事業所は{cur:,}件（{LATEST_LABEL}時点、全国{nat_rank}位）。市区町村別・運営法人別の事業所数と、半年間の新規掲載・掲載終了の事業所。",
                 hero, body, og=f"og/p/{PREF_SLUGS[pi]}.png")

    # ---------- 市区町村
    order = {c: i for i, c in enumerate(codes)}
    pref_munis = collections.defaultdict(list)
    for mk in all_munis:
        pref_munis[mk[0]].append(mk)
    for mk in all_munis:
        pi, mname = mk
        pref = PREFS[pi]
        path = muni_path(pi, mname)
        rel = "../../../"
        cur, pv = muni_total[latest][mk], muni_total[prev][mk]
        siblings = pref_munis[pi]
        prank = sorted(siblings, key=lambda m: -muni_total[latest][m]).index(mk) + 1
        hero = f"""<div>
  {crumbs(rel, [(pref, href(rel, f"p/{PREF_SLUGS[pi]}/")), (mname, None)])}
  <div class="eyebrow" style="margin-top:12px">{E(pref)}　{E(LATEST_LABEL)}時点</div>
  <h1>{E(mname)}の障害福祉事業所</h1>
  <div class="big"><div><span class="n">{cur:,}</span><span class="u">事業所</span></div>
    <div class="meta"><span>半年で <b>{delta(cur - pv)}</b></span><span>{E(pref)}内 <b>{prank}位</b> / {len(siblings)}</span></div></div>
  <p class="since">{f'<a href="{href(rel, kurashi_path(pi, mname))}">障がいのある方のくらしやすさ（分野ごとの充実度）</a>　' if kurashi_ok(mk, siblings) else ""}<a href="{href(rel, matome_path(pi, mname))}">お仕事で使う方へ：{E(mname)}のまとめ（印刷できます）</a></p>
</div>"""
        rows, dirs = [], []
        for c in sorted((c for c in codes if S[c][latest]["muni"].get(mk) or (prev in S[c] and S[c][prev]["muni"].get(mk))), key=order.get):
            ser = [muni_at(c, p, mk) for p in periods]
            v, v0 = ser[-1], ser[-2]
            within = sorted(siblings, key=lambda m: -S[c][latest]["muni"].get(m, 0))
            r_in = within.index(mk) + 1 if v else None
            rows.append(f'<tr><td class="name"><a href="{href(rel, ms_path(pi, mname, c) if v else ps_path(pi, c))}">{E(SERVICES[c][1])}</a></td>'
                        f'<td class="n">{v:,}</td><td class="r">{delta(v - v0) if v0 is not None else ""}</td>'
                        f'<td class="r tnum">{f"{r_in}位" if r_in else "－"}</td><td>{spark(ser, 64, 22)}</td></tr>')
            offs = [(no, o) for no, o in S[c][latest]["offices"].items() if mk in o["munis"]]
            if offs:
                offs.sort(key=lambda x: (0 if c == GH and x[0] in FRESH else 1, x[1]["munis"][mk][0]))
                def nm(no, o):
                    fp = fac_path(no)
                    t = E(o["munis"][mk][0])
                    return f'<a href="{href(rel, fp)}">{t}</a>' if fp else t
                lis = "".join(
                    f'<li><b>{nm(no, o)}{fresh_chip(no) if c == GH else (NEW_CHIP if no in new_nos[c] else "")}</b>'
                    f'<span>{E(o["corp"])}</span><span>{E(join_addr(mname, o["munis"][mk][1]))}</span></li>'
                    for no, o in offs)
                lis += f'<li class="more-link"><a href="{href(rel, ms_path(pi, mname, c))}">{E(mname)}の{E(SERVICES[c][1])}のページへ</a></li>'
                if c == GH:
                    dirs.insert(0, f'<details id="group-home" open><summary>{E(SERVICES[c][1])}<span class="c">{len(offs):,}件</span></summary><ul>{lis}</ul></details>')
                else:
                    dirs.append(f'<details><summary>{E(SERVICES[c][1])}<span class="c">{len(offs):,}件</span></summary><ul>{lis}</ul></details>')
        near = "".join(f'<a href="{href(rel, muni_path(*m))}"><span>{E(m[1])}</span><span class="c">{muni_total[latest][m]:,}</span></a>'
                       for m in sorted(siblings, key=lambda m: -muni_total[latest][m]) if m != mk)
        ido_link = (f'<p class="sec-sub">外出の付きそいは<a href="{href(rel, path + IDO_SLUG + "/")}">{E(mname)}の移動支援（ガイドヘルプ）</a>のページにまとめています。</p>'
                    if any(S[c][latest]["muni"].get(mk) for c in IDO_CODES if c in S) else "")
        fresh_n = sum(1 for no, o in S[GH][latest]["offices"].items() if no in FRESH and mk in o["munis"]) if GH in S else 0
        story_html = story.muni_story(
            mname=mname, pref=pref, mk=mk, siblings=siblings, codes=codes, S=S, latest=latest, prev=prev,
            year_ago=year_ago, latest_label=LATEST_LABEL, muni_total=muni_total, pref_total=pref_total,
            mpop=pop_of(pi, mname), ppop=POP_PREF.get(pi), fresh_n=fresh_n, services=SERVICES, gh=GH, label=label)
        story_sec = (f'<section class="story"><h2>{E(mname)}の障害福祉のいま</h2>{story_html}'
                     f'<p class="note">{E(LATEST_LABEL)}時点の国の公表データ（WAM NET）から、ジモふくがまとめました。件数は延べ数です。</p></section>') if story_html else ""
        body = f"""
{story_sec}
<section><h2>{E(mname)}の事業所一覧</h2><p class="sec-sub">事業所名を押すと、電話番号や地図のある詳しいページへ移れます。「新規掲載」の印があるグループホームは最近できた事業所で、入居者を募集している可能性があるため先頭に並べています。ほかのサービスは、サービス名を押すと一覧が開きます。</p>
<div class="dir">{"".join(dirs)}</div>{ido_link}</section>
<section><h2>{E(mname)}のサービス別の事業所数</h2><p class="sec-sub">サービス名を押すと、{E(mname)}のそのサービスの事業所が見られます。増減は{E(label(prev))}との比較、順位は{E(pref)}内の市区町村の中での順位です。</p>
<div class="table-wrap"><table><thead><tr><th>サービス</th><th class="r">事業所数</th><th class="r">半年の増減</th><th class="r">県内順位</th><th class="r">推移</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>
<section><h2>{E(pref)}のほかの市区町村</h2><div class="pref-grid">{near}</div></section>"""
        top = sorted(((S[c][latest]["muni"].get(mk, 0), c) for c in codes), reverse=True)[:3]
        tops = "・".join(f"{SERVICES[c][1]}{n}件" for n, c in top if n)
        page(path, f"{mname}（{pref}）の障害福祉事業所一覧と数の推移",
             f"{pref}{mname}の障害福祉サービス事業所は{cur:,}件（{LATEST_LABEL}時点、延べ）。{tops}など。サービス別の事業所数・増減と事業所の一覧。",
             hero, body, og=og_image(f"m/{PREF_SLUGS[pi]}/{mname}", pref, f"{mname}の障害福祉", cur, "か所",
                                     [f"{SERVICES[c][1]} {n:,}か所" for n, c in top if n]))

    # ---------- 市区町村 × サービス
    build_muni_services(S, codes, periods, latest, prev, new_nos, pref_munis)
    build_ido(S, codes, latest)

    # ---------- お仕事で使う方へ（データ）
    build_data(S, codes, periods, latest, prev, year_ago, new_nos)
    build_matome(S, codes, periods, latest, prev, year_ago, new_nos)
    build_kurashi(S, codes, periods, latest, prev)
    build_corps(S, codes, periods, latest, prev, new_nos)
    build_near(S, codes, latest)
    build_privacy()
    build_contact()
    build_start(S, codes, latest)
    build_kit()
    build_about(codes)
    build_news()
    build_saved()
    build_reports(S, codes, periods)
    build_guides(S, codes, periods)
    build_kouchin(S, periods[-1])

    # ---------- 事業所ページ
    build_facilities(S, codes, periods, latest, new_nos)
    build_aki()   # 事業所ページで集めたグループホームの一覧（AKI_GH）を使うので、事業所ページのあと
    jobs.build(page, crumbs, PAGES, SITE_NAME)   # 求人（scripts/jobs.py）。事業所の方が自分で送り、運営者が確かめて載せる（PHP は site/kyujin/）

    draw_og_images()

    # ---------- 404・sitemap・robots
    nf = (OUT / "index.html").read_text(encoding="utf-8")
    base_path = urllib.parse.urlparse(SITE_URL).path.rstrip("/") + "/"
    nf = nf.replace("<head>", f'<head>\n<base href="{base_path}">', 1)
    (OUT / "404.html").write_text(nf, encoding="utf-8")
    # sitemap は1ファイル5万件までなので、分けて書き、sitemap.xml をその目次にする
    # ページの種類ごとにファイルを分けると、Search Console の「ページ」で種類ごとに登録された数が見られる
    chunk = 40000
    by_kind = collections.defaultdict(list)
    for p in PAGES:
        by_kind[sitemap_kind(p)].append(p)
    parts = []
    for kind in sorted(by_kind, key=lambda k: SITEMAP_KINDS.index(k)):
        ps = by_kind[kind]
        for i in range(0, len(ps), chunk):
            urls = "".join(f"<url><loc>{E(SITE_URL + '/' + urllib.parse.quote(p))}</loc></url>\n" for p in ps[i:i + chunk])
            name = f"sitemap-{kind}-{i // chunk + 1}.xml"
            (OUT / name).write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n', encoding="utf-8")
            parts.append(name)
        print(f"sitemap {kind}: {len(ps):,}")
    maps = "".join(f"<sitemap><loc>{SITE_URL}/{n}</loc></sitemap>\n" for n in parts)
    (OUT / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{maps}</sitemapindex>\n', encoding="utf-8")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n", encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    print(f"ページ数: {len(PAGES):,}")


SITEMAP_KINDS = ["top", "service", "pref", "muni", "muni-service", "facility", "corp", "data", "report", "guide"]


def sitemap_kind(path):
    """sitemap の分け方。top=トップ、service=サービス別、pref=都道府県、muni=市区町村、muni-service=市区町村×サービス、
    facility=事業所、corp=法人、data=お仕事で使う方へ・くらしやすさ、report=レポート、guide=はじめての方へ・運営者などの案内。"""
    seg = path.split("/")[:-1]
    if not seg:
        return "top"
    if seg[0] == "p":
        if len(seg) == 2 or (len(seg) >= 3 and seg[2] == "s"):
            return "pref"
        return "muni" if len(seg) == 3 else "muni-service"
    return {"s": "service", "f": "facility", "c": "corp", "data": "data", "kurashi": "data", "report": "report"}.get(seg[0], "guide")


def join_addr(mname, addr):
    """市区町村名と番地をつなぐ。番地の側に市区町村名が入っているデータもあるので、重ねない。"""
    return addr if addr.startswith(mname) else mname + addr


def svc_label(c):
    return "グループホーム" if c == GH else SERVICES[c][0]


def build_muni_services(S, codes, periods, latest, prev, new_nos, pref_munis):
    """市区町村 × サービスのページ。「札幌市 就労継続支援B型」のように探す人が多い組み合わせ。"""
    rel = "../../../../"
    count = 0
    for c in codes:
        name, short, slug = SERVICES[c]
        sname = SEARCH_NAME.get(c, name)
        L, P_ = S[c][latest], S[c].get(prev)
        by_muni = collections.defaultdict(list)
        for no, o in L["offices"].items():
            for mk in o["munis"]:
                by_muni[mk].append((no, o))
        for mk, offs in by_muni.items():
            pi, mname = mk
            pref = PREFS[pi]
            cur = L["muni"].get(mk, 0)
            pv = P_["muni"].get(mk, 0) if P_ else None
            ser = [S[c][p]["muni"].get(mk, 0) if p in S[c] else None for p in periods]
            within = sorted((m for m in pref_munis[pi] if L["muni"].get(m)), key=lambda m: -L["muni"].get(m, 0))
            r_in = within.index(mk) + 1
            offs.sort(key=lambda x: (0 if c == GH and x[0] in FRESH else 1 if x[0] in new_nos[c] else 2, x[1]["munis"][mk][0]))

            def li(no, o):
                fp = fac_path(no)
                t = E(o["munis"][mk][0])
                chip = fresh_chip(no) if c == GH else (NEW_CHIP if no in new_nos[c] else "")
                wage = f'<span class="wage">{E(wage_text(no))}</span>' if c == B_CODE and no in KOUCHIN else ""
                chip += hyoka_chip(no, c)
                return (f'<li{" class=has-fav" if fp else ""}{li_attrs(no, o, c, no in new_nos[c])}><b>{f"""<a href="{href(rel, fp)}">{t}</a>""" if fp else t}{chip}</b>{fav_btn(no, o["munis"][mk][0]) if fp else ""}'
                        f'<span>{corp_link(rel, o["corp_key"], o["corp"])}</span><span>{E(join_addr(mname, o["munis"][mk][1]))}</span>{wage}{when_html(o)}</li>')
            items = "".join(li(no, o) for no, o in offs)
            n_new = sum(1 for no, _ in offs if no in new_nos[c])
            hero = f"""<div>
  {crumbs(rel, [(pref, href(rel, f"p/{PREF_SLUGS[pi]}/")), (mname, href(rel, muni_path(pi, mname))), (short, None)])}
  <div class="eyebrow" style="margin-top:12px">{E(pref)}{E(mname)}　{E(LATEST_LABEL)}時点</div>
  <h1>{E(mname)}の{E(sname)}</h1>
  <p class="lede">{E(DESC.get(c, ""))}</p>
  <div class="big"><div><span class="n">{cur:,}</span><span class="u">事業所</span></div>
    <div class="meta">{f'<span>半年で <b>{delta(cur - pv)}</b></span>' if pv is not None else ''}<span>{E(pref)}内 <b>{r_in}位</b> / {len(within)}</span></div></div>
</div>"""
            near = "".join(f'<a href="{href(rel, ms_path(*m, c))}"><span>{E(m[1])}</span><span class="c">{L["muni"][m]:,}</span></a>'
                           for m in within if m != mk)
            others = "".join(f'<a href="{href(rel, ms_path(pi, mname, x))}"><span>{E(SERVICES[x][1])}</span><span class="c">{S[x][latest]["muni"][mk]:,}</span></a>'
                             for x in codes if x != c and S[x][latest]["muni"].get(mk))
            fresh_note = "「新規掲載」の印がある事業所は最近できた事業所で、入居者を募集している可能性があるため先頭に並べています。" if c == GH else "「新規掲載」の印は、この半年で新しく公表データに載った事業所です。"
            # 人口あたりの数を県全体とくらべる一文。ページごとに中身が変わり、地域の様子もつかめる
            mpop, ppop = pop_of(pi, mname), POP_PREF.get(pi)
            density, per = "", None
            if mpop and ppop and L["pref"].get(pi):
                a, b = cur / mpop * 10000, L["pref"][pi] / ppop * 10000
                per = (a, b)
                cmp_ = "より多め" if a > b * 1.15 else "より少なめ" if a < b * 0.85 else "と同じくらい"
                density = (f'<p class="density">{E(mname)}の{E(short)}は、人口1万人あたり<b>{a:.1f}か所</b>です。'
                           f'{E(pref)}全体（{b:.1f}か所）{cmp_}です。</p>')
            ido = (f'<p class="sec-sub">外出の付きそいを探している方は、<a href="{href(rel, muni_path(pi, mname) + IDO_SLUG + "/")}">{E(mname)}の移動支援（ガイドヘルプ）</a>のページもご覧ください。</p>'
                   if c in IDO_CODES else "")
            near_url = f'{href(rel, "data/near/")}?s={c}&amp;p={pi}&amp;m={urllib.parse.quote(mname)}'
            many = len(offs) >= 5
            tools = (f'<div class="list-tools">'
                     + (f'<input id="flt" class="filter" type="search" placeholder="名前・住所・法人でしぼりこむ" aria-label="事業所をしぼりこむ" data-target="#flt-list"><span class="note" id="flt-note" aria-live="polite"></span>' if many else '')
                     + f'<a class="near-link" href="{near_url}">住所やいまいる場所から近い順に見る</a></div>'
                     + (sort_tools(c) if many else ''))
            n_wage = sum(1 for no, _ in offs if no in KOUCHIN) if c == B_CODE else 0
            wage_note = ""
            if n_wage:
                ws = sorted(KOUCHIN[no]["yen"] for no, _ in offs if no in KOUCHIN)
                k0 = next(KOUCHIN[no] for no, _ in offs if no in KOUCHIN)
                wage_note = (f'<p class="sec-sub">平均工賃（利用者に支払った工賃の1人あたりの月平均）は、{E(KOUCHIN_PREF.get(k0["src"], pref))}が公表している{E(k0["year"])}の工賃実績から、'
                             f'事業所名で結びつけられた{n_wage}か所に出しています。この{n_wage}か所では、まん中の事業所が<b>月{ws[len(ws) // 2]:,}円</b>です。'
                             f'金額は事業所の作業や利用日数によって大きく変わるので、見学のときに確かめてください。'
                             + (lambda a: f'{a}も見られます。' if a else "")(kouchin_link(rel, k0["src"], f'{KOUCHIN_PREF.get(k0["src"], pref)}の工賃が高い事業所と市区町村ごとの平均'))
                             + '</p>')
            n_eval = sum(1 for no, _ in offs if hyoka_for(no, c))
            if n_eval:
                wage_note += (f'<p class="sec-sub"><span class="chip eval" style="margin-left:0">第三者評価</span> の印は、東京都の福祉サービス第三者評価を受けて結果が公表されている事業所です（{n_eval}か所）。'
                              f'受けるかどうかは事業所が決めるもので、印がないことはサービスがよくないという意味ではありません。評価の内容は各事業所のページからご覧ください。</p>')
            body = f"""
<section><h2>{E(mname)}の{E(short)}の一覧</h2>{density}<p class="sec-sub">{cur:,}か所の事業所があります。事業所名を押すと、電話番号や地図のある詳しいページへ移れます。{fresh_note}空き状況や費用などは、各事業所にお問い合わせください。</p>{wage_note}
{tools}{'<p class="callout aki-list-note" id="aki-list-note" hidden></p>' if c == GH else ""}
<div class="dir"><details open><summary>{E(short)}<span class="c">{len(offs):,}件</span></summary><ul id="flt-list">{items}</ul></details></div>{ido}{aki_cta(rel) if c == GH else ""}</section>
{job_ad("muni_service") if c in WORK_CODES else ""}
<section><h2>{E(mname)}で{E(short)}を使い始めるまで</h2>{flow_html(c, mname, rel)}</section>
{area_box(rel, pi, mname, c, per, cur - pv if pv is not None else None, n_new)}
<section><h2>{E(mname)}の{E(short)}の数の推移</h2>{trend_chart(periods, ser)}</section>
{f'<section><h2>{E(pref)}のほかの市区町村の{E(short)}</h2><p class="sec-sub"><a href="{href(rel, ps_path(pi, c))}">{E(pref)}の{E(short)}のまとめを見る</a></p><div class="pref-grid">{near}</div></section>' if near else ''}
{f'<section><h2>{E(mname)}のほかのサービス</h2><p class="sec-sub"><a href="{href(rel, muni_path(pi, mname))}">{E(mname)}の障害福祉事業所をすべて見る</a></p><div class="pref-grid">{others}</div></section>' if others else ''}"""
            new_txt = f"この半年で{n_new}か所が新しく載りました。" if n_new else ""
            page(ms_path(pi, mname, c), f"{mname}の{sname}一覧 {cur:,}か所（{pref}）",
                 f"{pref}{mname}の{sname}の事業所{cur:,}か所の一覧（{LATEST_LABEL}時点）。{new_txt}電話番号・地図・運営法人と、使い始めるまでの流れ。",
                 hero, body, (f'<script src="{rel}assets/filter.js" defer></script>' if len(offs) >= 5 else "")
                 + (f'<script src="{rel}assets/aki.js" defer></script>' if c == GH else ""), og=muni_og(pi, mname),
                 noindex=cur <= THIN_MUNI_SERVICE)
            count += 1
    print(f"市区町村×サービスのページ: {count:,}")


HM_RE = re.compile(r"(\d{1,2})[:：時](\d{2})?")


def open_days(closed: str):
    """定休日の文から、土曜・日曜に開いているか。わからないときは None。"""
    t = (closed or "").strip()
    if not t:
        return None, None
    if re.fullmatch(r"(なし|無し|無|年中無休|なし。?)", t):
        return True, True
    sat = "土" not in t
    sun = not re.search(r"日曜|^日|[土、・,，\s/／]日(?!数)", t)
    return sat, sun


def end_min(hours: str):
    """平日の時間の文から、終わる時刻（分）。"09:00-16:00" → 960。読めないときは None。"""
    hm = HM_RE.findall(hours or "")
    if len(hm) < 2:
        return None
    h, m = hm[-1]
    v = int(h) * 60 + int(m or 0)
    return v if 0 < v <= 24 * 60 else None


def li_attrs(no, o, c, is_new):
    """一覧のしぼりこみ・並べかえ（assets/filter.js）に使う印。"""
    a = []
    if is_new or (c == GH and no in FRESH):
        a.append('data-new="1"')
    sat, sun = open_days(o.get("closed"))
    if sat is not None:
        a.append(f'data-sat="{int(sat)}" data-sun="{int(sun)}"')
    e = end_min(o.get("hours"))
    if e:
        a.append(f'data-end="{e}"')
    if (o.get("cap") or "").isdigit():
        a.append(f'data-cap="{int(o["cap"])}"')
    if c == B_CODE and no in KOUCHIN:
        a.append(f'data-wage="{KOUCHIN[no]["yen"]}"')
    if c == GH:
        a.append(f'data-no="{E(no)}"')   # 空き情報（assets/aki.js）を結びつける
    return (" " + " ".join(a)) if a else ""


def when_html(o):
    """一覧に、平日の時間と定休日を短く出す。"""
    parts = []
    if o.get("hours"):
        parts.append(f"平日 {o['hours']}")
    if o.get("closed"):
        parts.append(f"休み {o['closed']}")
    if o.get("cap") and o["cap"].isdigit():
        parts.append(f"定員 {o['cap']}人")
    return f'<span class="when">{E("｜".join(parts))}</span>' if parts else ""


def sort_tools(c):
    """しぼりこみのボタンと並べかえ。中身のない項目は filter.js が隠す。"""
    opts = '<option value="">おすすめ順</option><option value="end">終わる時間が遅い順</option><option value="cap">定員の多い順</option>'
    if c == B_CODE:
        opts += '<option value="wage">平均工賃の高い順</option>'
    return ('<div class="sort-tools" id="sort-tools" hidden>'
            '<div class="chips" role="group" aria-label="しぼりこむ">'
            '<button type="button" data-only="sat" aria-pressed="false">土曜も開いている</button>'
            '<button type="button" data-only="sun" aria-pressed="false">日曜も開いている</button>'
            '<button type="button" data-only="late" aria-pressed="false">17時以降も</button>'
            '<button type="button" data-only="new" aria-pressed="false">新しく載った所</button>'
            + ('<button type="button" data-only="aki" aria-pressed="false" hidden>空きあり</button>' if c == GH else '')
            + '</div>'
            f'<label class="sort"><span>並べかえ</span><select id="sort-by">{opts}</select></label></div>')


def build_ido(S, codes, latest):
    """市区町村ごとの移動支援（ガイドヘルプ）のページ。

    移動支援は市区町村の地域生活支援事業で、WAM NET の公表データには入っていない。
    「〇〇区 移動支援」で探す人に、申し込み先と、移動支援もあわせて行うことが多い
    訪問系の事業所（同行援護・行動援護・重度訪問介護・居宅介護）を案内する。
    移動支援をしているかどうかはデータにないので、そう書いて事業所や窓口への確認をすすめる。
    """
    rel = "../../../../"
    cs = [c for c in IDO_CODES if c in codes]
    by_muni = collections.defaultdict(dict)
    for c in cs:
        for no, o in S[c][latest]["offices"].items():
            for mk in o["munis"]:
                by_muni[mk].setdefault(no, [o, []])[1].append(c)
    count = 0
    for mk, offs in by_muni.items():
        pi, mname = mk
        pref = PREFS[pi]
        w = madoguchi(mname)
        n = len(offs)
        rows = sorted(offs.items(), key=lambda x: (min(cs.index(c) for c in x[1][1]), x[1][0]["munis"][mk][0]))

        def li(no, o, svcs):
            fp = fac_path(no)
            t = E(o["munis"][mk][0])
            tags = "".join(f'<span class="chip">{E(SERVICES[c][1])}</span>' for c in svcs)
            return (f'<li><b>{f"""<a href="{href(rel, fp)}">{t}</a>""" if fp else t}{tags}</b>'
                    f'<span>{corp_link(rel, o["corp_key"], o["corp"])}</span><span>{E(join_addr(mname, o["munis"][mk][1]))}</span></li>')
        items = "".join(li(no, o, sv) for no, (o, sv) in rows)
        cnt = {c: S[c][latest]["muni"].get(mk, 0) for c in cs}
        svc_links = "".join(f'<a href="{href(rel, ms_path(pi, mname, c))}"><span>{E(SERVICES[c][1])}</span><span class="c">{cnt[c]:,}</span></a>'
                            for c in cs if cnt[c])
        hero = f"""<div>
  {crumbs(rel, [(pref, href(rel, f"p/{PREF_SLUGS[pi]}/")), (mname, href(rel, muni_path(pi, mname))), ("移動支援", None)])}
  <div class="eyebrow" style="margin-top:12px">{E(pref)}{E(mname)}　{E(LATEST_LABEL)}時点</div>
  <h1>{E(mname)}の移動支援（ガイドヘルプ）</h1>
  <p class="lede">一人での外出がむずかしい人に、ヘルパーが付きそって買い物や通院、余暇の外出などを手伝うサービスです。{E(mname)}で使うときの申し込み先と、近くの事業所をまとめました。</p>
  <div class="big"><div><span class="n">{n:,}</span><span class="u">事業所</span></div>
    <div class="meta"><span>外出の支援をしている訪問系の事業所</span></div></div>
</div>"""
        tools = (f'<div class="list-tools"><input id="flt" class="filter" type="search" placeholder="名前・住所・法人でしぼりこむ" aria-label="事業所をしぼりこむ" data-target="#flt-list">'
                 f'<span class="note" id="flt-note" aria-live="polite"></span></div>' if n > 10 else "")
        body = f"""
<section><h2>{E(mname)}で移動支援を使うには</h2>
<p>移動支援は、国の障害福祉サービスではなく、市区町村がそれぞれ決めて行う事業（地域生活支援事業）です。使える人、1か月に使える時間、利用料、使える外出の目的（通勤・通学などは対象外のことが多い）は、市区町村ごとに違います。</p>
<ol class="flow"><li>{E(w)}の障害福祉の窓口に、移動支援を使いたいと相談し、申請する。</li><li>決まった時間数などが書かれた通知（受給者証など）を受け取る。</li><li>{E(mname)}に登録している移動支援の事業所と契約し、利用を始める。登録事業所の一覧は窓口でもらえます。</li></ol>
<p class="note">市区町村によって「ガイドヘルプ」「外出支援」など呼び方が違うことがあります。</p></section>
<section><h2>国のサービスで外出を支えるもの</h2>
<p class="sec-sub">障害の種類によっては、移動支援のかわりに国の障害福祉サービスで外出の付きそいを受けられます。目が見えにくい人は<b>同行援護</b>、知的障害や精神障害で行動に危険がともなう人は<b>行動援護</b>、重い障害で常に介護が必要な人は<b>重度訪問介護</b>、通院の付きそいは<b>居宅介護</b>（通院等介助）が使えます。</p>
<div class="pref-grid">{svc_links}</div></section>
<section><h2>{E(mname)}の外出の支援をしている事業所</h2>
<p class="sec-sub">同行援護・行動援護・重度訪問介護・居宅介護の事業所{n:,}か所です。こうした訪問系の事業所は、移動支援もあわせて行っていることが多くあります。ただし国の公表データには移動支援をしているかどうかは載っていないので、事業所か{E(w)}にお問い合わせください。</p>
{tools}
<div class="dir"><details open><summary>訪問系の事業所<span class="c">{n:,}件</span></summary><ul id="flt-list">{items}</ul></details></div></section>"""
        page(muni_path(pi, mname) + IDO_SLUG + "/", f"{mname}の移動支援（ガイドヘルプ）申し込み先と事業所（{pref}）",
             f"{pref}{mname}で移動支援（ガイドヘルプ）を使いたい方へ。申し込み先、使い始めるまでの流れ、外出の支援をしている同行援護・行動援護・居宅介護などの事業所{n:,}か所。",
             hero, body, f'<script src="{rel}assets/filter.js" defer></script>' if n > 10 else "", og=muni_og(pi, mname))
        count += 1
    print(f"移動支援のページ: {count:,}")


class Nearby:
    """サービスごとに、緯度・経度のます目（約5km）で事業所を引く。近い順の一覧を作る。"""
    CELL = 0.05

    def __init__(self):
        self.g = collections.defaultdict(lambda: collections.defaultdict(list))

    @staticmethod
    def ll(o):
        h = o["houses"][0] if o.get("houses") else None
        try:
            la, ln = float(h[3]), float(h[4])
        except (TypeError, ValueError, IndexError):
            return None
        return (la, ln) if 20 <= la <= 46 and 122 <= ln <= 154 else None

    def add(self, c, no, la, ln):
        self.g[c][(int(la / self.CELL), int(ln / self.CELL))].append((la, ln, no))

    def find(self, c, la, ln, k=8, skip=(), max_km=15.0):
        a, b = int(la / self.CELL), int(ln / self.CELL)
        out = []
        r_max = min(int(max_km / (self.CELL * 78)) + 1, 4)   # 経度1度は北海道で約78km
        for r in range(0, r_max + 1):
            ring = [(x, y) for x in range(a - r, a + r + 1) for y in range(b - r, b + r + 1) if max(abs(x - a), abs(y - b)) == r]
            for cell in ring:
                for la2, ln2, no in self.g[c].get(cell, ()):
                    if no in skip:
                        continue
                    d = dist_km(la, ln, la2, ln2)
                    if d <= max_km:
                        out.append((d, no))
            # このリングより外は r*CELL 以上離れているので、もう k 件そろっていれば止める
            if len(out) >= k and sorted(out)[k - 1][0] < r * self.CELL * 91:
                break
        return sorted(out)[:k]


def build_gone(S, codes, periods, latest, offs, names, near_html):
    """前回の公表データにあって今回なくなった事業所のページ。事業所名で検索して来た人に、
    休止・廃止の可能性と、近くの同じサービスを案内する（電話がつながらない空振りを減らす）。"""
    prev = periods[-2]
    rel = "../../"
    gone = collections.defaultdict(dict)
    for c in codes:
        if prev not in S[c] or not S[c][prev].get("offices"):
            continue
        for no, o in S[c][prev]["offices"].items():
            if no not in offs and re.fullmatch(r"[0-9A-Za-z]{1,20}", no):
                gone[no][c] = o
    # 同じ市区町村に同じ名前の事業所が今回載っていれば、番号が変わっただけの可能性がある
    by_name = collections.defaultdict(list)
    for x, cs in offs.items():
        for oc in cs.values():
            for mk, (nm, _) in oc["munis"].items():
                by_name[(mk, re.sub(r"\s", "", nm))].append(x)
    n = 0
    for no, cs in gone.items():
        m = GH if GH in cs else next(iter(cs))
        o = cs[m]
        pi = o["p"]
        pref = PREFS[pi]
        mk = next(iter(o["munis"]), None)
        name = display_name(o)
        place = pref + (mk[1] if mk else "")
        h0 = o["houses"][0] if o["houses"] else (name, "", "", "", "")
        tel = next((x["tel"] for x in cs.values() if x["tel"]), "")
        items = [(pref, href(rel, f"p/{PREF_SLUGS[pi]}/"))]
        if mk:
            items.append((mk[1], href(rel, muni_path(*mk))))
        items.append((name, None))
        same = sorted({x for c in cs for mk2 in cs[c]["munis"] for x in by_name.get((mk2, re.sub(r"\s", "", cs[c]["munis"][mk2][0])), ())})
        same_html = ""
        if same:
            same_html = ('<div class="gone-same"><b>同じ名前の事業所が、別の事業所番号で載っています。</b>番号が変わっただけかもしれません。<ul>'
                         + "".join(f'<li><a href="{href(rel, fac_path(x))}">{E(names[x])}</a>（{E(offs[x][next(iter(offs[x]))]["corp"])}）</li>' for x in same[:5])
                         + '</ul></div>')
        new_no = REPLACED.get(no)
        if new_no in offs:   # 運営法人が変わり、手で足した事業所（data/additions.json）として続いている
            nc = offs[new_no][next(iter(offs[new_no]))]
            same_html = (f'<div class="gone-same"><b>運営法人が変わり、「{E(names[new_no])}」として続いています。</b>'
                         f'いまの運営法人は{E(nc["corp"])}です。<ul><li><a href="{href(rel, fac_path(new_no))}">{E(names[new_no])}のページを見る</a></li></ul></div>')
        labels = "・".join(svc_label(c) for c in cs)
        hero = f"""<div>
  {crumbs(rel, items)}
  <div class="eyebrow" style="margin-top:12px">{E("・".join(SERVICES[c][0] for c in cs))}<span class="chip gone">国のデータに載っていません</span></div>
  <h1>{E(name)}</h1>
  <p class="lede">{E(o["corp"])}が運営していた、{E(place)}の事業所です。{E(label(prev))}の国の公表データには載っていましたが、{E(LATEST_LABEL)}のデータには載っていません。休止・廃止のほか、事業所番号が変わった可能性があります。</p>
</div>"""
        here = Nearby.ll(o)
        nb_html, nb_n = near_html(m, *here, skip={no}, k=10) if here else ("", 0)
        short = SERVICES[m][1]
        info = [("事業所名", E(name)), ("サービス", E(labels)), ("運営法人", E(o["corp"])), ("所在地", E(h0[1] + h0[2]))]
        if tel:
            info.append(("電話番号（当時）", f'<span class="tnum">{E(tel)}</span><br><span class="note">いまはつながらないことがあります。</span>'))
        info.append(("事業所番号", f'<span class="tnum">{E(no)}</span>'))
        info_html = "".join(f'<tr><th scope="row">{k}</th><td class="name">{v}</td></tr>' for k, v in info)
        body = f"""
<section><h2>この事業所について</h2>{same_html}
<div class="table-wrap"><table class="info"><tbody>{info_html}</tbody></table></div>
<p class="note">{E(label(prev))}時点の国の公表データです。いまも続けているかは、運営法人に確かめてください。続けている場合は、<a href="{rel}contact/?f={E(no)}&amp;fn={urllib.parse.quote(name)}" rel="nofollow">お知らせ</a>いただければ表示を直します。</p></section>
{f'<section><h2>近くの{E(short)}</h2><p class="sec-sub">{E(LATEST_LABEL)}のデータに載っている、近い事業所です。距離はまっすぐ測ったものです。</p><div class="dir"><details open><summary>近い順<span class="c">{nb_n}件</span></summary><ul>{nb_html}</ul></details></div></section>' if nb_html else ''}
{f'<section><h2>{E(mk[1])}の{E(short)}</h2><p class="sec-sub"><a href="{href(rel, ms_path(*mk, m))}">{E(mk[1])}の{E(short)}の一覧を見る</a></p></section>' if mk and S[m][latest]["muni"].get(mk) else ''}"""
        page(f"f/{no}/", f"{name}（{place}）｜国のデータに載らなくなった事業所",
             f"{name}（{o['corp']}、{place}）は{LATEST_LABEL}の国の公表データに載っていません。休止・廃止の可能性と、近くの{short}の事業所。",
             hero, body, noindex=True)   # 検索に出さない（中身が少ない）。事業所名で来た人にはサイト内の案内として残す
        n += 1
    print(f"載らなくなった事業所のページ: {n:,}")


def dist_km(la1, ln1, la2, ln2):
    r = math.pi / 180
    x = math.sin((la2 - la1) * r / 2) ** 2 + math.cos(la1 * r) * math.cos(la2 * r) * math.sin((ln2 - ln1) * r / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(x))


def km_text(d):
    return f"{d * 1000:.0f}m" if d < 1 else f"{d:.1f}km"


# ---------------------------------------------------------------- グループホームのまわり（駅・病院・お店）

AROUND_KINDS = [  # (種類, 見出し, さがす範囲 km, 出典)
    ("station", "最寄りの駅", 5.0, "ksj"),
    ("hospital", "病院", 5.0, "ksj"),
    ("clinic", "診療所（クリニック）", 3.0, "ksj"),
    ("super", "スーパー", 3.0, "osm"),
    ("conv", "コンビニ", 3.0, "osm"),
    ("drug", "ドラッグストア・薬局", 3.0, "osm"),
    ("office", "市区町村の役所", 10.0, "ksj"),
]


CLINIC_SKIP = re.compile(r"医務室|老人ホーム|老人保健|健康管理|健診|検診|保健室|刑務所|拘置所|自衛隊|社員|職員|企業内|工場")  # 施設の中だけの診療所は外す


class Places:
    """駅・病院・お店などの位置を、緯度・経度のます目（約2km）で引く。"""
    CELL = 0.02

    def __init__(self):
        self.g = collections.defaultdict(lambda: collections.defaultdict(list))
        self.n = collections.Counter()
        f = ROOT / "data" / "report" / "stations.csv"
        if f.exists():
            with f.open(encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    self.add("station", r["name"] + "駅", r["line"], r["lat"], r["lng"])
        f = ROOT / "data" / "around" / "poi.csv.gz"
        if f.exists():
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    self.add(r["kind"], r["name"], r["sub"], r["lat"], r["lng"])

    def add(self, k, name, sub, la, ln):
        if k == "clinic" and CLINIC_SKIP.search(name):
            return
        try:
            la, ln = float(la), float(ln)
        except ValueError:
            return
        self.g[k][(int(la / self.CELL), int(ln / self.CELL))].append((la, ln, name, sub))
        self.n[k] += 1

    def find(self, k, la, ln, max_km, n=1):
        a, b = int(la / self.CELL), int(ln / self.CELL)
        r = int(max_km / (self.CELL * 78)) + 1
        out = []
        for x in range(a - r, a + r + 1):
            for y in range(b - r, b + r + 1):
                for la2, ln2, name, sub in self.g[k].get((x, y), ()):
                    d = dist_km(la, ln, la2, ln2)
                    if d <= max_km:
                        out.append((d, name, sub))
        out.sort()
        return out if n is None else out[:n]


PLACES: list = []


def walk_text(d):
    """まっすぐ測った距離と、歩いた時間のめやす（1分80m）。"""
    m = d * 1000
    t = f"約{m / 1000:.1f}km" if m >= 1000 else f"約{max(50, round(m / 50) * 50):,}m"
    return t + (f"・歩いて約{max(1, math.ceil(m / 80))}分" if m <= 2400 else "")


def around_gh(la, ln, mname=""):
    """グループホームの事業所ページに出す「くらしのまわり」。"""
    if not PLACES:
        PLACES.append(Places())
    pl = PLACES[0]
    if not pl.n.get("station") and not pl.n.get("hospital"):
        return ""
    rows, srcs = [], set()
    for k, h, km, src in AROUND_KINDS:
        if not pl.n.get(k):
            continue
        hits = pl.find(k, la, ln, km, n=None if k in ("clinic", "office") else 1)
        if k == "office":   # ちがう市区町村の役所は出さない（政令市の区は「〇〇区役所」）
            ward = re.sub(r"^.+?市(?=.+区$)", "", mname) if mname else ""
            hits = [x for x in hits if mname and (x[1].startswith(mname) or ward != mname and x[1].startswith(ward))][:1]
            if not hits:
                continue
        if hits:
            d, name, sub = hits[0]
            extra = f"（{E(sub)}）" if sub and k == "station" and sub != "本線" else ""
            v = f"<b>{E(name)}</b>{extra}<br><span class=\"tnum\">{walk_text(d)}</span>"
            if k == "clinic":
                n1 = sum(1 for x in hits if x[0] <= 1.0)
                d, name, sub = next((x for x in hits if "内" in x[2]), hits[0])
                v = (f"<b>1km以内に{n1}か所</b><br><span class=\"note\">いちばん近い内科：{E(name)}（<span class=\"tnum\">{walk_text(d)}</span>）</span>"
                     if "内" in sub else f"<b>1km以内に{n1}か所</b><br><span class=\"note\">いちばん近い所：{E(name)}（<span class=\"tnum\">{walk_text(d)}</span>）</span>")
        else:
            v = f'<span class="note">{km:g}km以内に見つかりませんでした' + ("（地図データに載っていないお店もあります）" if src == "osm" else "") + "</span>"
        srcs.add(src)
        rows.append(f'<tr><th scope="row">{E(h)}</th><td class="name">{v}</td></tr>')
    if not rows:
        return ""
    cite = []
    if "ksj" in srcs:
        cite.append("駅・病院・診療所・役所：国土数値情報（鉄道 2023年、医療機関 2020年、市町村役場等 2022年）")
    if "osm" in srcs:
        cite.append('お店：<a href="https://www.openstreetmap.org/copyright" rel="noopener" target="_blank">© OpenStreetMap contributors</a>')
    return (f'<section class="gh-around"><h2>くらしのまわり</h2><p class="sec-sub">届け出の住所から、いちばん近い駅・病院・お店などです。'
            f'グループホームの住まいが届け出の住所と別の場所にあることもあります。距離はまっすぐ測ったもので、歩く時間は1分80mで計算しためやすです。</p>'
            f'<div class="table-wrap"><table class="info"><tbody>{"".join(rows)}</tbody></table></div>'
            f'<p class="note">{"。".join(cite)}。お店は開業・閉業が反映されていないことがあります。</p></section>')


# 検索に出さない（noindex）中身の少ないページ。2026-11 に Google 検索からほぼ消え、19万ページのうち
# 多くが「クロール済み - インデックス未登録」になったので、中身の少ないページを検索から外してサイト全体の評価を上げる。
# ページは残し、サイト内のリンクからは見られる。sitemap からは外れる（page() の noindex）。
THIN_MUNI_SERVICE = 2   # 市区町村×サービスで、事業所がこの数以下のページ（事業所ページとほぼ同じ中身になる）


def thin_fac(no, cs, new_nos):
    """国のデータに営業時間も定員もなく、工賃・第三者評価などジモふくだけの情報もない事業所ページ。
    グループホームは公表データに時間・定員がほとんど載らないので外さない。新しく載った所・手で足した所も外さない。"""
    if GH in cs or no in KOUCHIN or no in HYOKA or no in ADDITIONS or any(no in new_nos[c] for c in cs):
        return False
    return not any(oc.get("hours") or oc.get("cap") for oc in cs.values())


def build_facilities(S, codes, periods, latest, new_nos):
    """事業所ページ。1つの事業所番号で複数のサービスを行う事業所は、1ページにまとめる。"""
    first_seen = {}
    for p in periods:
        for c in codes:
            for no in (S[c][p].get("nos") or ()) if p in S[c] else ():
                first_seen.setdefault(no, p)
    offs = collections.defaultdict(dict)   # 事業所番号 → サービス → o（サービスは codes の順）
    for c in codes:
        for no, o in S[c][latest]["offices"].items():
            if no in FAC_PAGES:
                offs[no][c] = o
    main = {no: GH if GH in cs else next(iter(cs)) for no, cs in offs.items()}
    names = {no: display_name(cs[main[no]]) for no, cs in offs.items()}
    near = Nearby()
    for no, cs in offs.items():
        for c, oc in cs.items():
            p_ = Nearby.ll(oc)
            if p_:
                near.add(c, no, *p_)

    def near_html(c, la, ln, skip, k=8):
        """近くの同じサービスの事業所（まっすぐ測った距離）。"""
        hits = near.find(c, la, ln, k=k, skip=skip)
        return "".join(
            f'<li><b><a href="{href(rel, fac_path(x))}">{E(names[x])}</a>{hyoka_chip(x, c)}</b><span><b class="km tnum">{km_text(d)}</b>｜{E(offs[x][main[x]]["corp"])}｜{E(place_of(x))}</span>'
            + (f'<span class="wage">{E(wage_text(x))}</span>' if c == B_CODE and x in KOUCHIN else "") + '</li>'
            for d, x in hits), len(hits)
    by_corp = collections.defaultdict(list)
    by_muni = collections.defaultdict(list)   # (市区町村, サービス) → 事業所番号
    for no, cs in offs.items():
        o = cs[main[no]]
        by_corp[o["corp_key"]].append(no)
        for c, oc in cs.items():
            for mk in oc["munis"]:
                by_muni[(mk, c)].append(no)
    rel = "../../"
    prev = periods[-2]
    # 解説文用：地域・サービスごとの定員の分布と、法人の広がり
    caps_muni = collections.defaultdict(list)
    caps_pref = collections.defaultdict(list)
    for no, cs in offs.items():
        for c, oc in cs.items():
            if (oc.get("cap") or "").isdigit():
                caps_pref[(oc["p"], c)].append(int(oc["cap"]))
                for mk_ in oc["munis"]:
                    caps_muni[(mk_, c)].append(int(oc["cap"]))
    corp_pref_n = {k: len({offs[x][main[x]]["p"] for x in v}) for k, v in by_corp.items()}

    def place_of(no):
        o = offs[no][main[no]]
        return office_place(o)

    for no, cs in offs.items():
        path = fac_path(no)
        m = main[no]
        o = cs[m]
        pi = o["p"]
        pref = PREFS[pi]
        mk = next(iter(o["munis"]), None)
        name = names[no]
        place = pref + (mk[1] if mk else "")
        tel = next((x["tel"] for x in cs.values() if x["tel"]), "")
        url = FIXES.get(no, {}).get("url") or next((x["url"] for x in cs.values() if x["url"].startswith(("http://", "https://"))), "")
        items = [(pref, href(rel, f"p/{PREF_SLUGS[pi]}/"))]
        if mk:
            items.append((mk[1], href(rel, muni_path(*mk))))
        items.append((name, None))
        fs = first_seen.get(no)
        since = (f"{label(periods[0])}以前から" if fs == periods[0] else f"{label(fs)}から") if fs else ""
        h0 = o["houses"][0] if o["houses"] else (name, "", "", "", "")
        acts = []
        if tel:
            acts.append(f'<a class="act main" href="tel:{E(re.sub(r"[^0-9+]", "", tel))}"><span>電話する</span><b class="tnum">{E(tel)}</b></a>')
        if h0[3] and h0[4]:
            acts.append(f'<a class="act" href="https://www.google.com/maps/search/?api=1&amp;query={urllib.parse.quote(h0[3] + "," + h0[4])}" rel="noopener" target="_blank"><span>地図で見る</span><b>Google マップ</b></a>')
        if url:
            acts.append(f'<a class="act" href="{E(url)}" rel="nofollow noopener" target="_blank"><span>事業所のホームページ</span><b>開く</b></a>')
        acts.append(fav_btn(no, name, big=True))
        actions = f'<div class="actions">{"".join(acts)}</div>'
        # 保存した事業所のページ（/saved/）が、このページから読み取る中身
        fav = dict(no=no, name=name, svc=[svc_label(c) for c in cs], corp=o["corp"], addr=h0[1] + h0[2], tel=tel,
                   lat=h0[3], lng=h0[4], cap=(o["cap"] + ("人" if o["cap"].isdigit() else "")) if o["cap"] else "",
                   hours=o["hours"] or "", closed=o["closed"] or "", url=url,
                   wage=wage_text(no).replace("平均工賃 ", "") if B_CODE in cs and no in KOUCHIN else "")
        fav_json = '<script type="application/json" id="fav-data">' + json.dumps(fav, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") + "</script>"
        labels = "・".join(svc_label(c) for c in cs)
        if list(cs) == [GH]:
            eyebrow = "グループホーム（共同生活援助）"
            lede = f"{o['corp']}が運営する、{place}のグループホームです。"
        else:
            eyebrow = "・".join("グループホーム（共同生活援助）" if c == GH else SERVICES[c][0] for c in cs)
            lede = f"{o['corp']}が運営する、{place}の事業所です。{labels}を行っています。"
        if no in FRESH:
            lede += "この1年で新しく公表データに載ったグループホームで、入居者を募集している可能性があります。"
        hero = f"""<div>
  {crumbs(rel, items)}
  <div class="eyebrow" style="margin-top:12px">{E(eyebrow)}{fresh_chip(no) if GH in cs else (NEW_CHIP if any(no in new_nos[c] for c in cs) else "")}</div>
  <h1>{E(name)}</h1>
  <p class="lede">{E(lede)}</p>
  {actions}
  <p class="since">公表データへの掲載：{E(since)}</p>
</div>"""
        def maplink(lat, lng):
            if lat and lng:
                q = urllib.parse.quote(f"{lat},{lng}")
                return f' <a href="https://www.google.com/maps/search/?api=1&amp;query={q}" rel="noopener" target="_blank">地図</a>'
            return ""

        def svc_link(c):
            mkc = next(iter(cs[c]["munis"]), None)
            t = "共同生活援助（グループホーム）" if c == GH else SERVICES[c][0]
            return f'<a href="{href(rel, ms_path(*mkc, c) if mkc else ps_path(pi, c))}">{E(t)}</a>'
        info = [
            ("事業所名", E(name)),
            ("サービス", "<br>".join(svc_link(c) for c in cs)),
            ("運営法人", corp_link(rel, o["corp_key"], o["corp"]) + (f'<br><span class="note">法人番号 {E(o["corp_key"])}</span>' if o["corp_key"].isdigit() else "")),
            ("所在地", E(h0[1] + h0[2]) + maplink(h0[3], h0[4])),
        ]
        if tel:
            info.append(("電話番号", f'<span class="tnum">{E(tel)}</span>'))
        if url:
            info.append(("ホームページ", f'<a href="{E(url)}" rel="nofollow noopener" target="_blank">{E(url)}</a>'))
        if o["cap"]:
            info.append(("定員", E(o["cap"]) + ("人" if o["cap"].isdigit() else "")))
        if B_CODE in cs and no in KOUCHIN:
            k = KOUCHIN[no]
            src = KOUCHIN_PREF.get(k["src"], "都道府県")
            info.append(("平均工賃（月額）",
                         f'<b class="tnum">{k["yen"]:,}円</b><br><span class="note">就労継続支援B型で利用者に支払った工賃の1人あたりの月平均です。'
                         f'{E(src)}の公表資料（{E(k["year"])}の工賃実績）より。'
                         f'<a href="{E(KOUCHIN_URLS.get(k["src"], ""))}" rel="nofollow noopener" target="_blank">資料</a>'
                         + (lambda a: f'　{a}' if a else "")(kouchin_link(rel, k["src"], f'{src}の工賃ランキング')) + '</span>'))
        hs = list({h["url"]: h for h in hyoka_for(no) if h["c"] in cs}.values())  # 多機能型は1つの評価が2つのサービスに当たる
        if hs:
            info.append(("第三者評価（東京都）",
                         "<br>".join(f'<b>{E(h["year"])}に受けています</b>（{E(h["svcname"])}）　'
                                     f'<a href="{E(h["url"])}" rel="nofollow noopener" target="_blank">評価結果を見る</a>' for h in hs)
                         + f'<br><span class="note">{E(HYOKA_NOTE)}評価の内容は、東京都福祉保健財団の'
                           f'「<a href="{HYOKA_TOP}" rel="nofollow noopener" target="_blank">とうきょう福祉ナビゲーション</a>」でご覧ください。</span>'))
        if o["hours"]:
            info.append(("利用できる時間（平日）", E(o["hours"])))
        if o["closed"]:
            info.append(("定休日", E(o["closed"])))
        info.append(("事業所番号", f'<span class="tnum">{E(no)}</span>'))
        info_html = "".join(f'<tr><th scope="row">{k}</th><td class="name">{v}</td></tr>' for k, v in info)
        houses = "".join(
            f'<li><b>{E(h[0])}</b><span>{E(h[1] + h[2])}{maplink(h[3], h[4])}</span></li>' for h in o["houses"])
        svcs = "".join(
            f'<li><b>{svc_link(c)}{"" if display_name(cs[c]) == name else f"<span class=note>（{E(display_name(cs[c]))}）</span>"}</b><span>{E(DESC.get(c, ""))}</span></li>'
            for c in cs)

        def fac_links(nos, limit=30):
            nos = sorted((x for x in nos if x != no), key=lambda x: names[x])
            out = "".join(
                f'<li><b><a href="{href(rel, fac_path(x))}">{E(names[x])}</a></b><span>{E("・".join(SERVICES[c][1] for c in offs[x]))}｜{E(offs[x][main[x]]["corp"])}｜{E(place_of(x))}</span></li>'
                for x in nos[:limit])
            return out, len(nos), len(nos) - limit
        corp_html, corp_n, corp_more = fac_links(by_corp[o["corp_key"]])
        muni_html, muni_n, muni_more = fac_links(by_muni[(mk, m)]) if mk else ("", 0, 0)
        short = SERVICES[m][1]
        here = Nearby.ll(o)
        nb_html, nb_n = near_html(m, *here, skip={no}) if here else ("", 0)
        near_url = f'{href(rel, "data/near/")}?s={m}' + (f'&amp;p={pi}&amp;m={urllib.parse.quote(mk[1])}' if mk else "")
        nb_sec = (f'<section><h2>近くの{E(short)}</h2><p class="sec-sub">この事業所から近い順です。距離はまっすぐ測ったもので、道のりとは違います。</p>'
                  f'<div class="dir"><details open><summary>近い順<span class="c">{nb_n}件</span></summary><ul>{nb_html}</ul></details></div>'
                  f'<p class="note"><a href="{near_url}">住所やいまいる場所から近い順に見る</a></p></section>') if nb_html else ""
        gh_cost = (f'<p class="cost-note">グループホームは、サービス利用料のほかに<b>家賃・食費・光熱水費・日用品費など</b>が毎月かかります。'
                   f'毎月の合計はホームに確かめてください。<a href="{href(rel, HIYOU_PATH)}">費用のめやす</a></p>')
        around_sec = ""
        if here:
            hits3 = near.find(m, *here, k=10 ** 6, skip={no}, max_km=3.0)
            new3 = sum(1 for _, x in hits3 if x in new_nos[m])
            tiles = [(f"半径3km以内のほかの{short}", f"{len(hits3)}", "か所"), ("そのうち、この半年で新しく載った", f"{new3}", "か所")]
            if mk:
                mpop, ppop = pop_of(pi, mk[1]), POP_PREF.get(pi)
                Lm = S[m][latest]
                if mpop and ppop and Lm["pref"].get(pi):
                    tiles.append((f"{mk[1]}の人口1万人あたり（{pref}は{Lm['pref'][pi] / ppop * 10000:.1f}）", f"{Lm['muni'].get(mk, 0) / mpop * 10000:.1f}", "か所"))
            ar = area_report_for(pi, mk[1]) if mk else None
            more = (f'<a href="{href(rel, AREA_PATH)}" data-cta="fac_around">{E(ar["city"])}の地域レポート（くわしい数字・無料）</a>' if ar
                    else (f'<a href="{href(rel, matome_path(*mk))}">{E(mk[1])}のまとめ（サービス別の数と増え方）</a>' if mk else ""))
            around_sec = (f'<section class="around"><h2>この事業所のまわり</h2><p class="sec-sub">事業所の方へ。{E(LATEST_LABEL)}時点の国の公表データから、同じ{E(short)}のまわりの様子をまとめました。距離はまっすぐ測ったものです。</p>'
                          '<div class="around-tiles">' + "".join(f'<div><span>{E(t)}</span><b class="tnum">{v}</b><i>{u}</i></div>' for t, v, u in tiles) + '</div>'
                          f'<p class="around-links">{more}<a href="{rel}kit/?f={E(no)}" rel="nofollow">このページを紹介する（QRコード・バナー）</a></p></section>')
        report = (f'<p class="note fix-link">情報がまちがっているときは、<a href="{rel}contact/?f={E(no)}&amp;fn={urllib.parse.quote(name)}" rel="nofollow">まちがいを知らせる</a>から教えてください。'
                  f'確かめて、このサイトの表示を直します。</p>'
                  + ("" if no in SHOUKAI else
                     f'<p class="note shoukai-ask">事業所の方へ：このページに、特色や写真、見学の案内を<b>無料</b>で載せられます。'
                     f'<a href="{rel}contact/?s=1&amp;f={E(no)}&amp;fn={urllib.parse.quote(name)}" rel="nofollow">ひとことを載せる</a></p>')
                  + jobs.fac_link(rel, no))
        corp_more_note = f'<p class="note">ほか{corp_more}件は<a href="{href(rel, corp_path(o["corp_key"]))}">法人のページ</a>へ。</p>' if corp_more > 0 and corp_path(o["corp_key"]) else (f'<p class="note">ほか{corp_more}件。</p>' if corp_more > 0 else "")
        near3 = len(near.find(m, *here, k=10 ** 6, skip={no}, max_km=3.0)) if here else None
        fac_story = story.fac_story(
            no=no, name=name, cs=cs, main=m, o=o, mk=mk, pref=pref, short=short, periods=periods, latest=latest, prev=prev,
            first_seen=first_seen, same_muni=by_muni[(mk, m)] if mk else [], cap_pool_muni=caps_muni.get((mk, m), []),
            cap_pool_pref=caps_pref.get((pi, m), []),
            prev_offices={c: S[c][prev]["offices"].get(no) if prev in S[c] and S[c][prev]["offices"] else None for c in cs},
            corp_nos=len(by_corp[o["corp_key"]]), corp_prefs=corp_pref_n.get(o["corp_key"], 1), near3=near3,
            fresh=no in FRESH, services=SERVICES, gh=GH, label=label)
        story_sec = (f'<section class="story"><h2>{E(name)}について</h2>{fac_story}'
                     f'<p class="note">{E(LATEST_LABEL)}時点までの国の公表データ（WAM NET）から、ジモふくがまとめました。</p></section>') if fac_story else ""
        aki_sec = aki_box(rel, no) if GH in cs else ""
        if GH in cs:
            AKI_GH[no] = [name, place, tel]
            AKI_PREF[no] = pi
        body = f"""<div class="fac-cols"><div class="fac-main">
{aki_sec}
{shoukai_box(rel, no)}
{story_sec}
<section><h2>基本情報</h2>
<div class="table-wrap"><table class="info"><tbody>{info_html}</tbody></table></div>
<p class="note">{E(LATEST_LABEL)}時点の国の公表データです。空き状況や費用などは、事業所に直接お問い合わせください。</p>{gh_cost if GH in cs else ""}{aki_office_link(rel, no) if GH in cs else ""}
<p class="note">「保存する」を押すと、<a href="{rel}saved/">保存した事業所</a>のページで、ほかの事業所と並べて比べたり、地図つきの一覧を印刷したりできます。</p>{report}{fav_json}</section>
{around_gh(*here, mk[1] if mk else "") if GH in cs and here else ""}
{nb_sec}</div><div class="fac-side">
<section><h2>行っているサービス</h2><p class="sec-sub">同じ事業所番号で公表されているサービスです。サービス名を押すと、{E(mk[1] if mk else pref)}の同じサービスの事業所が見られます。</p><div class="dir"><details open><summary>サービス<span class="c">{len(cs)}種類</span></summary><ul>{svcs}</ul></details></div></section>
{job_ad("facility") if any(x in WORK_CODES for x in cs) else ""}
{f'<section><h2>公表データに載っている住居</h2><p class="sec-sub">グループホームは複数の住居を持つことがありますが、公表データにすべての住居が載っているとは限りません。</p><div class="dir"><details open><summary>住居<span class="c">{len(o["houses"])}か所</span></summary><ul>{houses}</ul></details></div></section>' if m == GH and len(o["houses"]) > 1 else ''}
{f'<section><h2>{E(o["corp"])}のほかの事業所</h2><div class="dir"><details open><summary>同じ法人<span class="c">{corp_n}件</span></summary><ul>{corp_html}</ul></details></div>{corp_more_note}</section>' if corp_html else ''}
{around_sec}
{f'<section><h2>{E(mk[1])}のほかの{E(short)}</h2><div class="dir"><details><summary>同じ市区町村<span class="c">{muni_n}件</span></summary><ul>{muni_html}</ul></details></div><p class="note"><a href="{href(rel, ms_path(*mk, m))}">{E(mk[1])}の{E(short)}をすべて見る</a></p></section>' if muni_html else ''}</div></div>"""
        if list(cs) == [GH]:
            title = f"{name}（{place}）のグループホーム情報"
        else:
            title = f"{name}（{place}）の{svc_label(m)}{'など' if len(cs) > 1 else ''}"
        page(path, title,
             f"{name}は{o['corp']}が運営する{place}の{labels}の事業所。所在地、電話番号、同じ法人や同じ地域の事業所。",
             hero, body, f'<script src="{rel}assets/aki.js" defer></script>' if GH in cs else "", og=muni_og(*mk) if mk else "og/top.png",
             ld_extra=fac_ld(name, o["corp"], pref, h0, tel, url, labels), noindex=thin_fac(no, cs, new_nos))
    print(f"施設ページ: {len(offs):,}")
    # 空き情報のフォーム（aki/send.php）が、受け付けてよい事業所かを確かめる一覧
    (OUT / "aki").mkdir(parents=True, exist_ok=True)
    (OUT / "aki" / "gh.json").write_text(json.dumps(AKI_GH, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    by_pref = collections.defaultdict(list)
    for no in sorted(AKI_GH, key=lambda x: AKI_GH[x][0]):
        if no in AKI_PREF:
            nm, place, _ = AKI_GH[no]
            by_pref[AKI_PREF[no]].append([no, nm, place.removeprefix(PREFS[AKI_PREF[no]])])
    (OUT / "aki" / "gh").mkdir(exist_ok=True)
    for pi in range(len(PREFS)):
        (OUT / "aki" / "gh" / f"{pi}.json").write_text(json.dumps(by_pref.get(pi, []), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"空き情報を受け付けるグループホーム: {len(AKI_GH):,}")
    build_gone(S, codes, periods, latest, offs, names, near_html)
    muni_list = sorted({mk for c in codes for mk in S[c][latest]["muni"]})
    # 検索用の索引。事業所が多いので8つに分け、検索欄を触ったときに並行して読み込む。
    # 法人名は表にして番号で引き、ファイルを小さくする。
    muni_ix = {mk: i for i, mk in enumerate(muni_list)}
    order = sorted(offs, key=lambda x: (offs[x][main[x]]["p"], names[x]))
    n_parts = 8
    size = -(-len(order) // n_parts)
    parts = []
    for k in range(n_parts):
        corp_ix, corps, fl = {}, [], []
        for no in order[k * size:(k + 1) * size]:
            o = offs[no][main[no]]
            ci = corp_ix.setdefault(o["corp"], len(corps))
            if ci == len(corps):
                corps.append(o["corp"])
            mk = next(iter(o["munis"]), None)
            alt = " ".join(sorted({display_name(x) for x in offs[no].values()} - {names[no]}))
            fl.append([no, names[no], ci, o["p"], muni_ix.get(mk, -1), [codes.index(c) for c in offs[no]]] + ([alt] if alt else []))
        name = f"search/f{k + 1}.json"
        (OUT / "assets" / name).parent.mkdir(parents=True, exist_ok=True)
        (OUT / "assets" / name).write_text(json.dumps(dict(C=corps, f=fl), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        parts.append(name)
    index = dict(P=PREFS, S=PREF_SLUGS, N=[SERVICES[c][1] for c in codes],
                 m=[[mk[1], mk[0]] for mk in muni_list], F=parts)
    (OUT / "assets" / "search.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


CSV_SOURCE = "出典：独立行政法人福祉医療機構 WAM NET「障害福祉サービス等情報公表システムデータのオープンデータ」をもとに ジモふく（https://jimofuku.jp/）が集計"


def write_csv(path: pathlib.Path, note: str, header, rows) -> int:
    """Excel でそのまま開けるよう、BOM つき UTF-8・CRLF で書く。先頭2行は出典と注記。"""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow([CSV_SOURCE])
    w.writerow([note])
    w.writerow(header)
    w.writerows(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8"))
    return path.stat().st_size


def build_data(S, codes, periods, latest, prev, year_ago, new_nos):
    """お仕事で使う方へのページ。くらべ表のもとデータ、半年の動き、CSV を書き出す。"""
    path = "data/"
    rel = "../"
    dd = OUT / "data"
    ya = year_ago if year_ago != prev else None

    def counts(c, p, key, k):
        return S[c][p][key].get(k, 0) if p and p in S[c] else None

    # 運営法人の数（最新時点だけ。事業所の一覧を持っているのは最新と前回だけなので）
    corp_pref = {c: collections.defaultdict(set) for c in codes}
    corp_muni = {c: collections.defaultdict(set) for c in codes}
    for c in codes:
        for o in S[c][latest]["offices"].values():
            corp_pref[c][o["p"]].add(o["corp_key"])
            for mk in o["munis"]:
                corp_muni[c][mk].add(o["corp_key"])

    def all_corps(table, k):
        return len(set().union(*(table[c].get(k, set()) for c in codes)))

    def sum4(vals):
        out = []
        for i in range(3):
            v = [x[i] for x in vals if x[i] is not None]
            out.append(sum(v) if v else None)
        return out

    # 都道府県のくらべ表：サービスごとに [最新, 半年前, 1年前, 運営法人数]
    T = {}
    for c in codes:
        T[c] = [[counts(c, latest, "pref", pi), counts(c, prev, "pref", pi), counts(c, ya, "pref", pi), len(corp_pref[c].get(pi, ()))]
                for pi in range(47)]
    T["all"] = [sum4([T[c][pi] for c in codes]) + [all_corps(corp_pref, pi)] for pi in range(47)]

    # 市区町村のくらべ表は都道府県ごとのファイルにして、選んだときだけ読み込む
    munis_by_pref = collections.defaultdict(set)
    for c in codes:
        for p in (latest, prev):
            if p in S[c]:
                for mk in S[c][p]["muni"]:
                    munis_by_pref[mk[0]].add(mk)
    latest_munis = {mk for c in codes for mk in S[c][latest]["muni"]}
    for pi in range(47):
        rows = []
        for mk in sorted(munis_by_pref[pi], key=lambda m: m[1]):
            sv = {}
            for c in codes:
                v = [counts(c, latest, "muni", mk), counts(c, prev, "muni", mk), counts(c, ya, "muni", mk), len(corp_muni[c].get(mk, ()))]
                if v[0] or v[1] or v[2]:
                    sv[c] = v
            allv = sum4(list(sv.values())) + [all_corps(corp_muni, mk)]
            rows.append([mk[1], href(rel, matome_path(*mk)) if mk in latest_munis else "", allv, sv, pop_of(*mk)])
        f = dd / "m" / f"{PREF_SLUGS[pi]}.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # 半年の動き：新しく載った事業所・載らなくなった事業所。都道府県ごとのファイルにする。
    corps_prev = {c: {o["corp_key"] for o in S[c][prev]["offices"].values()} if prev in S[c] else None for c in codes}
    corps_cur = {c: {o["corp_key"] for o in S[c][latest]["offices"].values()} for c in codes}
    moves = collections.defaultdict(dict)
    move_rows = []
    for c in codes:
        if prev not in S[c]:
            continue
        L, P_ = S[c][latest]["offices"], S[c][prev]["offices"]
        for kind, nos, src in ((1, sorted(new_nos[c]), L), (0, sorted(set(P_) - set(L)), P_)):
            for no in nos:
                o = src[no]
                mk = next(iter(o["munis"]), None)
                name = display_name(o) if o["houses"] else o["name"]
                # 新規：そのサービスを全国でまだしていなかった法人 / 終了：そのサービスを全国でしなくなった法人
                first = int(o["corp_key"] not in (corps_prev[c] if kind else corps_cur[c]))
                fac = href(rel, fac_path(no)) if kind and fac_path(no) else ""
                # 1つの事業所が複数のサービスを始めたときは、画面では1行にまとめる
                r = moves[o["p"]].setdefault((kind, no), [kind, [], mk[1] if mk else "", name, o["corp"], [], "", href(rel, corp_path(o["corp_key"])) if corp_path(o["corp_key"]) else ""])
                r[1].append(c)
                if first:
                    r[5].append(c)
                r[6] = r[6] or fac
                move_rows.append([("新規掲載" if kind else "掲載終了"), SERVICES[c][0], PREFS[o["p"]], mk[1] if mk else "", no, name, o["corp"],
                                  o["corp_key"] if o["corp_key"].isdigit() else "",
                                  ("この法人が初めて行うサービス" if kind else "この法人がこのサービスをすべてやめた") if first else ""])
    for pi in range(47):
        rows = sorted(moves[pi].values(), key=lambda r: (-r[0], r[2], r[3]))
        (dd / "mv" / f"{PREF_SLUGS[pi]}.json").parent.mkdir(parents=True, exist_ok=True)
        (dd / "mv" / f"{PREF_SLUGS[pi]}.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    move_rows.sort(key=lambda r: (r[0] != "新規掲載", PREFS.index(r[2]), r[3], r[1], r[5]))

    # CSV
    plabels = [label(p) for p in periods]
    cnote = "事業所数は事業所番号の数（1つの事業所が複数のサービスを行う場合はサービスごとに数える）。空欄はその時点のデータがないもの。" + (POP_SOURCE + "。" if POP_PREF else "")
    pref_rows = [[PREFS[pi], POP_PREF.get(pi, ""), SERVICES[c][0]] + [("" if p not in S[c] else S[c][p]["pref"].get(pi, 0)) for p in periods]
                 for pi in range(47) for c in codes]
    muni_keys = sorted({mk for c in codes for p in S[c] for mk in S[c][p]["muni"]})
    muni_rows = []
    for mk in muni_keys:
        for c in codes:
            vals = [("" if p not in S[c] else S[c][p]["muni"].get(mk, 0)) for p in periods]
            if any(vals):
                muni_rows.append([PREFS[mk[0]], mk[1], pop_of(*mk) or "", SERVICES[c][0]] + vals)
    gap_rows = [[SERVICES[c][0], PREFS[mk[0]], mk[1]] for c in codes for mk in sorted(latest_munis) if not S[c][latest]["muni"].get(mk)]
    span = f"{prev}-{latest}"
    files = [
        ("todofuken.csv", f"都道府県別・サービス別の事業所数（{plabels[0]}〜{plabels[-1]}）", "都道府県ごと・サービスごとに、各時点の事業所数を並べた表です。",
         write_csv(dd / "todofuken.csv", cnote, ["都道府県", f"人口（{POP_ASOF[0]}）", "サービス"] + plabels, pref_rows), len(pref_rows)),
        ("shikuchoson.csv", f"市区町村別・サービス別の事業所数（{plabels[0]}〜{plabels[-1]}）", "市区町村ごと・サービスごとに、各時点の事業所数を並べた表です。事業所が1か所もない組み合わせは省いています。",
         write_csv(dd / "shikuchoson.csv", cnote + "市区町村は事業所の所在地。", ["都道府県", "市区町村", f"人口（{POP_ASOF[0]}）", "サービス"] + plabels, muni_rows), len(muni_rows)),
        (f"ugoki-{span}.csv", f"半年間に新しく載った事業所・載らなくなった事業所（{label(prev)}→{label(latest)}）", "事業所名・運営法人・所在地の一覧です。その法人が初めて行うサービスかどうかの印もつけています。",
         write_csv(dd / f"ugoki-{span}.csv", f"{label(prev)}と{label(latest)}の公表データをくらべ、掲載の有無で判定。実際の開設・廃止日とは一致しない場合がある。掲載終了には休止や番号の変更も含む。",
                   ["区分", "サービス", "都道府県", "市区町村", "事業所番号", "事業所名", "運営法人", "法人番号", "法人のようす"], move_rows), len(move_rows)),
        ("nai.csv", f"そのサービスが1か所もない市区町村（{LATEST_LABEL}時点）", "サービスごとに、事業所が1か所もない市区町村を並べた表です。",
         write_csv(dd / "nai.csv", f"{LATEST_LABEL}時点で、なんらかの障害福祉サービスの事業所がある市区町村のうち、そのサービスの事業所が所在地にない市区町村。近くの市区町村の事業所を使える場合もある。",
                   ["サービス", "都道府県", "市区町村"], gap_rows), len(gap_rows)),
    ]
    dl_names = {"todofuken.csv": f"ジモふく_都道府県別事業所数_{latest}.csv", "shikuchoson.csv": f"ジモふく_市区町村別事業所数_{latest}.csv",
                f"ugoki-{span}.csv": f"ジモふく_新規掲載と掲載終了_{span}.csv", "nai.csv": f"ジモふく_サービスがない市区町村_{latest}.csv"}
    def size_label(b):
        return f"{b / 1024 / 1024:.1f}MB" if b >= 1024 * 1024 else f"{max(1, b // 1024):,}KB"
    dl_html = "".join(
        f'<li><a class="dl" href="{E(fn)}" download="{E(dl_names[fn])}"><b>{E(t)}</b><span>{E(d)}</span>'
        f'<span class="meta">CSV（Excel で開けます）・{n:,}行・{size_label(size)}</span></a></li>'
        for fn, t, d, size, n in files)

    svc_opts = "".join(f'<optgroup label="{E(g)}">' + "".join(f'<option value="{c}">{E(SERVICES[c][1])}</option>' for c in cs if c in S) + "</optgroup>"
                       for g, cs in GROUPS)
    pref_opts = "".join(f'<option value="{pi}">{PREFS[pi]}</option>' for pi in range(47))
    blob = json.dumps(dict(P=PREFS, S=PREF_SLUGS, T=T, N={c: SERVICES[c][1] for c in codes},
                           pl=[href(rel, f"p/{PREF_SLUGS[pi]}/") for pi in range(47)], pp=[POP_PREF.get(pi) for pi in range(47)],
                           cur=LATEST_LABEL, prev=label(prev), ya=label(ya) if ya else ""),
                      ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    n_new = sum(1 for r in move_rows if r[0] == "新規掲載")
    n_first = sum(1 for r in move_rows if r[0] == "新規掲載" and r[8])
    hero = f"""<div>
  {crumbs(rel, [("お仕事で使う方へ", None)])}
  <div class="eyebrow" style="margin-top:12px">データ　{E(LATEST_LABEL)}時点</div>
  <h1>お仕事で使う方へ</h1>
  <p class="lede">事業所の運営、相談支援、自治体の計画づくりなどに使えるよう、地域ごとの事業所の数と増え方、半年間の動きをまとめました。表はそのままダウンロードできます。</p>
  <div class="big"><div><span class="n">{n_new:,}</span><span class="u">件</span></div>
    <div class="meta"><span>この半年に新しく載った事業所</span><span>うち <b>{n_first:,}件</b> は、その法人が初めて行うサービス</span></div></div>
</div>"""
    body = f"""
<section id="compare"><h2>地域のくらべ表</h2>
<p class="sec-sub">地域とサービスを選ぶと、事業所の数と、半年前・1年前からの増え方を一覧にします。表の見出しを押すと並べ替えられます。</p>
<div class="controls">
  <select id="cp-area" aria-label="地域"><option value="-1">全国（都道府県ごと）</option>{pref_opts}</select>
  <select id="cp-svc" aria-label="サービス"><option value="all">全サービス（延べ）</option>{svc_opts}</select>
</div>
<p class="note" id="cp-note"></p>
<div class="table-wrap"><table class="sortable" id="cp-table"><thead><tr>
  <th><button data-k="name">地域</button></th>
  <th class="r"><button data-k="n">事業所数</button></th>
  <th class="r"><button data-k="d6">半年の増減</button></th>
  <th class="r"><button data-k="d12">1年の増減</button></th>
  <th class="r"><button data-k="r12">1年の増え方</button></th>
  <th class="r"><button data-k="corp">運営法人</button></th>{'<th class="r"><button data-k="per">人口1万人あたり</button></th>' if POP_PREF else ''}
</tr></thead><tbody id="cp-body"></tbody></table></div>
<p class="note">運営法人は、その地域でそのサービスを行う法人の数です（{E(LATEST_LABEL)}時点）。市区町村は事業所の所在地で数えています。{f"人口1万人あたりは、{E(POP_ASOF[0])}の人口で割った数です（{POP_SOURCE}）。" if POP_PREF else ""}</p>
</section>
<section id="moves"><h2>半年の動き</h2>
<p class="sec-sub">{E(label(prev))}から{E(LATEST_LABEL)}までに、新しく公表データに載った事業所と、載らなくなった事業所です。「初めて」の印は、その法人がそのサービスを全国でまだ行っていなかった（新しく始めた）ことを示します。</p>
<div class="controls">
  <select id="mv-pref" aria-label="都道府県"><option value="">都道府県を選んでください</option>{pref_opts}</select>
  <select id="mv-svc" aria-label="サービス"><option value="all">全サービス</option>{svc_opts}</select>
  <div class="seg" id="mv-kind" role="group" aria-label="区分">
    <button data-kind="1" aria-pressed="true">新しく載った</button>
    <button data-kind="0" aria-pressed="false">載らなくなった</button>
  </div>
  <label class="check"><input type="checkbox" id="mv-first"> 初めての法人だけ</label>
</div>
<p class="note" id="mv-note">都道府県を選ぶと一覧が出ます。</p>
<div class="dir"><ul id="mv-list" class="mv-list"></ul></div>
<button class="more" id="mv-more" hidden>さらに表示</button>
<p class="note">掲載の有無で判定しているため、実際の開設・廃止日とは一致しない場合があります。「載らなくなった」には、廃止のほか休止や事業所番号の変更も含みます。</p>
</section>
<section id="gaps"><h2>そのサービスが1か所もない市区町村</h2>
<p class="sec-sub">サービスを選ぶと、その事業所が1か所もない市区町村を一覧にします。開業する場所を考えるときや、地域で足りないサービスを確かめるときに使えます。</p>
<div class="controls">
  <select id="gp-svc" aria-label="サービス"><option value="">サービスを選んでください</option>{svc_opts}</select>
  <select id="gp-pref" aria-label="地域"><option value="-1">全国</option>{pref_opts}</select>
</div>
<p class="note" id="gp-note">サービスを選ぶと一覧が出ます。</p>
<div id="gp-list" class="gp-list"></div>
<p class="note">ここに出るのは、なんらかの障害福祉サービスの事業所がある市区町村です。事業所の所在地で数えているため、近くの市区町村の事業所を使える場合もあります。</p>
</section>
<section id="near-link"><a class="pro-link" href="near/"><span class="eyebrow">地図の場所から</span><b>近くの事業所を、近い順に出す</b><span>住所・市区町村・いまいる場所から、近い事業所を距離つきで並べます。相談支援で利用先の候補を探すときに。</span><i aria-hidden="true">→</i></a></section>
<section id="download"><h2>データのダウンロード</h2>
<p class="sec-sub">どれも CSV という形式で、Excel でそのまま開けます。データが新しくなるたびに作り直しています（年2回、3月末と9月末の時点）。</p>
<ul class="dl-list">{dl_html}</ul>
<div class="howto"><h3>使うときのお願い</h3>
<p>資料や会議などで使うときは、出典として次のように書いてください。ファイルの1行目にも同じ文が入っています。</p>
<p class="cite">{E(CSV_SOURCE)}</p>
<p>事業所ごとの住所・電話番号などすべての項目が必要な場合は、国のもとのデータ（<a href="https://www.wam.go.jp/content/wamnet/pcpub/top/sfkopendata/">WAM NET のオープンデータ</a>）を使ってください。</p></div>
</section>"""
    scripts = f'<script id="data-data" type="application/json">{blob}</script>\n<script src="{rel}assets/data.js" defer></script>'
    page(path, "お仕事で使う方へ｜障害福祉の事業所データ（地域のくらべ表・ダウンロード）",
         f"障害福祉サービス事業所の数を、都道府県・市区町村・サービスごとにくらべられる表と、半年間に新しく載った事業所の一覧。CSV でダウンロードできます（{LATEST_LABEL}時点）。",
         hero, body, scripts,
         og=og_image("data", "お仕事で使う方へ", "障害福祉の事業所データ", n_new, "件",
                     ["この半年に新しく載った事業所", "地域のくらべ表", "CSV でダウンロード"]))
    print(f"データページ: 動き {len(move_rows):,}件、市区町村CSV {len(muni_rows):,}行")


def office_place(o):
    mk = next(iter(o["munis"]), None)
    return PREFS[o["p"]] + (mk[1] if mk else "")


def build_matome(S, codes, periods, latest, prev, year_ago, new_nos):
    """市区町村ごとの「まとめ1枚」。そのまま印刷して会議などで使えるようにする。"""
    ya = year_ago if year_ago != prev else None
    L = {c: S[c][latest] for c in codes}
    munis = sorted({mk for c in codes for mk in L[c]["muni"]})
    by_pref = collections.defaultdict(list)
    for mk in munis:
        by_pref[mk[0]].append(mk)
    # 市区町村ごとの事業所（最新）と、半年で載らなくなった事業所
    here = collections.defaultdict(list)
    gone = collections.defaultdict(list)
    for c in codes:
        for no, o in L[c]["offices"].items():
            for mk in o["munis"]:
                here[mk].append((c, no, o))
        if prev in S[c]:
            for no, o in S[c][prev]["offices"].items():
                if no not in L[c]["offices"]:
                    for mk in o["munis"]:
                        gone[mk].append((c, no, o))
    rank = {}
    for c in codes:
        for pi, ms in by_pref.items():
            order = sorted((m for m in ms if L[c]["muni"].get(m)), key=lambda m: -L[c]["muni"][m])
            for i, m in enumerate(order):
                rank[(c, m)] = (i + 1, len(order))

    def cnt(c, p, mk):
        return S[c][p]["muni"].get(mk, 0) if p and p in S[c] else None

    rel = "../../../"
    for mk in munis:
        pi, mname = mk
        pref = PREFS[pi]
        offs = here[mk]
        tot = sum(L[c]["muni"].get(mk, 0) for c in codes)
        tot0 = sum(cnt(c, prev, mk) or 0 for c in codes)
        tot1 = sum(cnt(c, ya, mk) or 0 for c in codes) if ya else None
        corps = collections.Counter(o["corp_key"] for _, _, o in offs)
        cname = {o["corp_key"]: o["corp"] for _, _, o in offs}
        new_here = [(c, no, o) for c, no, o in offs if no in new_nos[c]]
        mpop = pop_of(pi, mname)
        rows = []
        missing = []
        for gname, cs in GROUPS:
            gr = []
            for c in cs:
                if c not in S:
                    continue
                v = L[c]["muni"].get(mk, 0)
                v0, v1 = cnt(c, prev, mk), cnt(c, ya, mk)
                if not v and not v0:
                    missing.append(SERVICES[c][1])
                    continue
                ncorp = len({o["corp_key"] for cc, _, o in offs if cc == c})
                r = rank.get((c, mk))
                per = (f'<td class="r tnum">{per10k(v, mpop)}<span class="note">（県 {per10k(L[c]["pref"].get(pi, 0), POP_PREF.get(pi))}）</span></td>'
                       if mpop else "")
                gr.append(f'<tr><td class="name">{E(SERVICES[c][1])}</td><td class="n">{v:,}</td>'
                          f'<td class="r">{delta(v - v0) if v0 is not None else ""}</td><td class="r">{delta(v - v1) if v1 is not None else ""}</td>'
                          f'<td class="r tnum">{ncorp:,}</td><td class="r tnum">{f"{r[0]}位 / {r[1]}" if r else "－"}</td>{per}</tr>')
            if gr:
                rows.append(f'<tr class="grp"><td colspan="{7 if mpop else 6}">{E(gname)}</td></tr>' + "".join(gr))
        top = corps.most_common(10)
        top_rows = "".join(f'<tr><td class="r tnum">{i + 1}</td><td class="name">{corp_link(rel, k, cname[k])}</td><td class="n">{n:,}</td></tr>'
                           for i, (k, n) in enumerate(top))

        def li(c, no, o):
            fp = fac_path(no) if no in L[c]["offices"] else None
            nm = o["munis"].get(mk, (o["name"],))[0]
            nm = f'<a href="{href(rel, fp)}">{E(nm)}</a>' if fp else E(nm)
            return f'<li><b>{nm}</b><span>{E(SERVICES[c][1])}｜{corp_link(rel, o["corp_key"], o["corp"])}</span></li>'
        new_html = "".join(li(*x) for x in sorted(new_here, key=lambda x: (codes.index(x[0]), x[2]["name"])))
        gone_html = "".join(li(*x) for x in sorted(gone[mk], key=lambda x: (codes.index(x[0]), x[2]["name"])))
        hero = f"""<div>
  {crumbs(rel, [("お仕事で使う方へ", href(rel, "data/")), (pref, None), (mname, None)])}
  <div class="eyebrow" style="margin-top:12px">{E(pref)}　{E(LATEST_LABEL)}時点のまとめ</div>
  <h1>{E(mname)}の障害福祉のまとめ</h1>
  <div class="big"><div><span class="n">{tot:,}</span><span class="u">事業所（延べ）</span></div>
    <div class="meta"><span>半年で <b>{delta(tot - tot0)}</b></span>{f'<span>1年で <b>{delta(tot - tot1)}</b></span>' if tot1 is not None else ''}<span>運営法人 <b>{len(corps):,}</b></span><span>半年の新規掲載 <b>{len(new_here):,}件</b></span>{f'<span>人口 <b>{mpop:,}人</b>（{E(POP_ASOF[0])}）</span>' if mpop else ''}</div></div>
  <p class="since noprint"><button class="print" onclick="window.print()">このページを印刷する</button>　<a href="{href(rel, muni_path(pi, mname))}">{E(mname)}の事業所の一覧へ</a></p>
</div>"""
        body = f"""
<section><h2>サービス別の事業所数</h2><p class="sec-sub">増減は{E(label(prev))}{f"・{E(label(ya))}" if ya else ""}との比較、順位は{E(pref)}の市区町村の中での順位です。運営法人は、{E(mname)}でそのサービスを行う法人の数です。</p>
<div class="table-wrap"><table><thead><tr><th>サービス</th><th class="r">事業所数</th><th class="r">半年</th><th class="r">1年</th><th class="r">法人</th><th class="r">県内順位</th>{'<th class="r">人口1万人あたり</th>' if mpop else ''}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>
{f'<p class="note"><b>{E(mname)}に事業所がないサービス：</b>{E("、".join(missing))}</p>' if missing else ''}</section>
<section><h2>事業所の多い運営法人</h2><p class="sec-sub">{E(mname)}で運営している事業所の数（サービスごとに数えた延べ数）の多い順です。</p>
<div class="table-wrap"><table><thead><tr><th class="r">順位</th><th>法人</th><th class="r">事業所</th></tr></thead><tbody>{top_rows}</tbody></table></div></section>
<section><h2>この半年の動き</h2><p class="sec-sub">{E(label(prev))}から{E(LATEST_LABEL)}までに、新しく公表データに載った事業所と、載らなくなった事業所です。掲載の有無で判定しているため、実際の開設・廃止日とは一致しない場合があります。</p>
<div class="dir"><details open><summary>新しく載った<span class="c">{len(new_here):,}件</span></summary>{f"<ul>{new_html}</ul>" if new_html else ""}</details>
<details{" open" if len(gone[mk]) <= 20 else ""}><summary>載らなくなった<span class="c">{len(gone[mk]):,}件</span></summary>{f"<ul>{gone_html}</ul>" if gone_html else ""}</details></div></section>
<p class="note">{E(CSV_SOURCE)}（{E(LATEST_LABEL)}時点）。{E(POP_SOURCE) + "（" + E(POP_ASOF[0]) + "）。" if mpop else ""}</p>"""
        page(matome_path(pi, mname), f"{pref}{mname}の障害福祉のまとめ（事業所数・増減・運営法人）",
             f"{pref}{mname}の障害福祉サービス事業所は延べ{tot:,}件（{LATEST_LABEL}時点）。サービス別の事業所数と増減、県内順位、事業所の多い運営法人、半年間に新しく載った事業所。",
             hero, body, og=muni_og(pi, mname))
    print(f"まとめページ: {len(munis):,}")


# ---------------------------------------------------------------- くらしやすさ（障がいのある方・家族の目線）

KURASHI_DIR = "kurashi/"
# 分野：(見出し, 一言, サービス)。数は延べ（1つの事業所が複数のサービスを行うときはサービスごとに数える）
KURASHI_FIELDS = [
    ("子ども", "発達の支援や、放課後・休みの日に通う場所", ["63", "65", "67", "66", "64"]),
    ("働く", "就職をめざす訓練や、自分のペースで働く場所", ["60", "45", "46", "62"]),
    ("日中に通う", "介護を受けながら日中を過ごす場所や、生活の訓練", ["22", "42", "41", "21"]),
    ("住まい", "グループホームや入所施設、泊まりで使えるショートステイ", ["33", "32", "24", "61", "34"]),
    ("家での支え", "ヘルパーが家に来るサービスや、外出の付きそい", ["11", "12", "15", "13", "14"]),
    ("相談", "サービスを使うための計画づくりや、くらしの相談", ["52", "70", "53", "54"]),
]
KURASHI_OPEN = ["65", "63", "60", "45", "46", "22", "42", "41"]   # 土曜・夕方に開いているかを数える通うサービス


def kurashi_ok(mk, munis):
    """くらしやすさのページを作る市区町村か。人口がわかり、区に分かれた政令市そのものでないもの。"""
    pi, m = mk
    return bool(pop_of(pi, m)) and not any(x[0] == pi and x[1] != m and x[1].startswith(m) and x[1].endswith("区") for x in munis)


def kurashi_path(pi, name):
    return f"{KURASHI_DIR}{PREF_SLUGS[pi]}/{name}/"


def kurashi_word(a, nat):
    """人口1万人あたりの数を全国とくらべた言い方。"""
    if a is None or not nat:
        return None, ""
    if a == 0:
        return "none", "ない"
    r = a / nat
    return ("hi", "多い") if r >= 1.2 else ("lo", "少ない") if r <= 0.8 else ("mid", "ふつう")


def build_kurashi(S, codes, periods, latest, prev):
    """市区町村ごとの「障がいのある方のくらしやすさ」。分野ごとの充実度を、人口あたりの数で全国・県とくらべる。
    総合点や順位はつけない（数の多さだけでくらしやすさは決まらないため）。"""
    L = {c: S[c][latest] for c in codes}
    P = {c: S[c].get(prev) for c in codes}
    fields = [(h, d, [c for c in cs if c in L]) for h, d, cs in KURASHI_FIELDS]
    munis = sorted({mk for c in codes for mk in L[c]["muni"]})
    nat_pop = sum(POP_PREF.values()) or None

    def fcount(cs, mk=None, pi=None, src=L):
        if mk is not None:
            return sum(src[c]["muni"].get(mk, 0) for c in cs if src.get(c))
        if pi is not None:
            return sum(src[c]["pref"].get(pi, 0) for c in cs if src.get(c))
        return sum(src[c]["n"] for c in cs if src.get(c))

    nat_per = {h: (fcount(cs) / nat_pop * 10000 if nat_pop else None) for h, _, cs in fields}
    # 市区町村ごとの位置（事業所の位置の真ん中）と、土曜・夕方に開いている通う場所の数、B型の工賃
    pts = collections.defaultdict(list)
    opens = collections.defaultdict(lambda: [0, 0, 0])   # [わかる数, 土曜も開く, 17時以降も開く]
    wages = collections.defaultdict(list)
    pref_wages = collections.defaultdict(list)
    for c in codes:
        for no, o in L[c]["offices"].items():
            ll = Nearby.ll(o)
            sat, _ = open_days(o.get("closed")) if c in KURASHI_OPEN else (None, None)
            e = end_min(o.get("hours")) if c in KURASHI_OPEN else None
            if c == B_CODE and no in KOUCHIN:
                pref_wages[o["p"]].append(KOUCHIN[no]["yen"])
            for mk in o["munis"]:
                if ll:
                    pts[mk].append(ll)
                if sat is not None:
                    x = opens[mk]
                    x[0] += 1
                    x[1] += int(sat)
                    x[2] += int(bool(e and e >= 17 * 60))
                if c == B_CODE and no in KOUCHIN:
                    wages[mk].append(KOUCHIN[no]["yen"])
    center = {}
    for mk, ps in pts.items():
        las, lns = sorted(p[0] for p in ps), sorted(p[1] for p in ps)
        center[mk] = (las[len(las) // 2], lns[len(lns) // 2])
    is_city_with_wards = {(pi, m[:m.index("市") + 1]) for pi, m in munis if re.search(r"市.+区$", m)}

    def neighbors(mk, k=6):
        if mk not in center:
            return []
        la, ln = center[mk]
        cand = [(dist_km(la, ln, *center[m]), m) for m in center if m != mk and m not in is_city_with_wards]
        return [m for d, m in sorted(cand)[:k] if d <= 40]

    def per_of(n, pop):
        return n / pop * 10000 if pop else None

    def field_rows(mk, pop):
        out = []
        for h, d, cs in fields:
            n = fcount(cs, mk)
            n0 = fcount(cs, mk, src=P) if prev else None
            a = per_of(n, pop)
            out.append(dict(h=h, d=d, cs=cs, n=n, n0=n0, per=a, word=kurashi_word(a, nat_per[h])))
        return out

    rel = "../../../"
    made = 0
    for mk in munis:
        pi, mname = mk
        if mk in is_city_with_wards or not pop_of(pi, mname):
            continue
        pref = PREFS[pi]
        pop = pop_of(pi, mname)
        ppop = POP_PREF.get(pi)
        rows = field_rows(mk, pop)
        many = [r["h"] for r in rows if r["word"][0] == "hi"]
        few = [r["h"] for r in rows if r["word"][0] in ("lo", "none")]
        lead = f"{E(mname)}は、全国とくらべて"
        if len(few) == len(rows):
            lead += "どの分野も、人口のわりに事業所が少なめです。となりの市区町村の事業所を使えることもあります。"
        elif many and few:
            lead += f"「{'」「'.join(many)}」の事業所が多く、「{'」「'.join(few)}」が少なめです。"
        elif many:
            lead += f"「{'」「'.join(many)}」の事業所が多く、ほかの分野もふつう以上です。"
        elif few:
            lead += f"「{'」「'.join(few)}」の事業所が少なめです。" + ("ほかの分野はふつうです。" if len(few) < len(rows) else "")
        else:
            lead += "どの分野もふつうの数です。"
        cards = []
        missing_all = []
        for r in rows:
            k, w = r["word"]
            pp = per_of(fcount(r["cs"], pi=pi), ppop)
            nat = nat_per[r["h"]]
            scale = max(r["per"] or 0, pp or 0, nat or 0) or 1
            def bar(lbl, v, cls=""):
                return (f'<div class="ks-bar{cls}"><span>{lbl}</span><div class="bar"><i style="width:{min(100, (v or 0) / scale * 100):.0f}%"></i></div>'
                        f'<b class="tnum">{(v or 0):.1f}</b></div>')
            svc = []
            for c in r["cs"]:
                v = L[c]["muni"].get(mk, 0)
                if v:
                    svc.append(f'<a href="{href(rel, ms_path(pi, mname, c))}">{E(SERVICES[c][1])} <b>{v:,}</b></a>')
                else:
                    missing_all.append(SERVICES[c][1])
                    svc.append(f'<span class="none">{E(SERVICES[c][1])} 0</span>')
            ch = "" if r["n0"] is None else f'<span class="ks-ch">半年で {delta(r["n"] - r["n0"])}</span>'
            cards.append(f"""<div class="ks-card">
  <div class="ks-top"><h3>{E(r["h"])}</h3><span class="ks-w {k}">{E(w)}</span></div>
  <p class="ks-d">{E(r["d"])}</p>
  <p class="ks-n"><span class="tnum">{r["n"]:,}</span>か所{ch}</p>
  <div class="ks-bars"><p class="ks-cap">人口1万人あたり</p>{bar(E(mname) if len(mname) <= 6 else "この街", r["per"], " me")}{bar(E(pref), pp)}{bar("全国", nat)}</div>
  <div class="ks-svcs">{"".join(svc)}</div>
</div>""")
        # 土曜・夕方
        op = opens.get(mk)
        open_html = ""
        if op and op[0]:
            open_html = f"""<section><h2>土曜や夕方も開いている通う場所</h2><p class="sec-sub">放課後等デイ・児童発達支援・就労系・生活介護など、通うサービスの事業所のうち、公表データに休みの日や時間が書かれている{op[0]:,}か所を数えました。</p>
<div class="kpis"><div class="kpi"><span class="k">土曜も開いている</span><span class="v">{op[1]:,}<small>か所（{op[1] / op[0] * 100:.0f}%）</small></span></div>
<div class="kpi"><span class="k">平日17時以降も開いている</span><span class="v">{op[2]:,}<small>か所（{op[2] / op[0] * 100:.0f}%）</small></span></div></div>
<p class="note">休みの日や時間は事業所が届け出た内容で、祝日や月ごとの予定は書かれていないことがあります。くわしくは各事業所に確かめてください。</p></section>"""
        wg = wages.get(mk, [])
        pw = pref_wages.get(pi, [])
        wage_html = ""
        if len(wg) >= 3 and pw:
            a, b = sum(wg) / len(wg), sum(pw) / len(pw)
            wage_html = (f'<section><h2>就労B型の平均工賃</h2><p class="sec-sub">B型で働いたときに受け取るお金（工賃）の月平均です。{E(pref)}の工賃実績の公表資料にある{len(wg)}か所の平均です。</p>'
                         f'<div class="kpis"><div class="kpi"><span class="k">{E(mname)}</span><span class="v">{a:,.0f}<small>円</small></span></div>'
                         f'<div class="kpi"><span class="k">{E(pref)}全体</span><span class="v">{b:,.0f}<small>円</small></span></div></div>'
                         f'<p class="sec-sub"><a href="{href(rel, ms_path(pi, mname, B_CODE))}">{E(mname)}の就労B型を工賃の高い順に見る</a></p></section>')
        nb = neighbors(mk)
        nb_rows = []
        for m in nb:
            mp = pop_of(*m)
            if not mp:
                continue
            cells = "".join(f'<td class="c"><span class="ks-w {kurashi_word(per_of(fcount(cs, m), mp), nat_per[h])[0]}">{E(kurashi_word(per_of(fcount(cs, m), mp), nat_per[h])[1])}</span></td>'
                            for h, _, cs in fields)
            nb_rows.append(f'<tr><td class="name"><a href="{href(rel, kurashi_path(*m))}">{E(m[1])}</a></td>{cells}</tr>')
        me_cells = "".join(f'<td class="c"><span class="ks-w {r["word"][0]}">{E(r["word"][1])}</span></td>' for r in rows)
        nb_html = ""
        if nb_rows:
            nb_html = f"""<section><h2>近くの市区町村とくらべる</h2><p class="sec-sub">通うサービスは、となりの市区町村の事業所を使えることも多くあります。お住まいの市区町村の窓口で、使えるかどうかを確かめてください。</p>
<div class="table-wrap"><table class="ks-table"><thead><tr><th>市区町村</th>{"".join(f'<th class="c">{E(h)}</th>' for h, _, _ in fields)}</tr></thead>
<tbody><tr class="me"><td class="name">{E(mname)}</td>{me_cells}</tr>{"".join(nb_rows)}</tbody></table></div></section>"""
        small = '<p class="note">人口が少ない町村では、1か所の違いで「多い」「少ない」が大きく変わります。</p>' if pop < 20000 else ""
        x = area_report_for(pi, mname)
        hero = f"""<div>
  {crumbs(rel, [(pref, href(rel, f"p/{PREF_SLUGS[pi]}/")), (mname, href(rel, muni_path(pi, mname))), ("くらしやすさ", None)])}
  <div class="eyebrow" style="margin-top:12px">{E(pref)}　{E(LATEST_LABEL)}時点</div>
  <h1>{E(mname)}の障がいのある方のくらしやすさ</h1>
  <p class="ks-lead">{lead}</p>
  <p class="since noprint"><button class="print" onclick="window.print()">このページを印刷する</button>　<a href="{href(rel, muni_path(pi, mname))}">{E(mname)}の事業所の一覧へ</a></p>
</div>"""
        body = f"""
<section><h2>分野ごとの事業所の数</h2><p class="sec-sub">人口1万人あたりの事業所の数を、全国とくらべて「多い」（全国の1.2倍以上）「ふつう」「少ない」（0.8倍以下）で表しています。数が多いほど選べる事業所が多いということで、サービスの良し悪しを表すものではありません。</p>
{small}<div class="ks-cards">{"".join(cards)}</div>
{f'<p class="note"><b>{E(mname)}にまだないサービス：</b>{E("、".join(missing_all))}</p>' if missing_all else ''}</section>
{open_html}{wage_html}{nb_html}
<section><h2>この数字の見方</h2><ul class="ks-how">
<li>数は国の公表データ（{E(LATEST_LABEL)}時点）に載っている事業所の数です。1つの事業所が複数のサービスを行うときは、サービスごとに数えています。</li>
<li>人口あたりの数は、障がいのある方の数ではなく、全体の人口で割っています。子どもの分野も同じです。</li>
<li>空きがあるか、どんな支援をしているかは、事業所ごとに違います。気になる事業所には見学を申しこんでみてください（<a href="{href(rel, "start/kengaku/")}">見学チェックシート</a>）。</li>
<li>どのサービスを使えばいいかわからないときは、<a href="{href(rel, "start/")}">どのサービスを探せばいい？</a>や、{E(mname)}の障がい福祉の窓口・相談支援事業所に相談できます。</li>
</ul></section>
<aside class="ks-pro noprint"><p>{E(mname)}で事業所の開設を考えている方へ：人口あたりの数や競合の状況、収支の試算をまとめた<a data-cta="kurashi" href="{href(rel, AREA_PATH)}{('#' + urllib.parse.quote(x['city'])) if x else ''}">地域レポート（無料）</a>もあります。</p></aside>
<p class="note">{E(CSV_SOURCE)}（{E(LATEST_LABEL)}時点）。{E(POP_SOURCE)}（{E(POP_ASOF[0])}）。{"就労B型の工賃は各都道府県の工賃実績の公表資料から。" if wage_html else ""}</p>"""
        words = "・".join(f"{r['h']}{r['word'][1]}" for r in rows)
        page(kurashi_path(pi, mname), f"{mname}（{pref}）の障がいのある方のくらしやすさ｜福祉サービスの充実度",
             f"{pref}{mname}の障がい福祉サービスを、子ども・働く・日中に通う・住まい・家での支え・相談の分野ごとに、人口あたりの事業所の数で全国とくらべました（{words}）。{LATEST_LABEL}時点。",
             hero, body, og=muni_og(pi, mname))
        made += 1
    # 入口：都道府県ごとの市区町村の一覧
    rel = "../"
    by_pref = collections.defaultdict(list)
    for pi, m in munis:
        if (pi, m) not in is_city_with_wards and pop_of(pi, m):
            by_pref[pi].append(m)
    blocks = "".join(f'<details><summary>{E(PREFS[pi])}<span class="c">{len(ms)}</span></summary><div class="pref-grid">'
                     + "".join(f'<a href="{href(rel, kurashi_path(pi, m))}"><span>{E(m)}</span></a>' for m in ms) + "</div></details>"
                     for pi, ms in sorted(by_pref.items()))
    hero = f"""<div>
  <div class="eyebrow">障がいのある方・ご家族へ</div>
  <h1>市区町村ごとのくらしやすさ</h1>
  <p class="ks-lead">お住まいの市区町村や、引っ越しを考えている街に、障がい福祉の事業所がどれくらいあるかを、子ども・働く・住まいなどの分野ごとに全国とくらべて見られます。無料で、登録もいりません。</p>
</div>"""
    body = f'<section><h2>都道府県から選ぶ</h2><div class="dir">{blocks}</div></section>'
    page(KURASHI_DIR, "市区町村ごとの障がいのある方のくらしやすさ｜福祉サービスの充実度",
         "全国の市区町村の障がい福祉サービスを、子ども・働く・日中に通う・住まい・家での支え・相談の分野ごとに、人口あたりの事業所の数で全国とくらべて見られます。",
         hero, body)
    print(f"くらしやすさ: {made:,}")


def build_corps(S, codes, periods, latest, prev, new_nos):
    """法人ごとのページ。どの地域で何を運営しているかを一覧にする。"""
    cur = collections.defaultdict(dict)    # 法人番号 → 事業所番号 → [サービス, ...], o
    for c in codes:
        for no, o in S[c][latest]["offices"].items():
            if o["corp_key"] in CORP_PAGES:
                cur[o["corp_key"]].setdefault(no, [[], o])[0].append(c)
    prevc = collections.defaultdict(collections.Counter)
    gone = collections.defaultdict(list)
    for c in codes:
        if prev not in S[c]:
            continue
        L = S[c][latest]["offices"]
        for no, o in S[c][prev]["offices"].items():
            if o["corp_key"] in CORP_PAGES:
                prevc[o["corp_key"]][c] += 1
                if no not in L:
                    gone[o["corp_key"]].append((c, no, o))
    rel = "../../"
    for k, offs in cur.items():
        first = next(iter(offs.values()))[1]
        name = first["corp"]
        svc = collections.Counter(c for cs, _ in offs.values() for c in cs)
        prefs = collections.Counter(o["p"] for _, o in offs.values())
        n_new = sum(1 for no, (cs, _) in offs.items() for c in cs if no in new_nos[c])
        total, total0 = sum(svc.values()), sum(prevc[k].values())
        srows = "".join(
            f'<tr><td class="name"><a href="{href(rel, "s/" + SERVICES[c][2] + "/")}">{E(SERVICES[c][1])}</a></td><td class="n">{svc[c]:,}</td>'
            f'<td class="r">{delta(svc[c] - prevc[k][c]) if prev in S[c] else ""}</td></tr>'
            for c in codes if svc[c] or prevc[k][c])
        pref_links = "".join(f'<a href="{href(rel, f"p/{PREF_SLUGS[pi]}/")}"><span>{PREFS[pi]}</span><span class="c">{n:,}</span></a>'
                             for pi, n in sorted(prefs.items(), key=lambda x: (-x[1], x[0])))
        groups = collections.defaultdict(list)
        for no, (cs, o) in offs.items():
            mk = next(iter(o["munis"]), None)
            groups[(o["p"], mk[1] if mk else "")].append((no, cs, o))
        dirs = []
        for (pi, mname), items in sorted(groups.items()):
            lis = "".join(
                f'<li><b>{f"""<a href="{href(rel, fac_path(no))}">{E(display_name(o))}</a>""" if fac_path(no) else E(display_name(o) if o["houses"] else o["name"])}'
                f'{NEW_CHIP if any(no in new_nos[c] for c in cs) else ""}</b><span>{E("・".join(SERVICES[c][1] for c in cs))}</span></li>'
                for no, cs, o in sorted(items, key=lambda x: x[2]["name"]))
            dirs.append(f'<details{" open" if len(groups) <= 6 else ""}><summary>{PREFS[pi]}{E(mname)}<span class="c">{len(items):,}か所</span></summary><ul>{lis}</ul></details>')
        gone_html = "".join(f'<li><b>{E(o["name"])}</b><span>{E(SERVICES[c][1])}｜{E(office_place(o))}</span></li>'
                            for c, no, o in sorted(gone[k], key=lambda x: x[2]["name"]))
        hero = f"""<div>
  {crumbs(rel, [("運営法人", None), (name, None)])}
  <div class="eyebrow" style="margin-top:12px">運営法人　{E(LATEST_LABEL)}時点</div>
  <h1>{E(name)}</h1>
  <div class="big"><div><span class="n">{len(offs):,}</span><span class="u">事業所</span></div>
    <div class="meta"><span>サービス <b>{len(svc)}種類</b></span><span><b>{len(prefs)}</b>都道府県</span><span>半年で（延べ） <b>{delta(total - total0)}</b></span></div></div>
  <p class="since">法人番号 {E(k)}　<a href="https://www.houjin-bangou.nta.go.jp/henkorireki-johoto.html?selHouzinNo={E(k)}" rel="noopener" target="_blank">国税庁の法人番号公表サイトで見る</a></p>
</div>"""
        body = f"""
<section><h2>行っているサービス</h2><p class="sec-sub">サービスごとの事業所数です。増減は{E(label(prev))}との比較です。</p>
<div class="table-wrap"><table><thead><tr><th>サービス</th><th class="r">事業所数</th><th class="r">半年の増減</th></tr></thead><tbody>{srows}</tbody></table></div></section>
<section><h2>事業所のある都道府県</h2><div class="pref-grid">{pref_links}</div></section>
<section><h2>事業所の一覧</h2><p class="sec-sub">所在地ごとにまとめています。「新規掲載」の印は、この半年で新しく公表データに載った事業所です。</p><div class="dir">{"".join(dirs)}</div></section>
{f'<section><h2>この半年で載らなくなった事業所</h2><p class="sec-sub">廃止のほか、休止や事業所番号の変更も含みます。</p><div class="dir"><details><summary>載らなくなった<span class="c">{len(gone[k]):,}件</span></summary><ul>{gone_html}</ul></details></div></section>' if gone_html else ''}"""
        page(corp_path(k), f"{name}が運営する障害福祉事業所（{len(offs):,}か所）",
             f"{name}（法人番号{k}）が運営する障害福祉サービスの事業所{len(offs):,}か所の一覧。サービス別の事業所数、事業所のある都道府県、半年間の増減（{LATEST_LABEL}時点）。",
             hero, body)
    print(f"法人ページ: {len(cur):,}")


def build_about(codes):
    """運営者について。サイトの目的・運営者・データの出どころ・お問い合わせ先をまとめる。"""
    rel = "../"
    hero = f"""<div>
  {crumbs(rel, [("運営者について", None)])}
  <h1>運営者について</h1>
  <p class="lede">{SITE_NAME}は、全国の障害福祉サービスの事業所を、地域やサービスの種類から探せる情報サイトです。</p>
</div>"""
    body = f"""<section><h2>サイトの概要</h2>
<div class="table-wrap"><table class="info"><tbody>
<tr><th scope="row">サイト名</th><td>{SITE_NAME}（じもふく・{TAGLINE}）</td></tr>
<tr><th scope="row">URL</th><td><a href="{rel or './'}">{E(SITE_URL)}/</a></td></tr>
<tr><th scope="row">運営者</th><td>システムM（個人で運営しています）</td></tr>
<tr><th scope="row">内容</th><td>障害福祉サービス{len(codes)}種類の事業所の一覧と地図、地域ごとの事業所数の推移、事業を考える方向けの地域レポート</td></tr>
<tr><th scope="row">お問い合わせ</th><td><a href="{rel}contact/">お問い合わせフォーム</a>からお送りください</td></tr>
</tbody></table></div></section>
<section><h2>このサイトを作った理由</h2>
<p>障害福祉の事業所を探している方に、地域にどんな事業所があるのかを分かりやすく見ていただきたいと思い、{SITE_NAME}を作りました。</p>
<p>国が公表しているデータには全国の事業所の情報がそろっていますが、そのままでは目当ての事業所にたどり着くのに手間がかかります。そこで、お住まいの地域や、利用したいサービスの種類から探しやすい形に整理しています。</p>
<p>また、障害福祉の事業を営む方や、福祉の現場で働く方々には深い敬意を抱いています。日々の支援に携わる皆さまのお役に立てるよう、地域ごとの事業所の動きや需給をまとめた、信頼できる質の高いレポートをお届けしていきます。</p></section>
<section><h2>掲載している情報の出どころ</h2>
<p>事業所の情報は、独立行政法人福祉医療機構の<a href="https://www.wam.go.jp/content/wamnet/pcpub/top/sfkopendata/">WAM NET「障害福祉サービス等情報公表システムデータのオープンデータ」</a>をもとに作成しています。新しいデータが公表されると、自動で取り込んでサイトを更新します。いま載せているのは{E(LATEST_LABEL)}時点のデータです。</p>
<p>内容は国の公表データのとおりで、{SITE_NAME}が各事業所に確認したものではありません。空き状況や利用料、見学については、各事業所へ直接お問い合わせください。</p></section>
<section><h2>ご利用にあたって</h2>
<p>掲載内容には注意を払っていますが、正確さや最新であることを保証するものではありません。このサイトの情報を利用したことで生じた損害については、責任を負いかねますのでご了承ください。</p>
<p>掲載内容のまちがいにお気づきの場合は、<a href="{rel}contact/">お問い合わせ</a>からお知らせください。確認のうえ訂正します。個人情報やアクセス解析の扱いは<a href="{rel}privacy/">プライバシーとアクセス解析について</a>をご覧ください。</p></section>"""
    page("about/", "運営者について",
         f"{SITE_NAME}（{TAGLINE}）の運営者、サイトを作った理由、掲載している情報の出どころについて。", hero, body)


NEWS = ROOT / "data" / "news" / "news.json"


def load_news():
    """data/news/news.json を新しい順に返す（必要な項目がないものは外す）。"""
    try:
        items = json.loads(NEWS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        items = []
    return sorted((i for i in items if i.get("date") and i.get("title") and i.get("url")),
                  key=lambda i: (i["date"], i.get("title", "")), reverse=True)


def news_id(i):
    """ニュース1件のページ内の目印（トップから /news/#n-xxxx で飛べるように）。"""
    return "n-" + hashlib.sha1(i["url"].encode("utf-8")).hexdigest()[:8]


def shoukai_cards(S, codes, latest):
    """紹介する事業所（新しい順）：[(事業所番号, 紹介, 事業所, サービスの短い名前)]。公表データにない（載らなくなった）事業所は出さない。"""
    out = []
    for no, x in sorted(SHOUKAI.items(), key=lambda kv: kv[1].get("date", ""), reverse=True):
        cs = [c for c in codes if no in S[c][latest]["offices"]]
        if not cs:
            continue
        m = GH if GH in cs else cs[0]
        out.append((no, x, S[m][latest]["offices"][no], "・".join(SERVICES[c][1] for c in cs)))
    return out


def shoukai_photo(rel, x, cls):
    f = x.get("photo") or ""
    if not re.fullmatch(r"[\w.-]+\.(?:jpg|jpeg|png|webp|svg)", f):
        return ""
    return f'<img class="{cls}" src="{rel}shoukai/{E(f)}" alt="" loading="lazy" decoding="async">'


def shoukai_top(S, codes, latest):
    """トップの「新しく載った事業所」。連絡をくださった事業所を、事業所から届いたひとことと一緒に並べる。"""
    cards = [c for c in shoukai_cards(S, codes, latest) if c[1].get("top")][:SHOUKAI_TOP]
    NOPIC = '<span class="sk-pic sk-nopic" aria-hidden="true"></span>'
    if not cards:
        return ""
    lis = "".join(
        f'<li><a href="{href("", fac_path(no))}">{shoukai_photo("", x, "sk-pic") or NOPIC}'
        f'<span class="sk-body"><span class="sk-top"><span class="sk-svc">{E(svc)}</span>'
        + ('<span class="sk-sample">見本</span>' if x.get("sample") else "")
        + f'<span class="sk-date">{E(x["date"][5:7].lstrip("0"))}月{E(x["date"][8:10].lstrip("0"))}日</span></span>'
        f'<b class="sk-name">{E(display_name(o))}</b><span class="sk-place">{E(office_place(o))}</span>'
        f'<span class="sk-catch">{E(x.get("catch", ""))}</span></span></a></li>'
        for no, x, o, svc in cards)
    return (f'<section id="shoukai" class="shoukai-new"><div class="feature-h"><span class="badge">事業所からのご紹介</span><h2>新しく載った事業所</h2></div>'
            f'<p class="sec-sub">ジモふくに連絡をくださった事業所を、事業所から届いたひとことと一緒に紹介しています（新しい順）。</p>'
            f'<ul class="shoukai-list">{lis}</ul>'
            f'<p class="shoukai-more">事業所の方へ：ジモふくでのご紹介は<b>無料</b>です。<a href="contact/?s=1">紹介を申し込む</a></p></section>')


def shoukai_box(rel, no):
    """事業所ページの「事業所からのひとこと」。文章と写真は事業所から届いたもの。"""
    x = SHOUKAI.get(no)
    if not x:
        return ""
    paras = "".join(f"<p>{E(t)}</p>" for t in x.get("text", []) if t)
    pts = "".join(f"<li>{E(t)}</li>" for t in x.get("points", []) if t)
    visit = f'<p class="sk-visit"><b>見学・相談</b>{E(x["visit"])}</p>' if x.get("visit") else ""
    d = x["date"]
    return (f'<section class="shoukai-box" id="hitokoto"><div class="sk-head"><span class="eyebrow">事業所からのひとこと</span>'
            + ('<span class="sk-sample">見本</span>' if x.get("sample") else "")
            + f'</div><h2>{E(x.get("catch", ""))}</h2>'
            f'<div class="sk-cols">{shoukai_photo(rel, x, "sk-photo")}<div class="sk-text">{paras}'
            + (f'<ul class="sk-points">{pts}</ul>' if pts else "") + f'{visit}</div></div>'
            f'<p class="note">この欄の文章と写真は、事業所から寄せられたものです（{E(d[:4])}年{E(d[5:7].lstrip("0"))}月{E(d[8:10].lstrip("0"))}日掲載）。'
            f'くわしいことは事業所に直接お問い合わせください。</p></section>')


def news_top(n=3):
    """トップの「障害福祉のニュース」欄。新しい順に n 件、押すと /news/ のその記事へ。"""
    items = load_news()[:n]
    if not items:
        return ""
    lis = "".join(
        f'<li><a href="news/#{news_id(i)}"><span class="nt-meta">{E(i["date"][5:7].lstrip("0"))}月{E(i["date"][8:10].lstrip("0"))}日　{E(i.get("source", ""))}</span>'
        f'<b>{E(i["title"])}</b></a></li>' for i in items)
    return (f'<section id="news" class="news-top"><div class="feature-h"><span class="badge">毎朝更新</span><h2>障害福祉のニュース</h2></div>'
            f'<p class="sec-sub">制度の改正や報酬、行政の発表など、障害福祉の大事な動きを毎朝えらんで、要点とひとこと解説をつけています。</p>'
            f'<ul class="news-top-list">{lis}</ul>'
            f'<p class="news-top-more"><a href="news/">ニュースをすべて見る<i aria-hidden="true">→</i></a></p></section>')


def build_news():
    """障害福祉のニュース。data/news/news.json（毎朝の定期タスクが足す）から /news/ と月ごとの /news/<YYYY-MM>/ を作る。
    1件は {"date","title","source","url","summary","point"}。記事の転載はせず、見出し・自分の言葉の要約・ひとこと解説・元記事へのリンクだけを載せる。"""
    items = load_news()
    months = sorted({i["date"][:7] for i in items}, reverse=True)

    def card(i):
        point = f'<p><b>ひとこと：</b>{E(i["point"])}</p>' if i.get("point") else ""
        return f"""<li class="news-item" id="{news_id(i)}"><div class="note">{E(i["date"])}　{E(i.get("source", ""))}</div>
<h3><a href="{E(i["url"])}" rel="noopener" target="_blank">{E(i["title"])}</a></h3>
<p>{E(i.get("summary", ""))}</p>{point}</li>"""

    def listing(rows):
        out, day = [], None
        for i in rows:
            if i["date"] != day:
                if day:
                    out.append("</ul></section>")
                day = i["date"]
                out.append(f'<section><h2>{E(day)}</h2><ul class="news-list">')
            out.append(card(i))
        if day:
            out.append("</ul></section>")
        return "".join(out)

    def month_links(rel):
        if not months:
            return ""
        links = "　".join(f'<a href="{rel}news/{m}/">{m[:4]}年{int(m[5:])}月</a>' for m in months)
        return f"<section><h2>月ごとのニュース</h2><p>{links}</p></section>"

    about = """<section><h2>このページについて</h2><p>厚生労働省やこども家庭庁の発表、福祉の専門紙などから、障害福祉に関わるニュースを毎朝えらんで、要点とひとこと解説をつけています。くわしい内容は、それぞれの元の記事・資料をご覧ください。</p></section>"""
    rel = "../"
    hero = f"""<div>
  {crumbs(rel, [("障害福祉のニュース", None)])}
  <div class="eyebrow" style="margin-top:12px">毎朝更新</div>
  <h1>障害福祉のニュース</h1>
  <p class="lede">制度の改正や報酬、行政の発表など、障害福祉の大事な動きを毎朝まとめています。事業所の方、ご本人・ご家族、相談支援の方に関わるポイントをひとことで。</p>
</div>"""
    recent = items[:40]
    body = (listing(recent) if recent else "<section><h2>準備中です</h2><p>まもなく毎朝のニュースを載せはじめます。</p></section>") + month_links(rel) + about
    page("news/", "障害福祉のニュース（毎朝更新）",
         "障害福祉の制度改正・報酬・行政の発表などのニュースを毎朝まとめ、要点とひとこと解説をつけています。", hero, body)
    for m in months:
        rel = "../../"
        label_m = f"{m[:4]}年{int(m[5:])}月"
        hero = f"""<div>
  {crumbs(rel, [("障害福祉のニュース", rel + "news/"), (label_m, None)])}
  <h1>障害福祉のニュース　{label_m}</h1>
</div>"""
        page(f"news/{m}/", f"障害福祉のニュース {label_m}",
             f"{label_m}の障害福祉のニュースのまとめ。", hero,
             listing([i for i in items if i["date"].startswith(m)]) + month_links(rel))


def build_privacy():
    """アクセス解析で外部に送る情報を知らせるページ。"""
    rel = "../"
    hero = f"""<div>
  {crumbs(rel, [("プライバシーとアクセス解析について", None)])}
  <h1>プライバシーとアクセス解析について</h1>
</div>"""
    ga = f"""<section><h2>アクセス解析（Google アナリティクス）</h2>
<p>{SITE_NAME}では、どのページがよく見られているかを知り、サイトをよくするために、Google LLC の「Google アナリティクス」を使っています。</p>
<div class="table-wrap"><table class="info"><tbody>
<tr><th scope="row">送る先</th><td>Google LLC</td></tr>
<tr><th scope="row">送る情報</th><td>見たページの住所、前に見ていたページ、日時、お使いのブラウザや端末の種類、おおよその地域、Cookie などで作られる識別番号</td></tr>
<tr><th scope="row">使いみち</th><td>アクセス数や、よく見られるページを数えるため。名前や連絡先など、個人を特定する情報は集めていません。</td></tr>
</tbody></table></div>
<p>送られた情報は Google のプライバシーポリシーに沿って扱われます：<a href="https://policies.google.com/technologies/partner-sites?hl=ja" rel="noopener" target="_blank">Google のサービスを使用するサイトやアプリから収集した情報の Google による使用</a></p>
<p>送りたくない場合は、<a href="https://tools.google.com/dlpage/gaoptout?hl=ja" rel="noopener" target="_blank">Google アナリティクス オプトアウト アドオン</a>を使うか、ブラウザの設定で Cookie を止めてください。</p></section>""" if GA_ID else ""
    body = f"""{ga}
<section><h2>広告について</h2>
<p>就労系のサービスのページには、株式会社ファンコミュニケーションズが運営する「A8.net」を通じた広告を載せています。広告のリンクを押すと、どのサイトから来たかを数えるために、A8.net が Cookie を使うことがあります。名前や連絡先など、個人を特定する情報は{SITE_NAME}には届きません。広告から申し込みがあると、{SITE_NAME}が紹介の報酬を受け取ることがあります。</p></section>
<section><h2>「近くの事業所」での位置情報</h2>
<p>「いまいる場所から」を押したときの位置情報は、お使いの端末の中で距離を計算するためだけに使い、どこにも送りません。「住所で」さがすときは、入力した住所を緯度・経度に変えるために、国土地理院の住所検索に送ります。</p></section>
<section><h2>「保存した事業所」の記録</h2>
<p>★で保存した事業所と、書きこんだメモは、お使いの端末のブラウザの中にだけ残ります。{SITE_NAME}には送られません。ブラウザの記録を消すと、保存も消えます。保存した事業所のページの地図は、国土地理院の地図（地理院タイル）を読みこんで表示しています。</p></section>
<section><h2>お問い合わせで送られた情報</h2>
<p><a href="{rel}contact/">お問い合わせ</a>で入力されたお名前・メールアドレス・内容は、メールで{SITE_NAME}の運営者に届きます。お返事をするためだけに使い、ほかの目的には使いません。続けて大量に送られるのを防ぐため、送った日時と、IP アドレスを元に戻せない形に変えたものを3日間だけ残します。</p></section>
<section id="aki"><h2>グループホームの空き情報で送られた情報</h2>
<p><a href="{rel}{AKI_PATH}">空き情報のフォーム</a>で送られた空き状況・入居できる方・費用のめやす・ひとことは、運営者が確かめたうえで、事業所ページと一覧に載せます。担当者のお名前・連絡先・メールアドレスは、送った方が事業所の職員かを確かめるためと、掲載のお知らせを送るためだけに使い、サイトには載せません。</p>
<p>送られた内容は{SITE_NAME}のサーバー（エックスサーバー）の公開されていない場所に保存し、運営者にもメールで届きます。確認が終わったもの、または{AKI_PENDING_DAYS}日たったものは消します。続けて大量に送られるのを防ぐため、送った日時と、IP アドレスを元に戻せない形に変えたものを3日間だけ残します。</p></section>
<section id="report"><h2>地域レポートの受け取りで入力された情報</h2>
<p><a href="{rel}{AREA_PATH}">地域レポート（無料）</a>の受け取りで入力されたメールアドレス・お立場・法人・団体名・選んだ市区と版は、{SITE_NAME}のサーバー（エックスサーバー）の公開されていない場所に保存し、運営者にもメールで届きます。</p>
<ul>
<li>使いみち：レポートのダウンロード用のリンクを送るため、どんな方に使われているかを知ってレポートやサイトをよくするため、運営者からのご案内（新しいレポート、データの更新、事業所の開設・運営に役立つサービスのご案内）を送るため。</li>
<li>ご案内のメールは「お知らせを受け取る」に印をつけた方だけに送ります。不要になったときは、メールに書いてある方法か<a href="{rel}contact/">お問い合わせ</a>から止められ、保存した情報の削除もお申し出いただけます。</li>
<li>法令にもとづく場合をのぞき、ご本人の同意なく第三者に渡したり、売ったりすることはありません。</li>
<li>続けて大量に送られるのを防ぐため、送った日時と、IP アドレスを元に戻せない形に変えたものを3日間だけ残します。</li>
</ul></section>
<section><h2>掲載している情報</h2>
<p>事業所の情報は、独立行政法人福祉医療機構 <a href="https://www.wam.go.jp/content/wamnet/pcpub/top/sfkopendata/">WAM NET のオープンデータ</a>をもとにしています。内容は国の公表データのとおりで、{SITE_NAME}が事業所に確認したものではありません。</p></section>"""
    page("privacy/", "プライバシーとアクセス解析について",
         f"{SITE_NAME}のアクセス解析（Google アナリティクス）で送る情報と、位置情報の扱いについて。", hero, body)


def build_saved():
    """★で保存した事業所を並べて比べ、地図つきの一覧を印刷するページ。中身は assets/saved.js が端末の記録から作る。"""
    rel = "../"
    hero = f"""<div>
  {crumbs(rel, [("保存した事業所", None)])}
  <div class="eyebrow" style="margin-top:12px">見学や相談の前に</div>
  <h1>保存した事業所</h1>
  <p class="lede">事業所のページや一覧で「☆」を押した事業所が、ここに並びます。並べて比べたり、地図つきの一覧を印刷したり、LINE で家族や担当者に送ったりできます。</p>
</div>"""
    body = f"""
<div id="sv-shared" class="sv-shared noprint" hidden><p><b>送られてきた一覧です。</b>自分の保存に加えると、あとでまた見られます。</p><button type="button" class="sv-btn" id="sv-import">この一覧を保存する</button></div>
<section id="sv-empty" hidden><h2>まだ保存した事業所はありません</h2>
<p>事業所のページの「保存する」や、一覧の右はしの「☆」を押すと、ここに並びます。保存はこの端末のブラウザの中だけに残り、登録はいりません。</p>
<p><a href="{rel}#purpose">目的からさがす</a>　<a href="{rel}#prefs">地域からさがす</a>　<a href="{rel}data/near/">近くの事業所をさがす</a></p></section>
<div id="sv-main" hidden>
<div class="sv-tools noprint">
  <div class="sv-view" role="group" aria-label="表示のしかた"><button type="button" id="sv-v-list" aria-pressed="true">一覧</button><button type="button" id="sv-v-table" aria-pressed="false">表で比べる</button></div>
  <button type="button" class="sv-btn" id="sv-print">印刷する（A4）</button>
  <a class="sv-btn line" id="sv-line" href="#" target="_blank" rel="noopener">LINEで送る</a>
  <button type="button" class="sv-btn sub" id="sv-copy">リンクをコピー</button>
  <span class="note" id="sv-msg" aria-live="polite"></span>
</div>
<div class="sv-print-head"><h2>候補の事業所リスト</h2><p><span id="sv-date"></span>　{SITE_NAME}（jimofuku.jp）で作成。情報は国の公表データ（{E(LATEST_LABEL)}時点）です。空き状況や費用は各事業所に確かめてください。</p></div>
<div id="sv-map" class="sv-map" role="img" aria-label="保存した事業所の地図"></div>
<ol id="sv-list" class="sv-list"></ol>
<div id="sv-table" class="table-wrap sv-table" hidden></div>
<p class="note noprint">保存とメモは、この端末のブラウザの中にだけ残ります。ほかの端末で見るときは「リンクをコピー」か「LINEで送る」を使ってください（メモは送られません）。</p>
<p class="note noprint">見学で聞くことは<a href="{rel}{KENGAKU_PATH}">見学チェックシート</a>にまとめています。費用は<a href="{rel}{HIYOU_PATH}">費用のめやす</a>で調べられます。</p>
<p class="noprint"><button type="button" class="sv-btn sub" id="sv-clear">すべて消す</button></p>
</div>"""
    scripts = ('<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">'
               '<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js" defer></script>')
    page("saved/", "保存した事業所", "★で保存した障害福祉の事業所を並べて比べ、地図つきの一覧を印刷したり LINE で送ったりできます。",
         hero, body, scripts, noindex=True)


# ---------------------------------------------------------------- はじめての方へ（探し始めの人向けの道具）
START_PATH = "start/"
HIYOU_PATH = "start/hiyou/"
KENGAKU_PATH = "start/kengaku/"
HIYOU_SRC = "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/hukushi_kaigo/shougaishahukushi/service/hutan1.html"

# どのサービスを探せばいい？：年齢 → やりたいこと → サービス
FINDER = [
    ("kid0", "小学校に入る前の子ども", [
        ("発達をうながす支援（療育）を受けたい", "通って、遊びや生活の練習をしながら発達を支える場所です。", ["63", "64"]),
        ("保育園・幼稚園で過ごしやすくしたい", "専門の職員が保育園などに行き、子どもと先生を支えます。", ["67"]),
        ("外に出るのがむずかしく、家に来てほしい", "重い障害などで通えない子どもの家に来て支援します。", ["66"]),
        ("短い間あずけたい（家族の休息・急用）", "泊まりや日中のあずかりです。", ["24"]),
        ("何を使えばいいか相談したい", "利用の計画づくりや、事業所選びの相談ができます（利用料はかかりません）。", ["70"]),
    ]),
    ("kid", "小学生から高校生まで", [
        ("放課後や長い休みに通う場所がほしい", "学校のあとや休みの日に通い、生活の力や人との関わりを育てます。", ["65"]),
        ("学校で過ごしやすくしたい", "専門の職員が学校などに行き、子どもと先生を支えます。", ["67"]),
        ("短い間あずけたい（家族の休息・急用）", "泊まりや日中のあずかりです。", ["24"]),
        ("家での介護や外出の付きそいがほしい", "ホームヘルプや、外出の付きそいです。", ["11", "13", "15", "ido"]),
        ("何を使えばいいか相談したい", "利用の計画づくりや、事業所選びの相談ができます（利用料はかかりません）。", ["70"]),
    ]),
    ("adult", "18歳以上", [
        ("一般の会社で働きたい（就職の準備）", "就職に向けた練習と仕事さがしの手伝いを受けます。原則2年までです。", ["60"]),
        ("支えを受けながら、お給料をもらって働きたい", "事業所と雇用契約を結んで働きます（最低賃金以上）。", ["45"]),
        ("自分のペースで働きたい・作業をしたい", "雇用契約なしで、体調に合わせて作業し、工賃を受け取ります。", ["46"]),
        ("就職したあとも続けられるよう支えてほしい", "働き始めた人の悩みや、会社との調整を手伝います。", ["62"]),
        ("日中に通う場所がほしい（介護や創作活動）", "食事や入浴の手伝い、創作や軽い作業をする通い先です。", ["22"]),
        ("ひとり暮らしや生活の練習をしたい", "家事やお金の管理など、暮らしの練習をします。", ["42", "41", "34"]),
        ("家を出て暮らす場所がほしい", "少人数で暮らす家や、入所施設です。利用料のほかに家賃・食費・光熱水費などがかかります。", ["33", "32"]),
        ("ひとり暮らしを続けられるよう見守ってほしい", "定期的に家を訪ね、困りごとの相談に乗ります。", ["61", "54"]),
        ("家での介護や家事を手伝ってほしい", "ホームヘルプ（入浴・排せつ・食事・家事）です。", ["11", "12"]),
        ("外出に付きそってほしい", "目の不自由な人の付きそい、行動の支援、市区町村の移動支援です。", ["15", "13", "ido"]),
        ("短い間あずけたい（家族の休息・急用）", "泊まりや日中のあずかりです。", ["24"]),
        ("病院や施設を出て、地域で暮らしたい", "退院・退所に向けた住まいさがしや準備を手伝います。", ["53"]),
        ("何を使えばいいか相談したい", "利用の計画づくりや、事業所選びの相談ができます（利用料はかかりません）。", ["52"]),
    ]),
]

# 見学で聞くこと
KENGAKU_COMMON = [
    "空きはあるか。ないときは、どのくらい待つか",
    "体験（お試し）で利用できるか",
    "送迎はあるか。家の近くまで来てくれるか",
    "利用料のほかにかかるお金（食事・おやつ・材料・行事など）",
    "職員の人数と、どんな資格の人がいるか",
    "1日の流れ（何時に来て、何をして、何時に帰るか）",
    "休みの日、開いている時間",
    "体調が悪くなったとき・災害のときの対応",
    "家族との連絡のしかた（連絡帳・電話・アプリなど）",
    "通っている人の年齢や様子、雰囲気",
]
KENGAKU = [
    ("work", "働く・作業をする（就労B型・A型・就労移行）", [
        "どんな作業・仕事があるか。選べるか",
        "工賃・お給料は月いくらか（B型は平均工賃、A型は時給と働く時間）",
        "週に何日・1日何時間から通えるか",
        "一般の会社への就職を手伝ってくれるか。これまでに就職した人の数",
        "（就労移行）どんな練習をするか。実習先はあるか",
        "（A型）雇用契約・社会保険の内容",
    ], ["46", "45", "60"]),
    ("day", "日中に通う（生活介護・自立訓練）", [
        "どんな活動をするか（創作・軽作業・外出・運動など）",
        "食事・入浴・トイレの手伝いはどこまでしてくれるか",
        "医療的なケア（たんの吸引・服薬など）に対応できるか",
        "看護師はいるか",
    ], ["22", "42", "41"]),
    ("kids", "子どもが通う（放課後等デイ・児童発達支援）", [
        "どんな支援をするか（1人ずつか、みんなでか、運動・学習・遊びなど）",
        "子どもごとの支援の計画を一緒に作ってくれるか",
        "学校・園への迎えはあるか。長い休みの日は何時から開くか",
        "専門の職員（保育士・作業療法士・言語聴覚士など）はいるか",
        "1回の時間と、週に何回通えるか",
        "同じくらいの年齢の子は何人いるか",
    ], ["65", "63"]),
    ("home", "暮らす（グループホーム）", [
        "家賃・食費・光熱費など、毎月の合計はいくらか（家賃の補助を使えるか）",
        "部屋は個室か。トイレやお風呂は共用か",
        "夜も職員がいるか",
        "日中の過ごし方（ほかの事業所に通うのか、ホームで過ごせるのか）",
        "体験入居ができるか",
        "通院の付きそい、お金の管理を手伝ってくれるか",
        "門限・外泊・家族の訪問のきまり",
    ], ["33"]),
    ("visit", "家に来てもらう・外出の付きそい（居宅介護など）", [
        "来てもらえる曜日と時間帯",
        "いつも同じヘルパーさんか",
        "急な変更や休みのときの連絡のしかた",
        "男性・女性のヘルパーの希望を聞いてもらえるか",
    ], ["11", "12", "15", "13"]),
]


def build_start(S, codes, latest):
    """はじめての方へ：どのサービスを探せばいい？、費用のめやす、見学チェックシート。"""
    def svc_cards(rel, cs):
        out = []
        for c in cs:
            if c == "ido":
                out.append(f'<a class="fd-svc" href="{rel}#prefs"><b>移動支援（ガイドヘルプ）</b><span>市区町村のサービス。地域を選ぶと、市区町村ごとのページで申し込み先が見られます。</span></a>')
                continue
            if c not in S:
                continue
            name, short, slug = SERVICES[c]
            n = S[c][latest]["n"]
            out.append(f'<a class="fd-svc" href="{rel}s/{slug}/#area"><b>{E(SEARCH_NAME.get(c, name))}</b><span>{E(DESC.get(c, ""))}</span><em>全国 {n:,}か所 → 地域からさがす</em></a>')
        return "".join(out)

    # ---- どのサービスを探せばいい？
    rel = "../"
    tabs = "".join(f'<button type="button" role="tab" data-age="{k}" aria-selected="{"true" if i == 0 else "false"}">{E(t)}</button>' for i, (k, t, _) in enumerate(FINDER))
    groups = []
    for i, (k, t, wishes) in enumerate(FINDER):
        ws = "".join(
            f'<details class="fd-wish"><summary><b>{E(w)}</b><span>{E(d)}</span></summary><div class="fd-svcs">{svc_cards(rel, cs)}</div></details>'
            for w, d, cs in wishes)
        groups.append(f'<div class="fd-group" data-age="{k}"><h3>{E(t)}</h3>{ws}</div>')
    hero = f"""<div>
  {crumbs(rel, [("はじめての方へ", None)])}
  <div class="eyebrow" style="margin-top:12px">はじめての方へ</div>
  <h1>どのサービスを探せばいい？</h1>
  <p class="lede">障害福祉のサービスは種類が多く、名前だけではわかりにくいものです。年齢と、困っていること・やりたいことを選ぶと、探すサービスがわかります。</p>
</div>"""
    body = f"""
<section><h2>1. 使う人の年齢</h2>
<div class="fd-tabs" role="tablist" aria-label="年齢">{tabs}</div></section>
<section><h2>2. 困っていること・やりたいこと</h2><p class="sec-sub">押すと、探すサービスが出ます。あてはまるものが複数あれば、いくつ使ってもかまいません。</p>
<div class="fd-groups">{"".join(groups)}</div></section>
<section><h2>わからないときは</h2>
<p>市区町村の障害福祉の窓口か、相談支援の事業所に「こんなことに困っている」と伝えると、合うサービスを一緒に考えてもらえます。相談支援の利用料はかかりません。</p>
<p><a href="{rel}s/keikaku-sodan/#area">相談支援の事業所をさがす（18歳以上）</a>　<a href="{rel}s/shogaiji-sodan/#area">障害児相談支援の事業所をさがす（18歳未満）</a></p></section>
{start_links(rel, "finder")}"""
    script = """<script>
(function () {
  var tabs = document.querySelectorAll('.fd-tabs [data-age]'), groups = document.querySelectorAll('.fd-group');
  function show(k) {
    tabs.forEach(function (b) { b.setAttribute('aria-selected', b.dataset.age === k); });
    groups.forEach(function (g) { g.hidden = g.dataset.age !== k; });
  }
  tabs.forEach(function (b) { b.addEventListener('click', function () { show(b.dataset.age); if (window.gtag) gtag('event', 'finder_age', { age: b.dataset.age }); }); });
  document.querySelectorAll('.fd-wish').forEach(function (d) {
    d.addEventListener('toggle', function () { if (d.open && window.gtag) gtag('event', 'finder_wish', { wish: d.querySelector('summary b').textContent }); });
  });
  show('kid0');
})();
</script>"""
    page(START_PATH, "どのサービスを探せばいい？障害福祉サービスの選び方",
         "年齢と、困っていること・やりたいことから、探すべき障害福祉サービス（放課後等デイサービス・就労B型・グループホームなど）がわかります。",
         hero, body, script)

    # ---- 費用のめやす
    rel = "../../"
    hero = f"""<div>
  {crumbs(rel, [("はじめての方へ", href(rel, START_PATH)), ("費用のめやす", None)])}
  <div class="eyebrow" style="margin-top:12px">はじめての方へ</div>
  <h1>障害福祉サービスの費用のめやす</h1>
  <p class="lede">毎月かかるお金は、大きく2つに分かれます。ひとつは<b>サービス利用料</b>（原則1割。世帯の収入で1か月の上限が決まる）。もうひとつは<b>食費・家賃・光熱水費などの実費</b>で、こちらは利用料の上限とは別にかかります。</p>
</div>"""
    def radios(name, opts):
        return "".join(f'<label class="hy-opt" data-v="{v}"><input type="radio" name="{name}" value="{v}"{" checked" if i == 0 else ""}><span>{E(t)}</span></label>' for i, (v, t) in enumerate(opts))
    body = f"""
<section><h2>毎月かかるお金を調べる</h2>
<form class="hy-form" id="hy" onsubmit="return false">
<fieldset><legend>使う人</legend>{radios("who", [("adult", "18歳以上"), ("kid", "18歳未満の子ども")])}</fieldset>
<fieldset id="hy-age-f" hidden><legend>子どもの年齢</legend>{radios("age", [("pre", "3歳から5歳（小学校に入る前の3年間）"), ("other", "それ以外")])}</fieldset>
<fieldset><legend>使うサービス</legend>{radios("svc", [("day", "通う・家に来てもらう（就労B型、生活介護、放課後等デイ、ホームヘルプなど）"), ("gh", "グループホーム"), ("nyusho", "入所施設")])}</fieldset>
<fieldset><legend>世帯の収入</legend>{radios("inc", [("hogo", "生活保護を受けている"), ("hika", "住民税がかからない（非課税）"), ("ippan1", "住民税がかかる：年収およそ600万円まで"), ("ippan2", "住民税がかかる：それより多い")])}</fieldset>
</form>
<div class="hy-result" aria-live="polite">
  <div class="hy-part"><span>① サービス利用料の上限（1か月）</span><b id="hy-yen" class="tnum">0円</b><p id="hy-note"></p></div>
  <div class="hy-part hy-extra"><span>② これとは別に、毎月かかるお金</span><ul id="hy-extra"></ul></div>
  <p class="hy-sum" id="hy-sum"></p>
</div>
<p class="note">「世帯」は、18歳以上の人は本人と配偶者だけで数えます（親の収入は入りません）。18歳未満の子どもは、保護者の世帯で数えます。年収は、住民税の「所得割」の金額（18歳以上は16万円未満、子どもは28万円未満）をおおまかに言いかえた目安です。正しい区分は市区町村の窓口で確かめてください。</p></section>
<section><h2>① サービス利用料の上限（1か月）</h2>
<p class="sec-sub">サービスを使った分の1割を払います。たくさん使っても、下の金額より多くはかかりません。<b>食費・家賃・光熱水費などは、この金額に入っていません。</b></p>
<div class="table-wrap"><table class="info"><thead><tr><th scope="col">世帯の収入</th><th scope="col">18歳以上</th><th scope="col">18歳未満</th></tr></thead><tbody>
<tr><th scope="row">生活保護</th><td>0円</td><td>0円</td></tr>
<tr><th scope="row">住民税がかからない</th><td>0円</td><td>0円</td></tr>
<tr><th scope="row">住民税がかかる（少なめ）</th><td>9,300円<br><span class="note">グループホーム・入所施設（20歳以上）は37,200円</span></td><td>4,600円（通う・家に来る）<br>9,300円（入所）</td></tr>
<tr><th scope="row">住民税がかかる（多め）</th><td>37,200円</td><td>37,200円</td></tr>
</tbody></table></div>
<p class="note">3歳から5歳（小学校に入る前の3年間）の子どもの児童発達支援などは、利用料がかかりません。</p></section>
<section><h2>② 利用料とは別にかかるお金（実費）</h2>
<p class="sec-sub">金額は事業所ごとに違います。見学のときに「毎月の合計はいくらか」を必ず確かめてください。</p>
<div class="hy-cards"><div class="hy-card"><h3>グループホーム</h3><dl><dt>別にかかるお金</dt><dd>家賃、食費、光熱水費、日用品費など。<b>毎月の合計は利用料より大きくなることが多い</b>ので、ホームごとに確かめてください。</dd><dt>国の軽くする仕組み</dt><dd>生活保護・住民税がかからない世帯などは、家賃の補助があります（1人あたり月1万円まで。家賃が1万円より安ければその額）。</dd></dl></div><div class="hy-card"><h3>入所施設</h3><dl><dt>別にかかるお金</dt><dd>食費、光熱水費など。</dd><dt>国の軽くする仕組み</dt><dd>生活保護・住民税がかからない世帯などは、食費・光熱水費を払っても<b>手元に少なくとも月25,000円</b>が残るよう、補助があります。</dd></dl></div><div class="hy-card"><h3>通う（就労B型・生活介護など）</h3><dl><dt>別にかかるお金</dt><dd>食事代、作業や活動の材料費、行事・交通費など。</dd><dt>国の軽くする仕組み</dt><dd>生活保護・住民税がかからない世帯と、住民税が少なめの世帯は、食事代が材料費だけになります（国の例では、月22日使って約5,100円）。</dd></dl></div><div class="hy-card"><h3>子どもが通う（放課後等デイなど）</h3><dl><dt>別にかかるお金</dt><dd>おやつ代、教材・活動費、行事の費用など。</dd></dl></div></div>
<p class="note">市区町村によっては、独自にさらに軽くしていることがあります。この表は国の決まり（厚生労働省「<a href="{HIYOU_SRC}" rel="noopener" target="_blank">障害者の利用者負担</a>」）をもとにしたもので、実際の金額は市区町村と事業所に確かめてください。</p></section>
{start_links(rel, "hiyou")}"""
    script = """<script>
(function () {
  var f = document.getElementById('hy'), yen = document.getElementById('hy-yen'), note = document.getElementById('hy-note');
  var extra = document.getElementById('hy-extra'), sum = document.getElementById('hy-sum');
  function v(n) { var x = f.querySelector('input[name=' + n + ']:checked'); return x ? x.value : ''; }
  function li(a) { return a.map(function (t) { return '<li>' + t + '</li>'; }).join(''); }
  function calc() {
    var who = v('who');
    var ghOpt = f.querySelector('.hy-opt[data-v=gh]');
    ghOpt.hidden = who === 'kid';
    if (who === 'kid' && v('svc') === 'gh') f.querySelector('input[name=svc][value=nyusho]').checked = true;
    var age = v('age'), svc = v('svc'), inc = v('inc'), low = inc === 'hogo' || inc === 'hika', y = 0, n = '';
    document.getElementById('hy-age-f').hidden = who !== 'kid';
    f.querySelector('.hy-opt[data-v=ippan1] span').textContent =
      who === 'kid' ? '住民税がかかる：年収およそ920万円まで' : '住民税がかかる：年収およそ600万円まで';
    if (low) y = 0;
    else if (inc === 'ippan2') y = 37200;
    else if (who === 'kid') y = svc === 'nyusho' ? 9300 : 4600;
    else y = svc === 'day' ? 9300 : 37200;
    if (who === 'kid' && age === 'pre' && svc === 'day') { y = 0; n = '3歳から5歳の児童発達支援などは、利用料がかかりません。'; }
    else if (y) n = '使った量が少なければ、これより安くなります（原則1割）。';
    else n = '利用料はかかりません。';
    yen.textContent = y.toLocaleString('ja-JP') + '円';
    note.textContent = n;
    var ex = [];
    if (svc === 'gh') {
      ex = ['<b>家賃</b>（ホームごとに違います）', '<b>食費</b>', '<b>光熱水費</b>', '<b>日用品費</b>など'];
      ex.push(low ? '家賃の補助：月1万円まで（家賃が1万円より安ければその額）' : '家賃の補助は、生活保護・住民税がかからない世帯などが対象です');
      sum.textContent = 'グループホームでは、②の家賃・食費などのほうが①の利用料より大きくなることが多いです。毎月の合計（家賃・食費・光熱水費など）を、ホームごとに必ず確かめてください。';
    } else if (svc === 'nyusho') {
      ex = ['<b>食費</b>', '<b>光熱水費</b>など'];
      if (who === 'adult') ex.push(low ? '補助：食費・光熱水費を払っても、手元に少なくとも月25,000円が残るようにする仕組みがあります' : '食費・光熱水費の補助は、生活保護・住民税がかからない世帯などが対象です');
      sum.textContent = '②は施設ごとに違います。毎月の合計を施設に確かめてください。';
    } else if (who === 'kid') {
      ex = ['おやつ代', '教材・活動の費用', '行事の費用など'];
      sum.textContent = '②は事業所ごとに違います。見学のときに確かめてください。';
    } else {
      ex = ['<b>食事代</b>（使う日だけ）', '作業や活動の材料費', '行事・交通費など'];
      ex.push(inc === 'ippan2' ? '食事代はそのままかかります' : '食事代は材料費だけになります（国の例では、月22日使って約5,100円）');
      sum.textContent = '②は事業所ごとに違います。見学のときに確かめてください。';
    }
    extra.innerHTML = li(ex);
  }
  f.addEventListener('change', function () { calc(); if (window.gtag) gtag('event', 'hiyou_calc'); });
  calc();
})();
</script>"""
    page(HIYOU_PATH, "障害福祉サービスの費用のめやす（利用料の上限と、家賃・食費など別にかかるお金）",
         "障害福祉サービスの利用料（1か月の上限）と、グループホームの家賃・食費・光熱水費など利用料とは別にかかるお金のめやす。家賃補助（月1万円まで）なども。",
         hero, body, script)

    # ---- 見学チェックシート
    hero = f"""<div class="noprint-hero">
  {crumbs(rel, [("はじめての方へ", href(rel, START_PATH)), ("見学チェックシート", None)])}
  <div class="eyebrow" style="margin-top:12px">はじめての方へ</div>
  <h1>見学チェックシート</h1>
  <p class="lede">事業所を見学するときに聞いておきたいことの一覧です。サービスを選んで印刷し、見学のときに持っていけます。</p>
</div>"""
    opts = "".join(f'<option value="{k}">{E(t)}</option>' for k, t, _, _ in KENGAKU)
    def li(x):
        return f'<li><label><input type="checkbox"><span>{E(x)}</span></label><i class="ks-line" aria-hidden="true"></i></li>'
    secs = "".join(
        f'<section class="ks-sec" data-k="{k}"><h2>{E(t)}で聞くこと</h2><ul class="ks-list">{"".join(li(x) for x in items)}</ul>'
        f'<p class="note noprint">事業所をさがす：' + "　".join(f'<a href="{rel}s/{SERVICES[c][2]}/#area">{E(SERVICES[c][1])}</a>' for c in cs if c in S) + '</p></section>'
        for k, t, items, cs in KENGAKU)
    body = f"""
<div class="ks-tools noprint"><label><span>サービス</span><select id="ks-k">{opts}</select></label><button type="button" class="sv-btn" id="ks-print">印刷する</button></div>
<div class="ks-sheet">
<div class="ks-head"><h2 class="ks-title">見学チェックシート</h2><div class="ks-fill"><span>事業所名</span><i></i><span>見学日</span><i></i><span>対応した人</span><i></i></div></div>
{secs}
<section class="ks-sec"><h2>どのサービスでも聞くこと</h2><ul class="ks-list">{"".join(li(x) for x in KENGAKU_COMMON)}</ul></section>
<section class="ks-sec ks-memo"><h2>気づいたこと・メモ</h2><div class="ks-lines" aria-hidden="true"></div></section>
<p class="note ks-src">{SITE_NAME}（jimofuku.jp）の見学チェックシート</p>
</div>
<p class="note noprint">チェック欄は画面でも押せますが、記録は残りません。<a href="{rel}saved/">保存した事業所</a>の印刷と一緒に使うと便利です。</p>
{start_links(rel, "kengaku")}"""
    script = """<script>
(function () {
  var s = document.getElementById('ks-k'), secs = document.querySelectorAll('.ks-sec[data-k]');
  var q = new URLSearchParams(location.search).get('k');
  if (q && s.querySelector('option[value="' + q + '"]')) s.value = q;
  function show() {
    secs.forEach(function (x) { x.hidden = x.dataset.k !== s.value; });
    document.querySelector('.ks-title').textContent = '見学チェックシート（' + s.options[s.selectedIndex].text.replace(/（.*/, '') + '）';
  }
  s.addEventListener('change', show);
  document.getElementById('ks-print').addEventListener('click', function () { if (window.gtag) gtag('event', 'kengaku_print', { kind: s.value }); window.print(); });
  show();
})();
</script>"""
    page(KENGAKU_PATH, "見学チェックシート（障害福祉の事業所を見学するときに聞くこと）",
         "就労B型・放課後等デイサービス・グループホームなど、障害福祉の事業所を見学するときに聞いておきたいことの一覧。印刷して持っていけます。",
         hero, body, script)


def build_kit():
    """事業所の方へ：自分の事業所のページを、QRコード・バナーでチラシやホームページから紹介する。中身は ?f=事業所番号 から作る。"""
    rel = "../"
    hero = f"""<div>
  {crumbs(rel, [("事業所の方へ：ページを紹介する", None)])}
  <div class="eyebrow" style="margin-top:12px">事業所の方へ（無料）</div>
  <h1>あなたの事業所のページを紹介する</h1>
  <p class="lede">{SITE_NAME}の事業所ページを、チラシやホームページ、名刺から案内できます。QRコードとバナーは自由に使えます。お申し込みや費用は要りません。</p>
</div>"""
    body = f"""
<section id="kit-none" hidden><h2>事業所を選んでください</h2>
<p>事業所ページのいちばん下にある「このページを紹介する（QRコード・バナー）」から開いてください。事業所は<a href="{rel}#search">検索</a>で見つけられます。</p></section>
<div id="kit" hidden>
<section><h2>事業所</h2><p class="kit-name"><b id="kit-name"></b><br><a id="kit-url" href="#"></a></p>
<p><button type="button" class="sv-btn sub" id="kit-copy-url">ページの住所（URL）をコピー</button> <span class="note" id="kit-msg" aria-live="polite"></span></p></section>
<section><h2>QRコード</h2><p class="sec-sub">チラシや掲示物に。読みとると、この事業所のページが開きます。</p>
<div class="kit-qr"><div id="kit-qr" role="img" aria-label="事業所ページのQRコード"></div>
<div class="kit-btns"><button type="button" class="sv-btn" id="kit-png">画像を保存（PNG）</button><button type="button" class="sv-btn sub" id="kit-print">案内カードを印刷</button></div></div></section>
<section><h2>ホームページに貼るバナー</h2><p class="sec-sub">下のコードを、事業所のホームページの HTML に貼りつけてください。</p>
<p class="kit-badge"><img src="{rel}badge.svg" width="200" height="56" alt="ジモふくに掲載されています"></p>
<textarea id="kit-code" class="kit-code" rows="3" readonly></textarea>
<p><button type="button" class="sv-btn sub" id="kit-copy-code">コードをコピー</button></p></section>
<section id="kit-aki" hidden><h2>グループホームの空き情報を載せる（無料）</h2><p>空いている部屋の数や、入居できる方を、事業所ページに載せられます。入居先を探しているご家族や相談支援専門員の方に見てもらえます。</p>
<p><a class="btn" id="kit-aki-link" href="{rel}aki/">空き情報を載せる・更新する</a></p></section>
<section><h2>載っている情報を直したいとき</h2><p>{SITE_NAME}の情報は国の公表データ（WAM NET）から作っています。まちがいは<a id="kit-fix" href="{rel}contact/">お問い合わせ</a>からお知らせください。このサイトの表示を直します。</p></section>
<div class="kit-card" aria-hidden="true"><div class="kit-card-in"><div><span class="kit-card-eyebrow">くわしい情報はこちら</span><b id="kit-card-name"></b><span>地図・電話番号・近くの事業所</span><span class="kit-card-site">{SITE_NAME}　jimofuku.jp</span></div><div id="kit-card-qr"></div></div></div>
</div>"""
    script = f'<script src="{rel}assets/qrcode.js" defer></script><script src="{rel}assets/kit.js" defer></script>'
    page("kit/", "事業所の方へ：ページを紹介する（QRコード・バナー）", f"{SITE_NAME}の事業所ページを、QRコードやバナーでチラシ・ホームページから紹介できます（無料）。",
         hero, body, script, noindex=True)


def aki_box(rel, no):
    """事業所ページの空き情報の欄。中身は assets/aki.js が aki/list.php から入れる（届いていなければ出さない）。"""
    return (f'<section class="aki-box" id="aki-box" data-f="{E(no)}" hidden><h2>空き情報</h2><div class="aki-body"></div>'
            f'<p class="note">事業所から届いた情報を、{SITE_NAME}が確かめて載せています。空き状況はすぐに変わるので、見学や入居の前に電話で確かめてください。'
            f'<a href="{rel}{AKI_PATH}?f={E(no)}" rel="nofollow">運営者・事業者の方：空き情報を更新する</a></p></section>')


def aki_office_link(rel, no):
    """事業所ページの、ホームの方への案内（空き情報が載っているときは assets/aki.js が隠す）。"""
    return (f'<div class="aki-cta" id="aki-cta"><div><span class="eyebrow">このホームの運営者・事業者の方へ（無料）</span><b>空き情報を載せませんか</b>'
            f'<span>空いている部屋の数や入居できる方を、このページのいちばん上に載せられます。会員登録はいりません。</span></div>'
            f'<a class="btn" href="{rel}{AKI_PATH}?f={E(no)}" rel="nofollow">空き情報を載せる</a></div>')


def aki_cta(rel):
    return (f'<div class="aki-cta"><div><span class="eyebrow">グループホームの運営者・事業者の方へ（無料）</span><b>空き情報を載せると、この一覧の先頭に並びます</b>'
            f'<span>「空きあり」の印がつき、入居先を探しているご家族や相談支援専門員の方の目にとまります。会員登録はいりません。</span></div>'
            f'<a class="btn" href="{href(rel, AKI_PATH)}">くわしく見る・載せる</a></div>')


def build_aki():
    """グループホームの空き情報のフォーム（/aki/?f=事業所番号）。送られた内容は運営者が確かめてから公開する（site/aki/）。"""
    rel = "../"
    hero = f"""<div class="hero-copy">
  {crumbs(rel, [("グループホームの空き情報を載せる", None)])}
  <div class="eyebrow" style="margin-top:12px">グループホームの運営者・事業者の方へ（無料）</div>
  <h1>空いているお部屋を、探している人へ。</h1>
  <p class="lede">{SITE_NAME}に空き情報を載せると、市区町村のグループホーム一覧で「空きあり」の印がつき、先頭に並びます。入居先を探すご家族や相談支援専門員の方が、まず目にするのはあなたのホームです。</p>
  <ul class="aki-points"><li>掲載は無料</li><li>会員登録なし</li><li>入力は3分ほど</li></ul>
  <p class="aki-hero-btn"><a class="btn sun" href="#aki-find">自分のホームをさがして載せる</a></p>
</div>
<div class="aki-mock" role="img" aria-label="市区町村のグループホーム一覧の見本。空き情報を載せたホームが「空きあり 2室」の印つきで先頭に出ている">
  <div class="aki-mock-bar"><b>〇〇市のグループホーム</b><span>空きありだけ表示</span></div>
  <div class="aki-mock-item on"><b>グループホームひだまり</b><small>〇〇市 △△町</small><em>空きあり<strong>2</strong>室</em>
    <p><span>女性</span><span>知的障害</span><span>精神障害</span><span>体験入居できる</span><span>月 約6万円</span></p></div>
  <div class="aki-mock-item"><b>グループホーム あおば</b><small>〇〇市 □□町</small></div>
  <div class="aki-mock-item"><b>ハウスみなみ</b><small>〇〇市 ◇◇</small></div>
  <div class="aki-mock-note">表示の見本です（ホーム名・内容は架空です）</div>
</div>"""
    sexes = "".join(f'<label class="aki-opt"><input type="radio" name="sex" value="{E(x)}" required> {E(x)}</label>' for x in AKI_SEXES)
    types = "".join(f'<label class="aki-opt"><input type="checkbox" name="types[]" value="{E(x)}"> {E(x)}</label>' for x in AKI_TYPES)
    rooms = "".join(f'<option value="{n}">{n}室</option>' for n in range(1, 11)) + '<option value="11">11室以上</option>'
    body = f"""
<div id="aki-land">
<div class="stats aki-stats">
  <div><span class="v">{len(AKI_GH):,}</span><span class="k">{SITE_NAME}に載っている全国のグループホーム</span></div>
  <div><span class="v">{len(FRESH):,}</span><span class="k">この1年で新しく公表データに載ったグループホーム</span></div>
  <div><span class="v">0円</span><span class="k">掲載の費用。会員登録もいりません</span></div>
  <div><span class="v">3分</span><span class="k">入力にかかる時間のめやす</span></div>
</div>
<section><h2>載せると、選ばれるきっかけが増えます</h2>
<p class="sec-sub">この1年で新しく載ったグループホームは{len(FRESH):,}か所。地域に選択肢が増えるほど、「いま入れるホーム」がひと目でわかることが、問い合わせのきっかけになります。</p><div class="aki-merits">
  <div><b>探している人の目にとまる</b><span>ホームのページのいちばん上に「空きあり　○室」と、入居できる方・受け入れる障害・費用のめやすが出ます。</span></div>
  <div><b>一覧の先頭に並ぶ</b><span>市区町村のグループホームの一覧で「空きあり」の印がつき、先頭に並びます。「空きあり」だけにしぼりこむこともできます。</span></div>
  <div><b>無料・登録なし・すぐ更新</b><span>入力は3分ほど。満室になったら「いまは空きなし」で送り直すだけです。前に送った内容が入った状態で始まります。</span></div>
</div></section>
<section><h2>こんな方に届きます</h2>
<p class="sec-sub">グループホームをさがす人は、住んでいる市区町村の一覧からホームを比べます。</p>
<div class="aki-reach">
  <div><i>家</i><b>入居先をさがすご本人・ご家族</b><span>近くで、いま入れるホームを知りたい方</span></div>
  <div><i>相</i><b>相談支援専門員の方</b><span>利用者さんに合う空きを、すばやく見つけたい方</span></div>
  <div><i>引</i><b>引っ越しを考えている方</b><span>引っ越し先の地域で暮らせる場所を調べる方</span></div>
</div></section>
<section><h2>載せるまでの流れ</h2><ol class="aki-steps">
  <li><b>ホームをさがす</b><span>下の「自分のホームをさがす」で、都道府県とホームの名前から選びます。</span></li>
  <li><b>空き情報を入力して送る</b><span>空いている部屋の数、入居できる方、受け入れる障害などを入れて送ります。</span></li>
  <li><b>{SITE_NAME}が確かめて載せる</b><span>運営者が内容を確かめてから載せます。はじめてのホームには、なりすましを防ぐため、公表されている電話番号へ確認のお電話をすることがあります。</span></li>
</ol>
<div class="aki-fresh"><b>情報はいつも新しく</b><span>古い空き情報で問い合わせが空振りにならないよう、更新から日がたつと表示が変わります。</span>
  <ol><li><strong>0〜60日</strong>そのまま表示</li><li><strong>60日〜</strong>「いまの状況とちがう可能性があります」と表示</li><li><strong>120日〜</strong>表示されなくなります</li></ol></div>
</section>
<section id="aki-find" class="aki-find"><h2>自分のホームをさがす</h2>
<p class="sec-sub">国の公表データ（WAM NET）に載っている、全国{len(AKI_GH):,}か所のグループホームから選べます。</p>
<div class="aki-find-form"><label><span>都道府県（しぼりこみ）</span><select id="aki-pref"><option value="">全国（すべて）</option>{"".join(f'<option value="{i}">{E(p)}</option>' for i, p in enumerate(PREFS))}</select></label>
<label><span>ホームの名前・市区町村（一部でも）</span><input id="aki-q" type="search" placeholder="例：さくら、苫小牧市"></label></div>
<p class="note" id="aki-find-msg" aria-live="polite"></p>
<ul class="aki-results" id="aki-results"></ul>
<p class="note">見つからないときは、事業所番号（10けた）を入れてもさがせます。それでも見つからないときは、公表データにまだ載っていない可能性があります。<a href="{rel}contact/">お問い合わせ</a>からお知らせください。</p></section>
<section><h2>よくあるご質問</h2><div class="faq">
  <details><summary>本当に無料ですか？</summary><p>はい、無料です。会員登録やログインもいりません。</p></details>
  <details><summary>満室になったら、どうすればいいですか？</summary><p>同じ手順で、「いまは空きなし（満室）」を選んで送ってください。ページに「いまは空きなし」と出ます。ご家族が問い合わせ先をしぼりやすくなります。</p></details>
  <details><summary>どれくらいで載りますか？</summary><p>運営者が確かめてから載せるので、数日かかることがあります。載せたら、入力されたメールアドレスにお知らせします。</p></details>
  <details><summary>しばらく更新しないと、どうなりますか？</summary><p>60日たつと「いまの状況とちがう可能性があります」と出て、120日たつと表示されなくなります。空き状況が変わったときに送り直してください。</p></details>
  <details><summary>載せるのをやめたいときは？</summary><p><a href="{rel}contact/">お問い合わせ</a>から、ホームの名前を書いてお知らせください。すぐに外します。</p></details>
  <details><summary>法人でいくつもホームがあります</summary><p>ホーム（事業所番号）ごとに送ってください。ホームのページの「空き情報を載せる」からも開けます。</p></details>
</div></section>
</div>
<section id="aki-form-sec" hidden><h2>入力してください</h2>
<p class="kit-name">ホーム：<b id="aki-name"></b>（事業所番号 <span id="aki-no"></span>）</p>
<p class="callout" id="aki-now" hidden></p>
<form class="form aki-form" method="post" action="send.php" id="aki-form">
  <input type="hidden" name="f" value="">
  <fieldset class="wide aki-fs"><legend>いまの空き状況<span class="req">必須</span></legend>
    <label class="aki-opt"><input type="radio" name="status" value="open" required checked> 空きあり</label>
    <label class="aki-opt"><input type="radio" name="status" value="full"> いまは空きなし（満室）</label></fieldset>
  <div class="wide aki-open">
    <div class="form-row">
      <label><span>空いている部屋の数<span class="req">必須</span></span><select name="rooms">{rooms}</select></label>
      <fieldset class="aki-fs"><legend>体験入居<span class="req">必須</span></legend>
        <label class="aki-opt"><input type="radio" name="trial" value="yes" checked> できる</label>
        <label class="aki-opt"><input type="radio" name="trial" value="no"> できない・相談</label></fieldset>
    </div>
    <fieldset class="aki-fs"><legend>入居できる方<span class="req">必須</span></legend>{sexes}</fieldset>
    <fieldset class="aki-fs"><legend>受け入れる障害（あてはまるものすべて）<span class="req">必須</span></legend>{types}</fieldset>
    <label><span>1か月の費用のめやす<span class="opt">任意</span></span><input name="cost" maxlength="40" placeholder="例：家賃・食費・光熱水費などで 月8万円ほど"></label>
    <label><span>ひとこと<span class="opt">任意・300字まで</span></span><textarea name="note" maxlength="300" placeholder="例：駅から徒歩10分。日中活動先への送迎があります。見学はいつでもどうぞ。"></textarea></label>
  </div>
  <fieldset class="wide aki-fs aki-who"><legend>送る方について（サイトには載せません）</legend>
    <label><span>担当者のお名前<span class="req">必須</span></span><input name="person" maxlength="60" required autocomplete="name"></label>
    <label><span>確認の連絡先（電話番号）<span class="req">必須</span></span><input name="contact" maxlength="100" required inputmode="tel" autocomplete="tel"></label>
    <label class="wide"><span>メールアドレス<span class="opt">任意</span></span><input name="email" type="email" maxlength="254" autocomplete="email" inputmode="email"><small class="note">載せたときに、お知らせをお送りします。</small></label>
  </fieldset>
  <label class="wide aki-agree"><input type="checkbox" name="agree" value="1" required> この事業所の職員（または運営法人の者）として送ります</label>
  <div class="hp" aria-hidden="true"><label>空けておいてください<input name="website" tabindex="-1" autocomplete="off"></label></div>
  <input type="hidden" name="e" value="0">
  <p class="note">送った内容は、{SITE_NAME}の運営者が確かめてから載せます（数日かかることがあります）。はじめての事業所には、なりすましを防ぐため、公表されている事業所の電話番号へ確認のお電話をすることがあります。入居者の方の個人情報は書かないでください。入力された情報の扱いは<a href="{rel}privacy/#aki">プライバシーについて</a>をご覧ください。</p>
  <button class="btn" type="submit">送る</button>
  <noscript><p class="callout">送るには、ブラウザの JavaScript を有効にしてください。</p></noscript>
</form></section>"""
    script = """<script>
(function () {
  var $ = function (id) { return document.getElementById(id); };
  // 入口：都道府県ごとの一覧（gh/<番号>.json）から、名前・市区町村・事業所番号でさがす
  function findHome() {
    var pref = $("aki-pref"), q = $("aki-q"), out = $("aki-results"), msg = $("aki-find-msg"), cache = {}, list = null;
    var norm = function (s) { return (s || "").normalize("NFKC").toLowerCase().replace(/[\\s　]/g, ""); };
    function show() {
      out.textContent = "";
      var w = norm(q.value);
      if (pref.value === "" && w.length < 2) { msg.textContent = "ホームの名前か市区町村を入れてください（2文字以上）。都道府県でしぼりこむこともできます。"; return; }
      if (pref.value === "" && !list) { loadAll(); return; }
      if (!list) { msg.textContent = "読みこんでいます…"; return; }
      var hits = list.filter(function (x) { return !w || norm(x[1] + x[2]).indexOf(w) >= 0 || x[0] === w; });
      msg.textContent = hits.length ? hits.length + "か所" + (hits.length > 50 ? "（はじめの50か所を出しています。名前を入れてしぼりこんでください）" : "") : "見つかりませんでした。";
      hits.slice(0, 50).forEach(function (x) {
        var li = document.createElement("li"), a = document.createElement("a"), b = document.createElement("b"), sp = document.createElement("span"), go = document.createElement("i");
        a.href = "?f=" + encodeURIComponent(x[0]);
        b.textContent = x[1]; sp.textContent = x[2] + "　事業所番号 " + x[0]; go.textContent = "このホームで載せる →";
        a.append(b, sp, go); li.append(a); out.append(li);
      });
    }
    // 都道府県を選ばないときは、全国の一覧（gh.json：事業所番号 → [名前, 所在地, 電話]）から名前・市区町村でさがす
    function loadAll() {
      if (cache.all) { list = cache.all; show(); return; }
      msg.textContent = "全国のグループホームを読みこんでいます…";
      if (cache.loading) return;
      cache.loading = true;
      fetch("gh.json").then(function (r) { return r.json(); }).then(function (d) {
        cache.all = Object.keys(d).map(function (no) { return [no, d[no][0], d[no][1]]; })
          .sort(function (a, b) { return a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0; });
        if (pref.value === "") { list = cache.all; show(); }
      }).catch(function () { cache.loading = false; msg.textContent = "読みこめませんでした。時間をおいてお試しください。"; });
    }
    function load() {
      var k = pref.value;
      list = null;
      if (k === "") { show(); return; }
      if (cache[k]) { list = cache[k]; show(); return; }
      show();
      fetch("gh/" + k + ".json").then(function (r) { return r.json(); }).then(function (d) { cache[k] = d; if (pref.value === k) { list = d; show(); } })
        .catch(function () { msg.textContent = "読みこめませんでした。時間をおいてお試しください。"; });
    }
    pref.addEventListener("change", load);
    q.addEventListener("input", function () {
      // 事業所番号（10けた）なら、都道府県（先頭2けた）を選んでおく
      var v = norm(q.value);
      if (/^\\d{10}$/.test(v) && +v.slice(0, 2) >= 1 && +v.slice(0, 2) <= 47 && pref.value !== String(+v.slice(0, 2) - 1)) { pref.value = String(+v.slice(0, 2) - 1); load(); return; }
      show();
    });
    if (pref.value !== "") load(); else show();
  }
  var no = new URLSearchParams(location.search).get("f") || "";
  if (!/^[0-9A-Za-z]{1,20}$/.test(no)) { findHome(); return; }
  $("aki-land").hidden = true;
  document.body.classList.add("aki-fill");
  var f = $("aki-form"), t0 = Date.now();
  f.elements.f.value = no;
  $("aki-no").textContent = no;
  var openBox = f.querySelector(".aki-open");
  function sync() {
    var open = f.elements.status.value === "open";
    openBox.hidden = !open;
    f.elements.rooms.required = open;
    [].forEach.call(f.querySelectorAll('[name=sex]'), function (x) { x.required = open; });
  }
  [].forEach.call(f.elements.status, function (r) { r.addEventListener("change", sync); });
  sync();
  f.addEventListener("submit", function (ev) {
    if (f.elements.status.value === "open" && !f.querySelector('[name="types[]"]:checked')) {
      ev.preventDefault();
      alert("受け入れる障害の種類を1つ以上選んでください。");
      return;
    }
    f.elements.e.value = Date.now() - t0;
    f.querySelector("button[type=submit]").disabled = true;
  });
  window.addEventListener("pageshow", function () { f.querySelector("button[type=submit]").disabled = false; });
  // 事業所ページから名前を読み、グループホームかを確かめる
  fetch("../f/" + no + "/", { cache: "no-cache" }).then(function (r) { return r.ok ? r.text() : ""; }).then(function (t) {
    var m = t.match(/<script type="application\\/json" id="fav-data">([\\s\\S]*?)<\\/script>/);
    if (!m || t.indexOf('id="aki-box"') < 0) { $("aki-land").hidden = false; document.body.classList.remove("aki-fill"); findHome(); return; }
    $("aki-name").textContent = JSON.parse(m[1]).name;
    $("aki-form-sec").hidden = false;
  }).catch(function () { $("aki-land").hidden = false; document.body.classList.remove("aki-fill"); findHome(); });
  // いま載っている内容があれば、入力欄に入れておく（更新しやすいように）
  fetch("list.php", { cache: "no-cache" }).then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
    var a = d && d.f && d.f[no];
    if (!a) return;
    var y = a.date.split("-");
    $("aki-now").textContent = "いま載っている内容（" + y[0] + "年" + (+y[1]) + "月" + (+y[2]) + "日）を入れてあります。変わったところを直して送ってください。";
    $("aki-now").hidden = false;
    f.elements.status.value = a.status;
    if (a.status === "open") {
      f.elements.rooms.value = String(Math.min(a.rooms, 11));
      f.elements.sex.value = a.sex;
      f.elements.trial.value = a.trial ? "yes" : "no";
      [].forEach.call(f.querySelectorAll('[name="types[]"]'), function (x) { x.checked = (a.types || []).indexOf(x.value) >= 0; });
      f.elements.cost.value = a.cost || "";
      f.elements.note.value = a.note || "";
    }
    sync();
  }).catch(function () {});
})();
</script>"""
    page(AKI_PATH, "グループホームの空き情報を載せる（無料）",
         f"グループホームの空き状況（空室数・入居できる方・受け入れる障害・費用のめやす）を、{SITE_NAME}のホームのページに無料で載せられます。会員登録なし。入居先を探すご家族や相談支援専門員の方に届きます。",
         hero, body, script, split=True)
    for n in ("common.php", "send.php", "ok.php", "list.php"):
        shutil.copy(ROOT / "site" / "aki" / n, OUT / AKI_PATH / n)

    rel = "../../"
    hero = f"""<div>
  {crumbs(rel, [("グループホームの空き情報を載せる", href(rel, AKI_PATH)), ("受け付けました", None)])}
  <h1>受け付けました</h1>
</div>"""
    body = f"""<section class="form-done"><p>空き情報をお送りいただき、ありがとうございます。{SITE_NAME}の運営者が内容を確かめてから、事業所ページに載せます。数日かかることがありますので、お待ちください。</p>
<p>はじめての事業所には、公表されている事業所の電話番号へ、確認のお電話をすることがあります。</p>
<p>空き状況が変わったとき（満室になったときも）は、事業所ページの「空き情報を載せる・更新する」から、もう一度お送りください。</p>
<p><a href="{rel}">トップページへもどる</a></p></section>"""
    page(AKI_PATH + "thanks/", "受け付けました", "グループホームの空き情報を受け付けました。", hero, body, noindex=True)


def start_links(rel, here):
    """はじめての方へ の3つのページをつなぐ段。"""
    items = [("finder", START_PATH, "どのサービスを探せばいい？", "年齢と、やりたいことから選ぶ"),
             ("hiyou", HIYOU_PATH, "費用のめやす", "1か月に払う上限の金額"),
             ("kengaku", KENGAKU_PATH, "見学チェックシート", "見学で聞くことを印刷"),
             ("saved", "saved/", "保存した事業所", "気になる事業所を比べる・印刷"),
             ("kurashi", KURASHI_DIR, "市区町村ごとのくらしやすさ", "分野ごとの事業所の多さを全国とくらべる")]
    cards = "".join(f'<a href="{href(rel, p)}"><b>{E(t)}</b><span>{E(d)}</span></a>' for k, p, t, d in items if k != here)
    return f'<section class="noprint"><h2>はじめての方へ</h2><div class="start-links">{cards}</div></section>'


CONTACT_KINDS = ["掲載内容のまちがい", "事業所の紹介（無料）", "サイトの使い方", "レポートについて", "取材・お仕事のご相談", "その他"]  # send.php の KINDS と同じにする


def build_contact():
    """お問い合わせフォーム。送信は send.php（PHP）がメールにして運営者へ届ける。"""
    rel = "../"
    hero = f"""<div>
  {crumbs(rel, [("お問い合わせ", None)])}
  <h1>お問い合わせ</h1>
  <p class="lede">{SITE_NAME}へのご意見・ご質問は、こちらからお送りください。</p>
</div>"""
    opts = "".join(f"<option>{E(k)}</option>" for k in CONTACT_KINDS)
    body = f"""<section><h2>入力してください</h2>
<p class="callout"><b>事業所の空き状況・利用料・見学のご相談は、各事業所へ直接お問い合わせください。</b>{SITE_NAME}は国の公表データをまとめたサイトで、事業所の運営はしていません。電話番号は各事業所のページに載っています。</p>
<form class="form" method="post" action="send.php" id="contact-form">
  <label><span>お問い合わせの種類<span class="req">必須</span></span>
    <select name="kind" required><option value="">選んでください</option>{opts}</select></label>
  <label><span>お名前<span class="opt">任意</span></span><input name="name" maxlength="60" autocomplete="name"></label>
  <label class="wide"><span>メールアドレス<span class="req">必須</span></span><input name="email" type="email" maxlength="254" required autocomplete="email" inputmode="email"></label>
  <label class="wide"><span>内容<span class="req">必須</span></span><textarea name="body" maxlength="4000" required placeholder="掲載内容のまちがいの場合は、ページの住所（URL）か事業所名も書いてください。"></textarea></label>
  <div class="hp" aria-hidden="true"><label>空けておいてください<input name="website" tabindex="-1" autocomplete="off"></label></div>
  <input type="hidden" name="e" value="0">
  <p class="note">お返事は、入力されたメールアドレスにお送りします。数日かかることがあります。入力された情報の扱いは<a href="{rel}privacy/">プライバシーについて</a>をご覧ください。</p>
  <button class="btn" type="submit">送る</button>
  <noscript><p class="callout">送るには、ブラウザの JavaScript を有効にしてください。</p></noscript>
</form></section>"""
    script = """<script>
(function () {
  var f = document.getElementById("contact-form"), t0 = Date.now();
  f.addEventListener("submit", function () {
    f.elements.e.value = Date.now() - t0;
    f.querySelector("button[type=submit]").disabled = true;
  });
  // 「もどる」で戻ったときにボタンが押せないままにならないように
  window.addEventListener("pageshow", function () { f.querySelector("button[type=submit]").disabled = false; });
  // 市区町村のページの「レポートをリクエストする」から来たときは、種類と内容を先に入れておく
  var q = new URLSearchParams(location.search), r = q.get("r");
  if (r && r.length <= 40) {
    f.elements.kind.value = "レポートについて";
    var ed = (q.get("ed") || "").slice(0, 40);
    f.elements.body.value = r + "の地域レポート" + (ed ? "（" + ed + "）" : "") + "を作ってほしいです（リクエスト）。\\n";
  }
  // 事業所ページの「まちがいを知らせる」「ひとことを載せる」から来たとき
  var fno = q.get("f") || "", fn = (q.get("fn") || "").slice(0, 80);
  if (q.get("s") === "1") {
    f.elements.kind.value = "事業所の紹介（無料）";
    f.elements.body.value = (/^[0-9A-Za-z]{1,20}$/.test(fno) ? "事業所：" + fn + "（事業所番号 " + fno + "）\\n" + location.origin + "/f/" + fno + "/\\n\\n" : "事業所名：\\n\\n")
      + "紹介してほしいこと（特色・見学の案内など）：\\n\\n写真を載せたいときは、このあと届く返信メールに添付してください。\\n";
  } else if (/^[0-9A-Za-z]{1,20}$/.test(fno)) {
    f.elements.kind.value = "掲載内容のまちがい";
    f.elements.body.value = "事業所：" + fn + "（事業所番号 " + fno + "）\\n" + location.origin + "/f/" + fno + "/\\n\\nまちがっているところ：\\n正しい内容：\\n";
  }
})();
</script>"""
    page("contact/", "お問い合わせ", f"{SITE_NAME}へのご意見・ご質問・掲載内容のまちがいのお知らせはこちらから。", hero, body, script)
    shutil.copy(ROOT / "site" / "contact" / "send.php", OUT / "contact" / "send.php")

    rel = "../../"
    hero = f"""<div>
  {crumbs(rel, [("お問い合わせ", href(rel, "contact/")), ("送りました", None)])}
  <h1>送りました</h1>
</div>"""
    body = f"""<section class="form-done"><p>お問い合わせありがとうございます。内容を確認して、入力されたメールアドレスにお返事します。数日かかることがありますので、お待ちください。</p>
<p>数日たってもお返事が届かないときは、迷惑メールのフォルダもご確認ください。</p>
<p><a href="{rel}">トップページへもどる</a></p></section>"""
    page("contact/thanks/", "送りました", "お問い合わせを受け付けました。", hero, body)
    PAGES.remove("contact/thanks/")   # サイトマップには載せない


SHOP = json.loads((ROOT / "data" / "report" / "shop.json").read_text(encoding="utf-8"))
AREA_PATH = "report/area/"


def area_report_for(pi, mname):
    """市区町村（政令市の区もふくむ）に地域レポートがあれば、その市の設定を返す。"""
    for x in SHOP["cities"]:
        if PREFS[pi] == x["pref"] and (mname == x["city"] or mname.startswith(x["city"]) and mname.endswith("区")):
            return x
    return None


def city_eds(x):
    """その市区で受け取れる版のキー。リクエストで作った市区は、作った版だけ（shop.json の eds）。"""
    return x.get("eds") or [e["key"] for e in SHOP["editions"]]


def eds_label(x):
    if not x.get("eds"):
        return ""
    return "・".join(e["short"] if "short" in e else e["name"].replace("継続支援", "").replace("放課後等デイ・児童発達支援", "放デイ・児発") for e in SHOP["editions"] if e["key"] in x["eds"]) + "のみ"


CITY_FACTS = json.loads((ROOT / "data" / "report" / "city_facts.json").read_text(encoding="utf-8"))["city"]
KISEI_PATH = "report/kisei/"      # 読み物：新しく開けない市区町村（総量規制）
GH2027_PATH = "report/gh-2027/"   # 読み物：グループホームの総量規制（2027年4月から）
RANKING_PATH = "report/ranking/"  # 読み物：人口あたりの事業所が多い市・少ない市
GH_KISEI = "グループホームは、2027年4月から総量規制の対象になります。市区町村の計画の量を超えている地域では、新しい指定を受けられないことがあります。"


def cap_of(x, mname, c):
    """手で調べた総量規制の文。政令市の区ごとに枠があるときは、その区の枠も返す。"""
    if not x:
        return None, None
    r = CITY_FACTS.get(x["city"], {}).get("open", {}).get("caps", {}).get(c)
    if not r:
        return None, None
    ward = mname[len(x["city"]):] if mname != x["city"] else ""
    return r, (r.get("wards", {}).get(ward, 0) if ward and "wards" in r else None)


def area_box(rel, pi, mname, c, per=None, half=None, n_new=0):
    """市区町村 × サービスのページに出す「開設を考える方へ」の段。全国の市区町村に出し、地域レポートにつなげる。
    per は (市区町村の人口1万人あたり, 県全体の人口1万人あたり)、half は半年の増減。"""
    ed = next((e for e in SHOP["editions"] if c in e["svcs"]), None)
    if not ed:
        return ""
    x = area_report_for(pi, mname)
    if x and ed["key"] not in city_eds(x):
        x = None   # この市区には、このサービスの版がまだない（リクエストで作る）
    short = SERVICES[c][1]
    facts = []
    if per:
        a, b = per
        word = "多め" if a > b * 1.15 else "少なめ" if a < b * 0.85 else "同じくらい"
        facts.append(f"<li><b>人口あたりの数</b>：1万人あたり{a:.1f}か所で、{E(PREFS[pi])}全体（{b:.1f}か所）とくらべて{word}です。</li>")
    if half is not None:
        facts.append(f"<li><b>この半年の動き</b>：{'増減なし' if not half else f'{half:+d}か所'}"
                     + (f"（新しく載った事業所{n_new}か所）" if n_new else "") + "。</li>")
    r, nw = cap_of(x, mname, c)
    if r:
        w = f"{mname[len(x['city']):]}の今年度の募集枠は{nw}か所です。" if nw else (f"{mname[len(x['city']):]}は今年度の募集がありません。" if nw == 0 else "")
        facts.append(f"<li><b>新しく開くときの規制</b>：{E(r['text'])}{E(w)}</li>")
    elif c == GH:
        facts.append(f'<li><b>新しく開くときの規制</b>：{E(GH_KISEI)}<a href="{href(rel, GH2027_PATH)}">くわしく</a></li>')
    else:
        facts.append(f'<li><b>新しく開くときの規制</b>：{E(short)}は、市区町村によって新しい指定を止めていることがあります（総量規制）。'
                     f'<a href="{href(rel, KISEI_PATH)}">わかっている市区町村の一覧</a></li>')
    if x:
        cta = (f'<p>{E(x["city"])}の地域レポート（{E(ed["name"])}）では、開設候補地の評価、競合の状況、収支試算と回収期間までを1冊にまとめています（{E(LATEST_LABEL)}のデータ、無料でお送りします）。</p>'
               f'<a class="area-btn" data-cta="muni-svc" href="{href(rel, AREA_PATH)}#{urllib.parse.quote(x["city"])}">無料で受け取る</a>')
    else:
        q = urllib.parse.urlencode({"r": PREFS[pi] + mname, "ed": ed["name"]})
        cta = (f'<p>{E(mname)}の地域レポート（{E(ed["name"])}）をリクエストいただければ、開設候補地の評価、競合の状況、収支試算と回収期間までを1冊にまとめて、無料でお届けします。'
               f'リクエストから1週間前後です。</p>'
               f'<a class="area-btn" data-cta="muni-svc-order" href="{href(rel, "contact/")}?{E(q)}">{E(mname)}のレポートをリクエストする</a>'
               f'<a class="area-sub" href="{href(rel, AREA_PATH)}">内容を見る</a>')
    return (f'<aside class="area-box"><p class="eyebrow">{E(mname)}で{E(short)}の開設を考えている方へ</p>'
            f'<h2>開設の前に見ておきたい数字</h2><ul class="area-facts">{"".join(facts)}</ul>{cta}'
            f'<p class="area-more">あわせて読む：<a href="{href(rel, KISEI_PATH)}">新しく開けない市区町村</a>　<a href="{href(rel, GH2027_PATH)}">グループホームの総量規制（2027年4月から）</a>　<a href="{href(rel, RANKING_PATH)}">人口あたりの事業所が多い市・少ない市</a></p></aside>')


REPORT_ROLES = ["ご本人・ご家族", "事業所の開設を考えている", "事業所を運営している", "相談支援・支援の仕事", "行政・学校・研究・報道", "その他"]   # site/report/dl.php は files.json の roles で確かめる


def build_area_reports():
    """地域別レポート（無料）の配布ページ。メールアドレスと引き換えに、ダウンロード用のリンクをメールで送る（site/report/dl.php）。"""
    rel = "../../"
    eds = "".join(
        f'<div><h3>{E(e["name"])}</h3><p class="note">{E(e["for"])}</p><ul>' + "".join(f"<li>{E(s)}</li>" for s in e["points"]) + "</ul></div>"
        for e in SHOP["editions"])
    rows = "".join(
        f'<tr id="{E(x["city"])}"><th>{E(x["city"])}<small>{E(x["pref"])}</small>'
        + (f'<small>{E(eds_label(x))}</small>' if x.get("eds") else "") + '</th>'
        f'<td><a class="area-btn" href="#dl" data-city="{E(x["city"])}">無料で受け取る</a></td></tr>'
        for x in SHOP["cities"])
    city_opts = "".join(f'<option value="{E(x["city"])}" data-eds="{E(" ".join(city_eds(x)))}">{E(x["city"])}（{E(x["pref"])}）</option>' for x in SHOP["cities"])
    ed_boxes = "".join(f'<label class="chk"><input type="checkbox" name="ed[]" value="{E(e["key"])}" checked> {E(e["name"])}</label>' for e in SHOP["editions"])
    role_opts = "".join(f"<option>{E(r)}</option>" for r in REPORT_ROLES)
    contact = href(rel, "contact/")
    hero = f"""<div>
  {crumbs(rel, [("レポート", href(rel, "report/")), ("地域レポート", None)])}
  <div class="eyebrow" style="margin-top:12px">数字ならジモふく　{E(LATEST_LABEL)}のデータ</div>
  <h1>開設・事業拡大を、データで判断するための地域レポート（無料）</h1>
  <p class="lede">開設候補地の評価、競合の状況、収支試算と回収期間を1冊にまとめた PDF です。商圏分析やセミナー資料にも使えます。下の{len(SHOP["cities"])}市区は、メールアドレスを入力するとすぐに受け取れます。ほかの市区町村も、リクエストをいただければ作成します。サービスごとに3つの版があります。</p>
  <p><a class="area-btn" href="#dl">無料で受け取る</a></p>
</div>"""
    uses = [("開設・事業拡大を検討している方", "どの地域に、どのサービスで開設・増設するかを、需要と競合の数字で判断できます。収支試算と必要資金は、事業計画や融資の相談の下書きに使えます。"),
            ("商圏分析をしたい法人の方", "既存の事業所の周辺や、新しい拠点の候補地について、需給指数と競合の状況を町丁目単位で確認できます。"),
            ("セミナー・研修の資料を作る方", "地域の事業所数の推移や需給の状況を、出典つきのグラフと表で示せます。数字や図は、出典を明記すれば資料に引用できます。")]
    uses_html = "".join(f"<div><h3>{E(h)}</h3><p>{E(t)}</p></div>" for h, t in uses)
    body = f"""
<section><h2>こんな方に</h2><div class="report-cols area-eds">{uses_html}</div></section>
<section><h2>3つの版の内容</h2><div class="report-cols area-eds">{eds}</div>
<h3>どの版にも入っている内容</h3><ul>{"".join(f"<li>{E(s)}</li>" for s in SHOP["common"])}</ul></section>
<section><h2>作成済みの市区</h2><p class="sec-sub">ほとんどの市区は3つの版（放デイ・児発／グループホーム／就労B型）があります。リクエストで作った市区は、作った版だけです。「無料で受け取る」を押すと、下の入力欄にその市区が入ります。</p>
<div class="table-wrap"><table class="area-table"><thead><tr><th>市区</th><th></th></tr></thead><tbody>{rows}</tbody></table></div></section>
<section id="dl"><h2>無料で受け取る</h2>
<p class="sec-sub">入力したメールアドレスに、ダウンロード用のリンクをお送りします（リンクは30日間使えます）。</p>
<form class="form" method="post" action="dl.php" id="dl-form">
  <label><span>市区<span class="req">必須</span></span><select name="city" required><option value="">選んでください</option>{city_opts}</select></label>
  <fieldset class="chks"><legend>版<span class="req">必須</span></legend>{ed_boxes}</fieldset>
  <label class="wide"><span>メールアドレス<span class="req">必須</span></span><input name="email" type="email" maxlength="254" required autocomplete="email" inputmode="email"></label>
  <label><span>お立場<span class="req">必須</span></span><select name="role" required><option value="">選んでください</option>{role_opts}</select></label>
  <label><span>法人・団体名<span class="opt">任意</span></span><input name="org" maxlength="100" autocomplete="organization"></label>
  <label class="chk wide"><input type="checkbox" name="news" value="1" checked> 新しいレポートやデータの更新のお知らせを、メールで受け取る</label>
  <div class="hp" aria-hidden="true"><label>空けておいてください<input name="website" tabindex="-1" autocomplete="off"></label></div>
  <input type="hidden" name="e" value="0">
  <p class="note wide">入力された内容の扱いは<a href="{href(rel, "privacy/")}#report">プライバシーについて</a>をご覧ください。メールが届かないときは、迷惑メールのフォルダもご確認ください。</p>
  <button class="btn" type="submit">メールで受け取る</button>
  <noscript><p class="callout">送るには、ブラウザの JavaScript を有効にしてください。</p></noscript>
</form></section>
<section id="order"><h2>ほかの市区町村のレポート</h2>
<p>上の一覧にない市区町村も作成できます（無料）。<a href="{contact}">お問い合わせ</a>から、種類で「レポートについて」を選び、市区町村名と版（放デイ・児発／グループホーム／就労B型）をお知らせください。作成できるかを確認したうえで、お届けの時期をメールでご案内します。</p>
<a class="area-btn" href="{contact}">お問い合わせからリクエストする</a></section>
<section><h2>開設を考える方への読み物（無料）</h2><ul>
<li><a href="{href(rel, KISEI_PATH)}">新しく開けない市区町村は？ 障害福祉の総量規制まとめ</a></li>
<li><a href="{href(rel, GH2027_PATH)}">グループホームは2027年4月から総量規制の対象に</a></li>
<li><a href="{href(rel, RANKING_PATH)}">人口あたりの事業所が多い市・少ない市ランキング</a></li></ul></section>
<section><h2>このレポートについて</h2><ul>
<li>事業所の数と場所は、福祉医療機構 WAM NET のオープンデータ（2021年11月から半年ごと）をもとにしています。町丁目ごとの人口は令和2年国勢調査です。</li>
<li>総量規制の状況は、作成時点で市区町村の公表資料を確認したものです。開設の準備を始める前に、必ず市区町村の最新の案内を確認してください。</li>
<li>収支試算は、全国の事業所の経営データを地域の報酬単価・給与水準・家賃に合わせたもので、開設を判断するためのたたき台です。</li>
<li>レポートの数字や図は、出典（ジモふく）を明記すれば資料などに引用できます。PDF そのものの再配布はご遠慮ください。</li></ul></section>"""
    script = """<script>
(function () {
  var f = document.getElementById("dl-form"), t0 = Date.now(), sel = f.elements.city;
  // 市区によって受け取れる版がちがう（リクエストで作った市区は、作った版だけ）
  function syncEds() {
    var o = sel.options[sel.selectedIndex], ok = o && o.getAttribute("data-eds");
    var bs = f.querySelectorAll("input[name='ed[]']");
    for (var i = 0; i < bs.length; i++) {
      var on = !ok || (" " + ok + " ").indexOf(" " + bs[i].value + " ") >= 0;
      bs[i].disabled = !on; bs[i].checked = on; bs[i].parentNode.style.opacity = on ? "" : ".45";
    }
  }
  function pick(c) { for (var i = 0; i < sel.options.length; i++) if (sel.options[i].value === c) { sel.value = c; syncEds(); return true; } return false; }
  sel.addEventListener("change", syncEds);
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[data-city]");
    if (a) pick(a.getAttribute("data-city"));
  });
  // 市区町村のページから #市区名 で来たときは、その市区を先に選んでおく
  try { var h = decodeURIComponent(location.hash.slice(1)); if (h) pick(h); } catch (e) {}
  f.addEventListener("submit", function (ev) {
    if (!f.querySelector("input[name='ed[]']:checked")) { ev.preventDefault(); alert("版を1つ以上選んでください。"); return; }
    f.elements.e.value = Date.now() - t0;
    f.querySelector("button[type=submit]").disabled = true;
    if (window.gtag) gtag("event", "report_dl", { city: sel.value, role: f.elements.role.value, transport_type: "beacon" });
  });
  window.addEventListener("pageshow", function () { f.querySelector("button[type=submit]").disabled = false; });
})();
</script>"""
    page(AREA_PATH, "地域レポート（無料）｜障害福祉事業所の開設を検討する方へ",
         f"障害福祉事業所の開設・商圏分析・セミナー資料に。開設候補地の評価・競合の状況・収支試算と回収期間をまとめた PDF を無料でお送りします（{LATEST_LABEL}のデータ）。",
         hero, body, script,
         og=og_image("report-area", "数字ならジモふく", "地域レポート（無料）", None, "",
                     ("開設候補地の評価・競合・収支試算を1冊に", f"{len(SHOP['cities'])}市区の PDF を無料で", "ほかの市区町村もリクエストで作成"),
                     pic=OG_SRC / "report-covers.png"))
    # 受け取りのしくみ（PHP）と、PHP が確かめる一覧
    out = OUT / AREA_PATH
    for n in ("common.php", "dl.php", "get.php", "list.php"):
        shutil.copy(ROOT / "site" / "report" / n, out / n)
    (out / "files.json").write_text(json.dumps({
        "cities": {x["city"]: {"pref": x["pref"], "file": x["file"], "eds": city_eds(x)} for x in SHOP["cities"]},
        "editions": {e["key"]: {"name": e["name"], "file": e["file"]} for e in SHOP["editions"]},
        "roles": REPORT_ROLES}, ensure_ascii=False), encoding="utf-8")
    hero = f"""<div>
  {crumbs("../../../", [("地域レポート", "../"), ("メールを送りました", None)])}
  <h1>メールを送りました</h1>
</div>"""
    body = """<section class="form-done"><p>お申し込みありがとうございます。入力されたメールアドレスに、ダウンロード用のリンクをお送りしました。メールのリンクを開くと、PDF をダウンロードできます（30日間使えます）。</p>
<p>数分たってもメールが届かないときは、迷惑メールのフォルダをご確認ください。それでも見つからないときは、メールアドレスをお確かめのうえ、もう一度お申し込みください。</p>
<p><a href="../">地域レポートのページへもどる</a></p></section>"""
    page(AREA_PATH + "sent/", "メールを送りました", "地域レポートのお申し込みを受け付けました。", hero, body, noindex=True)
    if AREA_PATH + "sent/" in PAGES:
        PAGES.remove(AREA_PATH + "sent/")   # サイトマップには載せない


GUIDE_SRC = "https://www.mhlw.go.jp/content/12200000/001716171.pdf"   # 厚生労働省・こども家庭庁「障害福祉サービス事業者等の指定のガイドライン」（令和8年6月）
GUIDE_SRC_NAME = "厚生労働省・こども家庭庁「障害福祉サービス事業者等の指定のガイドライン」（令和8年6月）"
CAP_LEVEL = {"stop": "新しい指定を止めている", "limit": "募集で選ばれた事業所だけ", "watch": "断られることがある"}
KISEI_CHECKED = "2026年10月"   # city_facts.json の caps を各市の公表資料で確かめた時期


def guide_cta(rel, frm, lead):
    """読み物の最後に置く、地域レポートへの案内。"""
    return (f'<aside class="area-box"><p class="eyebrow">数字ならジモふく</p><h2>開設を考えている市区町村の地域レポート</h2>'
            f'<p>{E(lead)}開設候補地の評価、競合の状況、総量規制の状況、収支試算と回収期間までを1冊にまとめた PDF です。'
            f'{len(SHOP["cities"])}市区は無料ですぐに受け取れ、ほかの市区町村もリクエストで作成します。</p>'
            f'<a class="area-btn" data-cta="{E(frm)}" href="{href(rel, AREA_PATH)}">無料で受け取る</a></aside>')


def guide_links(rel, here):
    items = [(KISEI_PATH, "新しく開けない市区町村は？ 障害福祉の総量規制まとめ"),
             (GH2027_PATH, "グループホームは2027年4月から総量規制の対象に"),
             (RANKING_PATH, "人口あたりの事業所が多い市・少ない市ランキング"),
             (KOUCHIN_PATH, "就労継続支援B型の工賃ランキング（都道府県別の平均と工賃が高い事業所）")]
    lis = "".join(f'<li><a href="{href(rel, p_)}"><b>{E(t)}</b></a></li>' for p_, t in items if p_ != here)
    return f'<section><h2>ほかの読み物</h2><ul class="report-list">{lis}</ul></section>'


def build_guides(S, codes, periods):
    """開設を考える方が調べる話題の読み物3本。数字は公表データから毎回作り直す。"""
    latest = periods[-1]
    rel = "../../"
    asof = f"{LATEST_LABEL}時点"

    # ---------- 新しく開けない市区町村（総量規制）
    rows = []
    for city, f in CITY_FACTS.items():
        x = next((y for y in SHOP["cities"] if y["city"] == city), None)
        for c, r in f.get("open", {}).get("caps", {}).items():
            pi = PREFS.index(x["pref"]) if x else None
            link = href(rel, muni_path(pi, city)) if x and S.get(c, {}).get(latest, {}).get("muni", {}).get((pi, city)) else None
            name = f'<a href="{link}">{E(city)}</a>' if link else E(city)
            rows.append(f'<tr><th>{name}<small>{E(x["pref"]) if x else ""}</small></th><td>{E(SERVICES[c][0])}</td>'
                        f'<td><b>{E(CAP_LEVEL.get(r["level"], ""))}</b><br>{E(r["text"])}</td><td><a href="{E(r["url"])}" rel="noopener">市の資料</a></td></tr>')
    capped = sorted({city for city, f in CITY_FACTS.items() if f.get("open", {}).get("caps")})
    free = [city for city in CITY_FACTS if city not in capped]
    hero = f"""<div>
  {crumbs(rel, [("レポート", href(rel, "report/")), ("新しく開けない市区町村", None)])}
  <div class="eyebrow" style="margin-top:12px">数字ならジモふく　{KISEI_CHECKED}に確認</div>
  <h1>新しく開けない市区町村は？ 障害福祉の総量規制まとめ</h1>
  <p class="lede">放課後等デイサービスや就労継続支援B型などは、市区町村や県が「この地域はもう足りている」と判断すると、新しい事業所の指定をしないことができます。これを総量規制といいます。開設の準備を始める前に、まず確かめておきたい点です。</p>
</div>"""
    body = f"""
<section><h2>総量規制の対象になるサービス</h2>
<p>国のガイドラインでは、次のサービスが対象です。指定をする都道府県や市（政令市・中核市など）が、計画で見込んだ量に届いている、または新しい指定で超えると判断したときに、指定をしないことができます。</p>
<ul><li>生活介護</li><li>就労継続支援A型・B型</li><li>障害者支援施設</li><li>児童発達支援・放課後等デイサービス</li><li>障害児入所施設</li>
<li><b>共同生活援助（グループホーム）は、2027年4月1日から対象に加わります。</b><a href="{href(rel, GH2027_PATH)}">くわしく</a></li></ul>
<p>ただし、強度行動障害のある方、重症心身障害の方、医療的ケアが必要な方を受け入れる事業所や、事業の引きつぎで中身が変わらない場合などは、対象から外すことが望ましいとされています。規制を解くときは、募集（公募）で事業所を選ぶことがすすめられています。</p>
<p class="note">出典：<a href="{GUIDE_SRC}" rel="noopener">{E(GUIDE_SRC_NAME)}</a></p></section>
<section><h2>規制があるとわかっている市</h2>
<p class="sec-sub">ジモふくが地域レポートを作った{len(CITY_FACTS)}市区について、{KISEI_CHECKED}に各市の公表資料で確かめた結果です。規制があったのは{"・".join(capped)}の{len(capped)}市でした。</p>
<div class="table-wrap"><table class="kisei-table"><thead><tr><th>市</th><th>サービス</th><th>内容</th><th>出典</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>
<p class="note">{"・".join(free)}は、地域レポートで扱う放課後等デイ・児童発達支援・グループホーム・就労B型について、{KISEI_CHECKED}の時点で新しい指定を止める案内は見つかりませんでした。規制は年度ごとに変わるため、開設の前に必ず窓口で確かめてください。</p></section>
<section><h2>自分の地域を確かめるには</h2><ol>
<li><b>指定の窓口を調べる</b>：多くは都道府県の障害福祉課です。政令市・中核市などは市が指定をしています。</li>
<li><b>市区町村の障害福祉計画を見る</b>：サービスごとに「見込量」が書かれています。いまの事業所の数がそれに近いほど、規制がかかりやすくなります。ジモふくの市区町村のページで、いまの数と半年ごとの増え方がわかります。</li>
<li><b>市や県のサイトで「総量規制」「公募」と検索する</b>：募集の時期や枠が公表されていることがあります。</li>
<li><b>窓口に事前相談する</b>：多くの自治体で、申請の前に相談が必要です。</li></ol></section>
{guide_cta(rel, "guide-kisei", "地域レポートでは、総量規制の状況を確かめたうえで、規制で開けない区やサービスを候補地から外しています。")}
{guide_links(rel, KISEI_PATH)}"""
    page(KISEI_PATH, "新しく開けない市区町村は？ 障害福祉の総量規制まとめ（2026年）",
         f"放課後等デイ・就労B型・生活介護などの総量規制とは。対象サービス、2027年4月からのグループホーム、規制があるとわかっている市（{'・'.join(capped)}）と、自分の地域の確かめ方。",
         hero, body, og=og_image("guide-kisei", "数字ならジモふく", "新しく開けない市区町村", None, "",
                                 ("障害福祉の総量規制まとめ", f"規制がある市：{'・'.join(capped)}", f"{KISEI_CHECKED}に確認")))

    # ---------- グループホームの総量規制（2027年4月から）
    gh = S.get(GH, {})
    ps = [p for p in periods if p in gh]
    tot = [sum(gh[p]["pref"].values()) for p in ps]
    first, now = tot[0], tot[-1]
    yr = gh.get(ps[-3]) if len(ps) >= 3 else None
    yr_tot = sum(yr["pref"].values()) if yr else None
    dens = sorted(((gh[latest]["pref"].get(pi, 0) / POP_PREF[pi] * 10000, pi) for pi in range(47) if POP_PREF.get(pi)), reverse=True)
    nat = now / sum(POP_PREF.values()) * 10000 if POP_PREF else None
    drows = "".join(f'<tr><td class="r tnum">{i}</td><td><a href="{href(rel, ps_path(pi, GH))}">{E(PREFS[pi])}</a></td><td class="r tnum">{v:.1f}</td>'
                    f'<td class="r tnum">{gh[latest]["pref"].get(pi, 0):,}</td></tr>' for i, (v, pi) in enumerate(dens[:10], 1))
    lrows = "".join(f'<tr><td class="r tnum">{47 - len(dens) + i}</td><td><a href="{href(rel, ps_path(pi, GH))}">{E(PREFS[pi])}</a></td><td class="r tnum">{v:.1f}</td>'
                    f'<td class="r tnum">{gh[latest]["pref"].get(pi, 0):,}</td></tr>' for i, (v, pi) in list(enumerate(dens, 1))[-5:])
    growth = f"{label(ps[0])}の{first:,}か所から、{label(ps[-1])}には{now:,}か所になりました（{(now / first - 1) * 100:.0f}%増）。" if first else ""
    yr_txt = f"この1年でも{now - yr_tot:+,}か所です。" if yr_tot else ""
    hero = f"""<div>
  {crumbs(rel, [("レポート", href(rel, "report/")), ("グループホームの総量規制", None)])}
  <div class="eyebrow" style="margin-top:12px">数字ならジモふく　{E(asof)}</div>
  <h1>グループホームは2027年4月から総量規制の対象に</h1>
  <p class="lede">障害者のグループホーム（共同生活援助）は、2027年4月1日から総量規制の対象サービスに加わります。計画で見込んだ量に届いている地域では、新しい指定を受けられないことがあります。開設を考えている方に向けて、変わる点と、いまの数字をまとめました。</p>
</div>"""
    body = f"""
<section><h2>何が変わるのか</h2><ul>
<li><b>いつから</b>：2027年4月1日から、共同生活援助が総量規制の対象サービスになります。</li>
<li><b>どうなるのか</b>：指定をする都道府県や市が、地域の定員の合計が障害福祉計画の見込量に届いている、または新しい指定で超えると判断したときは、指定をしないことができます。必ず止まるわけではなく、自治体ごとの判断です。</li>
<li><b>外れることが望ましいとされる場合</b>：強度行動障害のある方、重症心身障害の方、医療的ケアが必要な方を受け入れる場合や、事業の引きつぎで中身が変わらない場合などです。</li>
<li><b>規制を解くとき</b>：見込量と実際の量の差の分を、募集（公募）で選ぶことがすすめられています。</li></ul>
<p class="note">出典：<a href="{GUIDE_SRC}" rel="noopener">{E(GUIDE_SRC_NAME)}</a>。すでに放課後等デイ・就労B型などで同じ仕組みが使われており、札幌市・京都市・熊本市・大阪市などで実際に募集制や新規停止があります（<a href="{href(rel, KISEI_PATH)}">一覧</a>）。</p></section>
<section><h2>なぜグループホームが対象になるのか</h2>
<p>グループホームはここ数年で大きく増えています。公表データでは、{E(growth)}{E(yr_txt)}地域によって増え方に大きな差があり、足りている地域と足りない地域の差が課題になっています。</p>
<h3>全国のグループホームの数の推移</h3>{trend_chart(ps, tot, "か所")}</section>
<section><h2>人口あたりのグループホームが多い県</h2>
<p class="sec-sub">人口1万人あたりの数です（全国{f"{nat:.1f}" if nat else "－"}か所）。数が多い県ほど、計画の量に届いている地域が多い可能性があります。実際に規制するかどうかは、県や市の判断です。</p>
<div class="table-wrap"><table><thead><tr><th class="r">順位</th><th>都道府県</th><th class="r">1万人あたり</th><th class="r">事業所数</th></tr></thead><tbody>{drows}</tbody></table></div>
<h3>少ない県</h3>
<div class="table-wrap"><table><thead><tr><th class="r">順位</th><th>都道府県</th><th class="r">1万人あたり</th><th class="r">事業所数</th></tr></thead><tbody>{lrows}</tbody></table></div>
<p class="note">事業所数は WAM NET の公表データ（{E(asof)}）、人口は{E(POP_SOURCE.replace("人口：", ""))}。市区町村ごとの数は<a href="{href(rel, RANKING_PATH)}">ランキング</a>で見られます。</p></section>
<section><h2>開設を考えている方が、いまやっておきたいこと</h2><ol>
<li><b>候補の市区町村の障害福祉計画を見る</b>：グループホームの見込量（人数）と、いまの定員の合計がどれくらい近いかを確かめます。</li>
<li><b>指定の窓口に早めに相談する</b>：2027年4月以降の扱いや、募集の予定があるかを聞いておきます。</li>
<li><b>受け入れる方を考える</b>：重い障害の方や医療的ケアが必要な方を受け入れるホームは、規制から外れる可能性があります。</li>
<li><b>地域の数と増え方を見る</b>：ジモふくの市区町村のページで、グループホームの数と半年ごとの増え方がわかります。</li></ol></section>
{guide_cta(rel, "guide-gh2027", "グループホーム版の地域レポートでは、市内の大手法人の割合や直近半年に参入した法人も確かめられます。")}
{guide_links(rel, GH2027_PATH)}"""
    page(GH2027_PATH, "グループホームは2027年4月から総量規制の対象に｜開設前に知っておきたいこと",
         f"障害者グループホーム（共同生活援助）は2027年4月1日から総量規制の対象。何が変わるか、例外、全国の数の推移（{now:,}か所、{asof}）と人口あたりが多い県。",
         hero, body, og=og_image("guide-gh2027", "数字ならジモふく", "グループホームの総量規制", now, "か所",
                                 ("2027年4月1日から対象に", "何が変わるか・例外・いまの数", f"全国の数（{asof}）")))

    # ---------- 人口あたりの事業所が多い市・少ない市
    MIN_POP = 100000
    secs, tops = [], []
    for c in ("65", "33", "46"):
        if c not in S or latest not in S[c]:
            continue
        L = S[c][latest]
        vals = []
        for (pi, m), n in L["muni"].items():
            pp = pop_of(pi, m)
            if pp and pp >= MIN_POP:
                vals.append((n / pp * 10000, n, pi, m))
        vals.sort(key=lambda v: -v[0])
        if len(vals) < 20:
            continue
        def tr(i, v):
            a, n, pi, m = v
            return (f'<tr><td class="r tnum">{i}</td><td><a href="{href(rel, ms_path(pi, m, c))}">{E(m)}</a><small>{E(PREFS[pi])}</small></td>'
                    f'<td class="r tnum">{a:.1f}</td><td class="r tnum">{n:,}</td></tr>')
        head = '<thead><tr><th class="r">順位</th><th>市区町村</th><th class="r">1万人あたり</th><th class="r">事業所数</th></tr></thead>'
        hi = "".join(tr(i, v) for i, v in enumerate(vals[:10], 1))
        lo = "".join(tr(len(vals) - 9 + i, v) for i, v in enumerate(vals[-10:]))
        sname = SEARCH_NAME.get(c, SERVICES[c][0])
        secs.append(f"""<section id="{SERVICES[c][2]}"><h2>{E(sname)}</h2>
<p class="sec-sub">人口{MIN_POP // 10000}万人以上の{len(vals)}市区町村のうち、人口1万人あたりの事業所の数が多い10と少ない10です。</p>
<div class="rank-pair"><div><h3>多い市区町村</h3><div class="table-wrap"><table>{head}<tbody>{hi}</tbody></table></div></div>
<div><h3>少ない市区町村</h3><div class="table-wrap"><table>{head}<tbody>{lo}</tbody></table></div></div></div></section>""")
        tops.append(f"{SERVICES[c][1]}は{vals[0][3]}")
    jump = "".join(f'<a href="#{SERVICES[c][2]}">{E(SERVICES[c][1])}</a>' for c in ("65", "33", "46") if c in S)
    hero = f"""<div>
  {crumbs(rel, [("レポート", href(rel, "report/")), ("多い市・少ない市", None)])}
  <div class="eyebrow" style="margin-top:12px">数字ならジモふく　{E(asof)}</div>
  <h1>人口あたりの事業所が多い市・少ない市ランキング</h1>
  <p class="lede">放課後等デイサービス、グループホーム、就労継続支援B型について、人口1万人あたりの事業所の数を市区町村ごとに並べました。数が少ない地域は事業所が足りていない可能性があり、多い地域は競合が多く、総量規制がかかりやすい地域です。</p>
  <p class="jump">{jump}</p>
</div>"""
    body = f"""{"".join(secs)}
<section><h2>この数字の見方</h2><ul>
<li>事業所の数は WAM NET の公表データ（{E(asof)}）、人口は{E(POP_SOURCE.replace("人口：", ""))}です。政令市は区ごとに数えています。</li>
<li>人口全体で割っているので、放課後等デイは子どもの多い地域ほど多めに出ます。事業所ごとの定員の違いも入っていません。</li>
<li>人口あたりが少なくても、となりの市区町村の事業所を使っている人が多い地域もあります。</li></ul></section>
{guide_cta(rel, "guide-ranking", "地域レポートでは、市区町村の中を町丁目ごとに分けて、子どもや人口の数と周辺の定員から足りていない場所を探しています。")}
{guide_links(rel, RANKING_PATH)}"""
    page(RANKING_PATH, "人口あたりの障害福祉事業所が多い市・少ない市ランキング（放デイ・グループホーム・B型）",
         f"放課後等デイサービス・グループホーム・就労継続支援B型の、人口1万人あたりの事業所数が多い市区町村と少ない市区町村（人口10万人以上、{asof}）。",
         hero, body, og=og_image("guide-ranking", "数字ならジモふく", "多い市・少ない市", None, "",
                                 ("人口あたりの事業所数ランキング", "放デイ・グループホーム・B型", asof)))


KOUCHIN_PATH = "report/kouchin/"   # 読み物：就労継続支援B型の工賃（都道府県の公表資料から）
# 並びと平均に入れる金額の範囲。月20万円を超える金額（年額や読み取りのまちがいと思われる）と、月1,000円未満は外す
KOUCHIN_MIN, KOUCHIN_MAX = 1000, 200000


def build_kouchin(S, latest):
    """就労継続支援B型の工賃が高い事業所と、市区町村ごとの平均。都道府県の工賃実績の資料がある都道府県だけ。
    低い順の並びは作らない（工賃は作業の内容や利用者の状態で変わり、低いことがよくないという意味ではないため）。"""
    if B_CODE not in S or latest not in S[B_CODE] or not KOUCHIN:
        return
    offices = S[B_CODE][latest]["offices"]
    by_src = collections.defaultdict(list)   # 資料（都道府県） → [(金額, 事業所番号, o)]
    for no, k in KOUCHIN.items():
        o = offices.get(no)
        if o and k["src"] in KOUCHIN_PREF and KOUCHIN_MIN <= k["yen"] <= KOUCHIN_MAX:
            by_src[k["src"]].append((k["yen"], no, o))
    srcs = [s for s in PREF_SLUGS if KOUCHIN_N.get(s, 0) >= 30 and by_src.get(s)]
    if not srcs:
        return

    def fac_cell(rel, no, o):
        fp = fac_path(no)
        nm = E(display_name(o))
        mk = next(iter(o["munis"]), None)
        place = E(mk[1]) if mk else ""
        return (f'<a href="{href(rel, fp)}">{nm}</a>' if fp else nm) + f'<small>{place}｜{E(o["corp"])}</small>'

    def yen(v):
        return f"{v:,}円"

    def stats(rows):
        ys = sorted(r[0] for r in rows)
        return dict(n=len(ys), avg=round(sum(ys) / len(ys)), med=ys[len(ys) // 2],
                    over3=sum(1 for y in ys if y >= 30000), over5=sum(1 for y in ys if y >= 50000))

    head = '<thead><tr><th class="r">順位</th><th>事業所</th><th class="r">平均工賃（月額）</th></tr></thead>'
    note = ('<section><h2>この数字の見方</h2><ul>'
            '<li>平均工賃は、就労継続支援B型の事業所が利用者に支払った工賃の、1人あたりの月の平均です。各都道府県が毎年公表している「工賃実績」の資料から取り、事業所名・法人名・市区町村で国の公表データの事業所に結びつけています。結びつかなかった事業所は入っていません。</li>'
            '<li>工賃は、作業の内容や、通う日数・時間、利用者の方の状態によって大きく変わります。工賃が低いことは、その事業所がよくないという意味ではありません。通いやすさや雰囲気など、見学して確かめることが大切です。</li>'
            '<li>資料の年度より後に、金額が変わっている場合があります。くわしくは事業所にお問い合わせください。</li>'
            f'<li>月{KOUCHIN_MAX // 10000}万円を超える金額と月{KOUCHIN_MIN:,}円未満の金額は、資料の読み取りのまちがいの可能性があるため、並びと平均から外しています。</li></ul></section>')

    # ---------- 都道府県ごと
    pref_rows = []
    for s in srcs:
        rows = sorted(by_src[s], key=lambda r: -r[0])
        pi = PREF_SLUGS.index(s)
        pref = PREFS[pi]
        year = collections.Counter(KOUCHIN[r[1]]["year"] for r in rows).most_common(1)[0][0]
        st = stats(rows)
        path = f"{KOUCHIN_PATH}{s}/"
        rel = "../../../"
        top = "".join(f'<tr><td class="r tnum">{i}</td><td>{fac_cell(rel, no, o)}</td><td class="r tnum">{yen(y)}</td></tr>'
                      for i, (y, no, o) in enumerate(rows[:30], 1))
        by_m = collections.defaultdict(list)
        for r in rows:
            mk = next(iter(r[2]["munis"]), None)
            if mk:
                by_m[mk].append(r)
        mrows = sorted(((stats(v), mk) for mk, v in by_m.items() if len(v) >= 3), key=lambda x: -x[0]["avg"])
        mtab = "".join(
            f'<tr><td><a href="{href(rel, ms_path(*mk, B_CODE))}">{E(mk[1])}</a></td><td class="r tnum">{yen(t["avg"])}</td>'
            f'<td class="r tnum">{yen(t["med"])}</td><td class="r tnum">{t["n"]:,}</td></tr>' for t, mk in mrows)
        src_url = KOUCHIN_URLS.get(s, "")
        hero = f"""<div>
  {crumbs(rel, [("レポート", href(rel, "report/")), ("B型の工賃", href(rel, KOUCHIN_PATH)), (pref, None)])}
  <div class="eyebrow" style="margin-top:12px">数字ならジモふく　{E(pref)}の{E(year)}工賃実績から</div>
  <h1>{E(pref)}の就労継続支援B型　工賃が高い事業所と市区町村の平均</h1>
  <p class="lede">{E(pref)}が公表している工賃実績（{E(year)}）から、{st["n"]:,}か所の就労継続支援B型の平均工賃（月額）をまとめました。平均は{yen(st["avg"])}、真ん中の事業所は{yen(st["med"])}です。</p>
</div>"""
        body = f"""
<section><h2>{E(pref)}の工賃のようす</h2>
<div class="around-tiles"><div><span>平均工賃（月額）の平均</span><b class="tnum">{st["avg"]:,}</b><i>円</i></div>
<div><span>真ん中の事業所（中央値）</span><b class="tnum">{st["med"]:,}</b><i>円</i></div>
<div><span>月3万円以上の事業所</span><b class="tnum">{st["over3"]:,}</b><i>か所</i></div>
<div><span>月5万円以上の事業所</span><b class="tnum">{st["over5"]:,}</b><i>か所</i></div></div>
<p class="note">対象：工賃実績の資料にあり、国の公表データの事業所と結びついた{st["n"]:,}か所。{f'<a href="{E(src_url)}" rel="nofollow noopener" target="_blank">{E(pref)}の資料</a>' if src_url else ""}</p></section>
<section><h2>工賃が高い事業所（上位30）</h2><p class="sec-sub">事業所名を押すと、電話番号や地図のあるページへ移れます。</p>
<div class="table-wrap"><table>{head}<tbody>{top}</tbody></table></div></section>
{f'<section><h2>市区町村ごとの平均工賃</h2><p class="sec-sub">資料にある事業所が3か所以上の市区町村です。市区町村名を押すと、そこの就労継続支援B型の一覧が見られます。</p><div class="table-wrap"><table><thead><tr><th>市区町村</th><th class="r">平均</th><th class="r">中央値</th><th class="r">事業所</th></tr></thead><tbody>{mtab}</tbody></table></div></section>' if mtab else ""}
{note}
<section><h2>{E(pref)}の就労継続支援B型をさがす</h2><p><a href="{href(rel, ps_path(pi, B_CODE))}">{E(pref)}の就労継続支援B型（市区町村別の数）</a></p></section>"""
        page(path, f"{pref}の就労継続支援B型 工賃ランキング（{year}）｜市区町村ごとの平均も",
             f"{pref}の就労継続支援B型{st['n']:,}か所の平均工賃（月額、{year}の工賃実績）。平均{st['avg']:,}円、工賃が高い事業所の上位30と、市区町村ごとの平均。",
             hero, body, og=og_image(f"kouchin-{s}", "数字ならジモふく", f"{pref}のB型の工賃", st["avg"], "円",
                                     ("平均工賃（月額）の平均", "工賃が高い事業所・市区町村の平均", f"{year}の工賃実績")))
        pref_rows.append((s, pi, pref, year, st))

    # ---------- まとめのページ
    rel = "../../"
    allrows = sorted((r for s in srcs for r in by_src[s]), key=lambda r: -r[0])
    top = "".join(f'<tr><td class="r tnum">{i}</td><td>{fac_cell(rel, no, o)}<small>{E(PREFS[o["p"]])}</small></td><td class="r tnum">{yen(y)}</td></tr>'
                  for i, (y, no, o) in enumerate(allrows[:20], 1))
    ptab = "".join(
        f'<tr><td><a href="{href(rel, KOUCHIN_PATH + s + "/")}">{E(pref)}</a><small>{E(year)}</small></td><td class="r tnum">{yen(st["avg"])}</td>'
        f'<td class="r tnum">{yen(st["med"])}</td><td class="r tnum">{st["n"]:,}</td></tr>'
        for s, pi, pref, year, st in sorted(pref_rows, key=lambda x: -x[4]["avg"]))
    n_all = sum(x[4]["n"] for x in pref_rows)
    hero = f"""<div>
  {crumbs(rel, [("レポート", href(rel, "report/")), ("B型の工賃", None)])}
  <div class="eyebrow" style="margin-top:12px">数字ならジモふく　都道府県の工賃実績から</div>
  <h1>就労継続支援B型の工賃　都道府県別の平均と、工賃が高い事業所</h1>
  <p class="lede">{len(pref_rows)}都道府県が公表している工賃実績から、{n_all:,}か所の就労継続支援B型の平均工賃（月額）をまとめました。都道府県名を押すと、工賃が高い事業所と市区町村ごとの平均が見られます。</p>
</div>"""
    body = f"""
<section><h2>都道府県ごとの平均工賃</h2><p class="sec-sub">ジモふくが資料を読めた都道府県です。資料の年度は都道府県によって違います。</p>
<div class="table-wrap"><table><thead><tr><th>都道府県</th><th class="r">平均</th><th class="r">中央値</th><th class="r">事業所</th></tr></thead><tbody>{ptab}</tbody></table></div></section>
<section><h2>工賃が高い事業所（{len(pref_rows)}都道府県の上位20）</h2>
<div class="table-wrap"><table>{head}<tbody>{top}</tbody></table></div></section>
{note}
{guide_links(rel, KOUCHIN_PATH)}"""
    page(KOUCHIN_PATH, "就労継続支援B型の工賃ランキング｜都道府県別の平均と工賃が高い事業所",
         f"{len(pref_rows)}都道府県の工賃実績から、就労継続支援B型{n_all:,}か所の平均工賃（月額）を都道府県別・市区町村別にまとめ、工賃が高い事業所を並べました。",
         hero, body, og=og_image("kouchin", "数字ならジモふく", "B型の工賃ランキング", None, "",
                                 ("都道府県別の平均工賃", "工賃が高い事業所", f"{len(pref_rows)}都道府県の工賃実績から")))
    print(f"工賃のページ: {len(pref_rows) + 1}")


def report_path(p):
    return f"report/{p}/"


def build_reports(S, codes, periods):
    """データが新しくなるたびに1本ずつ増える「レポート」。各時点を前の時点・最初の時点とくらべる。"""
    start = periods[0]
    made = []
    for i in range(1, len(periods)):
        p, q = periods[i], periods[i - 1]
        cs = [c for c in codes if p in S[c]]
        made.append((p, build_report(S, cs, periods[: i + 1], p, q, start)))
    made.reverse()
    rel = "../"
    items = "".join(f'<li><a href="{href("", f"{p}/")}"><b>{E(t)}</b><span>{E(label(p))}時点のデータ</span></a></li>'
                    for p, t in made)
    hero = f"""<div>
  {crumbs(rel, [("レポート", None)])}
  <h1>レポート</h1>
  <p class="lede">国の公表データから、障害福祉の事業所がどう変わっているかをまとめています。データが新しくなるたびに1本ずつ増えます。引用・転載は出典（{SITE_NAME}、WAM NET）を書いていただければ自由です。</p>
</div>"""
    page("report/", "レポート｜障害福祉の事業所はどう変わったか",
         "国の公表データから、障害福祉の事業所の増え方・地域の差・入れ替わり・運営法人の変化をまとめたレポート。",
         hero, f'<section><a class="area-promo" href="{href(rel, AREA_PATH)}"><b>地域レポート（無料）</b><span>障害福祉事業所の開設を検討する方へ。開設候補地の評価・競合・収支試算を市区町村ごとに1冊にまとめた PDF を、無料でお送りします。ほかの市区町村もリクエストで作成します。</span></a></section>'
         f'<section><h2>開設を考える方への読み物</h2><ul class="report-list">'
         f'<li><a href="{href(rel, KISEI_PATH)}"><b>新しく開けない市区町村は？ 障害福祉の総量規制まとめ</b><span>対象のサービス、規制があるとわかっている市、自分の地域の確かめ方</span></a></li>'
         f'<li><a href="{href(rel, GH2027_PATH)}"><b>グループホームは2027年4月から総量規制の対象に</b><span>何が変わるか、例外、全国の数の推移</span></a></li>'
         f'<li><a href="{href(rel, RANKING_PATH)}"><b>人口あたりの事業所が多い市・少ない市ランキング</b><span>放課後等デイ・グループホーム・就労B型</span></a></li>'
         f'<li><a href="{href(rel, KOUCHIN_PATH)}"><b>就労継続支援B型の工賃ランキング</b><span>都道府県別の平均、市区町村ごとの平均、工賃が高い事業所</span></a></li></ul></section>'
         f'<section><h2>時点ごとのレポート</h2><ul class="report-list">{items}</ul></section>')
    build_area_reports()


def build_report(S, codes, ps, p, q, start):
    path = report_path(p)
    rel = "../../"
    lp, lq, ls = label(p), label(q), label(start)

    def tot(per, cs=codes):
        v = [S[c][per]["n"] for c in cs if per in S[c]]
        return sum(v) if v else None

    series = [tot(x) for x in ps]
    n_p, n_q = series[-1], series[-2]
    first_i = next(i for i, v in enumerate(series) if v)
    n_s = series[first_i]

    # サービス別：最初の時点からの増え方（最初の時点にないサービスは前回から）
    svc = []
    for c in codes:
        a = S[c][p]["n"]
        b = S[c][q]["n"] if q in S[c] else None
        f = S[c][start]["n"] if start in S[c] else None
        svc.append((c, a, b, f))
    grow = sorted([x for x in svc if x[3]], key=lambda x: -(x[1] - x[3]))
    svc_rows = "".join(
        f'<tr><th scope="row"><a href="{href(rel, "s/" + SERVICES[c][2] + "/")}">{E(SERVICES[c][1])}</a></th><td class="num">{a:,}</td>'
        f'<td class="num">{delta(a - b) if b is not None else "—"}</td>'
        f'<td class="num">{delta(a - f) if f is not None else "—"}</td>'
        f'<td class="num">{f"{a / f:.2f}倍" if f else "—"}</td></tr>'
        for c, a, b, f in sorted(svc, key=lambda x: -x[1]))

    # 地域：人口1万人あたり
    pref = collections.Counter()
    pref_s = collections.Counter()
    for c in codes:
        pref.update(S[c][p]["pref"])
        if start in S[c]:
            pref_s.update(S[c][start]["pref"])
    dens = sorted(((pref[pi] / POP_PREF[pi] * 10000, pi) for pi in range(47) if POP_PREF.get(pi)), reverse=True)
    rate = sorted(((pref[pi] / pref_s[pi], pi) for pi in range(47) if pref_s[pi]), reverse=True)

    def plist(items, fmt_):
        return "".join(f'<li><a href="{href(rel, f"p/{PREF_SLUGS[pi]}/")}">{PREFS[pi]}</a> <span class="num">{fmt_(v)}</span></li>' for v, pi in items)

    region_html = ""
    if dens:
        region_html = f"""<section><h2>地域の差</h2>
<p>人口1万人あたりの事業所数（全サービスの延べ）で、多い県と少ない県を並べました。人口は{E(POP_ASOF[0] or "最新")}時点の住民基本台帳人口です。</p>
<div class="report-cols"><div><h3>多い</h3><ol>{plist(dens[:5], lambda v: f"{v:.1f}")}</ol></div>
<div><h3>少ない</h3><ol>{plist(dens[-5:][::-1], lambda v: f"{v:.1f}")}</ol></div>
<div><h3>{E(ls)}から増えた割合が大きい</h3><ol>{plist(rate[:5], lambda v: f"{v:.2f}倍")}</ol></div></div>
<p class="note">いちばん多い{PREFS[dens[0][1]]}と少ない{PREFS[dens[-1][1]]}では、約{dens[0][0] / dens[-1][0]:.1f}倍の差があります。</p></section>"""

    # 入れ替わり：事業所番号で重ねずに数える
    def nos(per):
        out = set()
        for c in codes:
            if per in S[c]:
                out.update(S[c][per]["nos"] or ())
        return out

    now, before = nos(p), nos(q)
    n_new, n_gone = len(now - before), len(before - now)

    # 運営法人の種類
    ct_p, ct_s = collections.Counter(), collections.Counter()
    for c in codes:
        ct_p.update(S[c][p].get("ctype") or {})
        if start in S[c]:
            ct_s.update(S[c][start].get("ctype") or {})
    ct_rows = "".join(
        f'<tr><th scope="row">{E(k.replace("特定非営利活動法人", "NPO法人"))}</th><td class="num">{ct_s[k]:,}</td><td class="num">{ct_p[k]:,}</td><td class="num">{delta(ct_p[k] - ct_s[k])}</td></tr>'
        for k in CORP_FORMS + ["その他"] if ct_p[k] or ct_s[k])
    kk = sum(ct_p.values()) or 1
    top_form = max(CORP_FORMS, key=lambda k: ct_p[k])

    # サービスがない市区町村（その時点のデータに出てくる市区町村のうち）
    munis = set()
    for c in codes:
        munis.update(S[c][p]["muni"])
    gaps = sorted(((sum(1 for mk in munis if not S[c][p]["muni"].get(mk)), c) for c in codes if c in WATCH_GAPS), reverse=True)
    gap_rows = "".join(f'<tr><th scope="row">{E(SERVICES[c][1])}</th><td class="num">{n:,}</td><td class="num">{n / len(munis) * 100:.0f}%</td></tr>' for n, c in gaps)

    g1 = grow[0] if grow else None
    points = [f"全国の事業所（全サービスの延べ）は<b>{n_p:,}か所</b>。前回（{E(lq)}）から{delta(n_p - n_q)}、{E(label(ps[first_i]))}の{n_s:,}か所から<b>{n_p / n_s:.2f}倍</b>になりました。"]
    if g1:
        points.append(f"いちばん増えたのは<b>{E(SERVICES[g1[0]][1])}</b>で、{E(ls)}から{g1[1] - g1[3]:+,}か所（{g1[1] / g1[3]:.2f}倍）。")
    points.append(f"前回から新しく載った事業所は<b>約{n_new:,}か所</b>、載らなくなった事業所は約{n_gone:,}か所（事業所番号で重ねずに数えた数）。")
    points.append(f"運営法人の種類では<b>{E(top_form)}</b>がいちばん多く、全体の{ct_p[top_form] / kk * 100:.0f}%です。")
    if gaps:
        n, c = gaps[0]
        points.append(f"{E(SERVICES[c][1])}は、{len(munis):,}の市区町村のうち<b>{n:,}</b>（{n / len(munis) * 100:.0f}%）で事業所が1か所もありません。")
    title = f"障害福祉の事業所はどう変わったか（{lp}）"
    hero = f"""<div>
  {crumbs(rel, [("レポート", href(rel, "report/")), (lp, None)])}
  <div class="eyebrow" style="margin-top:12px">レポート　{E(lp)}時点のデータ</div>
  <h1>{E(title)}</h1>
  <p class="lede">国の公表データ（WAM NET）から、全国の障害福祉サービスの事業所の増え方、地域の差、入れ替わり、運営法人の変化をまとめました。</p>
</div>"""
    body = f"""
<section><h2>要点</h2><ul class="points">{"".join(f"<li>{x}</li>" for x in points)}</ul></section>
<section><h2>全国の推移</h2><p>全サービスの延べ事業所数です。初期の数字は、公表システムへの登録が行き渡る前のため少なめに出ている可能性があります。</p>
{trend_chart(ps, series, "か所")}</section>
<section><h2>サービス別</h2><p>事業所の多い順です。サービス名を押すと、そのサービスの事業所をさがせます。</p>
<div class="table-wrap"><table><thead><tr><th>サービス</th><th class="num">{E(lp)}</th><th class="num">前回から</th><th class="num">{E(ls)}から</th><th class="num">何倍</th></tr></thead><tbody>{svc_rows}</tbody></table></div></section>
{region_html}
<section><h2>入れ替わり</h2><p>前回（{E(lq)}）から今回までに、新しく載った事業所は<b>約{n_new:,}か所</b>、載らなくなった事業所は<b>約{n_gone:,}か所</b>でした。差し引き{delta(n_new - n_gone)}です。新しく載った事業所の一覧は<a href="{href(rel, "data/")}#moves">お仕事で使う方へ</a>で見られます（最新の時点だけ）。</p></section>
<section><h2>運営法人の種類</h2><p>法人名に含まれる言葉（「株式会社」など）で分けた、おおよその数です（延べ）。</p>
<div class="table-wrap"><table><thead><tr><th>種類</th><th class="num">{E(ls)}</th><th class="num">{E(lp)}</th><th class="num">増減</th></tr></thead><tbody>{ct_rows}</tbody></table></div></section>
<section><h2>サービスがない市区町村</h2><p>この時点のデータに出てくる{len(munis):,}の市区町村のうち、そのサービスの事業所が1か所もない市区町村の数です。データに出てこない市区町村は数えていないので、実際はもう少し多い可能性があります。</p>
<div class="table-wrap"><table><thead><tr><th>サービス</th><th class="num">ない市区町村</th><th class="num">割合</th></tr></thead><tbody>{gap_rows}</tbody></table></div></section>
<section><h2>注意点・出典</h2><ul>
<li>事業所数はサービスごとの延べ数です。1つの事業所が複数のサービスを行うと、それぞれで数えています。</li>
<li>「新しく載った」「載らなくなった」は公表データに載ったかどうかで判断しています。実際の開所日・廃止日とはずれることがあります。</li>
<li>運営法人の種類は法人名の言葉で分けたおおよその分類です。</li>
<li>出典：独立行政法人福祉医療機構 <a href="https://www.wam.go.jp/content/wamnet/pcpub/top/sfkopendata/">WAM NET「障害福祉サービス等情報公表システムデータのオープンデータ」</a>、{E(POP_SOURCE)}。集計は{SITE_NAME}。引用するときは「{SITE_NAME}（jimofuku.jp）調べ」と書いてください。</li>
</ul></section>"""
    page(path, title, f"{lp}時点の国の公表データから。全国{n_p:,}か所の障害福祉の事業所の増え方、地域の差、入れ替わり、運営法人の変化。",
         hero, body, og=og_image(f"report-{p}", "レポート", "障害福祉の事業所はどう変わったか", n_p, "か所",
                                 (f"{label(ps[first_i])}から{n_p / n_s:.2f}倍", f"前回から新しく約{n_new:,}か所")))
    return title


def build_near(S, codes, latest):
    """近くの事業所を近い順に出すページ。事業所の位置を 0.5 度ごとの区画に分けて書き出す。"""
    rel = "../../"
    dd = OUT / "data" / "near"
    offices = {}
    for c in codes:
        for no, o in S[c][latest]["offices"].items():
            h = o["houses"][0] if o["houses"] else None
            try:
                lat, lng = float(h[3]), float(h[4])
            except (TypeError, ValueError, IndexError):
                continue
            if not (20 <= lat <= 46 and 122 <= lng <= 154):
                continue
            r = offices.get(no)
            if r is None:
                fp = fac_path(no)
                cp = corp_path(o["corp_key"])
                r = offices[no] = [round(lat, 5), round(lng, 5), display_name(o) if o["houses"] else o["name"], [], o["corp"],
                                   office_place(o), href(rel, fp) if fp else "", href(rel, cp) if cp else "", o["tel"]]
            r[3].append(c)
    tiles = collections.defaultdict(list)
    centers = collections.defaultdict(list)
    for no, r in offices.items():
        tiles[(int(r[0] * 2), int(r[1] * 2))].append(r)
    for c in codes:
        for o in S[c][latest]["offices"].values():
            for mk, (_, _) in o["munis"].items():
                h = o["houses"][0] if o["houses"] else None
                try:
                    centers[mk].append((float(h[3]), float(h[4])))
                except (TypeError, ValueError, IndexError):
                    pass
    (dd / "t").mkdir(parents=True, exist_ok=True)
    for (a, b), rows in tiles.items():
        (dd / "t" / f"{a}_{b}.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    munis = []
    for mk, pts in sorted(centers.items()):
        pts = [x for x in pts if 20 <= x[0] <= 46 and 122 <= x[1] <= 154]
        if pts:
            # 中央値を使う（住所が間違った事業所に引っぱられないように）
            la = sorted(x[0] for x in pts)[len(pts) // 2]
            ln = sorted(x[1] for x in pts)[len(pts) // 2]
            munis.append([mk[0], mk[1], round(la, 4), round(ln, 4)])
    blob = json.dumps(dict(P=PREFS, N={c: SERVICES[c][1] for c in codes}, M=munis, T=sorted(f"{a}_{b}" for a, b in tiles)), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    svc_opts = "".join(f'<optgroup label="{E(g)}">' + "".join(f'<option value="{c}">{E(SERVICES[c][1])}</option>' for c in cs if c in S) + "</optgroup>"
                       for g, cs in GROUPS)
    pref_opts = "".join(f'<option value="{pi}">{PREFS[pi]}</option>' for pi in range(47))
    hero = f"""<div>
  {crumbs(rel, [("お仕事で使う方へ", href(rel, "data/")), ("近くの事業所", None)])}
  <div class="eyebrow" style="margin-top:12px">{E(LATEST_LABEL)}時点</div>
  <h1>近くの事業所を、近い順に</h1>
  <p class="lede">住所や市区町村、いまいる場所から、近い事業所を距離つきで並べます。距離はまっすぐ測ったもので、道のりとは違います。</p>
</div>"""
    body = f"""
<section><h2>場所を決める</h2>
<div class="near-how">
  <form id="nr-addr" class="near-row"><label for="nr-q">住所で</label><input id="nr-q" type="search" placeholder="例：札幌市中央区北1条西2丁目" autocomplete="street-address"><button>この住所から</button></form>
  <div class="near-row"><label for="nr-pref">市区町村で</label><select id="nr-pref"><option value="">都道府県</option>{pref_opts}</select><select id="nr-muni" disabled><option value="">市区町村</option></select></div>
  <div class="near-row"><button id="nr-geo" type="button">いまいる場所から</button><span class="note">位置情報の利用を許可してください。場所はこの端末の中だけで使い、どこにも送りません。</span></div>
</div>
<p class="note" id="nr-where" aria-live="polite"></p></section>
<section><h2>近い事業所</h2>
<div class="controls"><select id="nr-svc" aria-label="サービス"><option value="all">全サービス</option>{svc_opts}</select></div>
<p class="note" id="nr-note">場所を決めると一覧が出ます。</p>
<div class="dir"><ul id="nr-list" class="mv-list"></ul></div>
<button class="more" id="nr-more" hidden>さらに表示</button>
<p class="note">位置は国の公表データにある緯度・経度です。まれに位置がずれている事業所があります。おおよそ半径40km以内の事業所を出しています。</p></section>"""
    page("data/near/", "近くの障害福祉事業所を近い順にさがす（住所・市区町村・現在地から）",
         "住所や市区町村、現在地から、近くの障害福祉サービス事業所を距離の近い順に一覧にします。グループホーム、就労支援、放課後等デイサービスなどサービスで絞り込めます。",
         hero, body, f'<script id="near-data" type="application/json">{blob}</script>\n<script src="{rel}assets/near.js" defer></script>',
         og=og_image("near", "住所・市区町村・いまいる場所から", "近くの事業所を、近い順に", None, "",
                     ["グループホーム、就労支援、放課後等デイサービスなど", "距離つきで一覧にします"]))
    print(f"近くの事業所: {len(offices):,}か所、区画 {len(tiles):,}")


if __name__ == "__main__":
    if OUT.exists():
        shutil.rmtree(OUT)
    build()
