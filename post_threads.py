"""Публикует в Threads посты из очереди posts.csv, время которых наступило.

Запуск: python post_threads.py [--queue posts.csv] [--token-env THREADS_ACCESS_TOKEN] [--dry-run] [--max N]
Нужны переменные окружения (имена можно поменять флагами, чтобы вести несколько аккаунтов):
  THREADS_ACCESS_TOKEN - долгосрочный токен Threads (60 дней)
  THREADS_USER_ID      - id профиля Threads (можно "me")
"""
import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://graph.threads.com/v1.0"
HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = ["id", "publish_at", "rubric", "text", "status", "threads_post_id"]
MAX_LATE_HOURS = 12  # пост, опоздавший больше чем на 12 часов, пропускается, а не публикуется ночью


def api_post(path, params):
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(f"{API}/{path}", data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Threads API {e.code}: {e.read().decode(errors='replace')}") from None


def publish(text, user_id, token):
    container = api_post(f"{user_id}/threads", {"media_type": "TEXT", "text": text, "access_token": token})
    time.sleep(30)  # Meta рекомендует подождать ~30 секунд между созданием и публикацией
    result = api_post(f"{user_id}/threads_publish", {"creation_id": container["id"], "access_token": token})
    return result["id"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="показать, что ушло бы в Threads, ничего не публикуя")
    ap.add_argument("--max", type=int, default=1, help="сколько постов максимум за один запуск")
    ap.add_argument("--queue", default="posts.csv", help="файл очереди")
    ap.add_argument("--token-env", default="THREADS_ACCESS_TOKEN", help="переменная окружения с токеном")
    ap.add_argument("--user-env", default="THREADS_USER_ID", help="переменная окружения с id профиля")
    ap.add_argument("--skip-without-token", action="store_true", help="без токена спокойно пропустить, а не падать")
    args = ap.parse_args()
    QUEUE = os.path.join(HERE, args.queue)

    token = os.environ.get(args.token_env, "")
    user_id = os.environ.get(args.user_env, "me") or "me"
    if not token and not args.dry_run:
        if args.skip_without_token:
            print(f"{args.queue}: нет {args.token_env}, аккаунт ещё не подключён — пропускаю.")
            return
        sys.exit(f"Нет {args.token_env}")

    with open(QUEUE, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    now = dt.datetime.now(dt.timezone.utc)
    posted = 0
    changed = False
    for row in sorted(rows, key=lambda r: r["publish_at"]):
        if row["status"] != "queued":
            continue
        when = dt.datetime.fromisoformat(row["publish_at"])
        if when > now:
            continue
        text = row["text"].strip()
        if len(text) > 500:
            row["status"] = "error: длиннее 500 знаков"
            changed = True
            continue
        if now - when > dt.timedelta(hours=MAX_LATE_HOURS):
            row["status"] = "skipped: опоздал"
            changed = True
            print(f"#{row['id']} пропущен: время {row['publish_at']} давно прошло")
            continue
        if posted >= args.max:
            break
        if args.dry_run:
            print(f"[dry-run] #{row['id']} {row['publish_at']}\n{text}\n")
            posted += 1
            continue
        try:
            row["threads_post_id"] = publish(text, user_id, token)
            row["status"] = "published"
            print(f"#{row['id']} опубликован: {row['threads_post_id']}")
        except Exception as e:  # ошибка не останавливает очередь, пост останется в статусе ошибки
            row["status"] = f"error: {str(e)[:150]}"
            print(f"#{row['id']} ошибка: {e}", file=sys.stderr)
        changed = True
        posted += 1

    if changed and not args.dry_run:
        with open(QUEUE, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(rows)
    if posted == 0:
        print("Нечего публиковать: ни один пост ещё не наступил.")


if __name__ == "__main__":
    main()
