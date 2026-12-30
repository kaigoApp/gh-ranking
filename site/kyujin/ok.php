<?php
// 運営者用：届いた求人を「公開する／公開しない」。事業所と運営者用：公開中の求人を「取り下げる」。
// 入口はメールのリンクだけ（番号と、メールにだけ書いたトークンがそろったときだけ動く）。
// リンクを開いただけでは何も変えず、ボタンを押したとき（POST）に変える。メールソフトがリンクを先読みしても変わらない。
require __DIR__ . '/common.php';

function arg(string $k): string {
    $v = $_POST[$k] ?? $_GET[$k] ?? '';
    return is_string($v) ? $v : '';
}

function button_form(string $label, array $hidden, string $class = 'btn'): string {
    $in = '';
    foreach ($hidden as $k => $v) $in .= '<input type="hidden" name="' . h($k) . '" value="' . h($v) . '">';
    return '<form method="post" action="ok.php" style="display:inline-block;margin:0 12px 12px 0">' . $in
        . '<button type="submit" class="' . h($class) . '">' . h($label) . '</button></form>';
}

function pre(string $s): string {
    return '<pre style="white-space:pre-wrap;font:inherit;background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:12px 16px">' . h($s) . '</pre>';
}

$post = $_SERVER['REQUEST_METHOD'] === 'POST';
if ($post) same_site();

// ── 公開中の求人を取り下げる（公開したときのメールのリンクから）
$jid = arg('j');
$s = arg('s');
if ($jid !== '' || $s !== '') {
    $cur = read_public()[$jid] ?? null;
    if (!valid_id($jid) || !preg_match('/^[0-9a-f]{32}$/', $s) || !$cur || !hash_equals($cur['stop_hash'] ?? '', hash('sha256', $s))) {
        page_out(404, '見つかりませんでした', '<p>もう取り下げたか、掲載期間が終わっています。</p>');
    }
    $head = '<p><b>' . h($cur['title']) . '</b>（' . h($cur['office_name']) . '）</p>';
    if (!$post) {
        page_out(200, '求人を取り下げますか', $head . '<p>公開した日：' . h($cur['date']) . '　掲載終了日：' . h($cur['until']) . '</p>'
            . button_form('取り下げる', ['j' => $jid, 's' => $s]));
    }
    with_public(function (array &$all) use ($jid) { unset($all[$jid]); });
    page_out(200, '取り下げました', $head . '<p>求人をサイトから外しました。求人ページは「見つかりません」になり、検索サイトからも順に消えます。</p>');
}

// ── 届いた求人を公開する／しない
$id = arg('id');
$t = arg('t');
$rec = read_pending($id);
if (!$rec || !preg_match('/^[0-9a-f]{32}$/', $t) || !hash_equals($rec['token_hash'], hash('sha256', $t))) {
    page_out(404, '見つかりませんでした', '<p>もう公開したか、公開しないにしたか、受付から' . PENDING_DAYS . '日たって消えています。</p>');
}
$j = $rec['job'];
$head = '<p><b>' . h($j['office_name']) . '</b>（事業所番号 ' . h($j['no']) . '）<br>'
    . '<a href="../f/' . h($j['no']) . '/" target="_blank" rel="noopener">事業所ページを開く</a>　公表データの電話番号：' . h($j['office_tel'] ?: '（なし）') . '</p>';
$who = "担当者：{$rec['person']}\n確認の連絡先：{$rec['contact']}\nメール：{$rec['email']}";

if (!$post) {
    page_out(200, '求人を公開しますか', $head
        . '<h2>届いた内容</h2>' . pre(describe($j)) . pre($who)
        . '<p class="note">公表データの電話番号に電話して、担当者の方が送ったかを確かめてから公開してください。年齢・性別の制限や、実際とちがう条件がないかも見てください。</p>'
        . button_form('公開する', ['id' => $id, 't' => $t, 'act' => 'publish'])
        . button_form('公開しない（消す）', ['id' => $id, 't' => $t, 'act' => 'reject'], 'sv-btn sub'));
}

$act = arg('act');
if ($act === 'reject') {
    @unlink(pending_path($id));
    page_out(200, '公開しないにしました', $head . '<p>届いた内容は消しました。</p>');
}
if ($act !== 'publish') fail(400, 'ボタンを押してください。');

$stop = bin2hex(random_bytes(16));
$entry = $j + ['date' => date('Y-m-d'), 'until' => date('Y-m-d', time() + $j['term'] * 86400), 'stop_hash' => hash('sha256', $stop)];
with_public(function (array &$all) use ($id, $entry) { $all[$id] = $entry; });
@unlink(pending_path($id));

$url = SITE_URL . "/kyujin/j/?id=$id";
$stop_link = SITE_URL . "/kyujin/ok.php?j=$id&s=$stop";
$body = "{$j['office_name']}の求人「{$j['title']}」を掲載しました。\n$url\n\n"
    . "掲載終了日：{$entry['until']}（この日を過ぎると自動で外れます）\n\n"
    . "▼ 募集が終わったとき・内容を変えたいときは、こちらから取り下げてください\n$stop_link\n"
    . "内容を変えるときは、取り下げてから、事業所ページの「この事業所の求人を載せる」からもう一度お送りください。\n\n";
$to = owner_to();
if ($to !== '') send_mail($to, "【ジモふく】求人を公開しました：{$j['office_name']}", $body . $who . "\n", $rec['email']);
send_mail($rec['email'], "【ジモふく】求人を掲載しました：{$j['office_name']}",
    "{$rec['person']} 様\n\n" . $body
    . "Google の求人検索などに出るかどうか、いつ出るかは、それぞれのサービスしだいです。\n"
    . "応募やお問い合わせは、ジモふくを通さず、事業所へ直接届きます。\n"
    . "\n──────────\n" . SITE_NAME . "（地元の障害福祉が見つかるサイト）\n" . SITE_URL . "/\n"
    . "このメールは送信専用のアドレスから送っています。ご質問は " . SITE_URL . "/contact/ からお寄せください。\n");
page_out(200, '公開しました', $head . '<p>求人ページ：<a href="j/?id=' . h($id) . '">' . h($url) . '</a></p>'
    . '<p>掲載終了日は ' . h($entry['until']) . ' です。取り下げ用のリンクは、事業所と運営者のメールにお送りしました。</p>');
