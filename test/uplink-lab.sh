#!/bin/sh
# Disposable Linux lab only. Re-enter a fresh network namespace before any link changes.
set -eu
exec unshare -n -- /bin/sh -eu <<'LAB'
d=$(mktemp -d)
unshare -n -- sleep 90 &
peer=$!
trap 'kill "$peer" 2>/dev/null || true; rm -rf -- "$d"' EXIT
sleep 1
test "$(readlink /proc/$peer/ns/net)" != "$(readlink /proc/self/ns/net)"
switch() { nsenter -t "$peer" -n -- ip "$@"; }
switch link add br0 type bridge
switch addr add 192.0.2.1/24 dev br0
switch link set br0 up
for n in 0 1; do
  mkdir -p "$d/p$n/device"
  ip link add "p$n" type veth peer name "cable$n"
  ip link set "cable$n" netns "$peer"
  switch link set "cable$n" master br0
done
check() {
  python3 -B - "$d" "$1" "$2" <<'PY'
import sys
import time
from pathlib import Path
sys.path.insert(0, 'scripts')
import heartbeat
expected = dict(p0=sys.argv[2], p1=sys.argv[3])
for _ in range(20):
    ports = heartbeat.uplink_snapshot(sys_net=Path(sys.argv[1]))
    if ports == expected:
        break
    time.sleep(.1)
print(ports)
if ports != expected:
    raise SystemExit("unexpected local port state")
PY
  if [ "$1" = ROUTE_CANDIDATE ] || [ "$2" = ROUTE_CANDIDATE ]; then
    ping -n -I 192.0.2.2 -W 2 -c 1 192.0.2.1 >/dev/null
    nsenter -t "$peer" -n -- ping -n -W 2 -c 1 192.0.2.2 >/dev/null
    echo bidirectional-ok
  elif ping -n -W 1 -c 1 192.0.2.1 >/dev/null 2>&1; then
    exit 1
  fi
}
switch link set cable0 up
ip link set p0 up
ip addr add 192.0.2.2/24 dev p0
ip route add default via 192.0.2.1
check ROUTE_CANDIDATE ADMIN_DOWN
switch link set cable0 down
switch link set cable1 up
check NO_CARRIER ADMIN_DOWN
ip addr flush dev p0
ip link set p0 down
ip link add bond0 type bond mode active-backup miimon 50
ip link set p0 master bond0
ip link set p1 master bond0
ip link set bond0 up
ip addr add 192.0.2.2/24 dev bond0
ip route replace default via 192.0.2.1
sleep 1
check NO_CARRIER ROUTE_CANDIDATE
switch link set cable0 up
sleep 1
check STANDBY ROUTE_CANDIDATE
switch link set cable1 down
sleep 1
check ROUTE_CANDIDATE NO_CARRIER
switch link set cable0 down
sleep 1
check NO_CARRIER NO_CARRIER
LAB
