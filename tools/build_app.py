"""Build the phone app (android/) and put the APK where the server offers it (/app → data/app/karaoke-mic.apk).

    .venv\\Scripts\\python tools\\build_app.py

Needs JDK 17 and the Android SDK (ANDROID_HOME); Gradle comes through the project's wrapper. The release key is
android/keystore/ (not in git: every installation has its own). The first build makes it — keep it: an app signed with
another key cannot be installed over this one, phones would have to uninstall the app first."""
from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANDROID = ROOT / "android"
APK = ANDROID / "app" / "build" / "outputs" / "apk" / "release" / "app-release.apk"
KEYS = ANDROID / "keystore"          # karaoke-mic.jks + keystore.properties, read by app/build.gradle.kts
ALIAS = "karaoke-mic"


def keytool() -> str:
    home = os.environ.get("JAVA_HOME")
    exe = Path(home, "bin", "keytool.exe" if os.name == "nt" else "keytool") if home else None
    found = str(exe) if exe and exe.exists() else shutil.which("keytool")
    if not found:
        raise SystemExit("не найден keytool: нужен JDK 17 (JAVA_HOME или keytool в PATH)")
    return found


def ensure_key(keys: Path = KEYS) -> bool:
    """The release key: made once with a random password (keystore.properties); True if made now."""
    jks, props = keys / f"{ALIAS}.jks", keys / "keystore.properties"
    if jks.exists() and props.exists():
        return False
    if jks.exists() or props.exists():
        raise SystemExit(f"в {keys} есть только один из файлов {jks.name} / {props.name} — верните второй "
                         "(без пары ключ не открыть) или уберите оба, чтобы создать новый ключ")
    keys.mkdir(parents=True, exist_ok=True)
    password = secrets.token_urlsafe(24)
    env = dict(os.environ, KARAOKE_KEY_PASSWORD=password)     # not on the command line: other programs can see that
    subprocess.run([keytool(), "-genkeypair", "-keystore", str(jks), "-storetype", "PKCS12", "-alias", ALIAS,
                    "-keyalg", "RSA", "-keysize", "3072", "-validity", "10000", "-dname", "CN=Cat RaOke",
                    "-storepass:env", "KARAOKE_KEY_PASSWORD", "-keypass:env", "KARAOKE_KEY_PASSWORD"],
                   env=env, check=True, stdout=subprocess.DEVNULL)
    props.write_text("# release signing key of the phone app (keep it: without it the installed app cannot be updated)\n"
                     f"password={password}\n", encoding="utf-8")
    print(f"создан ключ подписи приложения: {keys} — сохраните эту папку (в git её нет); без неё обновить "
          "приложение на телефонах не получится, только удалить и поставить заново")
    return True


def main() -> int:
    sys.path.insert(0, str(ROOT))
    from karaoke.config import load_settings

    ensure_key()
    gradlew = ANDROID / ("gradlew.bat" if os.name == "nt" else "gradlew")
    r = subprocess.run([str(gradlew), "--console=plain", "assembleRelease"], cwd=ANDROID)
    if r.returncode or not APK.exists():
        print("сборка не удалась")
        return 1
    gradle = (ANDROID / "app" / "build.gradle.kts").read_text(encoding="utf-8")
    version = re.search(r'versionName\s*=\s*"([^"]+)"', gradle)
    dest = load_settings().db_path.parent / "app" / "karaoke-mic.apk"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    shutil.copyfile(APK, tmp)
    tmp.replace(dest)                    # a phone downloading right now gets the old file or the new one, whole
    print(f"готово: {dest} ({dest.stat().st_size / 1e6:.2f} МБ, версия {version.group(1) if version else '?'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
