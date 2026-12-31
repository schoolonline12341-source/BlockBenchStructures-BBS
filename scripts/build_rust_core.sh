#!/bin/sh
# Build the Rust core (crates/forge-core) in this offline-allowlisted sandbox.
#
# The sandbox can only reach pypi.org / files.pythonhosted.org / github.com,
# so the toolchain comes from PyPI wheels:
#   - rustc-bin : prebuilt rustc + cargo (put .../rust/bin on PATH)
#   - ziglang   : provides `python3 -m ziglang cc`, wrapped as /usr/local/bin/zigcc
#                 to act as the linker (rustc's self-contained lld is absent)
# zlib is linked from the system libz.so.1 via FFI (no crates.io needed).
set -eu

PY=python3

if ! "$PY" -c 'import rustc_bin' 2>/dev/null && ! command -v cargo >/dev/null 2>&1; then
    echo "installing rustc-bin + ziglang from PyPI ..."
    "$PY" -m pip install --break-system-packages rustc-bin ziglang
fi

if command -v cargo >/dev/null 2>&1; then
    RUSTBIN=$(command -v cargo)
else
    RUSTBIN=$("$PY" -c 'import rustc_bin, os; print(os.path.dirname(rustc_bin.__file__))')/bin/cargo
    export PATH="$(dirname "$RUSTBIN"):$PATH"
fi

if ! command -v zigcc >/dev/null 2>&1; then
    printf '#!/bin/sh\nexec %s -m ziglang cc "$@"\n' "$PY" > /usr/local/bin/zigcc
    chmod +x /usr/local/bin/zigcc
fi

echo "rustc: $(rustc --version)"
echo "cargo: $(cargo --version)"
cd "$(dirname "$0")/.."
cargo build --release
cargo test --release
echo "built: target/release/forge-core"
