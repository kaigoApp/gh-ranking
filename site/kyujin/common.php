<?php
// 求人（/kyujin/）で使う共通の部品。エックスサーバーの PHP で動く。空き情報（site/aki/）と同じしくみ。
// 事業所の方が /kyujin/touroku/?f=事業所番号 から求人を送る → 確認待ちとして保存し、運営者にメール
// → 運営者がメールのリンク（ok.php）で「公開する」→ 公開中の求人に入り、求人ページ（j/?id=）と一覧（/kyujin/）にすぐ出る。
// データは公開フォルダの外（jimofuku.jp/kyujin-data/）に置く。
//   kyujin-data/pending/<受付番号>.json  確認待ち（担当者名・連絡先を含む。公開しない）
//   kyujin-data/public.json              公開中の求人（求人番号 → 中身）
//   kyujin-data/log/                     送りすぎを防ぐための記録（3日で消す）
// ジモふくは応募を受け付けない（求職者の情報を集めない）。応募は事業所へ直接。
// 集めると職業安定法の「特定募集情報等提供事業」になり、届出が要るため。

mb_language('uni');
mb_internal_encoding('UTF-8');
date_default_timezone_set('Asia/Tokyo');

const SITE_NAME = 'ジモふく';
const SITE_URL = 'https://jimofuku.jp';
const FROM = 'noreply@jimofuku.jp';
const PENDING_DAYS = 30;       // 確認待ちのまま置いておく日数
const TERMS = [30, 60, 90];    // 掲載期間（日）。過ぎたら出さない（古い求人を残さない）
const EMPLOYMENT = ['正社員' => 'FULL_TIME', '契約社員' => 'FULL_TIME', 'パート・アルバイト' => 'PART_TIME'];
const PAY_UNIT = ['時給' => 'HOUR', '日給' => 'DAY', '月給' => 'MONTH'];
const INSURANCE = ['雇用保険', '健康保険', '厚生年金', '労災保険'];
const SMOKING = ['屋内禁煙', '敷地内禁煙', '喫煙室あり（屋内）', 'その他'];

$PUB = dirname(__DIR__);       // public_html
$BASE = dirname($PUB);         // jimofuku.jp/
$DATA = "$BASE/kyujin-data";

function h(string $s): string { return htmlspecialchars($s, ENT_QUOTES, 'UTF-8'); }

function page_out(int $code, string $title, string $html, string $rel = '../'): void {
    http_response_code($code);
    header('Content-Type: text/html; charset=utf-8');
    header('Cache-Control: no-store');
    $t = h($title);
    echo <<<HTML
<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>{$t}｜ジモふく</title>
<link rel="stylesheet" href="{$rel}assets/site.css"></head>
<body><main><div class="container"><section class="form-done">
<h1>{$t}</h1>{$html}
<p><a href="{$rel}">ジモふくのトップへ</a></p>
</section></div></main></body></html>
HTML;
    exit;
}

function fail(int $code, string $msg): void {
    page_out($code, 'うまくいきませんでした', '<p>' . h($msg) . '</p><p><button type="button" class="btn" onclick="history.back()">入力画面にもどる</button></p>');
}

function field(string $k, int $max, string $label = ''): string {
    $v = isset($_POST[$k]) && is_string($_POST[$k]) ? $_POST[$k] : '';
    $v = str_replace(["\r\n", "\r", "\n"], ' ', $v);
    $v = preg_replace('/[\x00-\x1F\x7F]/u', '', $v) ?? '';
    $v = trim($v);
    if (mb_strlen($v) > $max) fail(400, ($label !== '' ? "「{$label}」の" : '') . "入力が長すぎます（{$max}文字まで）。");
    return $v;
}

function textarea(string $k, int $max, string $label = ''): string {
    $v = isset($_POST[$k]) && is_string($_POST[$k]) ? $_POST[$k] : '';
    $v = str_replace(["\r\n", "\r"], "\n", $v);
    $v = preg_replace('/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/u', '', $v) ?? '';
    $v = trim(preg_replace("/\n{3,}/", "\n\n", $v) ?? '');
    if (mb_strlen($v) > $max) fail(400, ($label !== '' ? "「{$label}」の" : '') . "入力が長すぎます（{$max}文字まで）。");
    return $v;
}

function valid_no(string $no): bool { return (bool)preg_match('/^[0-9A-Za-z]{1,20}$/', $no); }
function valid_id(string $id): bool { return (bool)preg_match('/^[0-9a-f]{16}$/', $id); }

// 事業所の名前・住所・電話・法人名は、build.py が書いた事業所ページ（/f/<番号>/）の fav-data から読む。
// 公表データに載っている事業所だけ受け付け、確認の電話は公表データの番号にかける。
function office(string $no): ?array {
    global $PUB;
    if (!valid_no($no)) return null;
    $t = @file_get_contents("$PUB/f/$no/index.html");
    if ($t === false || !preg_match('#<script type="application/json" id="fav-data">(.*?)</script>#s', $t, $m)) return null;
    $d = json_decode(str_replace('<\\/', '</', $m[1]), true);
    return is_array($d) && ($d['name'] ?? '') !== '' ? $d : null;
}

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
    $headers = 'From: ' . mb_encode_mimeheader(SITE_NAME . ' 求人') . ' <' . FROM . '>';
    if ($reply_to !== '') $headers .= "\r\nReply-To: $reply_to";
    return mb_send_mail($to, $subject, $text, $headers, '-f' . FROM);
}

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

