package org.ct1105.voice.tv;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothProfile;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.AudioDeviceInfo;
import android.media.AudioManager;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.speech.RecognizerIntent;
import android.text.InputFilter;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.ArrayList;
import java.util.List;

public final class VoiceSettingsActivity extends Activity {
    private SharedPreferences prefs;
    private EditText endpointInput;
    private EditText tokenInput;
    private CheckBox lanHttpCheck;
    private TextView statusSummaryText;
    private TextView feedbackBanner;
    private long lastTestClickMs;
    private Button handsFree;
    private TextView wakeStatus, pageTitle, privacy;
    private VoiceUi.Row aiButton, aiExample, enrollButton, testButton, inputRow, engineRow;
    private VoiceUi.VoiceMark art;
    private ScrollView pages;
    private LinearLayout main, permissions, engine;
    private View selectedPage;
    private TextView inputDetails;
    private final Runnable hideFeedback=() -> feedbackBanner.setVisibility(View.GONE);
    private final Runnable updateWake=new Runnable() {
        @Override public void run() {
            if (handsFree==null) return;
            boolean on=HandsFreeService.active();
            art.active(on);
            String label=on ? "호출 대기 끄기" : "‘지니야’ 켜기";
            if (!label.contentEquals(handsFree.getText())) handsFree.setText(label);
            String status=on ? HandsFreeService.state() : "호출 대기 꺼짐";
            if ("본체 마이크로 ‘지니야’ 대기 중".equals(status)) status="본체 마이크로 호출 대기 중";
            if (!status.contentEquals(wakeStatus.getText())) {
                wakeStatus.setText(status);
                wakeStatus.setTextColor(on ? 0xff77e2cb : VoiceUi.SUB);
                privacy.setText(on ? "대기 중인 소리는 TV에서만 처리해요.\n신호음 뒤 질문은 글로 바꿔 PC에 보내요."
                        : "호출 대기를 켜면 리모컨 없이도\n목소리로 질문할 수 있어요.");
            }
            enrollButton.note(!on ? "호출 대기를 켜면 등록할 수 있어요" :
                    WakeEnrollment.saved(VoiceSettingsActivity.this) ? "등록한 발음 관리" : "내 목소리로 ‘지니야’ 등록");
            handsFree.postDelayed(this,650);
        }
    };
    private AlertDialog enrollmentDialog;
    private void enrollVoice() {
        WakeEnrollment enrollment = HandsFreeService.enroll();
        if (enrollment == null) {
            refreshInfo("호출 대기 중에 등록할 수 있습니다.",true);
            return;
        }
        AlertDialog.Builder dialog = new AlertDialog.Builder(this).setTitle("‘지니야’ 발음 등록")
                .setMessage("조용한 곳에서 본체 가까이 ‘지니야’라고 세 번 말합니다. 인식에 필요한 특징값만 이 TV에 저장합니다. 등록 중에는 AI에 질문하지 않습니다.")
                .setNegativeButton("취소",null)
                .setPositiveButton("시작", (d,w) -> recordExamples(enrollment));
        if (WakeEnrollment.saved(this)) dialog.setNeutralButton("등록 삭제", (d,w) -> enrollment.forget());
        dialog.show();
    }
    private void recordExamples(WakeEnrollment enrollment) {
        if (HandsFreeService.enroll() != enrollment) return;
        enrollment.begin();
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(26),dp(15),dp(26),dp(20));
        TextView message = new TextView(this);
        message.setTextSize(17);
        message.setTextColor(Color.WHITE);
        box.addView(message);
        android.widget.ProgressBar meter = new android.widget.ProgressBar(this,null,
                android.R.attr.progressBarStyleHorizontal);
        box.addView(meter,new LinearLayout.LayoutParams(-1,dp(24)));
        AlertDialog dlg = new AlertDialog.Builder(this).setTitle("내 목소리로 ‘지니야’ 등록")
                .setView(box).setNegativeButton("닫기",null).create();
        enrollmentDialog = dlg;
        Runnable update = new Runnable() {
            @Override public void run() {
                if (!dlg.isShowing()) return;
                if (HandsFreeService.enroll()!=enrollment) {
                    dlg.dismiss();
                    return;
                }
                String note = enrollment.feedback();
                if (!note.contentEquals(message.getText())) message.setText(note);
                meter.setProgress(enrollment.strength());
                if (enrollment.collecting()) meter.postDelayed(this,120);
                else meter.setVisibility(View.GONE);
            }
        };
        dlg.setOnDismissListener(d -> {
            enrollment.cancel();
            meter.removeCallbacks(update);
            enrollmentDialog=null;
        });
        dlg.show();
        update.run();
    }
    @Override protected void onPause() {
        feedbackBanner.removeCallbacks(hideFeedback);
        if (enrollmentDialog!=null) enrollmentDialog.dismiss();
        if (handsFree != null) handsFree.removeCallbacks(updateWake);
        super.onPause();
    }

    private void toggleWake() {
        if (HandsFreeService.active()) {
            HandsFreeService.disable(this);
            return;
        }
        if (!PersonalAi.paired(this)) {
            refreshInfo("먼저 내 PC의 AI를 연결해 주세요.",true);
            return;
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 1);
            return;
        }
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 3);
            return;
        }
        new AlertDialog.Builder(this).setTitle("‘지니야’ 호출 대기를 켤까요?")
            .setMessage("본체 마이크로 호출어를 계속 듣습니다. 대기 중 소리는 TV에서만 처리합니다. "
                    + "신호음 뒤에 말한 질문은 TV의 Whisper가 글로 바꿔 " + PersonalAi.label(this)
                    + "에 자동으로 보냅니다. 답변은 스피커로 읽어 줍니다.\n\n"
                    + "주변 사람이나 TV 소리로도 작동할 수 있습니다. PC에서 선택한 모델에 따라 외부 서비스로 질문이 전달될 수 있습니다. "
                    + "이 화면이나 알림에서 언제든지 끌 수 있습니다.")
            .setNegativeButton("취소",null)
            .setPositiveButton("호출 대기 켜기", (d,w) -> {
                try { HandsFreeService.enable(this); }
                catch (RuntimeException e) {
                    HandsFreeService.disable(this);
                    refreshInfo("호출어 대기를 시작하지 못했습니다. 마이크 권한을 확인하세요.",true);
                }
            }).show();
    }

    @Override protected void onResume() {
        super.onResume();
        if (handsFree==null) return;
        // A package update or reboot stops the foreground service. Resume only an
        // existing opt-in, from this visible screen, with all previous grants intact.
        if (!HandsFreeService.active() && HandsFreeService.enabled(this)
                && PersonalAi.paired(this) && LocalVoiceEngine.installed()
                && checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED
                && (Build.VERSION.SDK_INT<33 || checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                    ==PackageManager.PERMISSION_GRANTED)) {
            try { HandsFreeService.enable(this); }
            catch (RuntimeException e) { refreshInfo("호출 대기를 다시 시작하지 못했어요.",true); }
        }
        handsFree.removeCallbacks(updateWake);
        updateWake.run();
        aiButton.note(PersonalAi.label(this));
        aiExample.setVisibility(PersonalAi.paired(this) ? View.VISIBLE : View.GONE);
        if (feedbackBanner.getVisibility()!=View.VISIBLE || statusSummaryText.length()==0) refreshInfo(null,false);
        else feedbackBanner.postDelayed(hideFeedback,8000);
    }

    private int dp(int v) { return VoiceUi.dp(this,v); }
    private LinearLayout.LayoutParams lp(int width,int height) {
        return new LinearLayout.LayoutParams(width,height);
    }
    private LinearLayout.LayoutParams gap(int top) {
        LinearLayout.LayoutParams p=lp(-1,-2);
        p.topMargin=dp(top);
        return p;
    }
    private LinearLayout column() {
        LinearLayout v=new LinearLayout(this);
        v.setOrientation(LinearLayout.VERTICAL);
        return v;
    }
    private Button tvButton(String label, boolean primary, Runnable action) {
        Button b=new Button(this);
        b.setId(View.generateViewId());
        b.setText(label);
        VoiceUi.styleButton(b,primary);
        b.setOnClickListener(v -> action.run());
        return b;
    }
    private TextView summary(LinearLayout parent,String label,int font,int pad) {
        TextView t=VoiceUi.text(this,label,font,VoiceUi.SUB,false);
        t.setLineSpacing(dp(2),1f);
        parent.addView(t,gap(pad));
        return t;
    }
    private LinearLayout group(LinearLayout page,String title,int space) {
        TextView t=VoiceUi.text(this,title,14,VoiceUi.ACCENT,true);
        t.setAccessibilityHeading(true);
        t.setPadding(dp(15),0,0,dp(7));
        page.addView(t,gap(space));
        LinearLayout section=column();
        section.setBackground(VoiceUi.shape(this,VoiceUi.CARD,21));
        page.addView(section,lp(-1,-2));
        return section;
    }
    private LinearLayout detail(LinearLayout page,String title,int space) {
        LinearLayout v=group(page,title,space);
        v.setPadding(dp(18),dp(15),dp(18),dp(16));
        return v;
    }
    private VoiceUi.Row addRow(LinearLayout group,int glyph,String title,String hint,Runnable run) {
        VoiceUi.Row row=new VoiceUi.Row(this,glyph,title,hint,run);
        group.addView(row,lp(-1,-2));
        return row;
    }
    private void back() {
        if (selectedPage==main) finish();
        else openPage(main,selectedPage==permissions ? inputRow : engineRow);
    }
    private void openPage(LinearLayout page, View focus) {
        getSystemService(android.view.inputmethod.InputMethodManager.class)
                .hideSoftInputFromWindow(pages.getWindowToken(),0);
        if (selectedPage!=null) selectedPage.setVisibility(View.GONE);
        selectedPage=page;
        page.setVisibility(View.VISIBLE);
        pageTitle.setText(page==main ? "음성 인식" : page==permissions ? "마이크와 리모컨" : "음성 인식 방식");
        feedbackBanner.setVisibility(View.GONE);
        pages.scrollTo(0,0);
        handsFree.setNextFocusRightId(page==main ? testButton.getId() :
                page==permissions ? allowMic.getId() : chooseEngine.getId());
        if (focus!=null) focus.requestFocus();
        else if (page==permissions) allowMic.requestFocus();
        else if (page==engine) chooseEngine.requestFocus();
    }
    private Button allowMic, chooseEngine;
    private void testVoice() {
        long now=SystemClock.elapsedRealtime();
        if(now-lastTestClickMs<500L) return;
        lastTestClickMs=now;
        Intent intent=new Intent(this,VoicePromptActivity.class);
        intent.setAction(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE,"ko-KR");
        startActivityForResult(intent,200);
    }
    private void localEngine() {
        AndroidVoiceEngine.clear(prefs.edit())
                .putString("endpoint",VoicePolicy.DEFAULT_LOCAL_ENDPOINT).putString("token","")
                .putBoolean("allow_lan_http",false).apply();
        endpointInput.setText(VoicePolicy.DEFAULT_LOCAL_ENDPOINT);
        tokenInput.setText("");
        lanHttpCheck.setChecked(false);
        refreshInfo("오프라인 Whisper로 변경하고 외부 서버 설정을 지웠어요.",false);
    }
    private void buildMainPage() {
        LinearLayout sound=group(main,"음성 입력",0);
        testButton=addRow(sound,VoiceUi.MIC,"음성 시험","",this::testVoice);
        enrollButton=addRow(sound,VoiceUi.WAVE,"내 발음 등록","",this::enrollVoice);
        inputRow=addRow(sound,VoiceUi.REMOTE,"마이크와 리모컨","",() -> openPage(permissions,null));
        engineRow=addRow(sound,VoiceUi.ENGINE,"음성 인식 방식","",() -> openPage(engine,null));
        LinearLayout ai=group(main,"내 AI",15);
        aiButton=addRow(ai,VoiceUi.PC,"내 PC의 AI 연결","",
                () -> startActivity(new Intent(this,PersonalAiSettingsActivity.class)));
        aiExample=addRow(ai,VoiceUi.MESSAGE,"예시 질문으로 연결 확인","질문을 확인한 뒤 직접 전송",() -> {
            Intent example=new Intent(this,VoicePromptActivity.class);
            example.setAction(Intent.ACTION_VOICE_COMMAND);
            example.putExtra(VoicePromptActivity.EXAMPLE,true);
            startActivity(example);
        });
    }
    private void buildInputs() {
        LinearLayout box=detail(permissions,"입력 장치",0);
        inputDetails=summary(box,"",16,0);
        allowMic=tvButton("마이크 권한",true,() -> {
            if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)==PackageManager.PERMISSION_GRANTED)
                refreshInfo("마이크 권한이 허용되어 있어요.",false);
            else requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},1);
        });
        box.addView(allowMic,gap(14));
        if (Build.VERSION.SDK_INT>=31) {
            box.addView(tvButton("리모컨 권한",false,() -> {
                if(canConnect()) refreshInfo("블루투스 연결 권한이 허용되어 있어요.",false);
                else requestPermissions(new String[]{Manifest.permission.BLUETOOTH_CONNECT},2);
            }),gap(9));
        }
        LinearLayout guide=detail(permissions,"음성 입력 확인",15);
        summary(guide,"본체나 리모컨 가까이에서 말해 보세요. 음성 시험 화면에서 입력 크기를 확인할 수 있어요.",15,0);
        guide.addView(tvButton("음성 시험",false,this::testVoice),gap(12));
    }
    private void buildEngine() {
        LinearLayout box=detail(engine,"인식 서비스",0);
        statusSummaryText=summary(box,"",16,0);
        summary(box,"다른 앱을 선택하면 음성이 해당 앱에 전달돼요. 앱에 따라 외부 서버로 보낼 수 있어요.",14,8);
        chooseEngine=tvButton("설치된 음성 인식 서비스 선택",true,this::chooseService);
        box.addView(chooseEngine,gap(14));
        box.addView(tvButton("오프라인 Whisper로 복원",false,() ->
                new AlertDialog.Builder(this).setTitle("오프라인으로 복원할까요?")
                        .setMessage("선택한 앱과 외부 서버 설정을 지우고 TV 안에서 음성을 인식해요. 내 AI 연결은 유지돼요.")
                        .setNegativeButton("취소",null).setPositiveButton("복원",(d,w)->localEngine()).show()),gap(9));
        LinearLayout server=detail(engine,"고급 설정",15);
        summary(server,"서버 주소를 저장하면 선택한 Android 서비스가 해제돼요.",14,0);
        summary(server,"서버 주소",14,12);
        endpointInput=makeInput(server,VoicePolicy.DEFAULT_LOCAL_ENDPOINT,
                InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI);
        endpointInput.setText(prefs.getString("endpoint",VoicePolicy.DEFAULT_LOCAL_ENDPOINT));
        summary(server,"외부 서버 토큰",14,6);
        tokenInput=makeInput(server,"32~256자 · 주소가 바뀌면 다시 입력",
                InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
        tokenInput.setSaveEnabled(false);
        lanHttpCheck=new CheckBox(this);
        lanHttpCheck.setId(View.generateViewId());
        lanHttpCheck.setText("로컬 사설 IPv4 서버에 암호화되지 않은 HTTP 허용");
        lanHttpCheck.setTextColor(VoiceUi.ink(VoiceUi.TEXT,VoiceUi.DARK));
        lanHttpCheck.setButtonTintList(VoiceUi.ink(VoiceUi.ACCENT,VoiceUi.BLUE));
        lanHttpCheck.setTextSize(14);
        lanHttpCheck.setChecked(prefs.getBoolean("allow_lan_http",false));
        lanHttpCheck.setPadding(dp(10),dp(10),dp(10),dp(10));
        lanHttpCheck.setMinimumHeight(dp(48));
        lanHttpCheck.setBackground(VoiceUi.surface(this,VoiceUi.BUTTON,14));
        server.addView(lanHttpCheck,gap(7));
        server.addView(tvButton("서버 설정 저장",true,this::saveCustomEndpoint),gap(10));
    }
    private LinearLayout wakePanel() {
        LinearLayout panel=column();
        panel.setGravity(Gravity.CENTER_HORIZONTAL);
        GradientDrawable bg=new GradientDrawable(GradientDrawable.Orientation.TL_BR,
                new int[]{0xff1d2c49,0xff171f31,0xff191c25});
        bg.setCornerRadius(dp(28));
        panel.setBackground(bg);
        panel.setPadding(dp(18),dp(14),dp(18),dp(20));
        art=new VoiceUi.VoiceMark(this);
        panel.addView(art,new LinearLayout.LayoutParams(-1,0,1));
        TextView title=VoiceUi.text(this,"지니야",33,VoiceUi.TEXT,true);
        title.setAccessibilityHeading(true);
        panel.addView(title,lp(-2,-2));
        wakeStatus=VoiceUi.text(this,"",15,VoiceUi.ACCENT,true);
        wakeStatus.setGravity(Gravity.CENTER);
        wakeStatus.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        panel.addView(wakeStatus,gap(7));
        handsFree=tvButton("‘지니야’ 켜기",true,this::toggleWake);
        LinearLayout.LayoutParams toggle=gap(24);
        toggle.leftMargin=toggle.rightMargin=dp(16);
        panel.addView(handsFree,toggle);
        privacy=summary(panel,"",13,19);
        privacy.setGravity(Gravity.CENTER);
        privacy.setLineSpacing(dp(3),1f);
        return panel;
    }
    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN
                | WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        prefs=VoiceRecognitionService.preferences(this);
        LinearLayout root=column();
        root.setBackgroundColor(VoiceUi.CANVAS);
        root.setPadding(dp(30),dp(13),dp(30),dp(20));
        LinearLayout header=new LinearLayout(this);
        header.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout backButton=new LinearLayout(this);
        backButton.setId(View.generateViewId());
        backButton.setContentDescription("뒤로");
        backButton.setGravity(Gravity.CENTER);
        backButton.setBackground(VoiceUi.surface(this,VoiceUi.CARD,22));
        backButton.setFocusable(true);
        backButton.setDefaultFocusHighlightEnabled(false);
        backButton.setOnClickListener(v->back());
        backButton.addView(new VoiceUi.Glyph(this,VoiceUi.BACK),lp(dp(23),dp(23)));
        header.addView(backButton,lp(dp(42),dp(42)));
        pageTitle=VoiceUi.text(this,"음성 인식",30,VoiceUi.TEXT,true);
        pageTitle.setAccessibilityHeading(true);
        pageTitle.setPadding(dp(13),0,0,0);
        header.addView(pageTitle,new LinearLayout.LayoutParams(0,-2,1));
        root.addView(header,lp(-1,dp(54)));
        LinearLayout body=new LinearLayout(this);
        body.setPadding(0,dp(10),0,0);
        body.addView(wakePanel(),new LinearLayout.LayoutParams(0,-1,0.37f));
        pages=new ScrollView(this);
        pages.setVerticalScrollBarEnabled(false);
        pages.setFocusable(false);
        pages.setOverScrollMode(View.OVER_SCROLL_IF_CONTENT_SCROLLS);
        LinearLayout list=column();
        pages.addView(list);
        main=column();
        permissions=column();
        engine=column();
        list.addView(main);
        list.addView(permissions);
        list.addView(engine);
        permissions.setVisibility(View.GONE);
        engine.setVisibility(View.GONE);
        buildMainPage();
        buildInputs();
        buildEngine();
        LinearLayout.LayoutParams right=new LinearLayout.LayoutParams(0,-1,0.63f);
        right.leftMargin=dp(22);
        body.addView(pages,right);
        root.addView(body,new LinearLayout.LayoutParams(-1,0,1));
        feedbackBanner=VoiceUi.text(this,"",15,VoiceUi.ACCENT,true);
        feedbackBanner.setPadding(dp(16),dp(9),dp(16),dp(9));
        feedbackBanner.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        feedbackBanner.setVisibility(View.GONE);
        root.addView(feedbackBanner,gap(9));
        if(saved!=null) {
            endpointInput.setText(saved.getString("draft_endpoint",endpointInput.getText().toString()));
            lanHttpCheck.setChecked(saved.getBoolean("draft_lan_http",lanHttpCheck.isChecked()));
        }
        setContentView(root);
        handsFree.setNextFocusUpId(backButton.getId());
        testButton.setNextFocusUpId(backButton.getId());
        backButton.setNextFocusDownId(testButton.getId());
        if (Build.VERSION.SDK_INT>=33) getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT,this::back);
        openPage(main,testButton);
    }
    @Override public void onBackPressed() { back(); }
    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        if (endpointInput != null) {
            outState.putString("draft_endpoint", endpointInput.getText().toString());
        }
        if (lanHttpCheck != null) {
            outState.putBoolean("draft_lan_http", lanHttpCheck.isChecked());
        }
    }

    private EditText makeInput(LinearLayout parent, String hint, int inputType) {
        EditText e = new EditText(this);
        e.setId(View.generateViewId());
        e.setSingleLine(true);
        e.setHint(hint);
        VoiceUi.styleField(e);
        e.setInputType(inputType);
        e.setTypeface(Typeface.SANS_SERIF);
        e.setFilters(new InputFilter[]{new InputFilter.LengthFilter(256)});
        e.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.setMargins(0, 0, 0, dp(8));
        parent.addView(e, lp);
        return e;
    }

    private void chooseService() {
        if (Build.VERSION.SDK_INT < 33) {
            refreshInfo("다른 앱으로 음성을 전달하려면 Android 13 이상이 필요합니다.", true);
            return;
        }
        List<AndroidVoiceEngine.Candidate> services = AndroidVoiceEngine.candidates(this);
        if (services.isEmpty()) {
            refreshInfo("선택할 수 있는 다른 음성인식 서비스가 없습니다. 기존 설정을 유지합니다.", false);
            return;
        }
        String[] names = new String[services.size()];
        for (int i = 0; i < names.length; i++) names[i] = services.get(i).id();
        new AlertDialog.Builder(this)
                .setTitle("음성을 전달할 서비스 선택")
                .setItems(names, (dialog, which) -> confirmService(services.get(which)))
                .setNegativeButton("취소", null)
                .show();
    }

    private void confirmService(AndroidVoiceEngine.Candidate candidate) {
        new AlertDialog.Builder(this)
                .setTitle("이 서비스에 음성을 전달할까요?")
                .setMessage("패키지  " + candidate.name.getPackageName()
                        + "\n클래스  " + candidate.name.getClassName()
                        + "\n서명 SHA-256  " + candidate.signers
                        + "\n\n앱이 직접 마이크를 사용하거나 외부로 음성을 보낼 수 있습니다. "
                        + "서비스가 응답하지 않거나 서명이 달라지면 다른 엔진으로 자동 전환하지 않습니다.")
                .setNegativeButton("취소", null)
                .setPositiveButton("이 서비스 사용", (dialog, which) -> {
                    for (AndroidVoiceEngine.Candidate current : AndroidVoiceEngine.candidates(this)) {
                        if (candidate.name.equals(current.name) && candidate.signers.equals(current.signers)) {
                            current.select(prefs);
                            tokenInput.setText("");
                            refreshInfo("서비스를 선택했습니다. 음성 시험으로 입력 지원 여부를 확인하세요.", false);
                            return;
                        }
                    }
                    refreshInfo("선택한 서비스가 변경됐습니다. 목록을 다시 확인하세요.", true);
                }).show();
    }

    private boolean canConnect() {
        return Build.VERSION.SDK_INT < 31 ||
                checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED;
    }

    private boolean hasConnectedKtRemote() {
        if (!canConnect()) return false;
        try {
            BluetoothManager manager = getSystemService(BluetoothManager.class);
            if (manager == null || manager.getAdapter() == null || !manager.getAdapter().isEnabled()) return false;
            for (BluetoothDevice device : manager.getConnectedDevices(BluetoothProfile.GATT)) {
                if (VoicePolicy.isKtBleRemoteName(device.getName())) return true;
            }
        } catch (RuntimeException ignored) {
            // The controller can disappear while the settings screen is open.
        }
        return false;
    }

    private void saveCustomEndpoint() {
        try {
            String rawEndpoint = endpointInput.getText().toString().trim();
            String validated = VoicePolicy.validateEndpoint(rawEndpoint, lanHttpCheck.isChecked()).toString();
            String tok = tokenInput.getText().toString().trim();
            boolean local = VoicePolicy.DEFAULT_LOCAL_ENDPOINT.equals(validated);
            if (local) {
                tok = "";
            } else if (tok.isEmpty() && validated.equals(prefs.getString("endpoint", ""))) {
                tok = prefs.getString("token", "");
            }
            if (!VoicePolicy.validOptionalToken(tok)) {
                throw new IllegalArgumentException("토큰은 비워 두거나 32~256자 영문·숫자·-·_ 형식이어야 합니다.");
            }
            AndroidVoiceEngine.clear(prefs.edit())
                    .putString("endpoint", validated)
                    .putString("token", tok)
                    .putBoolean("allow_lan_http", lanHttpCheck.isChecked())
                    .apply();
            endpointInput.setText(validated);
            tokenInput.setText("");
            refreshInfo(local ? "오프라인 Whisper를 선택했습니다." : "외부 서버 설정을 저장했습니다.", false);
        } catch (IllegalArgumentException err) {
            refreshInfo("입력을 확인하세요. " + err.getMessage(), true);
        }
    }

    private void refreshInfo(String note, boolean isError) {
        AudioManager am = (AudioManager) getSystemService(AUDIO_SERVICE);
        boolean hasBuiltin = false;
        boolean hasRemoteBt = false;
        if (am != null) {
            for (AudioDeviceInfo dev : am.getDevices(AudioManager.GET_DEVICES_INPUTS)) {
                if (!dev.isSource()) continue;
                int t = dev.getType();
                if (t == AudioDeviceInfo.TYPE_BUILTIN_MIC) hasBuiltin = true;
                if (t == AudioDeviceInfo.TYPE_BLUETOOTH_SCO || t == AudioDeviceInfo.TYPE_BLE_HEADSET) {
                    hasRemoteBt = true;
                }
            }
        }
        boolean perm = checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
        String ep = prefs.getString("endpoint", VoicePolicy.DEFAULT_LOCAL_ENDPOINT);
        String component = prefs.getString(AndroidVoiceEngine.KEY, "");
        String engine;
        if (!component.isEmpty()) {
            engine = component;
            if (AndroidVoiceEngine.selected(this, component) == null)
                engine += " (서비스 또는 서명 확인 필요)";
        } else if (VoicePolicy.DEFAULT_LOCAL_ENDPOINT.equals(ep)) {
            engine = LocalVoiceEngine.installed() ? "오프라인 Whisper" : "오프라인 Whisper (설치 확인 필요)";
        } else {
            engine = "서버 " + ep;
        }
        boolean kt=hasConnectedKtRemote();
        String mic=hasBuiltin ? "본체 마이크" : "본체 마이크 감지 안 됨";
        String remote=kt ? "KT 리모컨 연결됨" : !canConnect() ? "리모컨 권한 필요" :
                hasRemoteBt ? "블루투스 오디오 연결됨" : "리모컨 연결 안 됨";
        boolean muted=am!=null && am.isMicrophoneMute();
        String access=!perm ? "마이크 권한 필요" : muted ? "마이크 음소거 중" : "마이크 권한 허용됨";
        testButton.note(!perm || muted ? access : hasRemoteBt ? "블루투스 오디오 우선" :
                kt ? "KT 리모컨 또는 본체 마이크" : mic+" · 한국어와 영어");
        inputRow.note(access+" · "+remote);
        inputDetails.setText(mic+"  ·  "+access+"\n"+remote+
                (hasRemoteBt ? "\n블루투스 오디오 입력을 먼저 사용해요." : ""));
        engineRow.note(component.isEmpty() && !VoicePolicy.DEFAULT_LOCAL_ENDPOINT.equals(ep)
                ? "외부 서버" : engine);
        statusSummaryText.setText(engine);
        feedbackBanner.removeCallbacks(hideFeedback);
        if (note == null || note.isEmpty()) {
            feedbackBanner.setVisibility(View.GONE);
        } else {
            feedbackBanner.postDelayed(hideFeedback,8000);
            GradientDrawable pill = new GradientDrawable();
            pill.setCornerRadius(dp(16));
            if (isError) {
                pill.setColor(0xFF3B1219);
                pill.setStroke(dp(1), 0xFFEF4444);
                feedbackBanner.setTextColor(0xFFFCA5A5);
            } else {
                pill.setColor(0xFF0F2E22);
                pill.setStroke(dp(1), 0xFF22C55E);
                feedbackBanner.setTextColor(0xFF86EFAC);
            }
            feedbackBanner.setBackground(pill);
            feedbackBanner.setText(note);
            feedbackBanner.setVisibility(View.VISIBLE);
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == 200 && resultCode == RESULT_OK && data != null) {
            ArrayList<String> res = data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
            if (res != null && !res.isEmpty()) {
                refreshInfo("인식 결과  \"" + res.get(0) + "\"", false);
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        boolean ok = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
        if (requestCode == 3) {
            if (ok) toggleWake();
            else refreshInfo("대기 상태와 중지 버튼을 표시하려면 알림을 허용하세요.", true);
        } else if (requestCode == 2) {
            refreshInfo(ok ? "블루투스 연결을 허용했습니다." : "리모컨 연결 권한이 없습니다. 본체 마이크로 시험하세요.", !ok);
        } else if (requestCode == 1) {
            refreshInfo(ok ? "마이크 권한이 허용되었습니다." : "음성인식을 사용하려면 마이크 권한이 필요합니다.", !ok);
        }
    }
}
