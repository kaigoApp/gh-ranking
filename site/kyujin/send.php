<?php
// 求人の登録フォーム（/kyujin/touroku/?f=事業所番号）の受け取り。
// すぐには公開せず、確認待ちとして保存して、運営者にメールで知らせる。運営者がメールのリンク（ok.php）から公開を決める。
require __DIR__ . '/common.php';

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    header('Location: touroku/', true, 303);
    exit;
}
same_site();

// 機械による自動送信をはじく：人には見えない欄が埋まっている、または画面を開いてすぐ送っている
if (field('website', 200) !== '') { header('Location: touroku/thanks/', true, 303); exit; }
if ((int)field('e', 20) < 20000) fail(400, '送信が早すぎました。入力を見直してから、もう一度「送る」を押してください。');

$no = field('f', 20);
$o = office($no);
if (!$o) fail(400, '事業所が見つかりませんでした。事業所ページの「この事業所の求人を載せる」から開いてください。');

$req = function (string $k, int $max, string $label, bool $multi = false): string {
    $v = $multi ? textarea($k, $max, $label) : field($k, $max, $label);
    if ($v === '') fail(400, "「{$label}」を入れてください。");
    return $v;
};

$j = [
    'no' => $no, 'office_name' => $o['name'], 'corp' => (string)($o['corp'] ?? ''), 'office_tel' => (string)($o['tel'] ?? ''),
    'title' => $req('title', 40, '職種'),
    'employment' => field('employment', 20),
    'work' => $req('work', 1000, '仕事内容', true),
    'work_change' => $req('work_change', 100, '業務内容の変更の範囲'),
    'pay_unit' => field('pay_unit', 5),
    'pay_min' => (int)field('pay_min', 9),
    'pay_max' => (int)field('pay_max', 9),
    'pay_note' => textarea('pay_note', 300, '給与の補足'),
    'zip' => field('zip', 8, '郵便番号'),
    'addr' => $req('addr', 120, '勤務地の住所'),
    'place_change' => $req('place_change', 100, '就業場所の変更の範囲'),
    'hours' => $req('hours', 300, '勤務時間', true),
    'break' => $req('break', 100, '休憩'),
    'overtime' => $req('overtime', 100, '時間外労働'),
    'holidays' => $req('holidays', 200, '休日', true),
    'contract' => $req('contract', 100, '契約期間'),
    'renew_limit' => field('renew_limit', 100, '契約更新の上限'),
    'trial' => $req('trial', 100, '試用期間'),
    'insurance' => isset($_POST['insurance']) && is_array($_POST['insurance']) ? array_values(array_intersect(INSURANCE, $_POST['insurance'])) : [],
    'insurance_note' => field('insurance_note', 100, '社会保険の補足'),
    'smoking' => field('smoking', 20),
    'skills' => textarea('skills', 300, '資格・経験'),
    'tel' => field('tel', 30, '応募の電話番号'),
    'tel_hours' => field('tel_hours', 60, '電話の受付時間'),
    'mail' => field('mail', 254, '応募のメールアドレス'),
    'contact_person' => field('contact_person', 40, '応募の担当'),
    'term' => (int)field('term', 3),
];
if (!isset(EMPLOYMENT[$j['employment']])) fail(400, '雇用形態を選んでください。');
if (!isset(PAY_UNIT[$j['pay_unit']])) fail(400, '給与の区分（時給・日給・月給）を選んでください。');
if ($j['pay_min'] < 1) fail(400, '給与の金額（下限）を入れてください。');
if ($j['pay_max'] !== 0 && $j['pay_max'] < $j['pay_min']) fail(400, '給与の上限は、下限より大きい金額にしてください。');
if (!in_array($j['smoking'], SMOKING, true)) fail(400, '受動喫煙対策を選んでください。');
if ($j['smoking'] === 'その他') $j['smoking'] = 'その他：' . $req('smoking_note', 60, '受動喫煙対策（その他）');
if (!in_array($j['term'], TERMS, true)) fail(400, '掲載期間を選んでください。');
if ($j['zip'] !== '' && !preg_match('/^\d{3}-?\d{4}$/', $j['zip'])) fail(400, '郵便番号は 123-4567 の形で入れてください。');
if ($j['tel'] === '' && $j['mail'] === '') fail(400, '応募の受け付け先（電話番号かメールアドレス）を入れてください。');
if ($j['mail'] !== '' && !filter_var($j['mail'], FILTER_VALIDATE_EMAIL)) fail(400, '応募のメールアドレスを正しく入れてください。');

