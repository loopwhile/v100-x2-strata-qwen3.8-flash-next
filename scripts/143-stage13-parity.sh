#!/usr/bin/env bash
# Run in the same toolchain container used for scripts/142-stage13-build.sh.
set -euo pipefail

build=/stage13/build
tools=/stage13/source/tools
venv=/opt/strata/.venv/bin
export LC_ALL=C

case "${1:-}" in
    cpu)
        cd "$build"
        ldd ./strata
        cuobjdump --list-elf ./strata
        cuobjdump --dump-resource-usage libstrata_pf_own.a
        "$venv/ctest" --output-on-failure --no-tests=error --timeout 600 \
            -R '^(iq_avx2_parity|q2_bitplane_parity|quant_parity|type_geometry_oracle|isa_guard_check)$'
        ;;
    spills)
        "$venv/python" "$tools/check_cuda_spills.py" "$build/libstrata_pf_own.a"
        ;;
    native-multi)
        exec "$build/native_multi_parity"
        ;;
    expert)
        [[ $# == 2 && $2 =~ ^iq[234]_[a-z]+/(iq4_nl|q2_0)$ ]] || {
            echo "Specify one audited gate/up and down pair, such as iq3_s/iq4_nl." >&2
            exit 2
        }
        exec "$build/native_expert_parity" --synthetic "$2"
        ;;
    gr)
        exec "$build/gr_write_norm_parity"
        ;;
    dflash2-q4)
        exec "$build/dflash2_q4_parity"
        ;;
    qsa-small)
        exec "$build/qsa_prompt_attn_parity" 4096 128 1
        ;;
    qsa-8k)
        exec "$build/qsa_prompt_attn_parity" 8192 512 2
        ;;
    *)
        echo "Usage: $0 {cpu|spills|native-multi|expert GU/DOWN|gr|dflash2-q4|qsa-small|qsa-8k}" >&2
        exit 2
        ;;
esac
