#!/usr/bin/env bash
# Tests and builds the Android app. It needs Ubuntu 24.04, or Docker from the fleet-tracker folder:
#   docker run --rm -v "$PWD/android:/src" ubuntu:24.04 bash /src/build.sh
# The result is android/out/motorpool.apk.
#
# With SITE, the app opens your address at once and asks nobody to type it:
#   docker run --rm -e SITE=https://fleet.yourcompany.in -v "$PWD/android:/src" ubuntu:24.04 bash /src/build.sh
# Then copy it to frontend/public/motorpool.apk, from where the site hands it out, and run: docker compose up -d --build web
#
# Phones install an update only when it is signed with the same key as before. The key is android/signing/motorpool.jks,
# with its password beside it. A first build makes them. Keep them safe, and out of Git.
set -euo pipefail
cd "$(dirname "$0")"
VERSION_CODE=2 VERSION_NAME=1.1 MIN_SDK=26 TARGET_SDK=34

if ! command -v javac curl unzip zip >/dev/null; then
    apt-get update -q && apt-get install -y -q --no-install-recommends openjdk-21-jdk-headless curl ca-certificates unzip zip
fi

mkdir -p lib signing
fetch() { # name, address, sha256
    [ -f "lib/$1" ] || curl -fsSL --retry 3 -o "lib/$1" "$2"
    echo "$3  lib/$1" | sha256sum -c --quiet
}
GOOGLE=https://dl.google.com/android/repository MAVEN=https://repo1.maven.org/maven2
fetch build-tools.zip $GOOGLE/build-tools_r35_linux.zip bd3a4966912eb8b30ed0d00b0cda6b6543b949d5ffe00bea54c04c81e1561d88
fetch platform.zip $GOOGLE/platform-34-ext7_r03.zip 16fdb74c55e59ae3ef52def135aec713508467bd56d7dabcd8c9be31fa8b20f3
fetch junit.jar $MAVEN/junit/junit/4.13.2/junit-4.13.2.jar 8e495b634469d64fb8acfa3495a065cbacc8a0fff55ce1e31007be4c16dc57d3
fetch hamcrest.jar $MAVEN/org/hamcrest/hamcrest-core/1.3/hamcrest-core-1.3.jar 66fdef91e9739348df7a096aa384a5685f4e875584cce89386a7a47251c4d8e9
fetch json.jar $MAVEN/org/json/json/20240303/json-20240303.jar 3cf6cd6892e32e2b4c1c39e0f52f5248a2f5b37646fdfbb79a66b46b618414ed
[ -d lib/tools ] || unzip -q lib/build-tools.zip -d lib/tools
[ -d lib/platform ] || unzip -q lib/platform.zip -d lib/platform
PATH="$(echo "$PWD"/lib/tools/*):$PATH"
ANDROID="$(echo lib/platform/*/android.jar)"

rm -rf work && mkdir -p work/gen work/classes work/tests out
SITE="${SITE:-}"
[[ "$SITE" =~ ^(https?://[A-Za-z0-9.:-]+)?$ ]] || { echo "SITE must look like https://fleet.yourcompany.in"; exit 1; }
cp -r app/src/main/res work/res
sed -i "s|\(name=\"site\"[^>]*>\)<|\1$SITE<|" work/res/values/site.xml
aapt2 compile --dir work/res -o work/res.zip
aapt2 link -o work/base.apk -I "$ANDROID" --manifest app/src/main/AndroidManifest.xml --java work/gen --auto-add-overlay \
    --min-sdk-version $MIN_SDK --target-sdk-version $TARGET_SDK --version-code $VERSION_CODE --version-name $VERSION_NAME work/res.zip

javac -nowarn -Xlint:-options --release 8 -encoding UTF-8 -cp "$ANDROID" -d work/classes $(find app/src/main/java work/gen -name '*.java')
javac -encoding UTF-8 -cp work/classes:lib/junit.jar:lib/json.jar -d work/tests $(find app/src/test -name '*.java')
java -cp work/tests:work/classes:lib/junit.jar:lib/hamcrest.jar:lib/json.jar org.junit.runner.JUnitCore app.motorpool.fleet.AddressTest app.motorpool.fleet.ReadingTest

d8 --release --min-api $MIN_SDK --lib "$ANDROID" --output work $(find work/classes -name '*.class')
(cd work && zip -q base.apk classes.dex)
zipalign -f -p 4 work/base.apk work/aligned.apk

if [ ! -f signing/motorpool.jks ]; then
    (umask 077; head -c 24 /dev/urandom | base64 | tr -d '/+=\n' > signing/password.txt)
    keytool -genkeypair -keystore signing/motorpool.jks -storepass:file signing/password.txt -alias motorpool -keyalg RSA -keysize 4096 -validity 10950 -dname "CN=Motorpool" 2>/dev/null
fi
apksigner sign --ks signing/motorpool.jks --ks-pass file:signing/password.txt --min-sdk-version $MIN_SDK --out out/motorpool.apk work/aligned.apk
apksigner verify --min-sdk-version $MIN_SDK --print-certs out/motorpool.apk | grep "certificate SHA-256"
rm -rf work
ls -l out/motorpool.apk
echo "Address built in: ${SITE:-none, the app asks for it}"
