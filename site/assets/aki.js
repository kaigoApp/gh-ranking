// グループホームの空き情報を、事業所ページと一覧のページに出す。
// 中身は aki/list.php（事業所から届き、運営者が確かめて公開したもの）から読む。
//   事業所ページ：<section id="aki-box" data-f="事業所番号"> に、空きの内容を入れる
//   一覧のページ：<li data-no="事業所番号"> に「空きあり」の印をつけ、先頭に並べる
//   トップ：<section id="aki-new"> に、空きありの新しい順の数件と、帯に「新しい空き情報」のお知らせを出す
(function () {
  const me = document.currentScript || document.querySelector('script[src*="assets/aki.js"]');
  const ROOT = me ? new URL('../', me.src) : new URL('/', location.href);
  const OLD_DAYS = 60;   // これより前の更新は「古いかもしれません」と出す
  const box = document.getElementById('aki-box');
  const lis = [...document.querySelectorAll('li[data-no]')];
  const news = document.getElementById('aki-new');
  if (!box && !lis.length && !news) return;
  const NEW_MAX = 6;        // トップに出す数
  const NEW_DAYS = 14;      // この日数以内の更新は「NEW」の印をつけ、帯でお知らせする

  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };
  const days = d => Math.floor((Date.now() - new Date(d + 'T00:00:00+09:00')) / 86400000);
  const roomsText = n => (n >= 11 ? '11室以上' : `${n}室`);
  const jdate = d => { const [y, m, dd] = d.split('-').map(Number); return `${y}年${m}月${dd}日`; };

  function showBox(a) {
    const old = days(a.date) > OLD_DAYS;
    const head = el('div', 'aki-head');
    if (a.status === 'open') {
      head.append(el('b', 'aki-badge', `空きあり　${roomsText(a.rooms)}`));
    } else {
      head.append(el('b', 'aki-badge full', 'いまは空きなし（満室）'));
    }
    head.append(el('span', 'aki-date', `${jdate(a.date)} 事業所から`));
    box.querySelector('.aki-body').prepend(head);
    if (a.status === 'open') {
      const dl = el('dl', 'aki-dl');
      const row = (k, v) => { if (v) dl.append(el('dt', null, k), el('dd', null, v)); };
      row('入居できる方', a.sex);
      row('受け入れる障害', (a.types || []).join('・'));
      row('体験入居', a.trial ? 'できる' : 'できない・相談');
      row('1か月の費用のめやす', a.cost);
      head.after(dl);
      if (a.note) dl.after(el('p', 'aki-note', a.note));
    }
    if (old) box.querySelector('.aki-body').append(el('p', 'aki-old', `${OLD_DAYS}日以上、更新されていません。いまの状況とちがう可能性があります。`));
    box.classList.add(a.status === 'open' ? 'is-open' : 'is-full');
    const cta = document.getElementById('aki-cta');   // 「空き情報を載せませんか」の案内は、載っていれば出さない
    if (cta) cta.hidden = true;
    box.hidden = false;
    if (window.gtag) gtag('event', 'aki_view', { status: a.status });
  }

  function markList(F) {
    const groups = new Map();   // 同じ一覧の中で、空きありを先頭に（元の順は保つ）
    let n = 0;
    for (const li of lis) {
      const a = F[li.dataset.no];
      if (!a || a.status !== 'open') continue;
      const b = li.querySelector(':scope > b');
      if (b) b.append(el('span', 'chip aki', `空きあり ${roomsText(a.rooms)}`));
      li.dataset.aki = '1';
      const ul = li.parentElement;
      if (!groups.has(ul)) groups.set(ul, []);
      groups.get(ul).push(li);
      n++;
    }
    for (const [ul, items] of groups) {
      for (const li of items.reverse()) ul.prepend(li);
    }
    if (!n) return;
    const note = document.getElementById('aki-list-note');
    if (note) {
      note.textContent = `事業所から空き情報が届いているホームが ${n} か所あります（先頭に並べています）。空き状況は変わるので、電話で確かめてください。`;
      note.hidden = false;
    }
    const btn = document.querySelector('[data-only="aki"]');
    if (btn) {
      btn.hidden = false;
      const tools = document.getElementById('sort-tools');
      if (tools) tools.hidden = false;
    }
  }

  function showNew(F) {
    const open = Object.entries(F)
      .filter(([, a]) => a.status === 'open' && a.name && days(a.date) <= OLD_DAYS)
      .sort((x, y) => (y[1].date > x[1].date ? 1 : y[1].date < x[1].date ? -1 : 0));
    if (!open.length) return;
    const ul = news.querySelector('.aki-new-list');
    for (const [no, a] of open.slice(0, NEW_MAX)) {
      const li = el('li');
      const link = el('a');
      link.href = new URL(`f/${encodeURIComponent(no)}/`, ROOT).href;
      const top = el('span', 'aki-new-top');
      top.append(el('b', 'chip aki', `空きあり ${roomsText(a.rooms)}`));
      if (days(a.date) <= NEW_DAYS) top.append(el('span', 'aki-new-tag', 'NEW'));
      top.append(el('span', 'aki-date', `${jdate(a.date)} 更新`));
      link.append(top, el('b', 'aki-new-name', a.name), el('span', 'aki-new-place', a.place));
      const who = [a.sex, (a.types || []).join('・')].filter(Boolean).join('／');
      if (who) link.append(el('span', 'aki-new-who', who));
      li.append(link);
      ul.append(li);
    }
    news.hidden = false;
    const fresh = open.filter(([, a]) => days(a.date) <= NEW_DAYS).length;
    const hero = document.getElementById('aki-hero-new');
    if (hero && fresh) {
      hero.append(el('span', 'aki-new-tag', 'NEW'), el('b', null, `グループホームの新しい空き情報が ${fresh} 件あります`), el('i', null, '↓'));
      hero.lastChild.setAttribute('aria-hidden', 'true');
      hero.hidden = false;
    }
  }

  fetch(new URL('aki/list.php', ROOT), { cache: 'no-cache' })
    .then(r => (r.ok ? r.json() : null))
    .then(d => {
      if (!d || !d.f) return;
      if (box) {
        const a = d.f[box.dataset.f];
        if (a) showBox(a);
      }
      if (lis.length) markList(d.f);
      if (news) showNew(d.f);
    })
    .catch(() => {});
})();
