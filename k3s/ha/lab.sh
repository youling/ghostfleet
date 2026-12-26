#!/bin/bash
# Disposable Linux lab only. Never invoke on an enrolled host.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
binary=$(realpath "$1")
test -x "$binary"
exec env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin HOME=/tmp GOMAXPROCS=3 CHECK_EXPIRY="${CHECK_EXPIRY:-}" \
    unshare -mnpf --kill-child --mount-proc bash -seu -o pipefail -- "$here" "$binary" <<'LAB'
umask 077
test "$$" = 1
cd "$1"
mount -t tmpfs tmpfs /run
mount -t tmpfs tmpfs /tmp
mount -t tmpfs tmpfs /var/lib
mkdir -p /run/netns
mkdir /tmp/etc
cp /etc/{passwd,group,hosts,nsswitch.conf,services,protocols} /tmp/etc
mount --bind /tmp/etc /etc
mkdir -p /etc/rancher
mount -t tmpfs tmpfs /etc/rancher
cp "$2" /tmp/k3s
ip link add br0 type bridge
ip link set br0 up
for i in 1 2 3; do
    ip netns add n$i
    ip link add eth$i type veth peer name tailscale0 netns n$i
    ip link set eth$i master br0 up
    ip -n n$i link set lo up
    ip -n n$i link set tailscale0 up
    ip -n n$i addr add 100.80.0.$i/24 dev tailscale0
done

start(){
    local i=$1
    shift
    ip netns exec n$i unshare -m bash -ec '
        mount -t tmpfs tmpfs /run
        mount -t tmpfs tmpfs /etc/rancher
        mount -t tmpfs tmpfs /var/lib
        i=$1
        shift
        echo $$ >/tmp/pid$i
        exec /tmp/k3s server --disable-agent --flannel-backend=none --disable-network-policy \
            --disable=traefik,servicelb,coredns,local-storage,metrics-server --node-name=n$i \
            --node-ip=100.80.0.$i --advertise-address=100.80.0.$i --bind-address=100.80.0.$i \
            --data-dir=/tmp/k$i --write-kubeconfig=/tmp/c$i --disable-helm-controller \
            --etcd-disable-snapshots "$@"' bash "$i" "$@" >>/tmp/log$i 2>&1 </dev/null &
}
lab_url(){
    # Only the three synthetic interfaces created in this namespace.
    case "$1:$2" in
        [123]:6443|[123]:2380) printf '%s://100.80.0.%s:%s' https "$1" "$2" ;;
        *) exit 1 ;;
    esac
}
k(){
    local n=$1
    shift
    ip netns exec n$n /tmp/k3s kubectl --kubeconfig=/tmp/c$n \
        --server="$(lab_url "$n" 6443)" --request-timeout=4s "$@"
}
ready(){
    for t in $(seq 1 60); do
        if k "$1" get --raw=/readyz 2>/dev/null | grep -qx ok; then echo "ready $1"; return; fi
        sleep 1
    done
    echo "readiness failed $1"; exit 1
}
alive(){ kill -0 "$(cat /tmp/pid$1)" 2>/dev/null; }
stop(){
    kill -TERM "$(cat /tmp/pid$1)"
    for t in $(seq 1 30); do
        if ! alive "$1"; then echo "stopped $1"; return; fi
        sleep 1
    done
    exit 1
}
guard(){ ip netns exec n$1 python3 -B lab_peer.py "$1" "$2"; }
members(){
    local cert=/tmp/k$1/server/tls/etcd
    ip netns exec n$1 curl --http1.1 --max-time 5 -fsS --cacert "$cert/peer-ca.crt" \
        --cert "$cert/peer-server-client.crt" --key "$cert/peer-server-client.key" \
        "$(lab_url "$1" 2380)/members" | python3 -c '
import json, sys
members = json.load(sys.stdin)
ids = sorted({m["id"] for m in members if not m.get("isLearner", False)})
if len(ids) != 3 or len(members) != 3:
    raise SystemExit("expected three voters")
print(ids)'
}

start 1 --cluster-init
ready 1
for i in 2 3; do
    start "$i" --server "$(lab_url 1 6443)" --token-file /tmp/k1/server/token
    ready "$i"
done
original=$(members 1)
k 1 create -f - <<'EOF'
apiVersion: v1
kind: Node
metadata:
  name: fixture-worker
