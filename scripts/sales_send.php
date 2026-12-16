<?php
// グループホーム運営法人への空き情報の案内メールを送る（scripts/sales_mail.py が作った outbox.json を標準入力で受け取る）。
// GitHub Actions が ssh でエックスサーバー上で動かす。公開フォルダには置かない（jimofuku.jp/sales-data/send.php）。
// 送るたびに sent.log に1行書くので、途中で止まっても同じ法人に二度送らない。
mb_language('uni');
mb_internal_encoding('UTF-8');
date_default_timezone_set('Asia/Tokyo');

const FROM = 'info@jimofuku.jp';
$dir = __DIR__;
$mails = json_decode(stream_get_contents(STDIN), true);
if (!is_array($mails)) { fwrite(STDERR, "outbox を読めませんでした\n"); exit(1); }

$stops = array_map('strtolower', array_map('trim', @file("$dir/stop.txt") ?: []));
$sent = [];
foreach (@file("$dir/sent.log") ?: [] as $line) {
    $p = explode("\t", trim($line));
    if (count($p) >= 3) { $sent[$p[1]] = true; $sent[strtolower($p[2])] = true; }
}

$ok = 0;
foreach ($mails as $m) {
    $to = strtolower(trim($m['to'] ?? ''));
    $corp = (string)($m['corp_key'] ?? '');
    if (!filter_var($to, FILTER_VALIDATE_EMAIL) || $corp === '') continue;
    if (in_array($to, $stops, true) || isset($sent[$to]) || isset($sent[$corp])) continue;
    $headers = 'From: ' . mb_encode_mimeheader('ジモふく') . ' <' . FROM . '>'
        . "\r\nList-Unsubscribe: <" . $m['unsub'] . '>, <mailto:' . FROM . '?subject=' . rawurlencode('配信停止') . '>';
    if (mb_send_mail($to, $m['subject'], $m['body'], $headers, '-f' . FROM)) {
        file_put_contents("$dir/sent.log", date('Y-m-d H:i') . "\t$corp\t$to\n", FILE_APPEND | LOCK_EX);
        $sent[$to] = $sent[$corp] = true;
        $ok++;
        sleep(20);   // まとめて送らず、少し間をあける
    } else {
        fwrite(STDERR, "送れなかった：$corp\n");
    }
}
echo "送った数：$ok\n";
