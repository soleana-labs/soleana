#!/bin/sh
set -eu
cd "$(dirname "$0")/../../.."
tool=${SOLEANA_LEAN_PREFIX:-$(cd lean && lean --print-prefix)}
deps="${VIRTUAL_ENV:?activate the Python 3.12 environment}/lib/python3.12/site-packages"
batch=0
if [ "${1-}" = --batch ]; then batch=1; shift; fi
case "${1-}" in
    "") set -- bwrap --unshare-all --cap-drop ALL ;;
    --system-sandbox)
        set -- sudo -n /usr/bin/bwrap --unshare-net --unshare-ipc --unshare-pid --unshare-uts ;;
    *) exit 2 ;;
esac
set -- "$@" --die-with-parent --new-session --clearenv \
    --ro-bind /usr /usr --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
    --proc /proc --dev /dev --tmpfs /tmp \
    --perms 0755 --dir /deps --perms 0755 --dir /tool --perms 0755 --dir /tool/lib \
    --ro-bind "$tool/lib/lean" /tool/lib/lean \
    --ro-bind lean/.lake/build/lib/lean /objects \
    --ro-bind lean/.lake/build/bin/soleana-admission /kernel \
    --ro-bind "$deps/cryptography" /deps/cryptography \
    --ro-bind "$deps"/_cffi_backend.*.so /deps/_cffi_backend.so \
    --ro-bind fixtures/soleana/admission/reader.py /reader.py \
    --ro-bind fixtures/soleana/admission/codec.py /codec.py \
    --setenv BATCH "$batch" --setenv LEAN_PATH /objects --setenv LEAN_NUM_THREADS 2 --setenv PYTHONPATH /deps --
if [ "$1" = sudo ]; then
    set -- "$@" /usr/bin/setpriv --reuid=65534 --regid=65534 --clear-groups --no-new-privs
fi
exec "$@" /usr/bin/python3 -B -S /reader.py
