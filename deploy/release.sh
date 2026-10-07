#!/usr/bin/env bash
# 发布新版本 App：改版本号 → 打包 → 放进桌面「Evolve安装包」文件夹 → 上传到服务器。
# 手机上的 App 打开时会提示更新。服务器上只保留最新一个版本。
#
# 用法：./deploy/release.sh 1.2 "这次更新了什么"
set -euo pipefail

VERSION="${1:?用法: ./deploy/release.sh <版本号> \"更新说明\"}"
NOTES="${2:?用法: ./deploy/release.sh <版本号> \"更新说明\"}"
VM="${EVOLVE_VM:-evolve}"
ZONE="${EVOLVE_ZONE:-us-west1-b}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$HOME/Desktop/Evolve安装包"
GRADLE_FILE="$ROOT/app/build.gradle.kts"
export JAVA_HOME="${JAVA_HOME:-/Applications/Android Studio.app/Contents/jbr/Contents/Home}"

# 服务器上已有的版本，新版本号必须更大，否则手机不会提示更新
SERVER_CODE=$(gcloud compute ssh "$VM" --zone "$ZONE" --command \
    "cat /opt/evolve/data/releases/latest.json 2>/dev/null || echo '{}'" 2>/dev/null \
    | python3 -c 'import json, sys; print(json.load(sys.stdin).get("version_code", 0))')
CURRENT_CODE=$(sed -nE 's/^ *versionCode = ([0-9]+)$/\1/p' "$GRADLE_FILE")
NEW_CODE=$(( (CURRENT_CODE > SERVER_CODE ? CURRENT_CODE : SERVER_CODE) + 1 ))

echo "==> 版本 ${VERSION}（versionCode ${NEW_CODE}）"
sed -i '' -E "s/^( *versionCode = )[0-9]+$/\1$NEW_CODE/; s/^( *versionName = )\"[^\"]*\"$/\1\"$VERSION\"/" "$GRADLE_FILE"

echo "==> 打包"
(cd "$ROOT" && ./gradlew -q :app:assembleRelease)
APK="$ROOT/app/build/outputs/apk/release/app-release.apk"
NAME="Evolve-v$VERSION.apk"

mkdir -p "$DEST"
cp "$APK" "$DEST/$NAME"

TMP="$(mktemp -d)"
cp "$APK" "$TMP/$NAME"
python3 - "$TMP" "$NAME" "$NEW_CODE" "$VERSION" "$NOTES" <<'PY'
import hashlib, json, os, sys
tmp, name, code, version, notes = sys.argv[1:]
path = os.path.join(tmp, name)
info = {
    "version_code": int(code),
    "version_name": version,
    "notes": notes,
    "file": name,
    "size": os.path.getsize(path),
    "sha256": hashlib.sha256(open(path, "rb").read()).hexdigest(),
}
json.dump(info, open(os.path.join(tmp, "latest.json"), "w"), ensure_ascii=False, indent=2)
PY

echo "==> 上传到服务器"
gcloud compute scp --zone "$ZONE" "$TMP/$NAME" "$TMP/latest.json" "$VM:/tmp/"
gcloud compute ssh "$VM" --zone "$ZONE" --command "\
    set -e; D=/opt/evolve/data/releases; sudo mkdir -p \$D; \
    sudo find \$D -name '*.apk' ! -name '$NAME' -delete; \
    sudo mv /tmp/$NAME /tmp/latest.json \$D/; sudo chown -R evolve:evolve \$D; ls -lh \$D"
rm -rf "$TMP"

echo
echo "发布完成 ✓  $NAME"
echo "  桌面：$DEST/$NAME"
echo "  手机上打开 Evolve 就会提示更新。记得提交 app/build.gradle.kts 的版本号改动。"
