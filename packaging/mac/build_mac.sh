#!/bin/bash
# Build NovaCompte.app (Apple silicon) and its disk image. Runs on a Mac, by hand or on GitHub
# (.github/workflows/mac.yml). Same rules as packaging/build.ps1: the code comes from a commit, through a
# whitelist; every download is checked; the result is checked clean, and its libraries against the licence page.
#
# Usage: packaging/mac/build_mac.sh <commit> <output folder> [version]
# The output folder must not hold an earlier build (stage/ or work/): the script deletes nothing it did not make.
# Needs JAVA_HOME (Temurin 21) and a python3 that has the libraries of requirements.txt (for the checks).
# Output: NovaCompte-<version>-mac.dmg and its .sha256; the application itself stays in <output folder>/stage.
set -euo pipefail

REF="$1"
mkdir -p "$2"
OUT="$(cd "$2" && pwd)"
cd "$(dirname "$0")/../.."
HERE="packaging/mac"

PY_NAME="cpython-3.13.18+20261215-aarch64-apple-darwin-install_only_stripped.tar.gz"
PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20261215/${PY_NAME/+/%2B}"
PY_SHA="d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8"
JRE_MODULES="java.base,java.naming,java.scripting,java.sql,java.xml,jdk.charsets,jdk.localedata"
# The same list as $AppFiles of build.ps1.
APP_FILES=(backend frontend launcher VERSION README.md LICENSE docs/demarrage.md docs/guide-utilisateur.md
    docs/architecture.md docs/developpeur.md docs/en/demarrage.md docs/en/guide-utilisateur.md)

APP="$OUT/stage/NovaCompte.app"
RES="$APP/Contents/Resources"
PY="$RES/python/bin/python3"
LIB="$RES/python/lib/python3.13"
if [[ -e "$OUT/stage" || -e "$OUT/work" ]]; then
    echo "Le dossier $OUT contient déjà une construction : choisissez un dossier vide."
    exit 1
fi
mkdir -p "$RES" "$APP/Contents/MacOS" "$OUT/work"

echo "== Code du commit $(git rev-parse --short "$REF^{commit}")"
git archive "$REF" "${APP_FILES[@]}" | tar -x -C "$RES"
VERSION="${3:-$(tr -d '[:space:]' < "$RES/VERSION")}"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?$ ]] || { echo "Version invalide : $VERSION"; exit 1; }
echo "$VERSION" > "$RES/VERSION"
echo "Version construite : $VERSION"

echo "== Python portable"
curl -fsSL -o "$OUT/work/python.tar.gz" "$PY_URL"
echo "$PY_SHA  $OUT/work/python.tar.gz" | shasum -a 256 -c -
tar -xzf "$OUT/work/python.tar.gz" -C "$RES"

echo "== Bibliothèques"
# pystray and Pillow draw the icon near the clock of Windows; pytest and playwright are test tools.
grep -viE '^(pytest|playwright|pystray|pillow)' requirements.txt > "$OUT/work/requirements-app.txt"
"$PY" -m pip install --disable-pip-version-check --no-input --no-compile --only-binary=:all: \
    -r "$OUT/work/requirements-app.txt" -c constraints.txt

echo "== Démarreur"
install_name_tool -id @rpath/libpython3.13.dylib "$RES/python/lib/libpython3.13.dylib" 2>/dev/null
clang -O2 -Wall -Werror -arch arm64 -mmacosx-version-min=14.0 -I "$RES/python/include/python3.13" \
    -L "$RES/python/lib" -lpython3.13 -Wl,-rpath,@executable_path/../Resources/python/lib \
    -o "$APP/Contents/MacOS/NovaCompte" "$HERE/starter.c"
sed "s/@NUMERIC_VERSION@/${VERSION%%-*}/" "$HERE/Info.plist" > "$APP/Contents/Info.plist"
plutil -lint "$APP/Contents/Info.plist"
cp "$HERE/NovaCompte.icns" "$RES/NovaCompte.icns"

echo "== Extension Claude Desktop"
(cd "$RES" && "$PY" -B -m backend.mcp.desktop_extension "$RES/Claude Desktop")

