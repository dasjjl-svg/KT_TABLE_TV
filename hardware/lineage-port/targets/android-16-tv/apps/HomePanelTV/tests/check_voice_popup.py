"""Exercise the KT key receiver and home speech session on a JDK, without opening a microphone."""
from pathlib import Path
import os
import subprocess
import tempfile
from xml.etree import ElementTree

app = Path(__file__).resolve().parents[1]
voice = app.parent / "VoiceServiceTV"
src = voice / "src/org/ct1105/voice/tv"
home = app / "src/org/ct1105/homepanel/tv"
a = "{http://schemas.android.com/apk/res/android}"
launcher = ElementTree.parse(app / "AndroidManifest.xml")
services = ElementTree.parse(voice / "AndroidManifest.xml")
permission = services.find(".//service[@" + a + "name='.HomeVoiceService']").get(a + "permission")
assert launcher.find("permission[@" + a + "name='" + permission + "']").get(a + "protectionLevel") == "signature"
assert permission in [p.get(a + "name") for p in launcher.findall("uses-permission")]
assert "android.permission.RECORD_AUDIO" not in [p.get(a + "name") for p in launcher.findall("uses-permission")]

popup = (src / "VoicePopup.java").read_text()
session = (src / "VoiceSession.java").read_text()
receiver = (home / "GenieKeyReceiver.java").read_text()
# Compile the actual decision paths. Keep the Android stand-ins out of the APK.
java = """
import java.util.*;
class Check {
    static class Context {
        boolean mic = true;
        int launches;
        HomePanelApp app;
        Context getApplicationContext(){ return app; }
        void startActivity(Intent i){ launches++; }
        int checkSelfPermission(String p){ return mic ? 0 : -1; }
    }
    static class HomePanelApp extends Context { HomeActivity resumedHome; }
    static class HomeActivity {
        static String ACTION_STANDBY;
        boolean focused = true;
        int prompts;
        boolean hasWindowFocus(){ return focused; }
        void showVoice(){ prompts++; }
    }
    static class Intent {
        static String ACTION_VOICE_COMMAND = "voice", EXTRA_KEY_EVENT = "event";
        static int FLAG_ACTIVITY_NEW_TASK = 1, FLAG_ACTIVITY_CLEAR_TOP = 2;
        Intent(String s){}
        Intent(Context c, Class<?> k){}
        String getAction(){ return "android.intent.action.GLOBAL_BUTTON"; }
        Intent setClassName(String pkg, String cls){ return this; }
        Intent setAction(String s){ return this; }
        Intent addFlags(int flags){ return this; }
        void putExtra(String key, Object obj){}
        KeyEvent getParcelableExtra(String key){ return new KeyEvent(); }
    }
    static class KeyEvent { int getScanCode(){ return 102; } }
    static class GenieKeyPolicy {
        enum Target { VOICE, CLOCK, ANDROID_SETTINGS }
        static boolean isShortcutPress(KeyEvent e){ return true; }
        static Target target(int scan){ assert scan == 102; return Target.VOICE; }
    }
    static class Settings { static String ACTION_SETTINGS; }
    static class Log { static void w(Object... args){ throw new AssertionError(); } }
    static class Toast {
        static int LENGTH_LONG;
        static Toast makeText(Object... args){ throw new AssertionError(); }
        void show(){}
    }
    static class BroadcastReceiver { public void onReceive(Context c, Intent i){} }
    static class Handler { Handler(Looper l){} void post(Runnable r){ queue.add(r); } }
    static class Looper { static Looper getMainLooper(){ return null; } }
    static class PackageManager { static int PERMISSION_GRANTED=0; }
    static class Manifest { static class permission { static String RECORD_AUDIO; } }
    static class ComponentName { ComponentName(Context c, Class<?> k){} }
    static class Bundle extends HashMap<String,Object> {
        void putString(String key, String value){ put(key,value); }
        String getString(String key,String fallback){ return (String)getOrDefault(key,fallback); }
        void putFloat(String key,float f){ put(key,f); }
        ArrayList<String> getStringArrayList(String key){ return new ArrayList<>(Arrays.asList((String)get(key))); }
    }
    static class ResultReceiver {
        List<Integer> events = new ArrayList<>();
        void send(int code,Bundle b){ events.add(code); }
    }
    static class VoiceRecognitionService { static String INPUT, ENGINE, TV_COMMAND; }
    static class RecognizerIntent {
        static String ACTION_RECOGNIZE_SPEECH, EXTRA_LANGUAGE, EXTRA_LANGUAGE_MODEL, LANGUAGE_MODEL_FREE_FORM, EXTRA_MAX_RESULTS;
    }
    interface RecognitionListener {
        void onReadyForSpeech(Bundle b); void onBeginningOfSpeech(); void onRmsChanged(float v);
        void onEndOfSpeech(); void onError(int code); void onResults(Bundle b);
        void onPartialResults(Bundle b); void onBufferReceived(byte[] b); void onEvent(int code, Bundle b);
    }
    static class SpeechRecognizer {
        static final int ERROR_AUDIO=1, ERROR_SPEECH_TIMEOUT=2, ERROR_NO_MATCH=3, ERROR_SERVER=4;
        static final String RESULTS_RECOGNITION="results";
        static SpeechRecognizer last;
        RecognitionListener listener;
        boolean cancelled, destroyed;
        static SpeechRecognizer createSpeechRecognizer(Context c, ComponentName n){ return last=new SpeechRecognizer(); }
        void setRecognitionListener(RecognitionListener r){ listener=r; }
        void startListening(Intent request){ listener.onReadyForSpeech(null); }
        void stopListening(){ listener.onEndOfSpeech(); }
        void cancel(){ cancelled=true; listener.onError(ERROR_AUDIO); }
        void destroy(){ destroyed=true; }
    }
    static final java.util.concurrent.BlockingQueue<Runnable> queue=new java.util.concurrent.LinkedBlockingQueue<>();
    static class PersonalAi {
        static volatile PersonalAi last;
        boolean cancelled;
        PersonalAi(Context context){ last=this; }
        static boolean paired(Context context){ return true; }
        static String label(Context context){ return "local"; }
        void cancel(){ cancelled=true; }
        String ask(String question) throws java.io.IOException { assert question.equals("질문"); return "예시 답변"; }
    }
""" + popup[popup.index("    public static final int LISTEN"):popup.index("    public interface Driver")] + """
    static """ + receiver[receiver.index("public final class GenieKeyReceiver"):] + """
    static """ + session[session.index("final class VoiceSession"):] + """
    public static void main(String[] args) throws Exception {
        Context c=new Context();
        c.app=new HomePanelApp();
        HomeActivity home=c.app.resumedHome=new HomeActivity();
        GenieKeyReceiver receiver=new GenieKeyReceiver();
        receiver.onReceive(c,new Intent("voice"));
        assert home.prompts==1 && c.launches==0;
        c.app.resumedHome=null;
        receiver.onReceive(c,new Intent("voice"));
        assert home.prompts==1 && c.launches==1;

        VoiceSession session=new VoiceSession(c,true,null);
        ResultReceiver output=new ResultReceiver();
        c.mic=false;
        session.action(LISTEN,output);
        assert output.events.equals(Arrays.asList(NO_PERMISSION)) && SpeechRecognizer.last==null;
        c.mic=true;
        session.action(LISTEN,output);
        SpeechRecognizer old=SpeechRecognizer.last;
        session.action(CANCEL,output);
        assert old.cancelled && old.destroyed;
        session.action(LISTEN,output);
        SpeechRecognizer active=SpeechRecognizer.last;
        Bundle result=new Bundle();
        result.putString("results","질문");
        old.listener.onResults(result);
        old.listener.onError(3);
        old.listener.onRmsChanged(4);
        assert !active.destroyed;
        active.listener.onBeginningOfSpeech();
        active.listener.onRmsChanged(4);
        session.action(STOP,output);
        active.listener.onResults(result);
        assert active.destroyed;
        assert output.events.equals(Arrays.asList(NO_PERMISSION,READY,READY,SPEAKING,METER,PROCESSING,TRANSCRIPT));
        assert PersonalAi.last==null;
        session.action(ASK,output);
        Runnable late = queue.poll(2, java.util.concurrent.TimeUnit.SECONDS);
        assert late!=null;
        session.action(CANCEL,output);
        assert PersonalAi.last.cancelled;
        late.run();
        assert output.events.size()==7;
        System.out.println("PASS home popup, app fallback, permission, retry, stale results, explicit AI request, late answer");
    }
}
"""
with tempfile.TemporaryDirectory() as temp:
    f = Path(temp) / "Check.java"
    f.write_text(java)
    jdk = Path(os.environ.get("JAVA_HOME", "/opt/homebrew/opt/openjdk")) / "bin"
    subprocess.run([jdk / "javac", "-encoding", "UTF-8", str(f)], check=True)
    subprocess.run([jdk / "java", "-ea", "-cp", temp, "Check"], check=True)
