#!/bin/sh
set -eu
cd "$(dirname "$0")/../../../lean"
tool=$(lean --print-prefix)
case "${1-}" in
    "")
        set -- bwrap --unshare-all --cap-drop ALL ;;
    --system-sandbox)
        set -- sudo -n /usr/bin/bwrap --unshare-net --unshare-ipc --unshare-pid --unshare-uts ;;
    *) exit 2 ;;
esac
set -- "$@" --die-with-parent --new-session --clearenv \
    --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
    --proc /proc --dev /dev --tmpfs /tmp --ro-bind "$tool" /tool \
    --ro-bind "$PWD/.lake/build/lib/lean" /objects \
    --ro-bind "$PWD/CheckProtocol.lean" /CheckProtocol.lean \
    --setenv LEAN_PATH /objects --setenv LEAN_NUM_THREADS 2 --setenv PATH /tool/bin:/usr/bin --
if [ "$1" = sudo ]; then
    set -- "$@" /usr/bin/setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs
fi
exec "$@" /tool/bin/lean -DwarningAsError=true --run /CheckProtocol.lean
