#!/bin/sh
# Build the Rust core (crates/forge-core).
#
# Portable by default: uses any system Rust toolchain (cargo on PATH) with the
# platform's default linker — this is what CI (GitHub runners) and normal
# machines use. No zigcc and no custom linker config is required or committed
# (the committed .cargo/config.toml that hardcoded linker=zigcc was removed in
# closeout C1).
#
# Sandbox-only fallback: this offline sandbox reaches only pypi.org /
# files.pythonhosted.org / github.com, so the toolchain comes from the PyPI
# `rustc-bin` wheel (cargo lives under the Python dist-packages `rust` dir).
# That wheel ships no self-contained lld and the sandbox has no usable system
# `ld`, so linking is routed through a `zigcc` wrapper (PyPI `ziglang` acting
# as a cc-compatible linker) via RUSTFLAGS — an environment variable set
# here, never a committed cargo config.
set -eu

PY=python3

if ! command -v cargo >/dev/null 2>&1; then
    if ! "$PY" -c 'import rustc_bin' 2>/dev/null; then
        echo "installing rustc-bin + ziglang from PyPI (sandbox fallback) ..."
        "$PY" -m pip install --break-system-packages rustc-bin ziglang
    fi
    RUSTBIN=$("$PY" -c 'import rustc_bin, os; print(os.path.dirname(rustc_bin.__file__))')/bin/cargo
    export PATH="$(dirname "$RUSTBIN"):$PATH"
fi

CARGO_BIN=$(command -v cargo)
RUSTC_WHEEL_DIR=$("$PY" -c 'import rustc_bin, os; print(os.path.dirname(rustc_bin.__file__))' 2>/dev/null || true)
case "$CARGO_BIN" in
    "$RUSTC_WHEEL_DIR"/*)
        # PyPI rustc-bin wheel in use (restricted sandbox): link via zigcc.
        if ! command -v zigcc >/dev/null 2>&1; then
            printf '#!/bin/sh\nexec %s -m ziglang cc "$@"\n' "$PY" > /usr/local/bin/zigcc 2>/dev/null \
                || printf '#!/bin/sh\nexec %s -m ziglang cc "$@"\n' "$PY" > ./zigcc
            chmod +x /usr/local/bin/zigcc 2>/dev/null || chmod +x ./zigcc
        fi
        export RUSTFLAGS="-C linker=zigcc -C link-self-contained=no"
        echo "sandbox fallback: RUSTFLAGS=$RUSTFLAGS"
        ;;
esac

echo "rustc: $(rustc --version)"
echo "cargo: $(cargo --version)"
cd "$(dirname "$0")/.."
cargo build --release
cargo test --release
echo "built: target/release/forge-core"
