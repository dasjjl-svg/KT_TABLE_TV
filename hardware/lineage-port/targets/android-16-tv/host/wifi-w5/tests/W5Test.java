package com.android.server.wifi;

import android.net.wifi.*;
import android.os.*;
import com.android.server.wifi.util.WifiPermissionsUtil;
import java.nio.file.*;
import java.util.*;
import static com.android.server.wifi.Ct1105W5.*;

public final class W5Test {
    static final Path file = Path.of("fake_sysfs");
    // Synthetic, locally administered test identifiers.
    static final String AP = String.join(":", "02","aa","bb","cc","dd","ee");
    static final String OTHER = String.join(":", "02","33","44","55","66","bb");
    static final String SSID = "\"offline\"";
    static final Object W = new Object(), CM = new Object();
    static WifiConfiguration c;
    static WifiInfo info;
    static AssocRejectEventInfo e;
    static WifiConfigManager configs;
    static WifiBlocklistMonitor blocks;
    static WifiPermissionsUtil permissions;
    static int count;
    static long t;
    static void check(boolean b, String name) {
        if (!b) throw new AssertionError(name);
        count++;
    }
    static String line(long ts, int f) {return "v1 "+ts+" "+AP+" "+f+"\n";}
    static void init(int f) throws Exception {
        t = SystemClock.now + 50000;
        SystemClock.now = t-30000;
        info = new WifiInfo();
        info.networkId = 9; info.frequency = f; info.ssid = SSID; info.bssid = AP;
        remember(W,info);
        SystemClock.now = t-4000; leave(W,2);
        SystemClock.now = t;
        configs = new WifiConfigManager(); blocks = new WifiBlocklistMonitor();
        permissions = new WifiPermissionsUtil();
        configs.config = c = new WifiConfiguration();
        c.SSID = SSID; c.networkId = 9;
        ScanResult ap = c.status.candidate = new ScanResult();
        ap.BSSID = AP; ap.frequency = f; ap.timestamp = (t-400)*1000;
        e = new AssocRejectEventInfo();
        e.statusCode = 30; e.ssid = SSID; e.bssid = AP;
        Files.writeString(file,line(t-20,f));
    }
    static void report(Object cm, int status, int reason, List<?> l, List<?> r) {
        reject(CM,9,e);
        cancelPending(); // WCM entry
        if (before(cm,status,reason,l)) after(W,cm,AP,c,r);
        endReport();
    }
    static void event() { report(CM,2,5,List.of(AP),List.of()); }
    static boolean consume() {return begin(W,CM,configs,blocks,permissions);}
    static void refused(String label) {
        event();
        check(!consume() && !waiting(),label);
    }
    static WifiScanner.ScanSettings settings(int... freqs) {
        WifiScanner.ScanSettings scan = new WifiScanner.ScanSettings();
        scan.channels = new WifiScanner.ChannelSpec[freqs.length];
        for (int n=0; n<freqs.length; n++) scan.channels[n] = new WifiScanner.ChannelSpec(freqs[n]);
        return scan;
    }
    static void start() {
        event();
        check(waiting() && consume() && !waiting(),"qualified rejection");
        scanState(0);
    }
    static void testProof() throws Exception {
        init(2447);
        Files.delete(file); refused("no permission or file");
        for (String v : new String[]{"none\n", "", "v1", line(t-20,2437), line(t-501,2447),
                line(t+1,2447),line(t-20,2447).replace(AP,OTHER),line(t-20,2447).strip(),
                line(t-20,2447)+"x",line(t-20,2447).replace("v1 ","v2 "),
                "x".repeat(180),line(t-20,2447).replace("\n"," 1000\n"),"v1 0 "+AP+" 2447\n"}) {
            Files.writeString(file,v); refused("invalid kernel response");
        }
        init(2447); event(); Files.writeString(file,"none\n"); check(!consume(),"conflicting assoc");
        init(2447); event(); SystemClock.now+=481; check(!consume(),"expired between callbacks");
        init(2447); event(); Files.writeString(file,line(t-4,2447)); check(!consume(),"newer attempt");
        init(2447); Files.writeString(file,line(t-500,2447)); start(); check(!finish(),"TTL boundary");
        System.out.println("PASS absent, malformed, timed, stale, conflicting and revoked evidence");
    }
    static void testReject() throws Exception {
        init(2447);
        for(int code=0;code<=255;code++) if(code!=30) {e.statusCode=code;refused("status "+code);}
        init(2447); e.timedOut=true; refused("timeout");
        init(2447); e.mboAssocDisallowedInfo=new MboOceController.MboAssocDisallowedAttr(); refused("MBO");
        init(2447); e.oceRssiBasedAssocRejectInfo=new MboOceController.OceRssiBasedAssocRejectAttr(); refused("OCE");
        init(2447); e.ssid="wrong"; refused("different ssid");
        init(2447); e.bssid=OTHER; refused("foreign reject");
        init(2447); e=null; refused("null reject");
        init(2447); reject(CM,7,e); check(!before(CM,2,5,List.of(AP)),"target mismatch");
        init(2447); reject(CM,9,e); endReport(); check(!before(CM,2,5,List.of(AP)),"not same report");
        init(2447); report(CM,11,5,List.of(AP),List.of()); check(!consume(),"timeout failure");
        init(2447); report(CM,2,0,List.of(AP),List.of()); check(!consume(),"reason");
        init(2447); report(W,2,5,List.of(AP),List.of()); check(!consume(),"wrong manager");
        init(2447); report(CM,2,5,List.of(AP,OTHER),List.of()); check(!consume(),"alternates");
        init(2447); report(CM,2,5,List.of(AP),List.of(OTHER)); check(!consume(),"candidate remains");
        init(2447); report(CM,2,5,List.of(AP),null); check(!consume(),"expired list");
        init(2447); report(CM,2,5,null,List.of()); check(!consume(),"null list");
        init(2447); event(); check(!begin(W,W,configs,blocks,permissions) && !consume(),"CMM replacement");
        init(2447); event(); check(!begin(CM,CM,configs,blocks,permissions),"WCM mismatch");
        init(2447); event(); clear(); check(!consume(),"radio stopped");
        init(2447); event(); cancelPending(); check(!consume(),"another attempt");
        System.out.println("PASS status 0..255, MBO/OCE, event scope, manager and candidate precedence");
    }
    static void testPolicy() throws Exception {
        init(2447); configs.disabled=true; refused("user");
        init(2447); permissions.restricted=true; refused("admin");
        init(2447); blocks.reasons.add(0); refused("active block"); check(blocks.reasons.contains(0),"block retained");
        init(2447); c.status.connected=false; refused("never connected");
        init(2447); c.status.enabled=false; refused("disabled");
        init(2447); c.status.candidate.timestamp=(t-10001)*1000; refused("stale observation");
        init(2447); c.status.candidate.BSSID=OTHER; refused("different candidate");
        init(2447); c.status.candidate.frequency=2412; refused("moved channel");
        init(2447); c.status.candidate=null; refused("missing candidate");
        init(2447); c.passpoint=true; refused("passpoint");
        init(2447); c.ephemeral=true; refused("ephemeral");
        init(2447); c.trusted=false; refused("untrusted");
        init(2447); c.allowAutojoin=false; refused("autojoin off");
        init(2447); c.fromWifiNetworkSuggestion=true; refused("suggestion");
        init(2447); c.fromWifiNetworkSpecifier=true; refused("specifier");
        init(2447); event(); configs.config=null; check(!consume(),"forgotten after report");
        init(2447); event(); configs.config.networkId=3; check(!consume(),"id changed");
        init(2447); remember(W,null); refused("no success");
        init(2447); SystemClock.now+=1800001; Files.writeString(file,line(SystemClock.now-10,2447));
        c.status.candidate.timestamp=(SystemClock.now-20)*1000; refused("old connection");
        Build.DEVICE="ct1105_bw_android16"; init(2447); refused("other board"); Build.DEVICE="ct1105_sb_android16";
        init(2447); remember(W,info); leave(W,1); SystemClock.now+=86_400_000; leave(W,2);
        SystemClock.now+=2000; Files.writeString(file,line(SystemClock.now-30,2447));
        c.status.candidate.timestamp=(SystemClock.now-200)*1000; start(); finish();
        init(2447); SystemClock.now+=1800001; leave(W,2); Files.writeString(file,line(SystemClock.now-30,2447));
        c.status.candidate.timestamp=(SystemClock.now-200)*1000; refused("second disconnect does not renew");
        init(5955); refused("unsupported band");
        System.out.println("PASS user/admin/auto-join/blocklist, history validity and device checks");
    }
    static void testScan() throws Exception {
        for (int f : new int[]{2412,2447,2472,5180,5745}) {
            init(f); start();
            WifiScanner.ScanSettings s=settings(2427,2442,f,2457);
            Object saved=s.channels[2], callback = new Object();
            check(narrow(W,s,true) && s.channels.length==1 && s.channels[0]==saved,"ChannelSpec "+f);
            track(W,s,callback); scanState(1); check(finish(),"listener retained");
            check(!failed(new Object()),"foreign failure");
            if(f==2447) {
                check(failed(callback) && !failed(callback),"single delayed full retry");
                scanState(2);
            } else {
                scanState(2);
                check(!failed(callback),"stale failure");
            }
            SystemClock.now+=80; Files.writeString(file,line(SystemClock.now-3,f));
            refused("second status 30 before new success");
        }
        init(2447); start(); WifiScanner.ScanSettings s=settings(2412,2462);
        check(!narrow(W,s,true) && s.channels==null && !finish(),"not in allowed list -> full");
        init(2447); start(); check(!narrow(W,settings(),false) && !finish(),"empty history -> full");
        init(2447); start(); check(!finish(),"deferred scheduler");
        s=settings(2412,2447); check(narrow(W,s,true) && s.channels.length==2,"next normal scan");
        init(2447); s=settings(2412,2447); check(narrow(W,s,true) && s.channels.length==2,"ordinary scan");
        System.out.println("PASS prior 2.4/5 GHz channel, original ChannelSpec, missing history, deferred, late callback, once per success");
    }
    public static void main(String[] args) throws Exception {
        testProof(); testReject(); testPolicy(); testScan();
        for (String record:args) {
            String[] fields=record.split(",");
            int f=Integer.parseInt(fields[0]), delay=Integer.parseInt(fields[1]);
            init(f); SystemClock.now+=delay; Files.delete(file);
            refused("no AUTH evidence");
            Files.writeString(file,line(t,f)); start();
            WifiScanner.ScanSettings scan=settings(2427,2442,2447,2457);
            check(narrow(W,scan,true) && scan.channels.length==1 && scan.channels[0].frequency==f,
                    "synthetic bare AUTH with channel history");
            finish();
        }
        System.out.println("PASS "+args.length+" synthetic cases: without proof -> stock, synthetic bare AUTH -> 2447");
        List<String> lines=Files.readAllLines(Path.of("kernel-output"));
        check(lines.size()==5, "wire fixture count");
        SystemClock.now=987654321+25-50000;
        for (int i=0; i<lines.size(); i++) {
            init(2447);
            Files.writeString(file,lines.get(i)+"\n");
            if(i==0 || i==3) {
                start();
                WifiScanner.ScanSettings scan=settings(2427,2442,2447,2457);
                check(narrow(W,scan,true) && scan.channels.length==1 && scan.channels[0].frequency==2447,"C to Java");
                finish();
            } else refused("timeout IE, later association response or non-30");
        }
        System.out.println("PASS C getter to Java: SAE and OPEN bare -> prior channel, Timeout Interval IE, ASSOC conflict and status 17 -> stock");
        Files.deleteIfExists(file);
        System.out.println("PASS "+count+" checks against Java policy, test-only fixture path, no Android or RF");
    }
}
