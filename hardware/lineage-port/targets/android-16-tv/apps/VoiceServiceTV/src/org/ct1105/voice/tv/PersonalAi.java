package org.ct1105.voice.tv;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.Proxy;
import java.net.SocketTimeoutException;
import java.net.URI;
import java.net.URISyntaxException;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.CancellationException;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import javax.net.ssl.SSLException;

/** One user-selected PC for this Android user. Only explicit pair/ask calls perform I/O. */
final class PersonalAi {
    static final String DEFAULT_ORIGIN = "http://127.0.0.1:18766";
    private static final String ENTRY = "connection";
    private static final String INVALID = "PC의 응답 형식을 확인할 수 없습니다.";
    private static final String CANCELLED = "요청을 취소했습니다.";
    private static final String TIMEOUT = "PC 응답 시간이 초과됐습니다. 잠시 후 다시 시도해 주세요.";
    private static final int MAX_BYTES = 64 * 1024;

    private final SharedPreferences prefs;
    private volatile boolean cancelled;
    private volatile FutureTask<JSONObject> task;
    private volatile HttpURLConnection connection;

    PersonalAi(Context context) {
        prefs = preferences(context);
    }

    private static SharedPreferences preferences(Context context) {
        return context.getSharedPreferences("personal_ai_v1", Context.MODE_PRIVATE);
    }

    static String validateOrigin(String value) throws IOException {
        if (DEFAULT_ORIGIN.equals(value)) return value;
        if (value != null && value.length() <= 512 && value.indexOf('%') < 0) {
            try {
                URI u = new URI(value);
                if ("https".equalsIgnoreCase(u.getScheme()) && u.getHost() != null
                        && !u.getHost().isEmpty() && u.getRawUserInfo() == null
                        && u.getRawPath().isEmpty() && u.getRawQuery() == null
                        && u.getRawFragment() == null && !u.getRawAuthority().endsWith(":")
                        && u.getPort() != 0 && u.getPort() <= 65535
                        && value.equalsIgnoreCase("https://" + u.getRawAuthority())) {
                    return "https://" + u.getRawAuthority();
                }
            } catch (URISyntaxException ignored) {}
        }
        throw new IOException("기본 주소 또는 경로가 없는 HTTPS 주소를 입력해 주세요.");
    }

    private static String field(JSONObject json, String name, String pattern) throws IOException {
        Object value = json.opt(name);
        if (!(value instanceof String) || !((String) value).matches(pattern)) throw new IOException(INVALID);
        return (String) value;
    }

    private static final class Link {
        final String origin, token, provider, model;

        Link(String address, String bearer, JSONObject response) throws IOException {
            origin = validateOrigin(address);
            token = bearer == null ? field(response, "token", "[0-9a-f]{64}") : bearer;
            provider = field(response, "provider", "codex|claude|antigravity|deepseek|ollama");
            String name = response.isNull("model") ? "" :
                    field(response, "model", "[^\\p{Cc}\\p{Cf}\\p{Zl}\\p{Zp}]{0,256}").trim();
            model = name.isEmpty() ? "default" : name;
        }

        void save(SharedPreferences prefs) throws IOException {
            try {
                // Persist only the connection, never the pairing code, question, or answer.
                String data = new JSONObject().put("origin", origin).put("token", token)
                        .put("provider", provider).put("model", model).toString();
                if (!prefs.edit().putString(ENTRY, data).commit()) {
                    prefs.edit().remove(ENTRY).apply();
                    throw new IOException("TV에 연결 정보를 저장하지 못했습니다.");
                }
            } catch (JSONException error) {
                throw new IOException(INVALID);
            }
        }
    }

    private static Link read(SharedPreferences prefs) {
        String raw = prefs.getString(ENTRY, null);
        if (raw == null) return null;
        try {
            JSONObject json = new JSONObject(raw);
            return new Link(json.optString("origin"), null, json);
        } catch (IOException | JSONException invalid) {
            return null;
        }
    }

    static boolean paired(Context context) {
        return read(preferences(context)) != null;
    }

    static String label(Context context) {
        Link link = read(preferences(context));
        return link == null ? "연결 안 됨" : link.provider + " · " + link.model;
    }

