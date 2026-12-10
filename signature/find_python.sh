#!/bin/sh
# Prints a Python 3.8+ for `make web-setup` and `make web` (Linux, macOS, WSL).
# Tries the interpreter given as $1 (the Makefile's PYTHON=), then every python3, python and py
# on PATH. Windows "app execution alias" stubs fail the version check and are skipped.
# Prints nothing and exits 1 if none works.
IFS='
'
for p in $1 $(which -a python3 python py 2>/dev/null) python3 python py; do
    if "$p" -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1; then
        printf '%s\n' "$p"
        exit 0
    fi
done
exit 1
