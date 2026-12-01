// 事業所の方へ：処遇改善加算のかんたん診断（/kasan/）
// 加算率と要件は令和8年6月以降のもの。入力はこの端末の中だけで計算し、どこにも送らない（前回の入力だけ localStorage に残す）。
(function () {
  const $ = id => document.getElementById(id);
  if (!$('ks-svc')) return;
  const T = ['Ⅳ', 'Ⅲ', 'Ⅱイ', 'Ⅱロ', 'Ⅰイ', 'Ⅰロ'];
  // [サービス, Ⅰイ, Ⅰロ, Ⅱイ, Ⅱロ, Ⅲ, Ⅳ, 相談支援の単一率]  null = その区分がない
  const S = [
    ['共同生活援助（介護サービス包括型）', 16.3, 16.9, 16.0, 16.6, 14.4, 12.1],
    ['共同生活援助（日中サービス支援型）', 16.3, 16.9, 16.0, 16.6, 14.4, 12.1],
    ['共同生活援助（外部サービス利用型）', 22.7, 23.3, 22.4, 23.0, 20.8, 16.8],
    ['居宅介護', 44.6, 45.6, 43.1, 44.1, 37.6, 30.2],
    ['重度訪問介護', 37.2, 38.2, 35.7, 36.7, 30.2, 24.8],
    ['同行援護', 44.6, 45.6, 43.1, 44.1, 37.6, 30.2],
    ['行動援護', 41.1, 42.1, 39.6, 40.6, 34.1, 27.7],
    ['重度障害者等包括支援', 25.2, 26.2, null, null, 19.1, 16.7],
    ['生活介護', 9.3, 9.7, 9.2, 9.6, 7.9, 6.7],
    ['施設入所支援', 18.6, 19.3, null, null, 16.5, 14.2],
    ['短期入所', 18.6, 19.3, null, null, 16.5, 14.2],
    ['療養介護', 16.4, 17.1, 16.2, 16.9, 14.3, 12.6],
    ['自立訓練（機能訓練）', 16.4, 17.1, 16.0, 16.7, 12.4, 10.6],
    ['自立訓練（生活訓練）', 16.4, 17.1, 16.0, 16.7, 12.4, 10.6],
    ['就労選択支援', 11.5, 11.9, 11.3, 11.7, 9.8, 8.1],
    ['就労移行支援', 11.5, 11.9, 11.3, 11.7, 9.8, 8.1],
    ['就労継続支援A型', 10.8, 11.2, 10.6, 11.0, 9.1, 7.5],
    ['就労継続支援B型', 10.5, 10.9, 10.3, 10.7, 8.8, 7.4],
    ['就労定着支援', 11.5, 11.9, null, null, 9.8, 8.1],
    ['自立生活援助', 11.5, 11.9, 11.3, 11.7, 9.8, 8.1],
    ['児童発達支援', 15.2, 15.8, 14.9, 15.5, 13.9, 11.7],
    ['医療型児童発達支援', 19.7, 20.3, 19.4, 20.0, 18.4, 15.0],
    ['放課後等デイサービス', 15.5, 16.1, 15.2, 15.8, 14.2, 11.9],
    ['居宅訪問型児童発達支援', 15.0, 15.6, null, null, 13.9, 11.7],
    ['保育所等訪問支援', 15.0, 15.6, null, null, 13.9, 11.7],
    ['福祉型障害児入所施設', 30.5, 32.0, 30.1, 31.6, 26.2, 23.5],
    ['医療型障害児入所施設', 28.5, 30.0, 28.1, 29.6, 24.2, 22.1],
    ['計画相談支援・障害児相談支援・地域相談支援', null, null, null, null, null, null, 5.1]
  ];
  const BASE = [
    ['m', '加算Ⅳ相当額の半分以上を、毎月の基本給や手当で配っている', 'ボーナスや一時金だけでは満たしません（月額賃金改善）'],
    ['cp1', '役職ごとの仕事内容・任用の条件と、給料の決まりを書面にして全職員に知らせている', 'キャリアパス要件Ⅰ'],
    ['cp2', '研修の計画を立て、研修の機会（受講費や勤務調整の支援など）を設けて全職員に知らせている', 'キャリアパス要件Ⅱ'],
    ['cp3', '勤続年数・資格・人事評価のいずれかで昇給する仕組みを書面にして全職員に知らせている', 'キャリアパス要件Ⅲ'],
    ['cp4', '経験・技能のある職員のうち1人以上が、改善後に年収460万円以上になっている', 'キャリアパス要件Ⅳ。小規模などやむを得ない事情があれば例外の扱いがあります'],
    ['cp5', '福祉専門職員配置等加算など、経験者・有資格者の配置に関する加算を算定している', 'キャリアパス要件Ⅴ（配置等要件）'],
    ['vis', '職場環境等の取り組み内容を、情報公表システムやホームページで具体的に公表している', '見える化（加算Ⅰ・Ⅱで必要）'],
    ['m2', '加算Ⅱロ相当額の半分以上を、毎月の給料で配っている', 'Ⅰロ・Ⅱロの特例要件のひとつ'],
    ['ren', '社会福祉連携推進法人に所属している', 'Ⅰロ・Ⅱロの特例要件のひとつ（生産性向上5つ以上の代わりになります）']
  ];
  const ENV = [
    ['入職促進', [['①', '経営理念・支援方針・人材育成方針と、その実現の仕組みを明確にしている'], ['②', '他の事業者と共同で採用・人事ローテーション・研修の制度をつくっている'], ['③', '他業種からの転職者・主婦層・中高年など、幅広く採用する仕組みがある（実績でも可）'], ['④', '職業体験の受け入れや地域行事への参加・主催をしている']]],
    ['資質向上・キャリアアップ', [['⑤', '働きながらの資格取得や専門研修の受講を支援している'], ['⑥', '研修受講やキャリア段位と人事考課を連動させている'], ['⑦', 'エルダー・メンター制度などがある'], ['⑧', '上司などとのキャリア面談など、定期的な相談の機会がある']]],
    ['両立支援・多様な働き方', [['⑨', '育児・介護と両立できる休業制度の充実や、事業所内託児の整備をしている'], ['⑩', '勤務シフトの工夫、短時間正規職員制度、非正規から正規への転換制度がある'], ['⑪', '有給休暇の取得目標を決め、取得状況を定期的に確認して声かけしている'], ['⑫', '情報共有や複数担当制で業務の偏りをなくし、有給を取りやすくしている'], ['⑬', '障害のある職員も働きやすい環境やシフトの配慮をしている']]],
    ['心身の健康管理', [['⑭', '業務・福利厚生・メンタルヘルスなどの相談窓口がある'], ['⑮', '短時間勤務者も受けられる健康診断・ストレスチェック、休憩室がある'], ['⑯', '介護技術の習得支援、リフトなどの活用、腰痛対策の研修をしている'], ['⑰', '事故・トラブル対応のマニュアルなど体制を整えている']]],
    ['生産性向上のための業務改善', [['⑱', '現場の課題の見える化（課題の洗い出し・整理、業務時間の調査など）をしている'], ['⑲', '5S活動などで職場環境を整えている'], ['⑳', '業務手順書の作成や記録・報告様式の工夫で、情報共有と負担軽減をしている'], ['㉑', '転記のいらない業務支援ソフトや、タブレットなどの情報端末を導入している'], ['㉒', 'インカム・ビジネスチャット・見守り機器などのICT機器を導入している'], ['㉓', '役割分担を明確にし、食事準備や清掃などの間接業務を分けて支援に集中できるようにしている'], ['㉔', '委員会・指針の共同設置、共同購入、システムの共通化など他事業所と協働している']]],
    ['やりがい・働きがいの醸成', [['㉕', 'ミーティングなどで職場の意思疎通を図り、職員の気づきを改善に生かしている'], ['㉖', '地域の子どもや住民との交流など、地域とのつながりを進めている'], ['㉗', '利用者本位の支援方針や法人理念を定期的に学ぶ機会がある'], ['㉘', '支援の好事例や、利用者・家族からの感謝を共有する機会がある']]]
  ];
  const PROD = 4;   // ENV のうち「生産性向上」の位置
  const KEY = 'jimofuku-kasan';
  const fmt = n => Math.round(n).toLocaleString('ja-JP');
  const man = n => { const v = n / 10000; return (v >= 100 ? Math.round(v).toLocaleString('ja-JP') : v.toFixed(1)) + '万円'; };
  const rates = s => {
    if (s[7] != null) return [['加算', s[7]]];
    const m = { 'Ⅰイ': s[1], 'Ⅰロ': s[2], 'Ⅱイ': s[3], 'Ⅱロ': s[4], 'Ⅲ': s[5], 'Ⅳ': s[6] };
    return T.filter(t => m[t] != null).map(t => [t, m[t]]);
  };
  const lbl = t => t === '加算' || t === '未取得' ? t : '加算' + t;
  const num = id => Number(String($(id).value).replace(/[^\d]/g, '')) || 0;

  $('ks-svc').innerHTML = S.map((s, i) => `<option value="${i}">${s[0]}</option>`).join('');
  $('ks-base').innerHTML = BASE.map(([k, t, h]) => `<label class="ks-chk"><input type="checkbox" data-k="${k}"><span>${t}<small>${h}</small></span></label>`).join('');
  $('ks-envs').innerHTML = ENV.map(([g, items], gi) => `<div class="ks-slip"><h3><span>職場環境等：${g}</span><span class="ks-cnt" id="ks-c${gi}"></span></h3>${items.map(([n, t]) => `<label class="ks-chk"><input type="checkbox" data-k="${n}"><span><b class="ks-no">${n}</b>${t}</span></label>`).join('')}</div>`).join('');

  const DEF = { svc: '0', amt: '7000000', cur: 'Ⅲ', ppl: '20', ck: [] };
  let st = { ...DEF };
  try { const v = JSON.parse(localStorage.getItem(KEY) || 'null'); if (v) st = { ...st, ...v }; } catch (e) { /* 保存できないときは毎回はじめから */ }

  function fillCur(keep) {
    const r = rates(S[+$('ks-svc').value]);
    const opts = ['未取得', ...r.map(x => x[0])];
    $('ks-cur').innerHTML = opts.map(v => `<option value="${v}">${v === '加算' ? '取得している' : lbl(v)}</option>`).join('');
    $('ks-cur').value = opts.includes(keep) ? keep : opts[Math.min(1, opts.length - 1)];
  }
  const checked = () => { const o = {}; document.querySelectorAll('#ks-check input[type=checkbox]').forEach(c => { o[c.dataset.k] = c.checked; }); return o; };

  function judge(o) {
    const cnt = ENV.map(([, items]) => items.filter(([n]) => o[n]).length);
    const total = cnt.reduce((a, b) => a + b, 0);
    const envMiss = hi => {
      const out = [];
      ENV.forEach(([g], i) => { const need = i === PROD ? (hi ? 3 : 2) : (hi ? 2 : 1); if (cnt[i] < need) out.push(`職場環境等「${g}」をあと${need - cnt[i]}つ`); });
      if (hi && !o['⑱']) out.push('職場環境等の⑱（現場の課題の見える化）が必須');
      const tn = hi ? 14 : 8;
      if (total < tn) out.push(`職場環境等を全体であと${tn - total}つ（合計${tn}以上）`);
      return out;
    };
    const need = {};
    const cp3 = !o.cp3 && '昇給の仕組みを書面にして周知（キャリアパス要件Ⅲ）';
    need['Ⅳ'] = [!o.m && '毎月の給料で加算Ⅳ相当額の半分以上を配る', !o.cp1 && '役職・任用の条件と給料の決まりを書面にして周知（キャリアパス要件Ⅰ）', !o.cp2 && '研修の計画と機会を設けて周知（キャリアパス要件Ⅱ）', ...envMiss(false)].filter(Boolean);
    need['Ⅲ'] = [...need['Ⅳ'], cp3].filter(Boolean);
    need['Ⅱイ'] = [...need['Ⅳ'].filter(x => !x.startsWith('職場環境等')), cp3, !o.cp4 && '経験・技能のある職員1人以上を年収460万円以上に（キャリアパス要件Ⅳ）', ...envMiss(true), !o.vis && '取り組み内容をホームページ等で公表（見える化）'].filter(Boolean);
    need['Ⅰイ'] = [...need['Ⅱイ'], !o.cp5 && '福祉専門職員配置等加算などを算定（キャリアパス要件Ⅴ）'].filter(Boolean);
    const pc = ['⑱', '⑲', '⑳', '㉑', '㉒', '㉓', '㉔'].filter(n => o[n]).length;
    const spA = !!(pc >= 5 && o['⑱'] && o['㉑']);
    const spMiss = [];
    if (!spA && !o.ren) {
      const m = [];
      if (pc < 5) m.push(`あと${5 - pc}つ`);
      if (!o['⑱']) m.push('⑱');
      if (!o['㉑']) m.push('㉑');
      spMiss.push(`特例要件：生産性向上の取り組みを5つ以上（⑱と㉑は必須／不足：${m.join('・')}）、または社会福祉連携推進法人に所属`);
    }
    if (!o.m2) spMiss.push('特例要件：加算Ⅱロ相当額の半分以上を毎月の給料で配る');
    need['Ⅱロ'] = [...need['Ⅱイ'], ...spMiss];
    need['Ⅰロ'] = [...need['Ⅰイ'], ...spMiss];
    const sodan = need['Ⅳ'].filter(x => !x.startsWith('毎月'));
    return { cnt, need, spCore: spA || !!o.ren, sodanOK: sodan.length === 0 || spA || !!o.ren, sodan };
  }

  let achieved = '未取得';
  function draw() {
    const s = S[+$('ks-svc').value], r = rates(s), amt = num('ks-amt'), ppl = num('ks-ppl'), cur = $('ks-cur').value;
    const rateOf = t => { const f = r.find(x => x[0] === t); return f ? f[1] : 0; };
    const cr = cur === '未取得' ? 0 : rateOf(cur), top = r[r.length - 1];
    const m = amt * cr / 100, y = m * 12;
    $('ks-rk').textContent = cur === '未取得' ? '今の加算額（年間）：未取得' : `今の区分（${lbl(cur)}・${cr}%）での加算額（年間）`;
    $('ks-ry').innerHTML = `${fmt(y)}<small>円</small>`;
    $('ks-rm').textContent = fmt(m) + '円';
    $('ks-rp').textContent = ppl ? fmt(m / ppl) + '円' : '—';
    const ty = amt * top[1] / 100 * 12, d = ty - y;
    $('ks-rg').textContent = d > 0 ? `最上位（${lbl(top[0])}）なら年間 ${man(ty)}。今より年 ${man(d)} 多く、職員の給料に回せます。` : '今いちばん上の区分です。';
    const max = Math.max(...r.map(x => x[1]));
    $('ks-bars').innerHTML = r.map(([t, v]) => `<div class="ks-bar${t === cur ? ' cur' : ''}"><div class="ks-n">${lbl(t)}</div><div class="ks-t"><div class="ks-f" style="width:${(v / max * 100).toFixed(1)}%"></div></div><div class="ks-v">${man(amt * v / 100 * 12)}<span>${v}%</span></div></div>`).join('');

    const o = checked(), j = judge(o);
    ENV.forEach((e, i) => { const lo = i === PROD ? 2 : 1, hi = i === PROD ? 3 : 2, c = j.cnt[i], el = $('ks-c' + i); el.textContent = `${c}つ（Ⅲ・Ⅳは${lo}、Ⅰ・Ⅱは${hi}以上）`; el.className = 'ks-cnt' + (c >= hi ? ' ok' : ''); });
    let html = '';
    achieved = '未取得';
    if (r[0][0] === '加算') {
      achieved = j.sodanOK ? '加算' : '未取得';
      html = `<div class="ks-k">判定</div><div class="ks-lv">${j.sodanOK ? '加算を取得できます' : 'まだ要件を満たしていません'}</div>`;
      html += `<h4>加算（${r[0][1]}%）<span>年 ${man(amt * r[0][1] / 100 * 12)}</span></h4><ul>${j.sodanOK ? '<li class="ok">要件を満たしています</li>' : j.sodan.map(x => `<li>${x}</li>`).join('') + '<li>または、特例要件（生産性向上5つ以上で⑱㉑必須、か社会福祉連携推進法人に所属）</li>'}</ul>`;
    } else {
      const avail = r.map(x => x[0]);
      for (const t of avail) if (j.need[t] && j.need[t].length === 0 && (achieved === '未取得' || rateOf(t) > rateOf(achieved))) achieved = t;
      html = `<div class="ks-k">今の内容で満たしている区分</div><div class="ks-lv">${achieved === '未取得' ? 'まだ要件を満たしていません' : lbl(achieved)}</div>`;
      const base = achieved === '未取得' ? 0 : rateOf(achieved);
      const ups = avail.filter(t => rateOf(t) > base);
      // 次の区分は足りないことを全部、その先の区分は「上に加えて」増えることだけを出す
      const shown = new Set();
      html += ups.length ? ups.map((t, i) => {
        const add = j.need[t].filter(x => !shown.has(x));
        add.forEach(x => shown.add(x));
        const list = add.length ? add.map(x => `<li>${x}</li>`).join('') : '<li class="ok">上と同じ準備で届きます</li>';
        return `<h4>${lbl(t)}まで<span>年 ＋${man(amt * (rateOf(t) - base) / 100 * 12)}</span></h4>${i ? '<p class="ks-more">上に加えて</p>' : ''}<ul>${list}</ul>`;
      }).join('') : '<ul><li class="ok">いちばん上の区分の要件を満たしています</li></ul>';
      if (j.spCore && !['Ⅱロ', 'Ⅰロ'].includes(achieved) && avail.includes('Ⅱロ')) html += '<p class="ks-tip">生産性向上の特例要件を満たしています。令和8年度は、キャリアパス要件Ⅰ〜Ⅳと職場環境等要件を年度内に整備する誓約で、加算Ⅱロを届け出る道もあります（年度内の整備が必要です）。</p>';
    }
    html += '<button class="sv-btn ks-apply" id="ks-apply" type="button">判定結果を「今の区分」に反映</button>';
    $('ks-verdict').innerHTML = html;
    $('ks-apply').addEventListener('click', () => { $('ks-cur').value = achieved; draw(); $('ks-top').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }); });

    // お問い合わせへ：サービスと判定だけを渡す（金額や印の内容は渡さない）
    const q = new URLSearchParams({ k: 'kasan', s: s[0], a: achieved === '加算' ? '取得できる' : lbl(achieved) });
    $('ks-ask').href = $('ks-ask').dataset.base + '?' + q.toString();
    try { localStorage.setItem(KEY, JSON.stringify({ svc: $('ks-svc').value, amt: $('ks-amt').value, cur: $('ks-cur').value, ppl: $('ks-ppl').value, ck: Object.keys(o).filter(k => o[k]) })); } catch (e) { /* 保存できなくても動く */ }
  }

  function load(v) {
    $('ks-svc').value = v.svc;
    if ($('ks-svc').selectedIndex < 0) $('ks-svc').value = '0';
    fillCur(v.cur);
    $('ks-amt').value = (Number(String(v.amt).replace(/[^\d]/g, '')) || 0).toLocaleString('ja-JP');
    $('ks-ppl').value = String(v.ppl).replace(/[^\d]/g, '');
    const ck = new Set(v.ck || []);
    document.querySelectorAll('#ks-check input[type=checkbox]').forEach(c => { c.checked = ck.has(c.dataset.k); });
    draw();
  }
  $('ks-svc').addEventListener('change', () => { fillCur($('ks-cur').value); draw(); });
  $('ks-cur').addEventListener('change', draw);
  $('ks-ppl').addEventListener('input', draw);
  $('ks-amt').addEventListener('input', draw);
  $('ks-amt').addEventListener('blur', () => { const n = num('ks-amt'); $('ks-amt').value = n ? n.toLocaleString('ja-JP') : ''; });
  $('ks-check').addEventListener('change', e => { if (e.target.matches('input[type=checkbox]')) draw(); });
  $('ks-reset').addEventListener('click', () => load({ ...DEF, ck: Object.entries(checked()).filter(([, v]) => v).map(([k]) => k) }));
  $('ks-clear').addEventListener('click', () => { document.querySelectorAll('#ks-check input[type=checkbox]').forEach(c => { c.checked = false; }); draw(); });
  load(st);
})();
