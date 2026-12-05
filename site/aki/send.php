<?php
// グループホームの空き情報フォーム（/aki/?f=事業所番号）の受け取り。
// すぐには公開せず、確認待ちとして保存して、運営者にメールで知らせる。運営者がメールのリンクから公開を決める。
require __DIR__ . '/common.php';

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    header('Location: ./', true, 303);
    exit;
}
same_site();

// 機械による自動送信をはじく：人には見えない欄が埋まっている、または画面を開いてすぐ送っている
if (field('website', 200) !== '') { header('Location: thanks/', true, 303); exit; }
if ((int)field('e', 20) < 3000) fail(400, '送信が早すぎました。少し待ってから、もう一度「送る」を押してください。');

$no = field('f', 20);
$gh = gh_list();
if (!valid_no($no) || !isset($gh[$no])) fail(400, '事業所が見つかりませんでした。事業所ページの「空き情報を載せる」から開いてください。');
[$name, $place, $office_tel] = array_pad($gh[$no], 3, '');

$status = field('status', 10);
if (!in_array($status, ['open', 'full'], true)) fail(400, '空き状況を選んでください。');
$aki = ['status' => $status];
if ($status === 'open') {
    $rooms = (int)field('rooms', 3);
    if ($rooms < 1 || $rooms > 30) fail(400, '空いている部屋の数を選んでください。');
    $sex = field('sex', 10);
    if (!in_array($sex, SEXES, true)) fail(400, '入居できる方（男性・女性）を選んでください。');
    $types = isset($_POST['types']) && is_array($_POST['types']) ? array_values(array_intersect(TYPES, $_POST['types'])) : [];
    if (!$types) fail(400, '受け入れる障害の種類を1つ以上選んでください。');
    $trial = field('trial', 5);
    if (!in_array($trial, ['yes', 'no'], true)) fail(400, '体験入居ができるかを選んでください。');
    $cost = field('cost', 40);
    $note = textarea('note', 300);
    if (preg_match('#https?://|www\.#i', $cost . $note)) fail(400, 'ひとことに URL は書けません。');
    $aki += ['rooms' => $rooms, 'sex' => $sex, 'types' => $types, 'trial' => $trial === 'yes', 'cost' => $cost, 'note' => $note];
}

$person = field('person', 60);
$contact = field('contact', 100);
$email = field('email', 254);
if ($person === '') fail(400, '担当者のお名前を入れてください。');
if ($contact === '') fail(400, '確認のための連絡先（電話番号）を入れてください。');
if ($email !== '' && !filter_var($email, FILTER_VALIDATE_EMAIL)) fail(400, 'メールアドレスを正しく入れてください。');
if (field('agree', 5) !== '1') fail(400, '「この事業所の職員として送ります」に印をつけてください。');

$to = owner_to();
if ($to === '') fail(503, 'ただいま空き情報を受け付けていません。時間をおいてお試しください。');
rate_limit(3, 600, 100);
clean_pending();

$id = bin2hex(random_bytes(8));
$token = bin2hex(random_bytes(16));
$rec = ['id' => $id, 'token_hash' => hash('sha256', $token), 'no' => $no, 'name' => $name, 'place' => $place,
        'office_tel' => $office_tel, 'aki' => $aki, 'person' => $person, 'contact' => $contact, 'email' => $email,
        'at' => date('c')];
if (@file_put_contents(pending_path($id), json_encode($rec, JSON_UNESCAPED_UNICODE), LOCK_EX) === false) {
    fail(500, '保存できませんでした。時間をおいて、もう一度お試しください。');
}

$now = read_public()[$no] ?? null;
$link = SITE_URL . "/aki/ok.php?id=$id&t=$token";
$text = "グループホームの空き情報が届きました。まだ公開していません。\n"
    . "内容を確かめて、下のリンクから「公開する」か「公開しない」を選んでください。\n\n"
    . "▼ 公開する・しないを選ぶ\n$link\n\n"
    . "事業所：{$name}（{$place}）\n"
    . "事業所番号：$no\n"
    . "事業所ページ：" . SITE_URL . "/f/$no/\n"
    . '公表データの電話番号：' . ($office_tel !== '' ? $office_tel : '（なし）') . "\n"
    . "──────────\n" . describe($aki) . "──────────\n"
    . "担当者：$person\n"
    . "確認の連絡先：$contact\n"
    . 'メール：' . ($email !== '' ? $email : '（なし）') . "\n"
    . '受付日時：' . date('Y年n月j日 H:i') . "\n\n"
    . ($now ? 'いま公開中の内容（' . $now['date'] . "）：\n" . describe($now) . "\n" : "この事業所の空き情報は、いまは公開していません。\n\n")
    . "なりすましを防ぐため、はじめての事業所は、公表データの電話番号に電話して、担当者の方が送ったかを確かめてから公開してください。\n"
    . "このリンクは" . PENDING_DAYS . "日間使えます。\n";
if (!send_mail($to, "【ジモふく】空き情報が届きました：$name", $text, $email)) {
    @unlink(pending_path($id));
    fail(500, 'メールの送信に失敗しました。時間をおいて、もう一度お試しください。');
}
header('Location: thanks/', true, 303);
