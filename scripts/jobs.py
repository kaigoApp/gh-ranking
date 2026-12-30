"""障害福祉の求人（/kyujin/）。事業所の方が自分で求人を送り、運営者が確かめてから載せる。

しくみは空き情報（site/aki/）と同じで、エックスサーバーの PHP で動く（site/kyujin/）。
  1. 事業所ページの「この事業所の求人を載せる（無料）」→ 登録フォーム（/kyujin/touroku/?f=事業所番号）
  2. 送ると確認待ちとして保存し、運営者にメール（send.php）
  3. 運営者がメールのリンクで「公開する」（ok.php）→ 一覧（/kyujin/）と求人ページ（/kyujin/j/?id=）にすぐ出る
  4. 掲載期間（30・60・90日）が過ぎると自動で出なくなる。事業所は届いたメールのリンクでいつでも取り下げられる

ここ（ビルド）で作るもの：
- 一覧と求人ページの見た目の型（_list.tpl・j/_job.tpl）。ヘッダー・フッターをほかのページとそろえるため、page() で作って名前を変える。
  中身は PHP が公開中の求人からその場で入れる。
- 登録フォーム（/kyujin/touroku/）と受付のページ（/kyujin/touroku/thanks/）
- site/kyujin/ の PHP を public/kyujin/ にコピー

ジモふくは応募を受け付けない（求職者の情報を集めない）。応募は事業所へ直接してもらう。
集めると職業安定法の「特定募集情報等提供事業」になり、届出が要るため。
"""

import html
import pathlib
import shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "public"
SRC = ROOT / "site" / "kyujin"
E = html.escape

KYUJIN = "kyujin/"
TOUROKU = KYUJIN + "touroku/"
TOUROKU_LINK = "この事業所の求人を載せる（無料）"

# common.php と同じにする
EMPLOYMENT = ["正社員", "契約社員", "パート・アルバイト"]
PAY_UNIT = ["時給", "日給", "月給"]
INSURANCE = ["雇用保険", "健康保険", "厚生年金", "労災保険"]
SMOKING = ["屋内禁煙", "敷地内禁煙", "喫煙室あり（屋内）", "その他"]
TERMS = [30, 60, 90]

TPL = ("%%TITLE%%", "%%DESC%%", "%%HERO%%", "%%BODY%%")


def fac_link(rel: str, no: str) -> str:
    """事業所ページに置く、求人の登録フォームへのリンク。"""
    return (f'<p class="note fix-link"><a href="{rel}{TOUROKU}?f={E(no)}" rel="nofollow">{TOUROKU_LINK}</a>　'
            '事業所の方へ。求人を無料で載せられます（会員登録なし）。</p>')


def _template(page, path: str, name: str) -> None:
    """page() で見た目の型を作り、PHP が読む名前（name）に変える。noindex で作るので sitemap には入らない（一覧は PHP が noindex を外す）。"""
    page(path, *TPL, noindex=True)
    (OUT / path / "index.html").replace(OUT / path / name)


def _lbl(text: str, inner: str, req: bool = True, cls: str = "", note: str = "") -> str:
    tag = '<span class="req">必須</span>' if req else '<span class="opt">任意</span>'
    note_html = f'<small class="note">{note}</small>' if note else ""
    return f'<label{f" class={chr(34)}{cls}{chr(34)}" if cls else ""}><span>{text}{tag}</span>{inner}{note_html}</label>'


def _inp(name: str, maxlen: int, req: bool = True, ph: str = "", extra: str = "") -> str:
    return (f'<input name="{name}" maxlength="{maxlen}"{" required" if req else ""}'
            f'{f" placeholder={chr(34)}{E(ph)}{chr(34)}" if ph else ""}{extra}>')


def _ta(name: str, maxlen: int, req: bool = True, ph: str = "", rows: int = 4) -> str:
    return (f'<textarea name="{name}" maxlength="{maxlen}" rows="{rows}"{" required" if req else ""}'
            f'{f" placeholder={chr(34)}{E(ph)}{chr(34)}" if ph else ""}></textarea>')


def _radios(name: str, values, checked=None) -> str:
    return "".join(f'<label class="aki-opt"><input type="radio" name="{name}" value="{E(str(v))}" required'
                   f'{" checked" if v == checked else ""}> {E(str(v))}{"日" if isinstance(v, int) else ""}</label>' for v in values)


