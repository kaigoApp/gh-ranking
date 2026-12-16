<?php
// 公開中のグループホームの空き情報を JSON で配る。事業所ページと一覧のページ（assets/aki.js）が読む。
// 取り下げ用の印は外し、更新がないまま HIDE_DAYS 日たったものは出さない。
require __DIR__ . '/common.php';

$out = [];
$limit = date('Y-m-d', time() - HIDE_DAYS * 86400);
foreach (read_public() as $no => $a) {
    if (!is_array($a) || ($a['date'] ?? '') < $limit) continue;
    unset($a['stop_hash']);
    // トップの「新しい空き情報」で出すホームの名前と場所（電話番号は出さない）
    [$a['name'], $a['place']] = array_pad(gh_list()[$no] ?? [], 2, '');
    $out[$no] = $a;
}
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: public, max-age=120');
header('X-Content-Type-Options: nosniff');
echo json_encode(['asof' => date('Y-m-d'), 'f' => (object)$out], JSON_UNESCAPED_UNICODE);
