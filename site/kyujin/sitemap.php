<?php
// 公開中の求人ページの sitemap（Search Console に https://jimofuku.jp/kyujin/sitemap.php を一度送っておく）。
require __DIR__ . '/common.php';

header('Content-Type: application/xml; charset=utf-8');
header('Cache-Control: public, max-age=600');
echo '<?xml version="1.0" encoding="UTF-8"?>' . "\n" . '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' . "\n";
echo '<url><loc>' . SITE_URL . "/kyujin/</loc></url>\n";
foreach (live_jobs() as $id => $j) {
    echo '<url><loc>' . h(SITE_URL . "/kyujin/j/?id=$id") . '</loc><lastmod>' . h($j['date']) . "</lastmod></url>\n";
}
echo "</urlset>\n";
