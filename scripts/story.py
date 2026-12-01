"""市区町村ページと事業所ページに入れる「データから読めること」の文章を作る。

公表データの数字（件数・推移・人口あたり・定員・掲載時期など）を読み解いて、
ページごとに中身の違う短い文章にする。数字の表だけのページより、
探している人が「この地域・この事業所はどういうところか」をつかみやすくするため。
"""
import html
import statistics

E = html.escape


def _cmp(a, b, tol=0.1):
    """a が b と比べて多いか少ないか（差が tol 未満なら同じくらい）。"""
    if not b:
        return None
    r = a / b
    if r >= 1 + tol:
        return "多い"
    if r <= 1 - tol:
        return "少ない"
    return "同じくらい"


def _pct(cur, base):
    return (cur - base) / base * 100 if base else None


def _signed(n):
    return f"{n:+,}" if n else "±0"


def muni_story(*, mname, pref, mk, siblings, codes, S, latest, prev, year_ago, latest_label,
               muni_total, pref_total, mpop, ppop, fresh_n, services, gh, label):
    """市区町村ページの「○○市の障害福祉のいま」の段落（HTMLの <p> の並び）を返す。"""
    pi = mk[0]
    cur = muni_total[latest][mk]
    if not cur:
        return ""
    ps = []
    rank = sorted(siblings, key=lambda m: -muni_total[latest][m]).index(mk) + 1
    s = f"{mname}には、{latest_label}時点で障害福祉サービスの事業所が延べ{cur:,}か所あります。"
    if len(siblings) > 1:
        s += f"{pref}の{len(siblings)}市区町村の中で、多いほうから{rank}番目です。"
    if mpop and ppop and pref_total[latest].get(pi):
        a, b = cur / mpop * 10000, pref_total[latest][pi] / ppop * 10000
        w = _cmp(a, b)
        s += (f"人口1万人あたりでは{a:.1f}か所で、{pref}全体の{b:.1f}か所と"
              + ("同じくらいの水準です。" if w == "同じくらい" else f"比べて{w}水準です。"))
    ps.append(s)

    # 1年の動き（1年前の時点のデータがあるサービスだけでくらべる）
    yc = [c for c in codes if year_ago in S[c]]
    if yc and year_ago != latest:
        now_m = sum(S[c][latest]["muni"].get(mk, 0) for c in yc)
        old_m = sum(S[c][year_ago]["muni"].get(mk, 0) for c in yc)
        now_p = sum(S[c][latest]["pref"].get(pi, 0) for c in yc)
        old_p = sum(S[c][year_ago]["pref"].get(pi, 0) for c in yc)
        gm, gp = _pct(now_m, old_m), _pct(now_p, old_p)
        if gm is not None and gp is not None:
            d = now_m - old_m
            if d > 0:
                s = f"この1年（{label(year_ago)}から）で{d:,}か所増え（{gm:+.1f}%）、"
                if abs(gm - gp) <= 0.5:
                    s += f"{pref}全体（{gp:+.1f}%）とほぼ同じペースです。"
                else:
                    s += f"{pref}全体の伸び（{gp:+.1f}%）を{'上回って' if gm > gp else '下回って'}います。"
            elif d < 0:
                s = f"この1年（{label(year_ago)}から）で{-d:,}か所減りました（{gm:+.1f}%）。{pref}全体では{gp:+.1f}%です。"
            else:
                s = f"この1年（{label(year_ago)}から）の事業所数は変わっていません。{pref}全体では{gp:+.1f}%です。"
            ps.append(s)

    # 内訳と、半年でとくに動いたサービス
    cnt = sorted(((S[c][latest]["muni"].get(mk, 0), c) for c in codes), reverse=True)
    top = [(n, c) for n, c in cnt if n][:3]
    if top:
        s = f"いちばん多いのは{services[top[0][1]][1]}（{top[0][0]:,}か所）"
        if len(top) > 1:
            s += "で、" + "、".join(f"{services[c][1]}（{n:,}か所）" for n, c in top[1:]) + "と続きます。"
        else:
            s += "です。"
        moves = sorted(((S[c][latest]["muni"].get(mk, 0) - S[c][prev]["muni"].get(mk, 0), c)
                        for c in codes if prev in S[c]), reverse=True)
        up = [(d, c) for d, c in moves if d > 0][:2]
        down = [(d, c) for d, c in reversed(moves) if d < 0][:1]
        if up:
            s += "この半年でとくに増えたのは" + "・".join(f"{services[c][1]}（{_signed(d)}）" for d, c in up) + "です。"
        if down:
            d, c = down[0]
            s += f"{services[c][1]}は{-d}か所減りました。"
        ps.append(s)

    # グループホーム
    if gh in S:
        ng = S[gh][latest]["muni"].get(mk, 0)
        if ng:
            s = f"グループホームは{ng:,}か所"
            if fresh_n:
                s += (f"で、そのうち{fresh_n}か所はこの1年で新しく公表データに載りました。"
                      "できたばかりのホームは入居者を募集していることが多いので、下の一覧の「新規掲載」の印を手がかりにしてください。")
            else:
                s += "で、この1年で新しく載ったホームはありません。"
            ps.append(s)

    # 県内の多くの市区町村にあるのに、ここには無いサービス
    if len(siblings) >= 4:
        lack = []
        for c in codes:
            if S[c][latest]["muni"].get(mk, 0):
                continue
            have = sum(1 for m in siblings if S[c][latest]["muni"].get(m, 0))
            if have / len(siblings) >= 0.6:
                lack.append((have, c))
        lack.sort(reverse=True)
        if lack:
            names = "・".join(services[c][1] for _, c in lack[:3])
            ps.append(f"一方で、{names}は{mname}に事業所がありません（{pref}内の多くの市区町村にはあります）。"
                      "近くの市区町村の事業所や、相談支援事業所・市区町村の窓口にも相談してみてください。")

    # 運営法人
    corps = {}
    for c in codes:
        for o in S[c][latest]["offices"].values():
            if mk in o["munis"]:
                k = o["corp_key"] or o["corp"]
                corps.setdefault(k, [o["corp"], 0])[1] += 1
    if len(corps) >= 3:
        name, n = max(corps.values(), key=lambda x: x[1])
        if n >= 3:
            ps.append(f"事業所を運営しているのは{len(corps):,}の法人で、もっとも多いのは{name}（{n}か所）です。")
    return "".join(f"<p>{E(p)}</p>" for p in ps)


