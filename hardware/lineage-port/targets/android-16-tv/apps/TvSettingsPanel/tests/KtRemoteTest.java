package com.android.tv.settings.ct1105;

import android.bluetooth.*;
import android.content.*;
import android.os.Handler;
import android.view.KeyEvent;
import androidx.preference.Preference;
import androidx.preference.PreferenceCategory;
import com.android.tv.settings.GlobalKeyReceiver;
import com.android.tv.settings.accessories.AccessoryUtils;
import java.util.List;

public class KtRemoteTest implements KtPairSession.Screen, KtRemoteGatt.Listener {
    final Context c = new Context();
    final BluetoothAdapter radio = c.radio.adapter;
    final BluetoothDevice d = remote();
    final BluetoothGattCharacteristic bat = new BluetoothGattCharacteristic("2a19", 2);
    final BluetoothGattCharacteristic find = new BluetoothGattCharacteristic("2a06", 4);
    final BluetoothGattService bas = new BluetoothGattService("180f", bat);
    final BluetoothGattService alert = new BluetoothGattService("1802", find);
    final KtPairSession session = new KtPairSession(c, this);
    final KtRemoteGatt client = new KtRemoteGatt(c, d, this);
    List<BluetoothDevice> choices;
    BluetoothDevice connected;
    String error, message;
    boolean finding;
    int battery = -1;

    private static BluetoothDevice remote() {
        BluetoothDevice device = new BluetoothDevice();
        device.name = "KT-GBOX-OH";
        return device;
    }

    public void progress(String title, String detail) {}
    public void choose(List<BluetoothDevice> devices) { choices = devices; }
    public void failed(String explanation) { error = explanation; }
    public void connected(BluetoothDevice device) { connected = device; }
    public void changed(int level, boolean active, String hint) {
        message = hint;
        battery = level;
        finding = active;
    }

    void key() throws Exception {
        RemoteComponentFactory factory = new RemoteComponentFactory();
        KeyEvent e = new KeyEvent();
        Intent action = new Intent("android.intent.action.GLOBAL_BUTTON", e);
        assert factory.instantiateReceiver(null, "unrelated", action) == null;
        BroadcastReceiver r = factory.instantiateReceiver(null, GlobalKeyReceiver.class.getName(), action);
        r.onReceive(c, new Intent("wrong", e));
        r.onReceive(c, new Intent("android.intent.action.GLOBAL_BUTTON", null));
        for (int code : new int[]{3, 23, 85, 141}) {
            e.code = code;
            r.onReceive(c, action);
        }
        e.code=225;
        e.input.virtual=true; r.onReceive(c,action); e.input.virtual=false;
        e.repeats=2; r.onReceive(c,action); e.repeats=0;
        e.cancel=true; r.onReceive(c,action); e.cancel=false;
        e.flags=KeyEvent.FLAG_FALLBACK; r.onReceive(c,action); e.flags=0;
        e.action=1; r.onReceive(c,action); e.action=0;
        c.guard.locked=true; r.onReceive(c,action); c.guard.locked=false;
        c.power.on=false; r.onReceive(c,action); c.power.on=true;
        assert c.launches == 0 && GlobalKeyReceiver.fallback == 0;
        r.onReceive(c,action);
        assert c.launches == 1;
        e.input.name="another remote"; r.onReceive(c,action);
        assert c.launches == 1 && GlobalKeyReceiver.fallback == 1;
    }

    void pair() {
        assert KtRemote.matches(" gbox bt rcu ") && !KtRemote.matches("KT-GBOX-OH headset");
        session.start();
        BluetoothDevice speaker = remote();
        speaker.name="KT-GBOX-OH speaker";
        radio.le.emit(speaker,d.name);
        radio.le.emit(speaker,null);
        radio.le.emit(d,"other");
        radio.le.emit(d,d.name);
        radio.le.emit(d,d.name);
        assert d.attempts == 0;
        Handler.expire(1800);
        assert choices == null && radio.le.cb == null && d.attempts == 1 && speaker.attempts == 0;
        d.state=BluetoothDevice.BOND_BONDING;
        c.send(BluetoothDevice.ACTION_BOND_STATE_CHANGED,d);
        c.send(BluetoothDevice.ACTION_BOND_STATE_CHANGED,speaker);
        d.connected=true;
        d.state=BluetoothDevice.BOND_BONDED;
        Handler.expire(500); // final bond broadcast was lost
        for (int i=0;i<7;i++) Handler.expire(500);
        assert d.connects == 1 && connected == null;
        d.profile=4;
        Handler.expire(500);
        assert connected == d && error == null && c.receiver == null;
    }

