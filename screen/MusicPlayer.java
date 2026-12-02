package local.lx04.doubao.screen;

import android.content.Context;
import android.media.AudioManager;
import android.media.MediaPlayer;
import android.util.Log;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Minimal player: the relay owns the library and does any transcoding, this
 * side only keeps the current queue position and plays an HTTP stream.
 */
final class MusicPlayer {
    private static final String TAG = "DoubaoMusic";
    private static volatile Context app;
    private static volatile MediaPlayer player;
    private static volatile String base = "";
    private static volatile String token = "";
    private static volatile String query = "";
    private static volatile JSONArray queue = null;
    private static volatile int index = -1;
    private static volatile String title = "";
    private static volatile boolean paused;

    static void configure(Context context, String host, int port, String deviceToken) {
        app = context.getApplicationContext();
        base = "http://" + host + ":" + port;
        token = deviceToken;
    }

    static JSONObject get(String path) throws Exception {
        return request(path);
    }

    static synchronized String playQuery(String q) throws Exception {
        query = q == null ? "" : q;
        JSONObject response = request("/music/play?q=" + encode(query) + "&offset=0");
        return start(response);
    }

    static synchronized String playId(String id) throws Exception {
        query = "";
        JSONObject response = request("/music/play?id=" + encode(id));
        return start(response);
    }

    static synchronized String next() throws Exception {
        return step(1);
    }

    static synchronized String prev() throws Exception {
        return step(-1);
    }

    private static String step(int delta) throws Exception {
        if (queue == null || queue.length() == 0) throw new IllegalStateException("empty queue");
        int target = index + delta;
        if (target < 0) target = queue.length() - 1;
        if (target >= queue.length()) target = 0;
        JSONObject response = request("/music/play?q=" + encode(query) + "&offset=" + target);
        return start(response);
    }

    private static String start(JSONObject response) throws Exception {
        if (!response.optBoolean("ok", false))
            throw new IllegalStateException(response.optString("error", "play rejected"));
        queue = response.getJSONArray("queue");
        index = response.optInt("index", 0);
        JSONObject track = queue.getJSONObject(index);
        playUrl(track.getString("url"), track.optString("title", ""));
        return snapshot();
    }

    private static void playUrl(String url, String name) {
        stop();
        title = name;
        try {
            MediaPlayer fresh = new MediaPlayer();
            fresh.setAudioStreamType(AudioManager.STREAM_MUSIC);
            fresh.setDataSource(url);
            fresh.setOnPreparedListener(mp -> {
                focused(true);
                mp.start();
                paused = false;
            });
            fresh.setOnCompletionListener(mp -> new Thread(() -> {
                try {
                    next();
                } catch (Exception e) {
                    Log.w(TAG, "NEXT " + e.getClass().getSimpleName());
                }
            }, "doubao-music-next").start());
            fresh.setOnErrorListener((mp, what, extra) -> {
                Log.w(TAG, "ERROR " + what + "/" + extra);
                stop();
                return true;
            });
            fresh.prepareAsync();
            player = fresh;
        } catch (Exception e) {
            Log.e(TAG, "PLAY " + e.getClass().getSimpleName(), e);
            throw new IllegalStateException(e.getClass().getSimpleName());
        }
    }

    static synchronized String pause() {
        if (player != null) {
            try {
                player.pause();
                paused = true;
            } catch (Exception ignored) {}
        }
        return snapshot();
    }

    static synchronized String resume() {
        if (player != null) {
            try {
                player.start();
                paused = false;
                focused(true);
            } catch (Exception ignored) {}
        }
        return snapshot();
    }

    static synchronized String stop() {
        MediaPlayer current = player;
        player = null;
        focused(false);
        paused = false;
        if (current != null) {
            try { current.stop(); } catch (Exception ignored) {}
            try { current.release(); } catch (Exception ignored) {}
        }
        return snapshot();
    }

    static String status() {
        return snapshot();
    }

    static boolean playing() {
        return player != null && !paused;
    }

    private static void focused(boolean gain) {
        Context context = app;
        if (context == null) return;
        AudioManager audio = (AudioManager) context.getSystemService(Context.AUDIO_SERVICE);
        if (audio == null) return;
        try {
            if (gain) audio.requestAudioFocus(null, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN);
            else audio.abandonAudioFocus(null);
        } catch (Exception ignored) {}
    }

    private static String snapshot() {
        JSONObject out = new JSONObject();
        try {
            out.put("ok", true);
            out.put("title", title);
            out.put("index", index);
            out.put("total", queue == null ? 0 : queue.length());
            out.put("playing", playing());
            out.put("paused", paused);
            if (queue != null && index >= 0 && index < queue.length())
                out.put("artist", queue.getJSONObject(index).optString("artist", ""));
        } catch (Exception ignored) {}
        return out.toString();
    }

    private static JSONObject request(String path) throws Exception {
        URL url = new URL(base + path + (path.contains("?") ? "&" : "?") + "token=" + encode(token));
        HttpURLConnection connection = (HttpURLConnection) url.openConnection();
        connection.setConnectTimeout(5000);
        connection.setReadTimeout(120000);
        try {
            int code = connection.getResponseCode();
            StringBuilder text = new StringBuilder();
            try (BufferedReader reader = new BufferedReader(
                    new InputStreamReader(code >= 400 ? connection.getErrorStream() : connection.getInputStream(), "UTF-8"))) {
                String line;
                while ((line = reader.readLine()) != null) text.append(line);
            }
            if (code >= 400) throw new IllegalStateException("http " + code);
            return new JSONObject(text.toString());
        } finally {
            connection.disconnect();
        }
    }

    private static String encode(String value) throws Exception {
        return URLEncoder.encode(value == null ? "" : value, "UTF-8");
    }
}