spec: {}
EOF
schedule(){
    k "$1" patch node fixture-worker --subresource=status --type=merge -p \
        "{\"status\":{\"capacity\":{\"cpu\":\"4\",\"memory\":\"1Gi\",\"pods\":\"50\"},\"allocatable\":{\"cpu\":\"4\",\"memory\":\"1Gi\",\"pods\":\"50\"},\"conditions\":[{\"type\":\"Ready\",\"status\":\"True\",\"lastHeartbeatTime\":\"$(date -u +%FT%TZ)\"}]}}"
    k "$1" patch node fixture-worker --type=merge -p '{"spec":{"taints":[]}}'
    k "$1" run "$2" --image=example.invalid/probe --restart=Never
    k "$1" wait pod/"$2" --for=condition=PodScheduled --timeout=40s
    test "$(k "$1" get pod "$2" -o jsonpath='{.spec.nodeName}')" = fixture-worker
}
for n in 1 2 3; do
    ip netns exec n$n nft -f - <<'EOF'
add table inet lab
add set inet lab gf_ha4 { type ipv4_addr . ipv4_addr; flags timeout; timeout 90s; }
add chain inet lab guard { type filter hook input priority -10; policy accept; }
add rule inet lab guard iifname "lo" counter return comment "preserve"
add rule inet lab guard iifname "tailscale0" ip saddr . ip daddr @gf_ha4 tcp dport { 2379, 2380, 6443 } return
add rule inet lab guard iifname "tailscale0" ip saddr . ip daddr @gf_ha4 udp dport 8472 return
add rule inet lab guard tcp dport { 2379, 2380, 6443 } drop
add rule inet lab guard udp dport 8472 drop
EOF
    guard "$n" 0
done
# Lose control on every member simultaneously. Cross the original kernel
# lease boundary while checking real writes from a different voter each round.
for round in 1 2 3 4 5 6; do
    for n in 1 2 3; do guard "$n" 4; done
    writer=$((round % 3 + 1))
    reader=$(((round + 1) % 3 + 1))
    test "$(members "$writer")" = "$original"
    k "$writer" create configmap "control-$round" --from-literal=round="$round"
    test "$(k "$reader" get configmap "control-$round" -o jsonpath='{.data.round}')" = "$round"
    echo "control outage: round=$round committed and read back"
    if [ "$round" != 6 ]; then sleep 20; fi
done
schedule 1 control-loss
test "$(k 2 get pod control-loss -o jsonpath='{.spec.nodeName}')" = fixture-worker
for n in 1 2 3; do guard "$n" 0; done
echo "control restored"
exercise(){
    local absent=$1 reboot=$2 live=$3
    echo "scenario absent=$absent reboot=$reboot live=$live"
    stop "$absent"
    guard "$live" "-$absent"; guard "$reboot" "-$absent"
    guard "$live" "$absent"; guard "$reboot" "$absent"
    ready "$live"; ready "$reboot"
    schedule "$live" "single-$absent"
    stop "$reboot"
    sleep 6
    if k "$live" get --raw=/readyz >/dev/null 2>&1; then echo unexpected-ready; exit 1; fi
    if k "$live" create configmap "denied-$absent" --from-literal=test=1 >/dev/null 2>&1; then
        echo unexpected-write; exit 1
    fi
    sleep 10
    guard "$live" "$absent"; guard "$reboot" "$absent"
    # Emulate service restart after loss of leader election, without rejoining.
    if ! alive "$live"; then echo "restart survivor $live"; start "$live"; fi
    start "$reboot"
    ready "$reboot"; ready "$live"
    test "$(members "$reboot")" = "$original"
    test "$(members "$live")" = "$original"
    echo "original voters retained"
    result=$(k "$live" get configmap "denied-$absent" --ignore-not-found -o name)
    test -z "$result"
    echo "denied-$absent absent after recovery"
    schedule "$reboot" "recovered-$absent"
    test "$(k "$live" get pod "recovered-$absent" -o jsonpath='{.spec.nodeName}')" = fixture-worker
    guard "$live" 0; guard "$reboot" 0; guard "$absent" 0
    start "$absent"
    ready "$absent"
    test "$(members "$absent")" = "$original"
    k "$absent" get pod "single-$absent" -o name
    echo "complete scenario $absent"
}
exercise 3 2 1
exercise 1 3 2
exercise 2 1 3
if [ -n "${CHECK_EXPIRY:-}" ]; then
    sleep 92
    ip netns exec n1 nft list set inet lab gf_ha4 > /tmp/readback
    if grep -q 'elements =' /tmp/readback; then exit 1; fi
    echo "expired"
fi
echo all-complete
LAB