def build_form(page, crumbs, site_name: str) -> None:
    rel = "../../"
    hero = f"""<div>
  {crumbs(rel, [("障害福祉の求人", rel + KYUJIN), ("求人を載せる", None)])}
  <div class="eyebrow" style="margin-top:12px">障害福祉の事業所の方へ（無料）</div>
  <h1>障害福祉の求人を、無料で載せませんか</h1>
  <p class="lede">{site_name}の求人ページに、事業所の求人を載せられます。Google の求人検索にも出やすい形で載せます。費用も、会員登録もいりません。</p>
</div>"""
    ins = "".join(f'<label class="aki-opt"><input type="checkbox" name="insurance[]" value="{E(x)}"> {E(x)}</label>' for x in INSURANCE)
    body = f"""
<div id="job-land">
<section><h2>載せるまでの流れ</h2><ol class="aki-steps">
  <li><b>事業所ページを開く</b><span>{site_name}で自分の事業所をさがし、事業所ページの「{TOUROKU_LINK}」を押します。</span></li>
  <li><b>求人の内容を入れて送る</b><span>仕事内容・給与・勤務時間など、法律で示すことになっている条件を入れます。10分ほどです。</span></li>
  <li><b>{site_name}が確かめて載せる</b><span>なりすましを防ぐため、公表されている事業所の電話番号へ確認のお電話をしてから載せます。載せたら、お知らせのメールをお送りします。</span></li>
</ol></section>
<section class="aki-find"><h2>事業所番号から始める</h2>
<form class="aki-find-form" id="job-find"><label><span>事業所番号（10けた）</span><input name="f" inputmode="numeric" maxlength="20" placeholder="例：1420202093" required></label>
<button class="btn" type="submit">この番号で始める</button></form>
<p class="note">事業所番号がわからないときは、<a href="{rel}#search">事業所をさがす</a>から自分の事業所のページを開き、「{TOUROKU_LINK}」を押してください。</p>
<p class="note" id="job-find-msg" aria-live="polite"></p></section>
<section><h2>よくあるご質問</h2><div class="faq">
  <details><summary>本当に無料ですか？</summary><p>はい、無料です。会員登録やログインもいりません。</p></details>
  <details><summary>応募はどこに届きますか？</summary><p>求人ページに出す電話番号かメールアドレスへ、求職者から直接届きます。{site_name}は応募の受け付けや取り次ぎはしません。</p></details>
  <details><summary>どれくらいの期間載りますか？</summary><p>30日・60日・90日から選べます。過ぎると自動で外れます。続けて載せるときは、もう一度送ってください。</p></details>
  <details><summary>募集が終わったら？</summary><p>載せたときのメールにある「取り下げる」のリンクから、すぐに外せます。</p></details>
  <details><summary>載せられないものはありますか？</summary><p>年齢や性別で応募をしぼる書き方（法律で原則として禁じられています）、URL、事実とちがう内容は載せられません。</p></details>
</div></section>
</div>
<section id="job-form-sec" hidden><h2>求人の内容を入れてください</h2>
<p class="kit-name">事業所：<b id="job-name"></b>（事業所番号 <span id="job-no"></span>）</p>
<form class="form" method="post" action="../send.php" id="job-form">
  <input type="hidden" name="f" value="">
  {_lbl("職種", _inp("title", 40, ph="例：グループホームの世話人（日勤）"), cls="wide")}
  <fieldset class="wide aki-fs"><legend>雇用形態<span class="req">必須</span></legend>{_radios("employment", EMPLOYMENT)}</fieldset>
  {_lbl("仕事内容", _ta("work", 1000, ph="例：入居者さん（知的障害のある方・男性5名）の食事づくり、掃除、通院の付き添いなど。", rows=6), cls="wide")}
  {_lbl("業務内容の変更の範囲", _inp("work_change", 100, ph="例：変更なし／法人の定める業務"), cls="wide", note="法律で示すことになっている項目です。")}
  <fieldset class="wide aki-fs"><legend>給与<span class="req">必須</span></legend>{_radios("pay_unit", PAY_UNIT)}
    <div class="form-row"><label><span>金額（下限・円）</span><input name="pay_min" type="number" min="1" max="99999999" required inputmode="numeric"></label>
    <label><span>上限（円・あれば）<span class="opt">任意</span></span><input name="pay_max" type="number" min="0" max="99999999" inputmode="numeric"></label></div></fieldset>
  {_lbl("給与の補足", _ta("pay_note", 300, False, "例：処遇改善手当・夜勤手当を含む。交通費は月2万円まで。", rows=3), False, "wide")}
  {_lbl("郵便番号", _inp("zip", 8, False, "例：222-0033", ' inputmode="numeric" autocomplete="postal-code"'), False)}
  {_lbl("勤務地の住所", _inp("addr", 120, ph="例：神奈川県横浜市港北区…"))}
  {_lbl("就業場所の変更の範囲", _inp("place_change", 100, ph="例：変更なし／法人の事業所"), cls="wide", note="法律で示すことになっている項目です。")}
  {_lbl("勤務時間", _ta("hours", 300, ph="例：9:00〜18:00（シフト制）", rows=3))}
  {_lbl("休憩", _inp("break", 100, ph="例：60分"))}
  {_lbl("時間外労働", _inp("overtime", 100, ph="例：なし／月平均5時間"))}
  {_lbl("休日", _ta("holidays", 200, ph="例：シフト制・月9日以上", rows=3))}
  {_lbl("契約期間", _inp("contract", 100, ph="例：期間の定めなし／1年（更新あり）"))}
  {_lbl("契約更新の上限", _inp("renew_limit", 100, False, "例：なし／通算5年まで"), False, note="期間の定めがあるときに入れてください。")}
  {_lbl("試用期間", _inp("trial", 100, ph="例：なし／3か月（条件は同じ）"))}
  <fieldset class="wide aki-fs"><legend>社会保険（あてはまるものすべて）</legend>{ins}</fieldset>
  {_lbl("社会保険の補足", _inp("insurance_note", 100, False, "例：週の労働時間により加入"), False, "wide")}
  <fieldset class="wide aki-fs"><legend>受動喫煙対策<span class="req">必須</span></legend>{_radios("smoking", SMOKING)}
    <label class="wide" id="smoking-note" hidden><span>その他の内容</span><input name="smoking_note" maxlength="60"></label></fieldset>
  {_lbl("資格・経験", _ta("skills", 300, False, "例：資格・経験なしでも大丈夫です。", rows=3), False, "wide")}
  <fieldset class="wide aki-fs aki-who"><legend>応募の受け付け先（求人ページに載せます。電話かメールのどちらかは必須）</legend>
    {_lbl("電話番号", _inp("tel", 30, False, extra=' inputmode="tel"'), False)}
    {_lbl("電話の受付時間", _inp("tel_hours", 60, False, "例：平日9:00〜17:00"), False)}
    {_lbl("メールアドレス", _inp("mail", 254, False, extra=' type="email" inputmode="email"'), False)}
    {_lbl("担当", _inp("contact_person", 40, False, "例：採用担当 山田"), False)}
  </fieldset>
  <fieldset class="wide aki-fs"><legend>掲載期間<span class="req">必須</span></legend>{_radios("term", TERMS, 60)}</fieldset>
  <fieldset class="wide aki-fs aki-who"><legend>送る方について（サイトには載せません）</legend>
    <label><span>担当者のお名前<span class="req">必須</span></span><input name="person" maxlength="60" required autocomplete="name"></label>
    <label><span>確認の連絡先（電話番号）<span class="req">必須</span></span><input name="contact" maxlength="100" required inputmode="tel" autocomplete="tel"></label>
    <label class="wide"><span>メールアドレス<span class="req">必須</span></span><input name="email" type="email" maxlength="254" required autocomplete="email" inputmode="email"><small class="note">載せたときのお知らせと、取り下げ用のリンクをお送りします。</small></label>
  </fieldset>
  <label class="wide aki-agree"><input type="checkbox" name="agree" value="1" required> この事業所の職員（または運営法人の者）として送ります</label>
  <label class="wide aki-agree"><input type="checkbox" name="agree2" value="1" required> 募集が終わったら取り下げます（内容を最新に保ちます）</label>
  <div class="hp" aria-hidden="true"><label>空けておいてください<input name="website" tabindex="-1" autocomplete="off"></label></div>
  <input type="hidden" name="e" value="0">
  <p class="note">送った内容は、{site_name}の運営者が確かめてから載せます（数日かかることがあります）。年齢や性別で応募をしぼる書き方や URL は載せられません。{site_name}は応募の受け付け・取り次ぎはしません。</p>
  <button class="btn" type="submit">送る</button>
  <noscript><p class="callout">送るには、ブラウザの JavaScript を有効にしてください。</p></noscript>
</form></section>"""
    script = """<script>
(function () {
  var $ = function (id) { return document.getElementById(id); };
  $("job-find").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var v = this.elements.f.value.normalize("NFKC").replace(/\\s/g, "");
    if (!/^[0-9A-Za-z]{1,20}$/.test(v)) { $("job-find-msg").textContent = "事業所番号は数字で入れてください。"; return; }
    location.search = "?f=" + encodeURIComponent(v);
  });
  var no = new URLSearchParams(location.search).get("f") || "";
  if (!/^[0-9A-Za-z]{1,20}$/.test(no)) return;
  var f = $("job-form"), t0 = Date.now();
  f.elements.f.value = no;
  $("job-no").textContent = no;
  var sn = $("smoking-note");
  [].forEach.call(f.elements.smoking, function (r) { r.addEventListener("change", function () {
    sn.hidden = f.elements.smoking.value !== "その他"; f.elements.smoking_note.required = !sn.hidden; }); });
  f.addEventListener("submit", function (ev) {
    if (!f.elements.tel.value.trim() && !f.elements.mail.value.trim()) {
      ev.preventDefault(); alert("応募の受け付け先（電話番号かメールアドレス）を入れてください。"); return;
    }
    f.elements.e.value = Date.now() - t0;
    f.querySelector("button[type=submit]").disabled = true;
  });
  window.addEventListener("pageshow", function () { f.querySelector("button[type=submit]").disabled = false; });
  // 事業所ページから名前と住所を読む（住所は勤務地に入れておく）
  fetch("../../f/" + no + "/", { cache: "no-cache" }).then(function (r) { return r.ok ? r.text() : ""; }).then(function (t) {
    var m = t.match(/<script type="application\\/json" id="fav-data">([\\s\\S]*?)<\\/script>/);
    if (!m) { $("job-find-msg").textContent = "事業所番号 " + no + " の事業所が見つかりませんでした。番号を確かめてください。"; return; }
    var d = JSON.parse(m[1]);
    $("job-name").textContent = d.name;
    if (d.addr && !f.elements.addr.value) f.elements.addr.value = d.addr;
    $("job-land").hidden = true;
    $("job-form-sec").hidden = false;
  }).catch(function () { $("job-find-msg").textContent = "読みこめませんでした。時間をおいてお試しください。"; });
})();
</script>"""
    page(TOUROKU, "障害福祉の求人を載せる（無料）",
         f"障害福祉の事業所の求人を、{site_name}の求人ページに無料で載せられます。会員登録なし。Google の求人検索にも出やすい形で載せます。",
         hero, body, script)

    rel = "../../../"
    hero = f"""<div>
  {crumbs(rel, [("障害福祉の求人", rel + KYUJIN), ("求人を載せる", rel + TOUROKU), ("受け付けました", None)])}
  <h1>受け付けました</h1>
</div>"""
    body = f"""<section class="form-done"><p>求人をお送りいただき、ありがとうございます。{site_name}の運営者が内容を確かめてから、求人ページに載せます。数日かかることがありますので、お待ちください。</p>
<p>なりすましを防ぐため、公表されている事業所の電話番号へ、確認のお電話をします。</p>
<p>載せたら、入力されたメールアドレスにお知らせします。そのメールに、募集が終わったときの取り下げ用のリンクがあります。</p>
<p><a href="{rel}">トップページへもどる</a></p></section>"""
    page(TOUROKU + "thanks/", "受け付けました", "求人を受け付けました。", hero, body, noindex=True)


def build(page, crumbs, pages: list, site_name: str) -> None:
    _template(page, KYUJIN, "_list.tpl")
    _template(page, KYUJIN + "j/", "_job.tpl")
    pages.append(KYUJIN)   # 一覧は PHP だが、sitemap に入れる（求人ページは /kyujin/sitemap.php）
    build_form(page, crumbs, site_name)
    for p in sorted(SRC.rglob("*.php")):
        dest = OUT / KYUJIN / p.relative_to(SRC)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(p, dest)
