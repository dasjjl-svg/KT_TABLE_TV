"""Small in-memory radio, GATT and key event doubles for TV Settings tests."""
REMOTE = {
    'android.os.PowerManager': '''
        public class PowerManager {
            public boolean on=true;
            public boolean isInteractive() { return on; }
        }''',
    'android.app.KeyguardManager': '''
        public class KeyguardManager {
            public boolean locked;
            public boolean isKeyguardLocked() { return locked; }
        }''',
    'android.view.InputDevice': '''
        public class InputDevice {
            public String name="hix5hd2-ir";
            public boolean virtual;
            public boolean isVirtual() { return virtual; }
            public int getId() { return 9; }
            public String getName() { return name; }
        }''',
    'android.view.KeyEvent': '''
        public class KeyEvent {
            public static final int KEYCODE_PAIRING=225, ACTION_DOWN=0, FLAG_FALLBACK=1024, FLAG_VIRTUAL_HARD_KEY=64;
            public int code=225,scan=237,flags,repeats,action,id=9;
            public boolean cancel;
            public InputDevice input=new InputDevice();
            public InputDevice getDevice() { return input; }
            public int getDeviceId() { return id; }
            public int getKeyCode() { return code; }
            public int getAction() { return action; }
            public int getScanCode() { return scan; }
            public int getRepeatCount() { return repeats; }
            public int getFlags() { return flags; }
            public boolean isCanceled() { return cancel; }
        }''',
    'androidx.core.app.CoreComponentFactory': '''
        public class CoreComponentFactory {
            public android.content.BroadcastReceiver instantiateReceiver(ClassLoader loader, String name,
                    android.content.Intent i) throws InstantiationException, IllegalAccessException, ClassNotFoundException {
                return null;
            }
        }''',
    'com.android.tv.settings.GlobalKeyReceiver': '''
        public class GlobalKeyReceiver extends android.content.BroadcastReceiver {
            public static int fallback;
            public void onReceive(android.content.Context c, android.content.Intent i) { fallback++; }
        }''',
    'com.android.tv.settings.ct1105.KtPairActivity': 'public class KtPairActivity {}',
    'android.bluetooth.le.ScanRecord': '''
        public class ScanRecord {
            public String name;
            public String getDeviceName() { return name; }
        }''',
    'android.bluetooth.le.ScanResult': '''
        public class ScanResult {
            public android.bluetooth.BluetoothDevice device;
            public boolean isConnectable() { return true; }
            public ScanRecord record=new ScanRecord();
            public ScanRecord getScanRecord() { return record; }
            public android.bluetooth.BluetoothDevice getDevice() { return device; }
        }''',
    'android.bluetooth.le.ScanSettings': '''
        public class ScanSettings {
            public static final int SCAN_MODE_LOW_LATENCY=2;
            public static class Builder {
                public Builder setScanMode(int mode) { return this; }
                public ScanSettings build() { return new ScanSettings(); }
            }
        }''',
    'android.bluetooth.le.ScanCallback': '''
        public abstract class ScanCallback {
            public abstract void onScanResult(int type,ScanResult result);
            public abstract void onScanFailed(int error);
        }''',
    'android.bluetooth.le.BluetoothLeScanner': '''
        public class BluetoothLeScanner {
            public ScanCallback cb;
            public void startScan(Object filters, ScanSettings settings, ScanCallback c) { assert cb==null; cb=c; }
            public void stopScan(ScanCallback c) { assert cb==c; cb=null; }
            public void emit(android.bluetooth.BluetoothDevice device,String name) {
                ScanResult result=new ScanResult();
                result.device=device; result.record.name=name; cb.onScanResult(1,result);
            }
        }''',
    'android.bluetooth.BluetoothStatusCodes': 'public class BluetoothStatusCodes { public static final int SUCCESS=0; }',
    'android.bluetooth.BluetoothGattCallback': '''
        public abstract class BluetoothGattCallback {
            public abstract void onServicesDiscovered(BluetoothGatt g,int status);
            public abstract void onConnectionStateChange(BluetoothGatt g,int status,int state);
            public abstract void onCharacteristicRead(BluetoothGatt g,BluetoothGattCharacteristic c,byte[] b,int s);
            public abstract void onCharacteristicWrite(BluetoothGatt g,BluetoothGattCharacteristic c,int status);
        }''',
    'android.bluetooth.BluetoothGattCharacteristic': '''
        public class BluetoothGattCharacteristic {
            public static final int PROPERTY_WRITE=8, PROPERTY_READ=2, PROPERTY_WRITE_NO_RESPONSE=4,
                    WRITE_TYPE_DEFAULT=2, WRITE_TYPE_NO_RESPONSE=1;
            private String id; private int props;
            public BluetoothGattCharacteristic(String id,int props) { this.id=id; this.props=props; }
            public int getProperties() { return props; }
            public java.util.UUID getUuid() { return java.util.UUID.fromString("0000"+id+"-0000-1000-8000-00805f9b34fb"); }
        }''',
    'android.bluetooth.BluetoothGattService': '''
        public class BluetoothGattService {
            String id;
            java.util.List<BluetoothGattCharacteristic> list;
            public BluetoothGattService(String id,BluetoothGattCharacteristic... cs) {
                this.id=id; list=java.util.Arrays.asList(cs);
            }
            public java.util.UUID getUuid() { return java.util.UUID.fromString("0000"+id+"-0000-1000-8000-00805f9b34fb"); }
            public java.util.List<BluetoothGattCharacteristic> getCharacteristics() { return list; }
        }''',
    'android.bluetooth.BluetoothGatt': '''
        import java.util.*;
        public class BluetoothGatt {
            public static final int GATT_SUCCESS=0;
            public BluetoothGattCallback cb;
            BluetoothDevice device;
            public boolean closed, discovered;
            public int writeStatus;
            public List<BluetoothGattService> services=new ArrayList<>();
            public BluetoothGattCharacteristic read, written;
            public List<Integer> history=new ArrayList<>();
            public BluetoothGatt(BluetoothDevice d,BluetoothGattCallback c) { device=d; cb=c; }
            public BluetoothDevice getDevice() { return device; }
            public boolean discoverServices() { return discovered=true; }
            public List<BluetoothGattService> getServices() { return services; }
            public boolean readCharacteristic(BluetoothGattCharacteristic c) {
                assert !closed && c.getUuid().toString().startsWith("00002a19");
                read=c; return true;
            }
            public int writeCharacteristic(BluetoothGattCharacteristic c,byte[] value,int type) {
                assert !closed && c.getUuid().toString().startsWith("00002a06");
                assert device.state==BluetoothDevice.BOND_BONDED;
                assert type==((c.getProperties()&4)!=0?1:2);
                assert value.length==1 && (value[0]==1 || value[0]==0);
                written=c; history.add((int)value[0]); return writeStatus;
            }
            public void open(BluetoothGattService... ss) {
                services.addAll(Arrays.asList(ss));
                cb.onConnectionStateChange(this,0,2);
                assert discovered;
                cb.onServicesDiscovered(this,0);
            }
            public void result(int level) { cb.onCharacteristicRead(this,read,new byte[]{(byte)level},0); }
            public void ack() { cb.onCharacteristicWrite(this,written,0); }
            public void close() { assert !closed; closed=true; }
        }''',
}
