<?php
// グループホームの空き情報（/aki/）で使う共通の部品。エックスサーバーの PHP で動く。
// 届いた空き情報と公開中の空き情報は、公開フォルダの外（jimofuku.jp/aki-data/）に置く。
//   aki-data/pending/<受付番号>.json  運営者の確認待ち（担当者名・連絡先を含む。公開しない）
//   aki-data/public.json              公開中の空き情報（事業所番号 → 中身。list.php が配る）
//   aki-data/log/                     送りすぎを防ぐための記録（3日で消す）
// 公開するかどうかは、運営者に届くメールのリンク（ok.php）から決める。

mb_language('uni');   // UTF-8 で送る
mb_internal_encoding('UTF-8');
date_default_timezone_set('Asia/Tokyo');

const SITE_NAME = 'ジモふく';
const SITE_URL = 'https://jimofuku.jp';
const FROM = 'noreply@jimofuku.jp';
const TYPES = ['身体障害', '知的障害', '精神障害', '難病'];
const SEXES = ['男性', '女性', '男女どちらも'];
const PENDING_DAYS = 30;   // 確認待ちのまま置いておく日数
const HIDE_DAYS = 120;     // 更新がないまま、この日数がたった空き情報は出さない

$BASE = dirname(__DIR__, 2);   // jimofuku.jp/（public_html の1つ上）
$DATA = "$BASE/aki-data";

function h(string $s): string { return htmlspecialchars($s, ENT_QUOTES, 'UTF-8'); }

function page_out(int $code, string $title, string $html): void {
    http_response_code($code);
    header('Content-Type: text/html; charset=utf-8');
    header('Cache-Control: no-store');
    $t = h($title);
    echo <<<HTML
<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>{$t}｜ジモふく</title>
<link rel="stylesheet" href="../assets/site.css"></head>
<body><main><div class="container"><section class="form-done">
<h1>{$t}</h1>{$html}
<p><a href="../">ジモふくのトップへ</a></p>
</section></div></main></body></html>
HTML;
    exit;
}

function fail(int $code, string $msg): void {
    page_out($code, 'うまくいきませんでした', '<p>' . h($msg) . '</p><p><button type="button" class="btn" onclick="history.back()">入力画面にもどる</button></p>');
}

// 1行の入力。改行と制御文字はとる
function field(string $k, int $max): string {
    $v = isset($_POST[$k]) && is_string($_POST[$k]) ? $_POST[$k] : '';
    $v = str_replace(["\r\n", "\r", "\n"], ' ', $v);
    $v = preg_replace('/[\x00-\x1F\x7F]/u', '', $v) ?? '';
    $v = trim($v);
    if (mb_strlen($v) > $max) fail(400, "入力が長すぎます（{$max}文字まで）。");
    return $v;
}

// 複数行の入力（ひとこと）
function textarea(string $k, int $max): string {
    $v = isset($_POST[$k]) && is_string($_POST[$k]) ? $_POST[$k] : '';
    $v = str_replace(["\r\n", "\r"], "\n", $v);
    $v = preg_replace('/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/u', '', $v) ?? '';
    $v = trim(preg_replace("/\n{3,}/", "\n\n", $v) ?? '');
    if (mb_strlen($v) > $max) fail(400, "入力が長すぎます（{$max}文字まで）。");
    return $v;
}

// 空き情報を受け付けるグループホームの一覧（build.py が書き出す。事業所番号 → [名前, 都道府県と市区町村, 電話]）
function gh_list(): array {
    static $g = null;
    if ($g === null) {
        $g = json_decode((string)@file_get_contents(__DIR__ . '/gh.json'), true);
        if (!is_array($g)) $g = [];
    }
    return $g;
}

function valid_no(string $no): bool {
    return (bool)preg_match('/^[0-9A-Za-z]{1,20}$/', $no);
}

// 運営者のアドレス（お問い合わせと同じ、公開フォルダの外の contact_to.txt）
function owner_to(): string {
    global $BASE;
    $to = @file_get_contents("$BASE/contact_to.txt");
    $to = $to === false ? '' : trim($to);
    return filter_var($to, FILTER_VALIDATE_EMAIL) ? $to : '';
}

function data_dir(string $sub = ''): string {
    global $DATA;
    $d = $sub === '' ? $DATA : "$DATA/$sub";
    if (!is_dir($d)) @mkdir($d, 0700, true);
    return $d;
}