    static String address(Context context) {
        Link link = read(preferences(context));
        return link == null ? DEFAULT_ORIGIN : link.origin;
    }

    static synchronized void forget(Context context) {
        HandsFreeService.disable(context);
        preferences(context).edit().remove(ENTRY).apply();
    }

    void pair(String address, String code) throws IOException {
        String origin = validateOrigin(address);
        if (code == null || !code.matches("[0-9]{8}")) throw new IOException("연결 코드 8자리를 입력해 주세요.");
        if (read(prefs) != null) throw new IOException("기존 PC 연결을 먼저 해제해 주세요.");
        JSONObject result = request(origin, null, code, false);
        Link link = new Link(origin, null, result);
        synchronized (PersonalAi.class) {
            if (cancelled || read(prefs) != null) throw new IOException(CANCELLED);
            link.save(prefs);
        }
    }

    String ask(String text) throws IOException {
        return exchange(text, false).optString("answer").trim();
    }

    byte[] converse(String text) throws IOException {
        JSONObject result = exchange(text, true);
        Object encoded = result.opt("pcm16");
        if (!(encoded instanceof String) || ((String) encoded).length() > 1280000)
            throw new IOException(INVALID);
        try {
            byte[] pcm = java.util.Base64.getDecoder().decode((String) encoded);
            if (pcm.length < 320 || pcm.length > 960000 || (pcm.length & 1) != 0)
                throw new IOException(INVALID);
            return pcm;
        } catch (IllegalArgumentException badEncoding) {
            throw new IOException(INVALID);
        }
    }

    private JSONObject exchange(String text, boolean spoken) throws IOException {
        if (text == null || text.trim().isEmpty()) throw new IOException("질문을 입력해 주세요.");
        // Match bridge.mjs, including its JavaScript UTF-16 length limit.
        if (text.length() > 1000) throw new IOException("질문은 1,000자 이내로 입력해 주세요.");
        if (!StandardCharsets.UTF_8.newEncoder().canEncode(text)) throw new IOException("질문 내용을 확인해 주세요.");
        for (int i = 0; i < text.length(); i++) {
            if (Character.isISOControl(text.charAt(i))) throw new IOException("질문을 한 줄로 입력해 주세요.");
        }
        Link link = read(prefs);
        if (link == null) throw new IOException("먼저 내 PC를 연결해 주세요.");
        JSONObject result = request(link.origin, link.token, text.trim(), spoken);
        Link latest = new Link(link.origin, link.token, result);
        Object answer = result.opt("answer");
        if (!(answer instanceof String)) throw new IOException(INVALID);
        String reply = (String) answer;
        if (reply.trim().isEmpty() || reply.length() > 4096) {
            throw new IOException(INVALID);
        }
        synchronized (PersonalAi.class) {
            checkActive(link.origin, link.token);
            if (!latest.provider.equals(link.provider) || !latest.model.equals(link.model)) {
                throw new IOException("PC의 AI 설정이 변경됐습니다. 새 코드로 다시 연결해 주세요.");
            }
        }
        return result;
    }

    private void checkActive(String origin, String token) throws IOException {
        if (cancelled) throw new IOException(CANCELLED);
        if (token == null) return;
        Link current = read(prefs);
        if (current == null || !current.origin.equals(origin) || !current.token.equals(token)) {
            throw new IOException(CANCELLED);
        }
    }

    void cancel() {
        cancelled = true;
        FutureTask<JSONObject> pending = task;
        if (pending != null) pending.cancel(true);
        HttpURLConnection active = connection;
        // disconnect() can block in TLS. Never run it on the Activity's main thread.
        if (active != null) new Thread(() -> close(active), "AiDisconnect").start();
    }

    private static void close(HttpURLConnection active) {
        try { active.disconnect(); } catch (RuntimeException ignored) {}
    }

