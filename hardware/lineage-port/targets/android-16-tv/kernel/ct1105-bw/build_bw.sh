# Sourced by the CT1105-SB guest build program right after it has built the released kernel.
# Uses its variables ($K source, $O output, $T input files) and its check_file and build_lp.

# The tree and the toolchain are proven first: same bytes as the released CT1105-SB kernel.
check_file ec28c08a1b309117877bd32b7129d38cf1be755c361a9a3cca99fbe9dd42ae54 "$T/Image"
check_file ee44b6e01626ef88870f94cdada24d5e83907d04b6e0870b81a907df5d80edc4 "$T/config"
check_file d42d51b69a123ba4a18119a2cba0d01591c603adf60c3a5bd090c0a5012c2941 "$T/vmlinux.symvers"
echo PASS-SB-RELEASE
mkdir "$T/bw"
cp "$T/vmlinux.symvers" "$T/bw/sb.symvers"

for change in "$T"/bw-source/000?-*.patch; do
    patch -p1 --batch --forward -F 0 < "$change"
done
cp "$T/bw-source/ct1105_bw_keys.c" drivers/input/misc/
cat "$T/bw-source/ct1105_bw.fragment" >> "$O/.config"
KCONFIG_CONFIG="$O/.config" make O="$O" ARCH=arm64 LLVM=1 HOSTCC=host-clang HOSTCXX=host-clang++ \
    KCFLAGS="-D__ANDROID_COMMON_KERNEL__" olddefconfig
cp "$O/.config" "$T/f2fs-expected"
build_lp "$(cat "$T/bw-source/version")" "$(cat "$T/bw-source/stamp")"
check_file ca60fcab2f26fc2a9bc8a924fac68d416ee32353f9cea7a499274f358fdc3153 "$O/certs/signing_key.x509"
cp "$O/arch/arm64/boot/Image" "$O/System.map" "$O/vmlinux.symvers" "$O/certs/signing_key.x509" "$T/bw/"
cp "$O/.config" "$T/bw/config"
echo PASS-BW
