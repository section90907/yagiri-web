#!/bin/bash
# タイトル動画に、BGM(音源)を付けた「SNS用」の mp4 を作る。開発用の道具(サイトのビルドには使わない)。
# 使い方: scripts/title-video/add-bgm.sh <slug> <音源ファイル> [切り出しの開始秒(既定 0.6)] [出力フォルダ(既定 ./out)]
# ★サイトに出す動画は「音なし」のまま(自動再生で音は鳴らせないため)。この音つき版は、Instagram・X・ストーリーズ用。
# ★音源(Suno などで作ったもの)はリポジトリに入れない。商用利用の可否は、使うサービスのプランの規約で確認する。
# 中身: 10秒を切り出し → 0.3秒のフェードイン・1秒のフェードアウト → 2パスで -14 LUFS(SNS向け)→ 映像は再エンコードせずに合成。
set -euo pipefail
slug="$1"; audio="$2"; start="${3:-0.6}"; out="${4:-./out}"
root="$(cd "$(dirname "$0")/../.." && pwd)"
video="$root/public/images/journal/$slug.mp4"
[ -f "$video" ] || { echo "動画がありません: $video(先に make.py $slug を実行)" >&2; exit 1; }
mkdir -p "$out"; tmp="$(mktemp -d)"
ffmpeg -hide_banner -v error -y -ss "$start" -t 10 -i "$audio" -af "afade=t=in:st=0:d=0.3,afade=t=out:st=9.0:d=1.0" "$tmp/cut.wav"
m="$(ffmpeg -hide_banner -nostats -i "$tmp/cut.wav" -af loudnorm=I=-14:TP=-1.5:LRA=7:print_format=json -f null - 2>&1 | sed -n '/^{/,/^}/p')"
g() { echo "$m" | python3 -c "import sys,json;print(json.load(sys.stdin)['$1'])"; }
ffmpeg -hide_banner -v error -y -i "$tmp/cut.wav" -af "loudnorm=I=-14:TP=-1.5:LRA=7:measured_I=$(g input_i):measured_TP=$(g input_tp):measured_LRA=$(g input_lra):measured_thresh=$(g input_thresh):offset=$(g target_offset):linear=true" -ar 48000 "$tmp/bgm.wav"
ffmpeg -hide_banner -v error -y -i "$video" -i "$tmp/bgm.wav" -map 0:v -map 1:a -c:v copy -c:a aac -b:a 192k -shortest -movflags +faststart "$out/${slug}_BGM.mp4"
rm -rf "$tmp"; echo "できました: $out/${slug}_BGM.mp4"