$all_text = implode("\n", array_filter($j, 'is_string'));
// URL は載せない（迷惑な投稿と、よそのページへの誘導を防ぐ）
if (preg_match('#https?://|www\.#i', $all_text)) fail(400, '求人の内容に URL は書けません。');
// 年齢・性別で応募をしぼる書き方は、原則として法律で禁じられている
if (preg_match('/[0-9０-９]{2}\s*(歳|才)\s*(まで|以下|未満|位まで|くらいまで)|(女性|男性)\s*(のみ|限定|だけ)|(男性|女性)の方に?限ります/u', $all_text)) {
    fail(400, '年齢や性別で応募をしぼる書き方（「〇歳まで」「女性のみ」など）は、法律で原則として禁じられているため載せられません。入居者が男性・女性だけ、と仕事内容に書くのはかまいません。');
}

$person = field('person', 60);
$contact = field('contact', 100);
$email = field('email', 254);
if ($person === '') fail(400, '担当者のお名前を入れてください。');
if ($contact === '') fail(400, '確認のための連絡先（電話番号）を入れてください。');
if ($email === '' || !filter_var($email, FILTER_VALIDATE_EMAIL)) fail(400, 'メールアドレスを正しく入れてください（掲載のお知らせと、取り下げ用のリンクをお送りします）。');
if (field('agree', 5) !== '1') fail(400, '「この事業所の職員として送ります」に印をつけてください。');
if (field('agree2', 5) !== '1') fail(400, '「募集が終わったら取り下げます」に印をつけてください。');

$to = owner_to();
if ($to === '') fail(503, 'ただいま求人を受け付けていません。時間をおいてお試しください。');
rate_limit(3, 600, 50);
clean_pending();

$id = bin2hex(random_bytes(8));
$token = bin2hex(random_bytes(16));
$rec = ['id' => $id, 'token_hash' => hash('sha256', $token), 'job' => $j,
        'person' => $person, 'contact' => $contact, 'email' => $email, 'at' => date('c')];
if (@file_put_contents(pending_path($id), json_encode($rec, JSON_UNESCAPED_UNICODE), LOCK_EX) === false) {
    fail(500, '保存できませんでした。時間をおいて、もう一度お試しください。');
}

$link = SITE_URL . "/kyujin/ok.php?id=$id&t=$token";
$text = "求人が届きました。まだ公開していません。\n"
    . "内容を確かめて、下のリンクから「公開する」か「公開しない」を選んでください。\n\n"
    . "▼ 公開する・しないを選ぶ\n$link\n\n"
    . "事業所：{$o['name']}（{$o['addr']}）\n"
    . "事業所番号：$no\n"
    . "事業所ページ：" . SITE_URL . "/f/$no/\n"
    . '公表データの電話番号：' . ($j['office_tel'] !== '' ? $j['office_tel'] : '（なし）') . "\n"
    . "──────────\n" . describe($j) . "──────────\n"
    . "担当者：$person\n確認の連絡先：$contact\nメール：$email\n"
    . '受付日時：' . date('Y年n月j日 H:i') . "\n\n"
    . "なりすましを防ぐため、公表データの電話番号に電話して、担当者の方が送ったかを確かめてから公開してください。\n"
    . "このリンクは" . PENDING_DAYS . "日間使えます。\n";
if (!send_mail($to, "【ジモふく】求人が届きました：{$o['name']}", $text, $email)) {
    @unlink(pending_path($id));
    fail(500, 'メールの送信に失敗しました。時間をおいて、もう一度お試しください。');
}
header('Location: touroku/thanks/', true, 303);
