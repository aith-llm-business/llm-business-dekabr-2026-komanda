#!/bin/bash
# Запуск на одноразовых машинах GitHub Actions. Реестр ключей пользователя не меняется.
set -euo pipefail
out="$1"
test "${GITHUB_ACTIONS:-}" = true
case "$(uname -s)" in
    Darwin)
        # На выделенной машине создаётся отдельная разблокированная связка.
        store="$RUNNER_TEMP/sverka-ci.keychain-db"
        key="$(openssl rand -hex 32)"
        security create-keychain -p "$key" "$store"
        security unlock-keychain -p "$key" "$store"
        unset key
        security list-keychains -d user -s "$store"
        security default-keychain -d user -s "$store"
        mount="$RUNNER_TEMP/SverkaVolume"
        hdiutil attach -nobrowse -readonly -mountpoint "$mount" "$out"/*.dmg
        trap 'hdiutil detach "$mount" || true' EXIT
        bundle="$mount/Сверка.app/Contents"
        codesign --verify --strict --verbose=2 "$mount/Сверка.app"
        "$bundle/MacOS/Sverka" --smoke
        app="$bundle/Resources/app"
        ;;
    Linux)
        export XDG_RUNTIME_DIR="$RUNNER_TEMP/desktop"
        mkdir -m700 "$XDG_RUNTIME_DIR"
        openssl rand -hex 32 | gnome-keyring-daemon --unlock --components=secrets > /dev/null
        image="$out/Sverka-Linux-x64.AppImage"
        "$image" --appimage-extract-and-run --smoke
        (cd "$RUNNER_TEMP" && "$image" --appimage-extract >/dev/null)
        app="$RUNNER_TEMP/squashfs-root/usr/sverka"
        ;;
    *) exit 2 ;;
esac
py="$app/runtime/bin/python3"
"$py" -I -B -X utf8 packaging/unix/verify.py "$app"
(
  cd "$app"
  ./runtime/bin/node --input-type=module -e '
    import {getLlama} from "node-llama-cpp";
    const gpu = process.platform === "darwin" && process.arch === "arm64" ? "metal" : false;
    const llama = await getLlama({gpu, build:"never", skipDownload:true, progressLogs:false});
    console.log("llama.cpp OK", process.arch, llama.gpu);
    await llama.dispose();
  '
)
python3 -m pip install --disable-pip-version-check --target "$RUNNER_TEMP/pytest" --only-binary=:all: pytest==9.0.2
"$py" -I -B -X utf8 -c '
import sys
sys.path[:0] = sys.argv[1:3]
import review, pytest
sys.exit(pytest.main(["-q", "tests/test_posix_import.py", "tests/test_posix_storage.py"]))
' "$app" "$RUNNER_TEMP/pytest"
