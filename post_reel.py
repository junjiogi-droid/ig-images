#!/usr/bin/env python3
"""Instagramリール投稿（Instagram API with Instagram Login / 標準ライブラリのみ）

reels/ にある1本分の設定（JSON）を読み、リールを1本だけ投稿する。定期実行はしない（手動実行だけ）。
  python3 post_reel.py reels/xxx.json            # ドライラン（内容と動画URLの確認だけ。トークン不要）
  python3 post_reel.py reels/xxx.json --publish  # 実際に投稿する

  - 必ず is_ai_generated=true（AI情報ラベル）を付ける
  - 投稿の前に、同じキャプションの投稿がないかを確かめる（二重投稿の防止）
  - 音楽は動画に入っているものだけ。インスタの曲は、このログイン方式のAPIでは付けられない

環境変数: IG_TOKEN（--publish のときだけ必須）、IG_USER_ID（省略時 me）
"""
import argparse
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request

from post_carousel import PostError, RetryLater, call, confirm_after_failure, find_published, publish

REELS_DIR = pathlib.Path(__file__).resolve().parent / "reels"
MAX_CAPTION = 2200
STATUS_WAITS = (15,) * 4 + (30,) * 12  # 動画の変換待ち。最大7分


def load(path):
    p = pathlib.Path(path).resolve()
    if p.parent != REELS_DIR or p.suffix != ".json":
        raise PostError("reels/ の中の .json を指定してください")
    try:
        reel = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PostError(f"設定を読めません: {e}") from e
    caption = (reel.get("caption") or "").strip()
    if not caption:
        raise PostError("キャプションが空です")
    if "AI生成" not in caption:
        raise PostError("キャプションに「AI生成」の表記がありません")
    if len(caption) > MAX_CAPTION:
        raise PostError(f"キャプションが{MAX_CAPTION}文字を超えています")
    url = reel.get("video_url") or ""
    if not url.startswith("https://") or not url.lower().split("?")[0].endswith(".mp4"):
        raise PostError("video_url には https の .mp4 を指定してください")
    return {"caption": caption, "video_url": url, "thumb_offset": int(reel.get("thumb_offset_ms", 0))}


def check_video(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30) as r:
            ctype = r.headers.get("Content-Type", "")
            size = int(r.headers.get("Content-Length") or 0)
    except (urllib.error.URLError, TimeoutError) as e:
        raise PostError(f"動画を取得できません: {e}") from e
    if "video/mp4" not in ctype:
        raise PostError(f"Content-Type が video/mp4 ではありません（{ctype}）")
    print(f"動画: OK（{size / 1e6:.1f}MB）")


def wait_finished(container_id, token):
    for wait in STATUS_WAITS:
        time.sleep(wait)
        st = call("GET", container_id, token, {"fields": "status_code,status"})
        if st.get("status_code") == "FINISHED":
            return
        if st.get("status_code") in ("ERROR", "EXPIRED"):
            raise PostError(f"動画の準備に失敗しました（まだ投稿していません）: {st.get('status')}")
    raise RetryLater(f"動画の準備が {sum(STATUS_WAITS)} 秒で終わりませんでした（まだ投稿していません）")


def publish_reel(reel, token, user_id):
    link = find_published(reel["caption"], token, user_id)
    if link:
        print("同じキャプションの投稿がすでにあります。新しく投稿しません。")
        return link
    container = call("POST", f"{user_id}/media", token, {
        "media_type": "REELS",
        "video_url": reel["video_url"],
        "caption": reel["caption"],
        "thumb_offset": reel["thumb_offset"],
        "share_to_feed": "true",
        "is_ai_generated": "true",
    })["id"]
    wait_finished(container, token)
    print("動画の準備: OK")
    try:
        media_id = publish(container, token, user_id)["id"]
    except PostError as e:
        return confirm_after_failure(e, reel["caption"], token, user_id)
    try:
        label = call("GET", media_id, token, {"fields": "is_ai_generated"}).get("is_ai_generated")
        print(f"AI情報ラベル: {label}")
        if label is not True:
            print("::warning::AI情報ラベルを確認できません。アプリで投稿を開いて確かめてください。")
    except PostError as e:
        print(f"::warning::AI情報ラベルを確認できません。アプリで投稿を開いて確かめてください: {e}")
    try:
        return call("GET", media_id, token, {"fields": "permalink"}).get("permalink", "(リンクを取得できませんでした)")
    except PostError:
        return "(投稿は完了。リンクは取得できませんでした)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("reel", help="reels/ の中の設定ファイル")
    ap.add_argument("--publish", action="store_true", help="指定したときだけ実際に投稿する")
    ap.add_argument("--user-id", default=os.environ.get("IG_USER_ID") or "me")
    a = ap.parse_args()
    token = os.environ.get("IG_TOKEN")
    if a.publish and not token:
        sys.exit("IG_TOKEN が設定されていません")
    try:
        reel = load(a.reel)
        print(f"--- キャプション（{len(reel['caption'])}文字） ---\n{reel['caption']}\n---")
        check_video(reel["video_url"])
        if not a.publish:
            print("ドライラン完了（投稿していません）。")
            return
        print(f"投稿しました: {publish_reel(reel, token, a.user_id)}")
    except PostError as e:
        sys.exit(f"::error::{e}")


if __name__ == "__main__":
    main()
