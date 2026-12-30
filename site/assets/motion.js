// トップの帯の動き：見出しのせり上がり（CSS）、数字の数え上げ、スクロールで段がふわっと現れる。
// 動きを減らす設定の端末では何もしない（数字も最初から表示）。
(() => {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || !("IntersectionObserver" in window)) return;
  document.documentElement.classList.add("mv");
  const nums = document.querySelectorAll(".bignum b[data-count]");
  const t0 = performance.now() + 500, dur = 2000;
  const tick = now => {
    const p = Math.min(1, Math.max(0, (now - t0) / dur)), e = 1 - Math.pow(1 - p, 3);
    nums.forEach(b => { b.textContent = Math.round(+b.dataset.count * e).toLocaleString("ja-JP"); });
    if (p < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  const targets = document.querySelectorAll("main .stats, main section, main .pro-link");
  const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } }), { threshold: 0.08 });
  targets.forEach(el => {
    if (el.getBoundingClientRect().top < innerHeight) return; // 最初から見えている段はそのまま
    el.classList.add("rv"); io.observe(el);
  });
})();
