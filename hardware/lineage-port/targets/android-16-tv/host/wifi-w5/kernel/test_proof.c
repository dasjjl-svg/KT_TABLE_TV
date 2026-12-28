// SPDX-License-Identifier: GPL-2.0-only
/* Host shims only. The policy under test is taken from the mac80211 board patch. */
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#include <string.h>
#include <sys/types.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
#define ETH_ALEN 6
#define NSEC_PER_SEC 1000000000ULL
#define NSEC_PER_MSEC 1000000ULL
#define TASK_COMM_LEN 16
#define DEFINE_SPINLOCK(n) pthread_mutex_t n = PTHREAD_MUTEX_INITIALIZER
#define spin_lock_bh(p) assert(pthread_mutex_lock(p)==0)
#define spin_unlock_bh(p) assert(pthread_mutex_unlock(p)==0)
#define WLAN_STATUS_ASSOC_REJECTED_TEMPORARILY 30
#define IEEE80211_STYPE_AUTH 0x00b0
#define IEEE80211_FCTL_STYPE 0x00f0
#define IEEE80211_STYPE_ASSOC_RESP 0x0010
#define IEEE80211_STYPE_REASSOC_RESP 0x0030
#define IEEE80211_STYPE_DEAUTH 0x00c0
#define IEEE80211_STYPE_DISASSOC 0x00a0
#define IEEE80211_SCTL_FRAG 0xf
#define WLAN_AUTH_OPEN 0
#define WLAN_AUTH_SAE 3
#define NL80211_IFTYPE_STATION 2
#define __kuid_val(x) (x)
#define current_euid() euid
#define get_task_comm(buf, unused) snprintf(buf, sizeof(buf), "%s", task_comm)
#define le16_to_cpu(v) (v)
#define ether_addr_copy(a,b) memcpy(a,b,ETH_ALEN)
#define ether_addr_equal(a,b) (!memcmp(a,b,ETH_ALEN))
#define is_valid_ether_addr(a) (!((a)[0] & 1) && memcmp(a,"\0\0\0\0\0",ETH_ALEN))
#define div_u64(a,b) ((a)/(b))
#define ktime_get_boottime_ns() clock_ns
#define net_eq(a,b) ((a)==(b))
#define dev_is_pci(d) ((d)->pci)
#define to_pci_dev(d) (&(d)->id)
#define dev_net(d) ((d)->ns)
#define dev_name(d) ((d)->name)
#define dev_driver_string(d) ((d)->driver)
#define ieee80211_vif_is_mld(v) ((v)->mld)
#define wiphy_dev(w) (w)
#define module_param_cb(name,op,data,mode) _Static_assert((mode)==0444, "mode")

static unsigned int euid;
static const char *task_comm;
static u64 clock_ns;
static int init_net, other_net;
static int sb, bw, hisi;
struct kernel_param { int dummy; };
struct kernel_param_ops { int (*get)(char *, const struct kernel_param *); };
struct pci_dev { int vendor, device; };
struct device { int pci; struct pci_dev id; const char *name, *driver; };
struct net_device { const char *name; int *ns; };
struct local { struct { struct device *wiphy; } hw; };
struct channel { u32 center_freq; };
struct bss { struct channel *channel; u8 bssid[6]; };
struct ieee80211_mgd_auth_data {
    int done, waiting, tries, link_id;
    struct bss *bss;
    u8 ap_addr[6];
    u16 algorithm, expected_transaction;
};
struct ieee80211_sub_if_data {
    struct { struct { struct ieee80211_mgd_auth_data *auth_data; } mgd; } u;
    struct local *local;
    struct net_device *dev;
    struct { int type, p2p, mld; u8 addr[6]; } vif;
};
struct ieee80211_mgmt {
    u16 frame_control, duration; u8 da[6],sa[6],bssid[6]; u16 seq_ctrl;
    union { struct { u16 auth_alg, auth_transaction, status_code; u8 variable[8]; } auth; } u;
};
_Static_assert(offsetof(struct ieee80211_mgmt, u.auth.variable)==30,"wire layout");

