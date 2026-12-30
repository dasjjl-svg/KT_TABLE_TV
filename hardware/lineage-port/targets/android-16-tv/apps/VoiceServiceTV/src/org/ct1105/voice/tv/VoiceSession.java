package org.ct1105.voice.tv;

import android.Manifest;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ResultReceiver;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import java.util.ArrayList;

import static org.ct1105.voice.tv.VoicePopup.*;

/** Owns one manual prompt in the voice app, including the microphone and private AI settings. */
final class VoiceSession {
    private final Context context;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final boolean command;
    private final String language;
    private ResultReceiver client;
    private SpeechRecognizer recognizer;
    private PersonalAi activeQuestion;
    private String pending;

    VoiceSession(Context context, boolean command, String language) {
        this.context = context;
        this.command = command;
        this.language = language == null ? "ko-KR" : language;
    }

    void action(int what, ResultReceiver receiver) {
        if (what == CANCEL) {
            close();
        } else if (what == LISTEN || what == EXAMPLE) {
            close();
            client = receiver;
            if (what == EXAMPLE) transcript("대한민국 수도 이름을 알려주세요.");
            else listen();
        } else if (what == STOP && recognizer != null) {
            try {
                recognizer.stopListening();
            } catch (RuntimeException unavailable) {
                destroyRecognizer();
                send(ERROR, "음성 인식이 중단됐어요. 다시 시도해 주세요.");
            }
        } else if (what == ASK && pending != null && activeQuestion == null && command) {
            ask();
        }
    }

    private void send(int event, String text) {
        Bundle data = new Bundle();
        data.putString(TEXT, text);
        if (event == TRANSCRIPT && command && PersonalAi.paired(context)) {
            data.putString(ACCOUNT, PersonalAi.label(context));
        }
        if (client != null) client.send(event, data);
    }

    private void transcript(String text) {
        pending = text;
        send(TRANSCRIPT, text);
    }

    private void listen() {
        if (context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            send(NO_PERMISSION, "");
            return;
        }
        try {
            SpeechRecognizer engine = SpeechRecognizer.createSpeechRecognizer(context,
                    new ComponentName(context, VoiceRecognitionService.class));
            recognizer = engine;
            engine.setRecognitionListener(new RecognitionListener() {
                @Override public void onReadyForSpeech(Bundle params) {
                    if (recognizer != engine) return;
                    String source = params == null ? "마이크" : params.getString(VoiceRecognitionService.INPUT, "마이크");
                    String name = params == null ? "" : params.getString(VoiceRecognitionService.ENGINE, "");
                    send(READY, name.isEmpty() ? source : source + "  ·  " + name);
                }
                @Override public void onBeginningOfSpeech() {
                    if (recognizer == engine) send(SPEAKING, "");
                }
                @Override public void onRmsChanged(float db) {
                    if (recognizer != engine) return;
                    Bundle data = new Bundle();
                    data.putFloat(LEVEL, db);
                    client.send(METER, data);
                }
                @Override public void onEndOfSpeech() {
                    if (recognizer == engine) send(PROCESSING, "");
                }
                @Override public void onError(int error) {
                    if (recognizer != engine) return;
                    destroyRecognizer();
                    String msg = error == SpeechRecognizer.ERROR_AUDIO
                            ? "마이크를 사용할 수 없어요. 연결과 음소거 상태를 확인해 주세요."
                            : error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT || error == SpeechRecognizer.ERROR_NO_MATCH
                            ? "목소리가 들리지 않았어요. 다시 말씀해 주세요."
                            : error == SpeechRecognizer.ERROR_SERVER
                            ? "음성 인식 엔진이 응답하지 않아요. 설정을 확인해 주세요."
                            : "음성 인식 오류가 발생했어요 (코드 " + error + "). 다시 시도해 주세요.";
                    send(ERROR, msg);
                }
                @Override public void onResults(Bundle results) {
                    if (recognizer != engine) return;
                    destroyRecognizer();
                    ArrayList<String> list = results == null ? null
                            : results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
                    if (list == null || list.isEmpty() || list.get(0) == null || list.get(0).trim().isEmpty()) {
                        send(ERROR, "인식된 문장이 없어요. 다시 말씀해 주세요.");
                    } else {
                        transcript(list.get(0).trim());
                    }
                }
                @Override public void onBufferReceived(byte[] buffer) {}
                @Override public void onPartialResults(Bundle partialResults) {}
                @Override public void onEvent(int eventType, Bundle params) {}
            });
            Intent req = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
            req.putExtra(RecognizerIntent.EXTRA_LANGUAGE, language);
            req.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
            req.putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1);
            req.putExtra(VoiceRecognitionService.TV_COMMAND, command);
            engine.startListening(req);
        } catch (RuntimeException unavailable) {
            destroyRecognizer();
            send(ERROR, "음성 인식을 시작할 수 없어요. 잠시 후 다시 시도해 주세요.");
        }
    }

    // Never accept arbitrary question text from another app. Only submit our last result on ASK.
    private void ask() {
        if (!PersonalAi.paired(context)) {
            send(ANSWER_ERROR, "내 AI 연결을 확인해 주세요.");
            return;
        }
        final PersonalAi ai = new PersonalAi(context);
        final String question = pending;
        activeQuestion = ai;
        new Thread(() -> {
            try {
                String answer = ai.ask(question);
                main.post(() -> finishQuestion(ai, ANSWER, answer));
            } catch (java.io.IOException error) {
                main.post(() -> finishQuestion(ai, ANSWER_ERROR, error.getMessage()));
            } catch (RuntimeException error) {
                main.post(() -> finishQuestion(ai, ANSWER_ERROR, "PC 연결과 모델 상태를 확인해 주세요."));
            }
        }, "owner-voice-question").start();
    }

    private void finishQuestion(PersonalAi ai, int event, String answer) {
        if (activeQuestion != ai) return;
        activeQuestion = null;
        send(event, answer);
    }

    private void destroyRecognizer() {
        SpeechRecognizer previous = recognizer;
        recognizer = null;
        if (previous == null) return;
        try { previous.cancel(); } catch (RuntimeException ignored) {}
        try { previous.destroy(); } catch (RuntimeException ignored) {}
    }

    void close() {
        destroyRecognizer();
        client = null;
        pending = null;
        if (activeQuestion != null) activeQuestion.cancel();
        activeQuestion = null;
    }
}
