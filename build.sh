#!/bin/bash
# Builds Longbox.apk with the Android tools from Ubuntu's package archive (no Gradle needed):
#   apt install aapt apksigner zipalign dalvik-exchange android-sdk-platform-23 android-framework-res openjdk-21-jdk
set -e
cd "$(dirname "$0")"
JAR=/usr/lib/android-sdk/platforms/android-23/android.jar
RES=/usr/share/android-framework-res/framework-res.apk
rm -rf build && mkdir -p build/classes
javac -nowarn -source 8 -target 8 -bootclasspath $JAR -d build/classes src/com/longbox/reader/*.java 2>&1 | grep -vE '^(Picked up|warning|Note)|^[0-9]+ warn' || true
[ -f build/classes/com/longbox/reader/MainActivity.class ] || { echo "Compile failed"; exit 1; }
dalvik-exchange --dex --min-sdk-version=24 --output=build/classes.dex build/classes 2>&1 | grep -v '^Picked up' || true
aapt package -f -M AndroidManifest.xml -S res -A assets -I $RES -F build/raw.apk -0 wasm -0 woff2
(cd build && aapt add raw.apk classes.dex >/dev/null)
zipalign -f 4 build/raw.apk build/aligned.apk
[ -f longbox.keystore ] || keytool -genkeypair -keystore longbox.keystore -storepass longbox -keypass longbox -alias longbox -keyalg RSA -keysize 2048 -validity 20000 -dname CN=Longbox 2>/dev/null
apksigner sign --ks longbox.keystore --ks-pass pass:longbox --min-sdk-version 24 --out Longbox.apk build/aligned.apk 2>&1 | grep -v '^Picked up' || true
apksigner verify --min-sdk-version 24 Longbox.apk 2>&1 | grep -v '^Picked up' || true
ls -la Longbox.apk