// 送りすぎを防ぐ。IP アドレスは元に戻せない形で、3日だけ残す
function rate_limit(int $per_ip, int $window, int $per_day): void {
    $dir = data_dir('log');
    $now = time();
    $ipkey = hash('sha256', ($_SERVER['REMOTE_ADDR'] ?? '') . '|' . __DIR__);
    $fp = @fopen("$dir/" . date('Ymd') . '.log', 'c+');
    if (!$fp) return;
    flock($fp, LOCK_EX);
    $lines = array_filter(explode("\n", stream_get_contents($fp)));
    if (count($lines) >= $per_day) fail(429, '本日は送られた数が多いため、受付を止めています。明日もう一度お試しください。');
    $mine = 0;
    foreach ($lines as $l) {
        [$t, $k] = array_pad(explode(' ', $l, 2), 2, '');
        if ($k === $ipkey && $now - (int)$t < $window) $mine++;
    }
    if ($mine >= $per_ip) fail(429, '続けて送られています。10分ほどたってから、もう一度お試しください。');
    fseek($fp, 0, SEEK_END);
    fwrite($fp, "$now $ipkey\n");
    flock($fp, LOCK_UN);
    fclose($fp);
    foreach (glob("$dir/*.log") ?: [] as $old) {
        if (filemtime($old) < $now - 3 * 86400) @unlink($old);
    }
}

function same_site(): void {
    $origin = $_SERVER['HTTP_ORIGIN'] ?? '';
    $host = preg_replace('/:\d+$/', '', $_SERVER['HTTP_HOST'] ?? '');
    if ($origin !== '' && parse_url($origin, PHP_URL_HOST) !== $host) fail(403, 'このページからは送れません。');
}

function send_mail(string $to, string $subject, string $text, string $reply_to = ''): bool {
    $headers = 'From: ' . mb_encode_mimeheader(SITE_NAME . ' 空き情報') . ' <' . FROM . '>';
    if ($reply_to !== '') $headers .= "\r\nReply-To: $reply_to";
    return mb_send_mail($to, $subject, $text, $headers, '-f' . FROM);
}

// 公開中の空き情報を、ロックしたまま読み書きする
function with_public(callable $fn) {
    $f = data_dir() . '/public.json';
    $fp = fopen($f, 'c+');
    if (!$fp) fail(500, '記録を開けませんでした。時間をおいて、もう一度お試しください。');
    flock($fp, LOCK_EX);
    $all = json_decode((string)stream_get_contents($fp), true);
    if (!is_array($all)) $all = [];
    $r = $fn($all);
    ftruncate($fp, 0);
    rewind($fp);
    fwrite($fp, json_encode($all, JSON_UNESCAPED_UNICODE));
    fflush($fp);
    flock($fp, LOCK_UN);
    fclose($fp);
    return $r;
}

function read_public(): array {
    $all = json_decode((string)@file_get_contents(data_dir() . '/public.json'), true);
    return is_array($all) ? $all : [];
}

// 受付番号（ファイル名にも使う）とトークン（メールのリンクにだけ書く）
function pending_path(string $id): string {
    if (!preg_match('/^[0-9a-f]{16}$/', $id)) return '';
    return data_dir('pending') . "/$id.json";
}

function read_pending(string $id): ?array {
    $p = pending_path($id);
    if ($p === '' || !is_file($p)) return null;
    $d = json_decode((string)file_get_contents($p), true);
    return is_array($d) ? $d : null;
}

// 古い確認待ちを消す
function clean_pending(): void {
    foreach (glob(data_dir('pending') . '/*.json') ?: [] as $f) {
        if (filemtime($f) < time() - PENDING_DAYS * 86400) @unlink($f);
    }
}

// 空き情報を人が読める文にする（メールと確認画面で使う）
function describe(array $a): string {
    if (($a['status'] ?? '') === 'full') return "空き状況：いまは空きなし（満室）\n";
    $rooms = $a['rooms'] >= 11 ? '11室以上' : "{$a['rooms']}室";
    $s = "空き状況：空きあり（{$rooms}）\n"
        . "入居できる方：{$a['sex']}\n"
        . '受け入れる障害：' . implode('・', $a['types']) . "\n"
        . '体験入居：' . ($a['trial'] ? 'できる' : 'できない・相談') . "\n";
    if (($a['cost'] ?? '') !== '') $s .= "1か月の費用のめやす：{$a['cost']}\n";
    if (($a['note'] ?? '') !== '') $s .= "ひとこと：\n{$a['note']}\n";
    return $s;
}
