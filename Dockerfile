# NovaCompte in server mode (NEWMONEY_MODE=server). Build from a clean export of the commit:
#   git archive HEAD | docker build -t newmoney:$(cat VERSION) -
# Same Python version (3.13.17) as the embedded Python of the Windows build ($PythonVersion in
# packaging/build.ps1); sqlcipher3 ships a manylinux wheel, so Python needs no build stage.
# The Microsoft Money import runs Java: a first stage ("money") builds the same runtime as the
# Windows build (packaging/build.ps1, Add-MoneyRuntime) and the final image copies the result.
# This build downloads the Temurin JDK image and three jars from Maven Central (checked by SHA-256).

# Stage "money": compile MnyExtract, fetch the three libraries, reduce the JDK with jlink.
# Same JDK as the Windows build (Temurin 21.0.13+9, "release" file of tools/mny/.runtime/jdk): raise
# both together. The tag is unverified until the first build.
FROM eclipse-temurin:21.0.13_9-jdk-noble AS money
# curl is installed here only (this stage never reaches the final image) so the build does not
# depend on what the base image happens to contain.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
# Same versions and SHA-256 as the jars of tools/mny/.runtime/lib. A mismatch fails the build
# before any of the three files is used.
RUN mkdir lib \
    && cd lib \
    && curl -fsSLO https://repo1.maven.org/maven2/com/healthmarketscience/jackcess/jackcess/5.0.4/jackcess-5.0.4.jar \
    && curl -fsSLO https://repo1.maven.org/maven2/com/healthmarketscience/jackcess/jackcess-encrypt/5.0.2/jackcess-encrypt-5.0.2.jar \
    && curl -fsSLO https://repo1.maven.org/maven2/org/bouncycastle/bcprov-jdk18on/1.86/bcprov-jdk18on-1.86.jar \
    && printf '%s\n' \
        '19a7494a56f439a57fda85c059b019b665802085cec5ae8186d1e028cc1bdfbc  jackcess-5.0.4.jar' \
        '6dbb05c767a15edd33fad0ca1d054767e71992748f2cba11d227bac00d4e648d  jackcess-encrypt-5.0.2.jar' \
        '2af190b300cbb0b35e248ccf5f4a06b6072030aeb3da7a98ec73abe5b4cb371f  bcprov-jdk18on-1.86.jar' \
        > SHA256SUMS \
    && sha256sum -c SHA256SUMS \
    && rm SHA256SUMS
COPY tools/mny/MnyExtract.java ./MnyExtract.java
COPY packaging/licenses ./licenses
# Same steps and module list as Add-MoneyRuntime ($JreModules in packaging/build.ps1). jlink
# --strip-debug needs objcopy on Linux, so only the Java debug attributes are stripped here.
RUN mkdir classes \
    && javac --release 21 -encoding UTF-8 -cp "lib/*" -d classes MnyExtract.java \
    && jar --create --file MnyExtract.jar -C classes . \
    && jlink --module-path "$JAVA_HOME/jmods" --add-modules java.base,java.naming,java.scripting,java.sql,java.xml,jdk.charsets,jdk.localedata \
        --include-locales=en,fr --strip-java-debug-attributes --no-header-files --no-man-pages \
        --compress=zip-6 --output jre \
    && cp "$JAVA_HOME/NOTICE" licenses/Temurin-NOTICE.txt

FROM python:3.13.17-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    NEWMONEY_MODE=server \
    NEWMONEY_DATA_DIR=/data \
    NEWMONEY_SETTINGS=/tmp/newmoney-settings.json

WORKDIR /app

# Desktop-only packages (tests, browser driver, tray icon) are left out of the image. constraints.txt
# gives the libraries they pull in the versions the tests ran with, not the newest of the day.
COPY requirements.txt constraints.txt /tmp/
RUN grep -viE '^(pytest|playwright|pystray|pillow)==' /tmp/requirements.txt > /tmp/requirements-server.txt \
    && pip install --only-binary=:all: -r /tmp/requirements-server.txt -c /tmp/constraints.txt \
    && rm /tmp/requirements.txt /tmp/requirements-server.txt /tmp/constraints.txt

# Same whitelist as packaging/build.ps1, without launcher/ (Windows only). The Money runtime
# (money/jre, money/lib, money/MnyExtract.jar) and the licence texts come from the "money" stage,
# in the layout that backend/services/mny_extract.find_runtime reads under the application root.
# They stay root-owned and world-readable (755/644): the user newmoney (uid 1000) only runs them.
COPY backend ./backend
COPY frontend ./frontend
COPY VERSION README.md LICENSE ./
COPY docs/demarrage.md docs/guide-utilisateur.md docs/architecture.md docs/developpeur.md ./docs/
COPY docs/en/demarrage.md docs/en/guide-utilisateur.md ./docs/en/
COPY --from=money /build/jre /app/money/jre
COPY --from=money /build/lib/ /app/money/lib/
COPY --from=money /build/MnyExtract.jar /app/money/MnyExtract.jar
COPY --from=money /build/licenses/ /app/licenses/

RUN useradd --uid 1000 --create-home newmoney \
    && mkdir /data \
    && chown newmoney:newmoney /data
USER newmoney

VOLUME /data
EXPOSE 8000

# No curl in the slim image: a loopback request from Python (allowed even behind a proxy list).
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]

CMD ["python", "-m", "backend.serve", "--host", "0.0.0.0", "--port", "8000"]