static int of_machine_is_compatible(const char *compat)
{
    if (!strcmp(compat,"kaonmedia,ct1105-sb")) return sb;
    if (!strcmp(compat,"kaonmedia,ct1105-bw")) return bw;
    assert(!strcmp(compat,"hisilicon,hi3798cv200"));
    return hisi;
}
static int sysfs_emit(char *buf,const char *fmt,...)
{
    if (!strcmp(fmt,"none\n")) return snprintf(buf,80,"none\n");
    assert(!strcmp(fmt,"v1 %llu %pM %u\n"));
    va_list args;
    va_start(args,fmt);
    unsigned long long t=va_arg(args,unsigned long long);
    const u8 *a=va_arg(args,u8 *);
    unsigned int mhz=va_arg(args,unsigned int);
    va_end(args);
    return snprintf(buf,80,"v1 %llu %02x:%02x:%02x:%02x:%02x:%02x %u\n",
                    t,a[0],a[1],a[2],a[3],a[4],a[5],mhz);
}
#include "proof.inc"
static void rx_clear(u16 fc)
{
#include "rx_switch.h"
}

static struct ieee80211_mgmt mg;
static struct ieee80211_sub_if_data vif;
static struct ieee80211_mgd_auth_data auth;
static struct device device;
static struct net_device netdev;
static struct local local;
static struct bss bss;
static struct channel ch;
static const u8 ap[6]={0x02,0xaa,0xbb,0xcc,0xdd,0xee};
static const u8 sta[6]={0x06,0x16,0x15,0x14,0x13,0x12};
static unsigned checks;
static void setup(void)
{
    euid=1000; task_comm="system_server"; sb=hisi=1; bw=0;
    clock_ns=987654321123456ULL;
    device=(struct device){1,{0x168c,0x003e},"0000:01:00.0","ath10k_pci"};
    netdev=(struct net_device){"wlan0",&init_net};
    local.hw.wiphy=&device;
    ch.center_freq=2447; bss.channel=&ch;
    auth=(struct ieee80211_mgd_auth_data){.tries=1,.link_id=-1,.bss=&bss,
                                          .algorithm=3,.expected_transaction=1};
    vif=(struct ieee80211_sub_if_data){.dev=&netdev,.local=&local};
    vif.u.mgd.auth_data=&auth; vif.vif.type=NL80211_IFTYPE_STATION;
    mg=(struct ieee80211_mgmt){.frame_control=0xb0,.seq_ctrl=0x2100,
        .u.auth={3,1,30,{0x38,5,3,0x90,1,0,0}}};
    ether_addr_copy(vif.vif.addr,sta); ether_addr_copy(mg.da,sta);
    ether_addr_copy(bss.bssid,ap); ether_addr_copy(auth.ap_addr,ap);
    ether_addr_copy(mg.bssid,ap); ether_addr_copy(mg.sa,ap);
    ct1105_auth30_clear();
}
static void expect(const char *value)
{
    char buf[80]="untouched";
    int n=ct1105_auth30_ops.get(buf,NULL);
    if (value) {
        assert(n==(int)strlen(value));
        assert(!strcmp(value,buf));
    } else {
        assert(n==-EACCES);
        assert(!strcmp(buf,"untouched"));
    }
    checks++;
}
#define NONE "none\n"
#define MOCK_AP "02:aa:bb" ":cc:dd:ee"
#define GOOD "v1 987654321 " MOCK_AP " 2447\n"
#define RX(n,f) do { ct1105_auth30_clear(); ct1105_auth30_observe(&vif,&mg,n,f); } while(0)
#define REJECT(change) do { setup(); RX(30,2447); expect(GOOD); change; RX(30,2447); expect(NONE); } while(0)
static void test_cases(void)
{
    setup(); expect(NONE); RX(30,2447); expect(GOOD);
    for (int fc=0;fc<=0xf0;fc+=16) {
        RX(30,2447); rx_clear(fc);
        expect((fc==0x10 || fc==0x30 || fc==0xb0 || fc==0xa0 || fc==0xc0) ? NONE : GOOD);
    }
    RX(30,2447);
    euid=0; task_comm="root"; expect(GOOD);
    euid=1000; expect(NULL);
    task_comm="system_server";
    euid=2000; expect(NULL); euid=10000; expect(NULL); euid=11000; expect(NULL);
    euid=1000; expect(GOOD);
    clock_ns+=NSEC_PER_SEC; expect(GOOD); ++clock_ns; expect(NONE);
    clock_ns=9000000; expect(NONE); ct1105_auth30_clear(); expect(NONE);
    setup(); RX(30,2447); clock_ns=987655000000000ULL;
    ch.center_freq=5180; mg.u.auth.auth_transaction=auth.expected_transaction=2;
    RX(30,5180); expect("v1 987655000 " MOCK_AP " 5180\n");
    setup(); mg.u.auth.auth_transaction=auth.expected_transaction=2;
    mg.u.auth.auth_alg=auth.algorithm=WLAN_AUTH_OPEN;
    RX(30,2447); expect(GOOD);
    setup(); RX(30,2447); RX(37,2447); expect(NONE);
    for(size_t i=0;i<=4096;i++) {RX(i,2447); expect(i==30 ? GOOD : NONE);}
    for(int i=0;i<=65535;i++) {mg.u.auth.status_code=i; RX(30,2447); expect(i==30 ? GOOD : NONE);}
    setup();
    for(int i=0;i<=65535;i++) {mg.frame_control=i; RX(30,2447); expect(i==0xb0 ? GOOD : NONE);}
    setup(); RX(30,2412); expect(NONE); RX(30,0); expect(NONE);
    REJECT(mg.seq_ctrl|=1);
    REJECT(vif.u.mgd.auth_data=NULL); REJECT(auth.done=1); REJECT(auth.waiting=1);
    REJECT(auth.tries=0); REJECT(auth.link_id=0); REJECT(auth.bss=NULL);
    REJECT(bss.channel=NULL); REJECT(ch.center_freq=0);
    REJECT(mg.da[3]++); REJECT(mg.sa[4]++); REJECT(mg.bssid[5]++);
    REJECT(auth.ap_addr[1]++); REJECT(bss.bssid[2]++);
    REJECT(mg.bssid[0]=mg.sa[0]=auth.ap_addr[0]=bss.bssid[0]=1);
    REJECT(mg.da[0]=vif.vif.addr[0]=1);
    REJECT(ether_addr_copy(mg.da,ap); ether_addr_copy(vif.vif.addr,ap));
    REJECT(auth.algorithm=0); REJECT(auth.expected_transaction=2);
    REJECT(mg.u.auth.auth_alg=auth.algorithm=1);
    REJECT(mg.u.auth.auth_alg=auth.algorithm=0);
    REJECT(mg.u.auth.auth_transaction=auth.expected_transaction=0);
    REJECT(mg.u.auth.auth_transaction=auth.expected_transaction=3);
    REJECT(mg.u.auth.auth_transaction=2);
    REJECT(vif.dev=NULL); REJECT(netdev.name="wlan1"); REJECT(netdev.ns=&other_net);
    REJECT(vif.vif.type=1); REJECT(vif.vif.p2p=1); REJECT(vif.vif.mld=1);
    REJECT(local.hw.wiphy=NULL); REJECT(device.pci=0);
    REJECT(device.name="0000:02:00.0"); REJECT(device.driver="ath11k_pci");
    REJECT(sb=0); REJECT(bw=1); REJECT(hisi=0);
    REJECT(device.id.vendor++); REJECT(device.id.device++);
}
static void *reader(void *unused)
{
    char buf[80];
    for (int i=0; i<20000; i++) {
        int n=ct1105_auth30_ops.get(buf,NULL);
        assert(n==(int)strlen(buf));
        assert(!strcmp(buf,GOOD)||!strcmp(buf,NONE));
    }
    return NULL;
}
int main(void)
{
    pthread_t t[2];
    test_cases(); setup();
    for (int i=0;i<2;i++) assert(!pthread_create(&t[i],NULL,reader,NULL));
    for (int i=0;i<20000;i++) RX(30,2447);
    for (int i=0;i<2;i++) assert(!pthread_join(t[i],NULL));
    printf("PASS %u policy/output assertions + 40000 concurrent mock reads\n",checks);
}
