<?php
// 運営者用：届いた空き情報を「公開する／公開しない」と、公開中の空き情報を「取り下げる」。
// 入口は運営者に届くメールのリンクだけ（受付番号と、メールにだけ書いたトークンがそろったときだけ動く）。
// リンクを開いただけでは何も変えず、ボタンを押したとき（POST）に変える。メールソフトがリンクを先読みしても公開されない。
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

// ── 公開中の空き情報を取り下げる（公開したときのメールのリンクから）
$no = arg('no');
$s = arg('s');
if ($no !== '' || $s !== '') {
    $cur = read_public()[$no] ?? null;
    if (!valid_no($no) || !preg_match('/^[0-9a-f]{32}$/', $s) || !$cur || !hash_equals($cur['stop_hash'] ?? '', hash('sha256', $s))) {
        page_out(404, '見つかりませんでした', '<p>もう取り下げたか、新しい内容に入れかわっています。</p>');
    }
    $name = gh_list()[$no][0] ?? $no;
    if (!$post) {
        page_out(200, '空き情報を取り下げますか', '<p><b>' . h($name) . '</b>（事業所番号 ' . h($no) . '）</p>'
            . pre('公開した日：' . $cur['date'] . "\n" . describe($cur))
            . button_form('取り下げる', ['no' => $no, 's' => $s]));
    }
    with_public(function (array &$all) use ($no) { unset($all[$no]); });
    page_out(200, '取り下げました', '<p><b>' . h($name) . '</b>の空き情報を、サイトから外しました。数分でページに反映されます。</p>');
}

// ── 届いた空き情報を公開する／しない
$id = arg('id');
$t = arg('t');
$rec = read_pending($id);
if (!$rec || !preg_match('/^[0-9a-f]{32}$/', $t) || !hash_equals($rec['token_hash'], hash('sha256', $t))) {
    page_out(404, '見つかりませんでした', '<p>もう公開したか、公開しないにしたか、受付から' . PENDING_DAYS . '日たって消えています。</p>');
}
$head = '<p><b>' . h($rec['name']) . '</b>（' . h($rec['place']) . '、事業所番号 ' . h($rec['no']) . '）<br>'
    . '<a href="../f/' . h($rec['no']) . '/" target="_blank" rel="noopener">事業所ページを開く</a>　公表データの電話番号：' . h($rec['office_tel'] ?: '（なし）') . '</p>';
$who = "担当者：{$rec['person']}\n確認の連絡先：{$rec['contact']}\nメール：" . ($rec['email'] ?: '（なし）');

if (!$post) {
    $cur = read_public()[$rec['no']] ?? null;
    page_out(200, '空き情報を公開しますか', $head
        . '<h2>届いた内容</h2>' . pre(describe($rec['aki']))
        . pre($who)
        . ($cur ? '<h2>いま公開中の内容（' . h($cur['date']) . '）</h2>' . pre(describe($cur)) . '<p>公開すると、新しい内容に入れかわります。</p>' : '')
        . '<p class="note">はじめての事業所は、公表データの電話番号に電話して、担当者の方が送ったかを確かめてから公開してください。</p>'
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
$entry = $rec['aki'] + ['date' => date('Y-m-d'), 'stop_hash' => hash('sha256', $stop)];
with_public(function (array &$all) use ($rec, $entry) { $all[$rec['no']] = $entry; });
@unlink(pending_path($id));

$stop_link = SITE_URL . '/aki/ok.php?no=' . rawurlencode($rec['no']) . "&s=$stop";
$to = owner_to();
if ($to !== '') {
    send_mail($to, "【ジモふく】空き情報を公開しました：{$rec['name']}",
        "{$rec['name']}（{$rec['place']}）の空き情報を公開しました。\n" . SITE_URL . "/f/{$rec['no']}/\n\n"
        . describe($rec['aki']) . "\n$who\n\n"
        . "▼ 取り下げるとき（満室になった・まちがいがあったなど）\n$stop_link\n\n"
        . "事業所から新しい内容が届いて公開すると、自動で入れかわります。\n", $rec['email']);
}
if ($rec['email'] !== '') {
    send_mail($rec['email'], "【ジモふく】空き情報を掲載しました：{$rec['name']}",
        "{$rec['person']} 様\n\nジモふくに、{$rec['name']}の空き情報を掲載しました。\n" . SITE_URL . "/f/{$rec['no']}/\n\n"
        . describe($rec['aki'])
        . "\n空き状況が変わったときは、事業所ページの「空き情報を載せる・更新する」から、もう一度送ってください。\n"
        . "満室になったときも「いまは空きなし」で送っていただけると、ご家族が探しやすくなります。\n"
        . "\n──────────\n" . SITE_NAME . "（地元の障害福祉が見つかるサイト）\n" . SITE_URL . "/\n"
        . "このメールは送信専用のアドレスから送っています。ご質問は " . SITE_URL . "/contact/ からお寄せください。\n");
}
page_out(200, '公開しました', $head . pre(describe($rec['aki']))
    . '<p>数分で事業所ページと一覧に「空きあり」が出ます。'
    . '取り下げるときのリンクは、運営者のメールにお送りしました。</p>'
    . '<p><a href="../f/' . h($rec['no']) . '/">事業所ページを見る</a></p>');
