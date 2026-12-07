#!/usr/bin/env bash
# 把 SQLite 資料庫存在 GitHub Release「data」的附件裡。
# GitHub Actions 每次都是一台新機器，資料庫要放在外面，歷史資料才會一直累積。
#
# 用法（需要 gh，並設定 GH_TOKEN；在 GitHub Actions 裡已內建）：
#   db_store.sh pull backend/disaster_data.db   取回最新一份；還沒有存過就什麼都不做
#   db_store.sh push backend/disaster_data.db   壓縮後上傳一份新的，只保留最新 KEEP 份
#
# 每次上傳新檔名（db-時間.sqlite.gz）再刪舊的，上傳失敗也不會弄丟上一份。
# 讀取 Release 失敗（不是「還沒建立」）時直接停止，避免從空的資料庫開始、把歷史蓋掉。
set -euo pipefail

TAG=${DB_RELEASE_TAG:-data}
KEEP=${DB_KEEP:-3}
REPO=${GITHUB_REPOSITORY:?需要 GITHUB_REPOSITORY（例如 owner/repo）}
export GH_REPO=$REPO

cmd=${1:-}
db=${2:-}
[ -n "$cmd" ] && [ -n "$db" ] || { echo "用法：$0 pull|push 資料庫路徑" >&2; exit 2; }

ASSETS='[.assets[].name | select(startswith("db-"))] | sort'

# Release 存在回傳 0、還沒建立回傳 1，其他錯誤直接結束
release_exists() {
  local err
  if err=$(gh api "repos/$REPO/releases/tags/$TAG" --silent 2>&1); then
    return 0
  fi
  case $err in
    *"HTTP 404"*) return 1 ;;
    *) echo "::error::讀取 Release「$TAG」失敗，為了不蓋掉舊資料，這次停止：$err" >&2; exit 1 ;;
  esac
}

pull() {
  if ! release_exists; then
    echo "還沒有存過資料庫，從空的開始"
    return
  fi
  local name tmp
  name=$(gh api "repos/$REPO/releases/tags/$TAG" --jq "$ASSETS | last // empty")
  if [ -z "$name" ]; then
    echo "Release「$TAG」裡還沒有資料庫，從空的開始"
    return
  fi
  tmp=$(mktemp -d)
  gh release download "$TAG" --pattern "$name" --dir "$tmp"
  mkdir -p "$(dirname "$db")"
  gunzip -c "$tmp/$name" > "$db"
  rm -rf "$tmp"
  echo "取回 $name（解壓後 $(du -h "$db" | cut -f1)）"
}

push() {
  [ -f "$db" ] || { echo "::error::找不到資料庫 $db" >&2; exit 1; }
  # 把 WAL 裡的內容寫回主檔，只上傳一個檔案就完整
  python3 -c 'import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); c.execute("PRAGMA wal_checkpoint(TRUNCATE)"); c.close()' "$db"

  if ! release_exists; then
    gh release create "$TAG" --prerelease --title "資料庫（GitHub Actions 自動更新）" \
      --notes "GitHub Actions 每次更新資料後，把 SQLite 資料庫壓縮存在這裡（見 .github/scripts/db_store.sh）。請不要手動刪除，否則歷史資料會從頭開始累積。"
  fi

  local name tmp old olds
  name="db-$(date -u +%Y%m%dT%H%M%SZ).sqlite.gz"
  tmp=$(mktemp -d)
  gzip -c "$db" > "$tmp/$name"
  gh release upload "$TAG" "$tmp/$name"
  echo "上傳 $name（壓縮後 $(du -h "$tmp/$name" | cut -f1)）"
  rm -rf "$tmp"

  # 新的上傳成功後才刪舊的，只留最新 KEEP 份。清理失敗不影響這次更新
  if ! olds=$(gh api "repos/$REPO/releases/tags/$TAG" --jq "$ASSETS | .[:-$KEEP][]"); then
    echo "::warning::列出舊的資料庫失敗，這次先不清理"
    return
  fi
  while read -r old; do
    [ -n "$old" ] || continue
    if gh release delete-asset "$TAG" "$old" --yes; then
      echo "刪除舊的 $old"
    else
      echo "::warning::刪除 $old 失敗，下次再清理"
    fi
  done <<<"$olds"
}

case $cmd in
  pull) pull ;;
  push) push ;;
  *) echo "用法：$0 pull|push 資料庫路徑" >&2; exit 2 ;;
esac