    void multiple() {
        session.start();
        BluetoothDevice second=remote();
        radio.le.emit(d,null);
        radio.le.emit(second,null);
        Handler.expire(1800);
        assert choices.size() == 2 && d.attempts == 0 && second.attempts == 0;
        session.select(remote());
        assert session.waitingForBond() == false;
        session.select(second);
        session.select(d);
        assert d.attempts == 0 && second.attempts == 1;
        c.send(BluetoothDevice.ACTION_BOND_STATE_CHANGED,second);
        assert error != null && c.receiver == null;
    }

    void timeout() {
        session.start();
        Handler.expire(6000);
        assert radio.scanning && radio.le.cb == null;
        Handler.expire(18000);
        assert radio.cancels == 1 && error != null && c.receiver == null;
        radio.scanning=true;
        KtPairSession shared=new KtPairSession(c,this);
        shared.start();
        radio.le.cb.onScanFailed(2);
        d.name=null;
        c.send(BluetoothDevice.ACTION_FOUND,d);
        d.name="KT-GBOX-OH";
        c.send(BluetoothDevice.ACTION_NAME_CHANGED,d);
        Handler.expire(1800);
        assert d.attempts == 1 && radio.cancels == 1 && radio.scanning;
        for (int i=0;i<90;i++) Handler.expire(500);
        assert c.receiver == null && error.contains("등록");
        radio.scanning=false;
        c.user.restriction="no_config_bluetooth";
        new KtPairSession(c,this).start();
        assert radio.le.cb == null && c.receiver==null;
        c.user.restriction=null;
        radio.state=10;
        KtPairSession off=new KtPairSession(c,this);
        off.start();
        assert radio.enabled==1;
        radio.state=12;
        c.send(BluetoothAdapter.ACTION_STATE_CHANGED,null);
        assert radio.le.cb != null;
        off.close();
        assert radio.le.cb == null;
    }

    void rebond() {
        session.start();
        d.state=BluetoothDevice.BOND_BONDED;
        radio.le.emit(d,d.name);
        Handler.expire(1800);
        assert d.attempts == 0;
        d.busy=true;
        for (int i=0; i<7; i++) Handler.expire(500);
        assert d.connects == 0;
        d.busy=false;
        d.profile=2;
        for (int i=7; i<40; i++) Handler.expire(500);
        assert d.connects == 1 && connected == null && error.contains("버튼");
        assert d.attempts==0 && d.state==BluetoothDevice.BOND_BONDED;
    }

    void battery() {
        assert KtRemoteGatt.percent(null)==-1 && KtRemoteGatt.percent(new byte[0])==-1;
        assert KtRemoteGatt.percent(new byte[]{1,2})==-1;
        for (int i=0;i<256;i++) assert KtRemoteGatt.percent(new byte[]{(byte)i})==(i>100?-1:i);
        client.read();
        assert d.gatt==null;
        d.state=BluetoothDevice.BOND_BONDED;
        client.read();
        BluetoothGatt old=d.gatt;
        BluetoothGattCharacteristic alternate=new BluetoothGattCharacteristic("2a19",2);
        BluetoothGattService vendor=new BluetoothGattService("fff0",alternate,find);
        old.open(vendor,bas);
        assert old.read==bat && old.history.isEmpty();
        old.result(75);
        assert battery==75 && old.closed;
        client.read();
        d.gatt.open(vendor);
        assert d.gatt.read==alternate;
        old.result(42);
        assert battery==75;
        d.gatt.result(255);
        assert battery==-1 && d.gatt.closed;
        client.read();
        d.gatt.open(vendor,new BluetoothGattService("fff1",bat));
        assert d.gatt.read==null && d.gatt.closed;
        client.read();
        Handler.expire(8000);
        assert d.gatt.closed && message.contains("응답");
        client.read();
        d.gatt.open(bas);
        d.gatt.cb.onCharacteristicRead(d.gatt,bat,new byte[]{100},133);
        assert battery==-1 && d.gatt.closed;
        client.close();
    }

