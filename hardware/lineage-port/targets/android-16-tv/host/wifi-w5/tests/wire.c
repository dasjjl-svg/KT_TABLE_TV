// SPDX-License-Identifier: GPL-2.0-only
#define main unused_kernel_suite_main
#include "test_proof.c"
#undef main

/* Use the kernel policy and its real sysfs formatter, with mock clocks and sysfs_emit. */
int main(void) {
    char line[80];
    for (int scenario=0; scenario<5; ++scenario) {
        setup();
        clock_ns += (u64)scenario * 50000000000ULL;
        if (scenario==3) {
            mg.u.auth.auth_alg=auth.algorithm=WLAN_AUTH_OPEN;
            mg.u.auth.auth_transaction=auth.expected_transaction=2;
        }
        if (scenario==4) mg.u.auth.status_code=17;
        RX(scenario==1 ? 37 : 30, 2447);
        if (scenario==2) rx_clear(IEEE80211_STYPE_ASSOC_RESP);
        int n=ct1105_auth30_ops.get(line,NULL);
        assert(n>0 && n==(int)strlen(line));
        assert(fwrite(line,1,n,stdout)==(size_t)n);
    }
    return 0;
}
