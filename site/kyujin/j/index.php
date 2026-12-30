<?php
// 求人ページ（/kyujin/j/?id=求人番号）。公開中の求人から、その場でページを作る。
// Google の求人の目印（JobPosting の構造化データ）を入れて、Google しごと検索や、ページを読みに来る求人検索が拾える形にする。
// 掲載期間が終わった・取り下げた求人は 404 にする（Google にも「もうない」と伝わる）。
require dirname(__DIR__) . '/common.php';

$id = isset($_GET['id']) && is_string($_GET['id']) ? $_GET['id'] : '';
$j = valid_id($id) ? (live_jobs()[$id] ?? null) : null;
$tpl = __DIR__ . '/_job.tpl';
$rel = '../../';
$crumb = function (array $items) use ($rel): string {
    $p = '<a href="' . $rel . '">全国</a>';
    foreach ($items as [$name, $href]) {
        $p .= '<span aria-hidden="true">›</span>' . ($href !== '' ? '<a href="' . h($href) . '">' . h($name) . '</a>' : '<span>' . h($name) . '</span>');
    }
    return '<nav class="crumbs" aria-label="パンくず">' . $p . '</nav>';
};

if (!$j) {
    $hero = '<div>' . $crumb([['障害福祉の求人', '../'], ['見つかりません', '']]) . '<h1>この求人は見つかりません</h1></div>';
    $body = '<section><p>掲載期間が終わったか、募集が終わって取り下げられました。</p><p><a href="../">いま載っている求人を見る</a></p></section>';
    render($tpl, SITE_URL . '/kyujin/', '求人が見つかりません', '掲載が終わった求人です。', $hero, $body, false, 404);
}

$url = SITE_URL . "/kyujin/j/?id=$id";
[$pref, $city, $street] = split_addr($j['addr']);
$place = $pref . $city;

// ── Google 向けの目印
$value = ['@type' => 'QuantitativeValue', 'unitText' => PAY_UNIT[$j['pay_unit']]];
if (!empty($j['pay_max']) && $j['pay_max'] > $j['pay_min']) { $value['minValue'] = $j['pay_min']; $value['maxValue'] = $j['pay_max']; }
else { $value['value'] = $j['pay_min']; }
$address = ['@type' => 'PostalAddress', 'addressCountry' => 'JP', 'addressRegion' => $pref, 'addressLocality' => $city, 'streetAddress' => $street];
if ($j['zip'] !== '') $address['postalCode'] = $j['zip'];
$desc_html = '';
foreach (rows($j) as $k => $v) $desc_html .= '<p><b>' . h($k) . '</b></p>' . paras($v);
$desc_html .= '<p><b>応募・お問い合わせ</b></p>' . paras(apply_text($j));
$ld = [
    '@context' => 'https://schema.org/', '@type' => 'JobPosting',
    'title' => $j['title'],
    'description' => $desc_html,
    'datePosted' => $j['date'],
    'validThrough' => $j['until'] . 'T23:59:59+09:00',
    'employmentType' => EMPLOYMENT[$j['employment']],
    'hiringOrganization' => ['@type' => 'Organization', 'name' => $j['corp'] !== '' ? $j['corp'] : $j['office_name']],
    'jobLocation' => ['@type' => 'Place', 'address' => $address],
    'baseSalary' => ['@type' => 'MonetaryAmount', 'currency' => 'JPY', 'value' => $value],
    'identifier' => ['@type' => 'PropertyValue', 'name' => SITE_NAME, 'value' => $id],
    'directApply' => false,
    'url' => $url,
];
$ld_html = '<script type="application/ld+json">' . str_replace('</', '<\/', json_encode($ld, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES)) . '</script>';

// ── ページ
$apply = [];
if ($j['tel'] !== '') {
    $apply[] = '<li>電話：<a href="tel:' . h(preg_replace('/[^\d+]/', '', $j['tel'])) . '">' . h($j['tel']) . '</a>'
        . ($j['tel_hours'] !== '' ? '　受付 ' . h($j['tel_hours']) : '') . '</li>';
}
if ($j['mail'] !== '') $apply[] = '<li>メール：<a href="mailto:' . h($j['mail']) . '">' . h($j['mail']) . '</a></li>';
if ($j['contact_person'] !== '') $apply[] = '<li>担当：' . h($j['contact_person']) . '</li>';
$table = '';
foreach (rows($j) as $k => $v) $table .= '<tr><th scope="row">' . h($k) . '</th><td>' . paras($v) . '</td></tr>';

$hero = '<div>' . $crumb([['障害福祉の求人', '../'], [$j['title'], '']])
    . '<div class="eyebrow" style="margin-top:12px">' . h($place) . '・' . h($j['employment']) . '</div>'
    . '<h1>' . h($j['title']) . '</h1>'
    . '<p class="lede">' . h($j['office_name']) . '・' . h(pay_text($j)) . '</p></div>';
$body = $ld_html
    . '<section class="callout"><h2>応募・お問い合わせ</h2><p>この求人には、' . h($j['office_name']) . 'へ直接ご連絡ください。</p><ul>' . implode('', $apply) . '</ul>'
    . '<p class="note">' . SITE_NAME . 'は応募の受け付けや、事業所への取り次ぎはしていません。お名前などの個人情報を' . SITE_NAME . 'に送っていただく必要はありません。</p></section>'
    . '<section><h2>募集の条件</h2><div class="table-wrap"><table class="info"><tbody>' . $table . '</tbody></table></div>'
    . '<p class="note">掲載した日：' . h($j['date']) . '　掲載終了日：' . h($j['until']) . '。内容は事業所から届いたもので、' . SITE_NAME . 'が雇用を約束するものではありません。条件は応募の前に事業所へご確認ください。</p>'
    . '<p><a href="../../f/' . h($j['no']) . '/">' . h($j['office_name']) . 'の事業所ページを見る</a></p></section>'
    . '<section><h2>この求人について</h2><p>まちがいや、すでに募集が終わっているなど、お気づきのことがあれば<a href="../../contact/">お問い合わせ</a>からお知らせください。確かめて、直すか取り下げます。</p></section>';
$title = "{$j['title']}（{$j['employment']}）{$j['office_name']}｜{$place}の求人";
$desc = "{$place}の{$j['office_name']}の求人です。{$j['title']}・{$j['employment']}、" . pay_text($j) . '。応募は事業所へ直接。';
render($tpl, $url, $title, $desc, $hero, $body, true);