    private JSONObject request(String origin, String token, String value, boolean spoken) throws IOException {
        // Read timeouts alone do not bound DNS, TLS or a server trickling response bytes.
        FutureTask<JSONObject> pending = new FutureTask<>(() -> post(origin, token, value, spoken));
        task = pending;
        try {
            checkActive(origin, token);
            new Thread(pending, "AiRequest").start();
            return pending.get(token == null ? 20 : 73, TimeUnit.SECONDS);
        } catch (TimeoutException timeout) {
            cancel();
            throw new IOException(TIMEOUT);
        } catch (InterruptedException interrupted) {
            cancel();
            Thread.currentThread().interrupt();
            throw new IOException(CANCELLED);
        } catch (CancellationException stopped) {
            throw new IOException(CANCELLED);
        } catch (ExecutionException failed) {
            Throwable cause = failed.getCause();
            if (cause instanceof IOException) throw (IOException) cause;
            throw new IOException(INVALID);
        } finally {
            task = null;
        }
    }

    private JSONObject post(String origin, String token, String value, boolean spoken) throws IOException {
        boolean pairing = token == null;
        int maxBytes = spoken ? 1280000 + MAX_BYTES : MAX_BYTES;
        int status;
        byte[] response;
        try {
            URL endpoint = new URL(origin + (pairing ? "/v1/pair" : spoken ? "/v1/converse" : "/v1/ask"));
            HttpURLConnection c = (HttpURLConnection) endpoint.openConnection(Proxy.NO_PROXY);
            connection = c;
            try {
                c.setInstanceFollowRedirects(false);
                c.setUseCaches(false);
                c.setConnectTimeout(8000);
                c.setReadTimeout(pairing ? 15000 : 71000);
                c.setRequestMethod("POST");
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                c.setRequestProperty("Accept", "application/json");
                if (!pairing) c.setRequestProperty("Authorization", "Bearer " + token);
                byte[] body = new JSONObject().put(pairing ? "code" : "text", value)
                        .toString().getBytes(StandardCharsets.UTF_8);
                c.setFixedLengthStreamingMode(body.length);
                checkActive(origin, token);
                try (OutputStream out = c.getOutputStream()) {
                    checkActive(origin, token);
                    out.write(body);
                }
                status = c.getResponseCode();
                if (status < 200 || status >= 300) throw statusError(status, pairing);
                if (c.getContentLengthLong() > maxBytes) throw new ResponseError(INVALID);
                try (InputStream in = c.getInputStream()) {
                    ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                    byte[] block = new byte[4096];
                    int n;
                    while ((n = in.read(block)) != -1) {
                        if (cancelled) throw new ResponseError(CANCELLED);
                        if (bytes.size() + n > maxBytes) throw new ResponseError(INVALID);
                        bytes.write(block, 0, n);
                    }
                    response = bytes.toByteArray();
                }
            } finally {
                connection = null;
                close(c);
            }
            return new JSONObject(new String(response, StandardCharsets.UTF_8));
        } catch (ResponseError known) {
            throw known;
        } catch (SocketTimeoutException timeout) {
            throw new IOException(TIMEOUT);
        } catch (SSLException invalidCertificate) {
            throw new IOException("PC의 HTTPS 인증서와 주소를 확인해 주세요.");
        } catch (JSONException invalid) {
            throw new IOException(INVALID);
        } catch (IOException unavailable) {
            throw new IOException(cancelled ? CANCELLED : "PC 연결을 확인해 주세요. PC 프로그램과 연결 주소를 확인하세요.");
        }
    }

    // The remote error body may contain credentials or provider diagnostics. Never display it.
    private static final class ResponseError extends IOException {
        ResponseError(String message) { super(message); }
    }

    private static ResponseError statusError(int status, boolean pairing) {
        if (status == 401 || status == 403 || (pairing && (status == 400 || status == 410))) {
            return new ResponseError(pairing ? "코드가 틀렸거나 만료됐습니다. PC에서 새 코드를 받아 주세요."
                    : "PC 인증이 만료됐습니다. 연결을 해제한 뒤 새 코드로 연결해 주세요.");
        }
        if (status == 429) return new ResponseError("요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.");
        if (status == 502 || status == 503) return new ResponseError("PC에서 AI 모델의 실행 상태와 설정을 확인해 주세요.");
        if (status == 408 || status == 504) return new ResponseError(TIMEOUT);
        if (status >= 300 && status < 400) return new ResponseError("다른 주소로 이동할 수 없습니다. PC 주소를 확인해 주세요.");
        return new ResponseError("PC에서 요청을 처리하지 못했습니다. PC 설정을 확인해 주세요.");
    }
}