// いま出してよい求人（掲載期間内）。新しい順
function live_jobs(): array {
    $today = date('Y-m-d');
    $out = [];
    foreach (read_public() as $id => $j) {
        if (is_array($j) && ($j['until'] ?? '') >= $today) $out[$id] = $j;
    }
    uasort($out, fn($a, $b) => strcmp($b['date'], $a['date']));
    return $out;
}

function pending_path(string $id): string {
    return valid_id($id) ? data_dir('pending') . "/$id.json" : '';
}

function read_pending(string $id): ?array {
    $p = pending_path($id);
    if ($p === '' || !is_file($p)) return null;
    $d = json_decode((string)file_get_contents($p), true);
    return is_array($d) ? $d : null;
}

function clean_pending(): void {
    foreach (glob(data_dir('pending') . '/*.json') ?: [] as $f) {
        if (filemtime($f) < time() - PENDING_DAYS * 86400) @unlink($f);
    }
}

function yen(int $n): string { return number_format($n) . '円'; }

function pay_text(array $j): string {
    $s = $j['pay_unit'] . ' ' . yen($j['pay_min']);
    if (!empty($j['pay_max']) && $j['pay_max'] > $j['pay_min']) $s .= '〜' . yen($j['pay_max']);
    return $s;
}

// 住所を都道府県・市区町村・それより後に分ける（Google の求人の目印に使う）
function split_addr(string $a): array {
    if (preg_match('/^(北海道|東京都|京都府|大阪府|.{2,3}県)(.+?郡.+?[町村]|.+?市.+?区|.+?[市区町村])(.*)$/u', $a, $m)) return [$m[1], $m[2], $m[3]];
    return ['', '', $a];
}

// 求人の条件（見出し → 中身）。職業安定法で募集のときに示す労働条件をそろえている。メール・確認画面・求人ページで使う
function rows(array $j): array {
    $r = [
        '職種' => $j['title'],
        '雇用形態' => $j['employment'],
        '仕事内容' => $j['work'],
        '業務内容の変更の範囲' => $j['work_change'],
        '給与' => pay_text($j) . ($j['pay_note'] !== '' ? "\n" . $j['pay_note'] : ''),
        '勤務地' => $j['office_name'] . "\n" . ($j['zip'] !== '' ? '〒' . $j['zip'] . ' ' : '') . $j['addr'],
        '就業場所の変更の範囲' => $j['place_change'],
        '勤務時間' => $j['hours'],
        '休憩' => $j['break'],
        '時間外労働' => $j['overtime'],
        '休日' => $j['holidays'],
        '契約期間' => $j['contract'],
    ];
    if ($j['renew_limit'] !== '') $r['契約更新の上限'] = $j['renew_limit'];
    $r['試用期間'] = $j['trial'];
    $r['社会保険'] = ($j['insurance'] ? implode('・', $j['insurance']) : 'なし') . ($j['insurance_note'] !== '' ? "\n" . $j['insurance_note'] : '');
    $r['受動喫煙対策'] = $j['smoking'];
    if ($j['skills'] !== '') $r['資格・経験'] = $j['skills'];
    $r['募集している法人'] = $j['corp'];
    return $r;
}

function apply_text(array $j): string {
    $s = '';
    if ($j['tel'] !== '') $s .= "電話：{$j['tel']}" . ($j['tel_hours'] !== '' ? "（受付 {$j['tel_hours']}）" : '') . "\n";
    if ($j['mail'] !== '') $s .= "メール：{$j['mail']}\n";
    if ($j['contact_person'] !== '') $s .= "担当：{$j['contact_person']}\n";
    return $s;
}

function describe(array $j): string {
    $s = '';
    foreach (rows($j) as $k => $v) $s .= "■{$k}\n{$v}\n";
    return $s . "■応募・お問い合わせ\n" . apply_text($j) . "■掲載期間\n{$j['term']}日（公開した日から）\n";
}

function paras(string $text): string {
    $out = '';
    foreach (preg_split("/\n\s*\n/u", trim($text)) as $b) {
        if (trim($b) === '') continue;
        $out .= '<p>' . implode('<br>', array_map('h', explode("\n", $b))) . '</p>';
    }
    return $out;
}

// build.py が書いた見た目の型（ヘッダー・フッターつき）に中身を入れる
function render(string $tpl_file, string $url, string $title, string $desc, string $hero, string $body, bool $index, int $code = 200): void {
    $tpl = @file_get_contents($tpl_file);
    if ($tpl === false) page_out(500, 'ページを作れませんでした', '<p>時間をおいてお試しください。</p>');
    $tpl = preg_replace('#<link rel="canonical" href="[^"]*">#', '<link rel="canonical" href="' . h($url) . '">', $tpl, 1);
    $tpl = preg_replace('#<meta property="og:url" content="[^"]*">#', '<meta property="og:url" content="' . h($url) . '">', $tpl, 1);
    if ($index) $tpl = str_replace("\n<meta name=\"robots\" content=\"noindex\">", '', $tpl);
    $tpl = strtr($tpl, ['%%TITLE%%' => h($title), '%%DESC%%' => h($desc), '%%HERO%%' => $hero, '%%BODY%%' => $body]);
    http_response_code($code);
    header('Content-Type: text/html; charset=utf-8');
    header('Cache-Control: public, max-age=300');
    echo $tpl;
    exit;
}