    void locate() {
        d.state=BluetoothDevice.BOND_BONDED;
        client.toggleFind();
        d.gatt.open(alert);
        assert d.gatt.written==find && d.gatt.history.equals(List.of(1));
        d.gatt.ack();
        assert finding;
        Handler.expire(12000);
        assert !finding && d.gatt.history.equals(List.of(1,0));
        d.gatt.ack();
        assert d.gatt.closed;
        client.toggleFind();
        d.gatt.open(bas);
        assert d.gatt.history.isEmpty() && d.gatt.closed;
        client.toggleFind();
        d.gatt.open(new BluetoothGattService("fff0",new BluetoothGattCharacteristic("2a06",8)));
        client.toggleFind();
        d.gatt.ack();
        assert d.gatt.history.equals(List.of(1,0));
        Handler.expire(2000);
        assert d.gatt.closed;
        client.toggleFind();
        d.gatt.writeStatus=201;
        d.gatt.open(alert);
        assert d.gatt.closed && !finding && message.contains("실패");
        client.read();
        d.gatt.open(bas,alert);
        BluetoothGatt stalled = d.gatt;
        client.toggleFind();
        Handler.expire(4_000);
        assert stalled.closed && d.gatt!=stalled;
        stalled.result(71);
        d.gatt.open(alert);
        d.gatt.ack();
        assert battery==-1 && finding;
        client.stopFind();
        d.gatt.ack();
        assert d.gatt.closed;
        client.read();
        d.gatt.open(bas,alert);
        client.toggleFind();
        assert d.gatt.history.isEmpty();
        d.gatt.result(44);
        d.gatt.ack();
        assert battery==44 && finding;
        client.close();
        assert d.gatt.history.equals(List.of(1,0));
        d.gatt.ack();
        assert d.gatt.closed;
    }

    void panel() {
        d.state=BluetoothDevice.BOND_BONDED;
        d.profile=4;
        radio.devices.add(d);
        AccessoryUtils.manager.cache.addDevice(d);
        InlineBluetoothPreference group = new InlineBluetoothPreference(c, null);
        assert d.gatt==null;
        group.click();
        PreferenceCategory saved = (PreferenceCategory) BluetoothPane.current.screen.rows.get(3);
        assert saved.rows.size()==2 && saved.rows.get(0).intent.target.getSimpleName().equals("BluetoothAccessoryActivity");
        Preference row=saved.rows.get(1);
        d.gatt.open(bas);
        d.gatt.result(0);
        assert row.summary.contains("0%") && row.title.contains("찾기");
        c.send("android.bluetooth.device.action.BATTERY_LEVEL_CHANGED", d);
        d.gatt.open(bas);
        d.gatt.result(82);
        assert row.summary.contains("82%");
        row.click();
        assert !radio.scanning;
        d.gatt.open(alert);
        d.gatt.ack();
        assert row.title.contains("중지");
        BluetoothPane.current.focus(false);
        assert d.gatt.history.equals(List.of(1,0));
        d.gatt.ack();
        assert row.title.contains("찾기") && row.summary.contains("82%");
        BluetoothPane.current.focus(true);
        row.click();
        d.gatt.open(alert);
        d.gatt.ack();
        group.onDetached();
        assert d.gatt.history.equals(List.of(1,0));
        d.gatt.ack();
        assert d.gatt.closed && c.receiver==null;
    }

    public static void main(String[] args) throws Exception {
        KtRemoteTest test=new KtRemoteTest();
        KtRemoteTest.class.getDeclaredMethod(args[0]).invoke(test);
        assert Handler.pending == null : "orphan timer";
        System.out.println("PASS " + args[0]);
    }
}
