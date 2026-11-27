#!/usr/bin/env bash
set -euo pipefail

TMP_BIND="/data/data/com.termux/files/usr/tmp/cdocker_live_www_$$"
mkdir -p "$TMP_BIND"
echo "HELLO_CDOCKER_HTTP_AND_BIND" > "$TMP_BIND/index.html"

cleanup() {
  cdocker rm -f live-web >/dev/null 2>&1 || true
  cdocker-compose -f ./examples/compose-example.yaml -p live-cmp down -v >/dev/null 2>&1 || true
  rm -rf "$TMP_BIND"
}
trap cleanup EXIT

echo "=== 1. SECURITY GUARDRAILS ==="
if cdocker run --rm -v /system:/mnt alpine:latest ls /mnt 2>/dev/null; then
  echo "FAIL: /system bind was not blocked!"; exit 1
else
  echo "OK: /system bind blocked"
fi
if cdocker run --rm --privileged alpine:latest true 2>/dev/null; then
  echo "FAIL: --privileged was not blocked!"; exit 1
else
  echo "OK: --privileged blocked by default"
fi

echo "=== 2. BIND MOUNT + PORT FORWARDING (-p HOST:CONT) + ANDROID SHIELD ==="
read -r HOST_PORT CONT_PORT < <(python3 -c '
import socket
s1 = socket.socket(); s1.bind(("127.0.0.1", 0)); p1 = s1.getsockname()[1]
s2 = socket.socket(); s2.bind(("127.0.0.1", 0)); p2 = s2.getsockname()[1]
s1.close(); s2.close()
print(p1, p2)
')
echo "Using ports HOST_PORT=$HOST_PORT -> CONT_PORT=$CONT_PORT"
cat > "$TMP_BIND/serve.sh" << 'EOF'
#!/bin/sh
while IFS= read -r line; do
  line=$(printf '%s' "$line" | tr -d '\r')
  [ -z "$line" ] && break
done
BODY=$(cat /www/index.html)
LEN=${#BODY}
printf 'HTTP/1.1 200 OK\r\nContent-Length: %s\r\nConnection: close\r\n\r\n%s' "$LEN" "$BODY"
EOF
chmod +x "$TMP_BIND/serve.sh"
cdocker run -d --name live-web -p "${HOST_PORT}:${CONT_PORT}" -v "$TMP_BIND:/www" alpine:latest \
  /bin/sh -c "echo 'LIVE_WEB_BOOT'; exec nc -lk -p ${CONT_PORT} -e /bin/sh /www/serve.sh"
sleep 2
echo "=== live-web logs ==="
cdocker logs live-web || true

HTTP_RESP=$(curl -fsS "http://127.0.0.1:${HOST_PORT}/index.html")
echo "HTTP_RESP=$HTTP_RESP"
test "$HTTP_RESP" = "HELLO_CDOCKER_HTTP_AND_BIND"

echo "=== 3. EXEC + ANDROID SHIELD CHECK + RW BIND + BASH->SH FALLBACK ==="
SYS_CONTENTS=$(cdocker exec live-web sh -c 'ls -A /system')
DATA_CONTENTS=$(cdocker exec live-web sh -c 'ls -A /data')
test -z "$SYS_CONTENTS" || { echo "FAIL: /system leaked: $SYS_CONTENTS"; exit 1; }
test -z "$DATA_CONTENTS" || { echo "FAIL: /data leaked: $DATA_CONTENTS"; exit 1; }
echo "OK: /system and /data are completely empty/shielded inside container"

cdocker exec live-web sh -c 'echo "WRITTEN_BY_GUEST" > /www/from_guest.txt'
test "$(cat "$TMP_BIND/from_guest.txt")" = "WRITTEN_BY_GUEST"
echo "OK: bidirectional bind mount verified"

FALLBACK_OUT=$(cdocker exec live-web bash -c 'echo BASH_FALLBACK_OK' | tr -d '\r')
echo "FALLBACK_OUT=$FALLBACK_OUT"
test "$FALLBACK_OUT" = "BASH_FALLBACK_OK"

echo "=== 4. PS / LOGS (-f) / INSPECT / STATS / PORT / STOP / START / RESTART / RM ==="
cdocker ps
cdocker ps -a
cdocker logs -n 5 live-web
timeout 2 cdocker logs -f live-web || true
cdocker inspect live-web | head -n 15
cdocker stats --no-stream live-web
cdocker port live-web "${CONT_PORT}/tcp"
cdocker stop live-web
cdocker start live-web
sleep 1
cdocker restart live-web
sleep 1
cdocker rm -f live-web

echo "=== 5. BUILD / PULL / IMAGES / RMI / SYSTEM PRUNE -a ==="
cdocker build -t cdocker-live-img:1.0 ./examples/hello
cdocker pull alpine:latest
cdocker images
cdocker rmi cdocker-live-img:1.0
cdocker system prune -a -f

echo "=== 6. CDOCKER-COMPOSE FULL CHEATSHEET (up -d, --build, --force-recreate, logs -f, down -v) ==="
cdocker-compose -f ./examples/compose-example.yaml -p live-cmp config --services
cdocker-compose -f ./examples/compose-example.yaml -p live-cmp up -d --build
sleep 1
cdocker-compose -f ./examples/compose-example.yaml -p live-cmp ps
cdocker-compose -f ./examples/compose-example.yaml -p live-cmp exec web sh -c 'ls -A /system && echo COMPOSE_EXEC_OK'
cdocker-compose -f ./examples/compose-example.yaml -p live-cmp logs -n 5 web
timeout 2 cdocker-compose -f ./examples/compose-example.yaml -p live-cmp logs -f web || true
cdocker-compose -f ./examples/compose-example.yaml -p live-cmp restart web
cdocker-compose -f ./examples/compose-example.yaml -p live-cmp run --rm db echo ONE_OFF_OK
cdocker-compose -f ./examples/compose-example.yaml -p live-cmp up -d --force-recreate
cdocker-compose -f ./examples/compose-example.yaml -p live-cmp down -v

echo "=== ALL_LIVE_CHECKS_PASSED ==="
