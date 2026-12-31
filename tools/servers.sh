#!/bin/bash
# Starts the local test servers in the background and waits until they answer.
#   tools/servers.sh FOLDER         start; their Python packages go into FOLDER/venv
#   tools/servers.sh FOLDER stop    stop them again
set -e
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1"
root=$(cd "$1" && pwd)
if [ -f "$root/serve.pid" ] && kill -0 "$(cat "$root/serve.pid")" 2>/dev/null; then
    pid=$(cat "$root/serve.pid")
    [ "$2" = stop ] || { echo "already running as $pid"; exit 0; }
    kill "$pid"
    while kill -0 "$pid" 2>/dev/null; do sleep 0.1; done
fi
rm -f "$root/serve.pid"
[ "$2" = stop ] && exit 0
if [ ! -x "$root/venv/bin/wsgidav" ]; then
    python3 -m venv "$root/venv"
    "$root/venv/bin/pip" -q install pyftpdlib==2.2.0 pyOpenSSL==26.5.1 asyncssh==2.21.1 'moto[s3,server]==5.1.22' boto3==1.42.97 wsgidav==4.4.1 cheroot==11.1.2
fi
rm -f "$root/ready"
nohup "$root/venv/bin/python" -W ignore "$here/servers.py" "$root" > "$root/serve.log" 2>&1 &
pid=$!
echo $pid > "$root/serve.pid"
for _ in $(seq 150); do
    [ -f "$root/ready" ] && { echo "ready"; exit 0; }
    kill -0 $pid 2>/dev/null || break
    sleep 0.2
done
tail -5 "$root/serve.log"
exit 1