echo "== Java de la reprise Money"
mkdir -p "$RES/money/lib" "$OUT/work/classes"
MAVEN=https://repo1.maven.org/maven2
curl -fsSL --output-dir "$RES/money/lib" --remote-name-all \
    "$MAVEN/com/healthmarketscience/jackcess/jackcess/5.0.4/jackcess-5.0.4.jar" \
    "$MAVEN/com/healthmarketscience/jackcess/jackcess-encrypt/5.0.2/jackcess-encrypt-5.0.2.jar" \
    "$MAVEN/org/bouncycastle/bcprov-jdk18on/1.86/bcprov-jdk18on-1.86.jar"
(cd "$RES/money/lib" && shasum -a 256 -c - <<'SUMS'
19a7494a56f439a57fda85c059b019b665802085cec5ae8186d1e028cc1bdfbc  jackcess-5.0.4.jar
6dbb05c767a15edd33fad0ca1d054767e71992748f2cba11d227bac00d4e648d  jackcess-encrypt-5.0.2.jar
2af190b300cbb0b35e248ccf5f4a06b6072030aeb3da7a98ec73abe5b4cb371f  bcprov-jdk18on-1.86.jar
SUMS
)
git show "$REF:tools/mny/MnyExtract.java" > "$OUT/work/MnyExtract.java"
"$JAVA_HOME/bin/javac" --release 21 -encoding UTF-8 -cp "$RES/money/lib/*" -d "$OUT/work/classes" "$OUT/work/MnyExtract.java"
"$JAVA_HOME/bin/jar" --create --file "$RES/money/MnyExtract.jar" -C "$OUT/work/classes" .
"$JAVA_HOME/bin/jlink" --module-path "$JAVA_HOME/jmods" --add-modules "$JRE_MODULES" --include-locales=en,fr \
    --strip-debug --no-header-files --no-man-pages --compress=zip-6 --output "$RES/money/jre"

echo "== Licences"
mkdir -p "$RES/licenses"
cp packaging/licenses/* "$HERE/Python-portable-LICENCES.txt" "$RES/licenses/"
cp "$JAVA_HOME/NOTICE" "$RES/licenses/Temurin-NOTICE.txt"

echo "== Ménage"
# What only serves to build or to test, and the window toolkit NovaCompte does not use.
rm -rf "${RES:?}"/python/{include,share} "${RES:?}"/python/lib/{pkgconfig,tcl*,tk*,itcl*,thread*,libtcl*,libtk*}
rm -rf "${LIB:?}"/{idlelib,tkinter,turtledemo,ensurepip,test,lib2to3} "${LIB:?}"/config-* "${LIB:?}"/lib-dynload/_tkinter*
rm -rf "${LIB:?}"/site-packages/{pip,pip-*}
find "${RES:?}/python/bin" -mindepth 1 ! -name 'python3' ! -name 'python3.13' -delete
find "${RES:?}" -name '*.pyc' -type f -delete
find "${RES:?}" -name __pycache__ -type d -empty -delete
python3 packaging/check_clean.py "$RES"
python3 packaging/third_party.py --compare "$LIB/site-packages"
# Compiled now, since nothing may be written in the application later. Never compared with the source again
# (unchecked): the application is replaced whole at each version. Paths of this computer left out (-s).
"$PY" -m compileall -q -f -j 0 --invalidation-mode unchecked-hash -s "$RES" "$LIB" "$RES/backend" "$RES/launcher"

echo "== Signature locale"
# Apple silicon runs signed code only. This signature names nobody: macOS still warns at the first opening.
find "$APP" -type f \( -name '*.dylib' -o -name '*.so' -o -path '*/bin/*' \) -print0 \
    | xargs -0 -n 50 codesign --force --sign - 2>/dev/null
codesign --force --sign - "$APP"
codesign --verify --deep --strict "$APP"

echo "== Image disque"
DMG="$OUT/NovaCompte-$VERSION-mac.dmg"
ln -s /Applications "$OUT/stage/Applications"
# hdiutil sometimes answers "resource busy" while the system indexes the new files.
for attempt in 1 2 3; do
    hdiutil create -quiet -ov -volname "NovaCompte" -srcfolder "$OUT/stage" -format ULMO "$DMG" && break
    [[ $attempt == 3 ]] && exit 1
    sleep 5
done
hdiutil verify -quiet "$DMG"
(cd "$OUT" && shasum -a 256 "$(basename "$DMG")" | tee "$(basename "$DMG").sha256")
du -sh "$APP" "$DMG"
