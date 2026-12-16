<?php
// 障害福祉の求人の一覧（/kyujin/）。公開中の求人から、その場で作る。
require __DIR__ . '/common.php';

$jobs = live_jobs();
$items = '';
foreach ($jobs as $id => $j) {
    [$pref, $city] = split_addr($j['addr']);
    $items .= '<li><a href="j/?id=' . h($id) . '"><b>' . h($j['title']) . '</b></a>'
        . '<span>' . h($j['office_name']) . '・' . h($pref . $city) . '・' . h($j['employment']) . '・' . h(pay_text($j)) . '</span>'
        . '<span class="note">掲載 ' . h($j['date']) . '</span></li>';
}
$hero = '<div><nav class="crumbs" aria-label="パンくず"><a href="../">全国</a><span aria-hidden="true">›</span><span>障害福祉の求人</span></nav>'
    . '<h1>障害福祉の求人</h1><p class="lede">障害福祉の事業所から届いた求人を載せています。応募は、それぞれの事業所へ直接どうぞ。</p></div>';
$body = '<section><h2>いま載っている求人（' . count($jobs) . '件）</h2>'
    . ($items !== '' ? '<ul class="kyujin-list">' . $items . '</ul>' : '<p>いまは載っている求人がありません。</p>') . '</section>'
    . '<section><h2>事業所の方へ</h2><p>障害福祉の事業所の求人を、' . SITE_NAME . 'に無料で載せられます。会員登録はいりません。'
    . '<a href="touroku/">求人を載せる（無料）</a></p>'
    . '<p class="note">' . SITE_NAME . 'は求人の情報を載せるだけで、応募の受け付けや、事業所への取り次ぎ・あっせんはしていません。</p></section>';
render(__DIR__ . '/_list.tpl', SITE_URL . '/kyujin/', '障害福祉の求人',
    '障害福祉の事業所の求人' . count($jobs) . '件。グループホームの世話人・生活支援員など。応募は事業所へ直接。掲載は無料。', $hero, $body, true);
