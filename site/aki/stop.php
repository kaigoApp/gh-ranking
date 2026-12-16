<?php
// グループホーム運営法人へ送った「空き情報を載せませんか」の案内の配信停止（メールのリンクから開く）。
// リンクを開いただけでは止めず、ボタンを押したとき（POST）に止める（メールソフトの先読みで止まらないように）。
// 止めたアドレスは公開フォルダの外の sales-data/stop.txt に書く。送る仕組み（scripts/sales_mail.py）がこれを見る。
require __DIR__ . '/common.php';

$e = strtolower(trim((string)($_POST['e'] ?? $_GET['e'] ?? '')));
$t = (string)($_POST['t'] ?? $_GET['t'] ?? '');
$dir = $BASE . '/sales-data';
$key = trim((string)@file_get_contents("$dir/key"));
$good = $key !== '' && filter_var($e, FILTER_VALIDATE_EMAIL)
    && hash_equals(substr(hash_hmac('sha256', $e, $key), 0, 24), $t);
if (!$good) page_out(400, '配信停止のリンクが正しくありません', '<p>お手数ですが、<a href="../contact/">お問い合わせ</a>か info@jimofuku.jp へ「配信停止」とお知らせください。</p>');

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    same_site();
    file_put_contents("$dir/stop.txt", "$e\n", FILE_APPEND | LOCK_EX);
    page_out(200, '配信を停止しました', '<p>' . h($e) . ' には、今後ジモふくからご案内をお送りしません。ご迷惑をおかけしました。</p>');
}
page_out(200, 'ご案内の配信停止', '<p>' . h($e) . ' への、ジモふくからのご案内を停止します。</p>'
    . '<form method="post" action="stop.php"><input type="hidden" name="e" value="' . h($e) . '"><input type="hidden" name="t" value="' . h($t) . '">'
    . '<button type="submit" class="btn">配信を停止する</button></form>');
