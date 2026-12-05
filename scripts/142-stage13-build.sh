#!/usr/bin/env bash
# Run in the CUDA 12 builder with the Stage 13 checkout and build volume at /stage13.
set -euo pipefail

root=/stage13
source_dir="$root/source"
build_dir="$root/build"
cmake=/opt/strata/.venv/bin/cmake
ninja=/opt/strata/.venv/bin/ninja
python=/opt/strata/.venv/bin/python

case "${1:-}" in
    0.1.67) ref=d46f5f268f8ed797e83a5c63a69bffbd7a581cf6 ;;
    0.1.73) ref=781d7d55abe30e99eb9394a8601f68536cf99f6c ;;
    *) echo "Usage: $0 {0.1.67|0.1.73} [jobs]" >&2; exit 2 ;;
esac
version=$1
jobs=${2:-6}
[[ $jobs =~ ^[1-9][0-9]*$ ]] || { echo "Invalid job count: $jobs" >&2; exit 2; }
[[ $(git -C "$source_dir" rev-parse HEAD) == "$ref" ]]
grep -Fq "project(strata VERSION $version " "$source_dir/engine/CMakeLists.txt"

nvcc --version
nvcc --version | grep 'release 12\.'
"$cmake" --version
"$ninja" --version
git -C "$source_dir" rev-parse HEAD 'HEAD^{tree}'
git -C "$source_dir" status --porcelain
git -C "$source_dir" diff --binary HEAD | sha256sum

mkdir -p "$build_dir"
if [[ -f "$build_dir/.stage13-ref" && $(<"$build_dir/.stage13-ref") != "$ref" ]]; then
    echo "Use a separate Stage 13 build directory for each engine ref." >&2
    exit 2
fi
printf '%s\n' "$ref" > "$build_dir/.stage13-ref"
"$cmake" -S "$source_dir/engine" -B "$build_dir" -G Ninja \
    -DCMAKE_MAKE_PROGRAM="$ninja" -DPython3_EXECUTABLE="$python" \
    -DCMAKE_BUILD_TYPE=Release -DSTRATA_ENABLE_CUDA=ON \
    -DSTRATA_EXPERIMENTAL_SM60=ON -DCMAKE_CUDA_ARCHITECTURES=70 \
    -DSTRATA_BUILD_TESTS=ON

"$cmake" --build "$build_dir" --parallel "$jobs" --target \
    strata iq_avx2_parity q2_bitplane_parity quant_parity type_geometry_oracle \
    native_expert_parity native_multi_parity gr_write_norm_parity \
    qsa_prompt_attn_parity dflash2_q4_parity

sha256sum "$build_dir/strata"