def fac_story(*, no, name, cs, main, o, mk, pref, short, periods, latest, prev, first_seen,
              same_muni, cap_pool_muni, cap_pool_pref, prev_offices, corp_nos, corp_prefs,
              near3, fresh, services, gh, label):
    """事業所ページの「この事業所について（公表データから）」の段落を返す。

    same_muni: 同じ市区町村・同じサービスの事業所番号（この事業所を含む）
    prev_offices: サービス → 半年前の時点の事業所 dict（無ければ None）
    """
    ps = []
    area = mk[1] if mk else pref

    # 公表データに載った時期と、地域の中での古さ
    fs = first_seen.get(no)
    if fs:
        if fs == periods[0]:
            s = f"{name}は、ジモふくが持っているいちばん古いデータ（{label(periods[0])}）の時点ですでに公表されていました。"
        elif fresh:
            s = (f"{name}は{label(fs)}に、この事業所番号で初めて公表データに載りました"
                 "（新しく開いた事業所のほか、運営が引き継がれた事業所なども含みます）。")
        else:
            y = (int(latest[:4]) * 12 + int(latest[4:]) - int(fs[:4]) * 12 - int(fs[4:])) / 12
            half = round(y * 2) / 2
            yt = f"{int(half)}年半" if half % 1 else f"{int(half)}年"
            s = f"{name}は{label(fs)}から公表データに載っています（約{yt}）。" if y >= 1 else f"{name}は{label(fs)}から公表データに載っています。"
        if mk and len(same_muni) >= 3:
            older = sum(1 for x in same_muni if x != no and first_seen.get(x, latest) < fs)
            same = sum(1 for x in same_muni if x != no and first_seen.get(x) == fs)
            if older == 0 and fs != periods[0]:
                s += f"{area}の{short}{len(same_muni)}か所の中で、もっとも早くから載っている事業所{'の1つ' if same else ''}です。"
            elif fs == periods[0]:
                s += f"{area}の{short}{len(same_muni)}か所のうち、{older + same + 1}か所がこの時点からある事業所です。"
            else:
                s += f"{area}の{short}{len(same_muni)}か所のうち、これより前から載っているのは{older}か所です。"
        ps.append(s)

    # 定員（地域の中央値とくらべる）
    cap = o.get("cap") or ""
    if cap.isdigit():
        n = int(cap)
        pool, where = (cap_pool_muni, area) if len(cap_pool_muni) >= 5 else (cap_pool_pref, pref)
        if len(pool) >= 5:
            med = statistics.median(pool)
            w = _cmp(n, med, 0.15)
            s = f"定員は{n}人で、{where}の{short}の定員の真ん中の値（{med:g}人）と比べて" + (
                "同じくらいの規模です。" if w == "同じくらい" else ("大きめです。" if w == "多い" else "小さめです。"))
            ps.append(s)

    # 半年前からの変化（住居・定員・サービス）
    changes = []
    po = prev_offices.get(main)
    if po:
        if main == gh:
            h0, h1 = len(po["houses"]), len(o["houses"])
            if h1 != h0 and h0 and h1:
                changes.append(f"公表されている住居が{h0}か所から{h1}か所に{'増えました' if h1 > h0 else '減りました'}")
        c0 = po.get("cap") or ""
        if c0.isdigit() and cap.isdigit() and c0 != cap:
            changes.append(f"定員が{c0}人から{cap}人に{'増えました' if int(cap) > int(c0) else '減りました'}")
    added = [c for c in cs if c != main and prev_offices.get(c) is None and first_seen.get(no) != latest]
    if added and any(prev_offices.get(c) for c in cs):
        changes.append("・".join(services[c][1] for c in added) + "が新しく加わりました")
    if changes:
        ps.append(f"半年前（{label(prev)}）とくらべると、" + "。".join(changes) + "。")

    # 運営法人の広がり
    corp = o["corp"]
    if corp_nos >= 2:
        s = f"運営する{corp}は、全国で{corp_nos:,}か所の事業所を公表しています"
        s += f"（{corp_prefs}都道府県）。" if corp_prefs >= 2 else f"（すべて{pref}）。"
        ps.append(s)
    elif corp:
        ps.append(f"運営する{corp}が公表している事業所は、ここ1か所です。")

    # まわり
    if near3 is not None:
        if near3 == 0:
            ps.append(f"半径3km以内に、ほかの{short}はありません。")
        else:
            ps.append(f"半径3km以内には、ほかに{short}が{near3}か所あります。見学や比較の候補は下の「近くの{short}」をご覧ください。")
    return "".join(f"<p>{E(p)}</p>" for p in ps)
