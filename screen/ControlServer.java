package local.lx04.doubao.screen;

import android.content.Context;
import android.content.Intent;
import android.media.AudioManager;
import android.media.MediaPlayer;
import android.os.Build;
import android.os.StatFs;
import android.os.SystemClock;
import android.util.Log;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URLDecoder;
import java.util.HashMap;
import java.util.Map;
import org.json.JSONObject;

/** Loopback LAN command endpoint so the relay can drive the speaker itself. */
public final class ControlServer {
    private static final String TAG = "DoubaoControl";
    private static final int PORT = 18879;
    private static volatile boolean running;
    private static volatile String token = "";
    private static volatile Context app;
    private static volatile MediaPlayer player;
    private static volatile android.media.ToneGenerator tone;

    public static void start(Context context) {
        if (running) return;
        app = context.getApplicationContext();
        readConfig(app);
        running = true;
        new Thread(ControlServer::serve, "doubao-control").start();
    }

    /** Token plus the relay address used for music streaming. */
    private static void readConfig(Context context) {
        File config = new File(context.getFilesDir(), "service-config.json");
        try (FileInputStream in = new FileInputStream(config)) {
            byte[] buffer = new byte[(int) config.length()];
            int n = in.read(buffer);
            if (n <= 0) return;
            JSONObject json = new JSONObject(new String(buffer, 0, n, "UTF-8"));
            token = json.optString("token", "");
            String host = json.optString("host", "");
            int port = json.optInt("music_port", 18880);
            if (!host.isEmpty()) MusicPlayer.configure(context, host, port, token);
        } catch (Exception e) {
            Log.e(TAG, "CONFIG " + e.getClass().getSimpleName());
        }
    }

    private static void serve() {
        while (running) {
            ServerSocket server = null;
            try {
                server = new ServerSocket(PORT, 4, InetAddress.getByName("0.0.0.0"));
                while (running) {
                    try (Socket socket = server.accept()) {
                        socket.setSoTimeout(4000);
                        handle(socket);
                    } catch (Exception e) {
                        Log.w(TAG, "ACCEPT " + e.getClass().getSimpleName());
                    }
                }
            } catch (Exception e) {
                Log.e(TAG, "LISTEN " + e.getClass().getSimpleName());
                try { Thread.sleep(2000); } catch (InterruptedException ignored) {}
            } finally {
                if (server != null) try { server.close(); } catch (Exception ignored) {}
            }
        }
    }

    private static void handle(Socket socket) throws Exception {
        BufferedReader reader = new BufferedReader(new InputStreamReader(socket.getInputStream(), "UTF-8"));
        String request = reader.readLine();
        if (request == null) return;
        StringBuilder body = new StringBuilder();
        String status = "200 OK";
        Map<String, String> query = new HashMap<>();
        String path = "";
        try {
            String[] parts = request.split(" ");
            if (parts.length < 2) throw new IllegalArgumentException("bad request");
            String target = parts[1];
            int mark = target.indexOf('?');
            path = mark < 0 ? target : target.substring(0, mark);
            if (mark >= 0) {
                for (String pair : target.substring(mark + 1).split("&")) {
                    int eq = pair.indexOf('=');
                    if (eq < 0) query.put(pair, "");
                    else query.put(pair.substring(0, eq), URLDecoder.decode(pair.substring(eq + 1), "UTF-8"));
                }
            }
            if (!path.equals("/status") && !token.isEmpty() && !token.equals(query.get("token")))
                throw new SecurityException("token rejected");
            body.append(execute(path, query));
        } catch (SecurityException e) {
            status = "403 Forbidden";
            body.setLength(0);
            body.append("{\"ok\":false,\"error\":\"forbidden\"}");
        } catch (Exception e) {
            status = "400 Bad Request";
            body.setLength(0);
            body.append("{\"ok\":false,\"error\":\"").append(e.getClass().getSimpleName()).append("\"}");
        }
        byte[] payload = body.toString().getBytes("UTF-8");
        String header = "HTTP/1.1 " + status + "\r\nContent-Type: application/json; charset=utf-8\r\n"
                + "Content-Length: " + payload.length + "\r\nConnection: close\r\n\r\n";
        OutputStream out = socket.getOutputStream();
        out.write(header.getBytes("UTF-8"));
        out.write(payload);
        out.flush();
    }

    private static String execute(String path, Map<String, String> query) throws Exception {
        AudioManager audio = (AudioManager) app.getSystemService(Context.AUDIO_SERVICE);
        if (path.equals("/status"))
            return "{\"ok\":true,\"volume\":" + audio.getStreamVolume(AudioManager.STREAM_MUSIC)
                    + ",\"playing\":" + (player != null) + "}";
        if (path.equals("/info")) return deviceInfo(audio);
        if (path.equals("/sh")) return shell(query.getOrDefault("cmd", ""));
        if (path.equals("/notify")) {
            String text = query.getOrDefault("text", "");
            StateReceiver.notice = text.length() > 200 ? text.substring(0, 200) : text;
            app.startActivity(new Intent(app, ConversationActivity.class)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP));
            final ConversationActivity view = StateReceiver.visible;
            if (view != null) view.runOnUiThread(view::render);
            try {
                if (tone == null) tone = new android.media.ToneGenerator(AudioManager.STREAM_MUSIC, 90);
                tone.startTone(android.media.ToneGenerator.TONE_PROP_BEEP2, 700);
            } catch (Exception ignored) { }
            return "{\"ok\":true}";
        }
        switch (path) {
            case "/volume/up":
                audio.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_RAISE, 0);
                break;
            case "/volume/down":
                audio.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_LOWER, 0);
                break;
            case "/volume/set":
                audio.setStreamVolume(AudioManager.STREAM_MUSIC,
                        Integer.parseInt(query.getOrDefault("level", "5")), 0);
                break;
            case "/volume/mute":
                audio.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_TOGGLE_MUTE, 0);
                break;
            case "/play":
                stopPlayback();
                MusicPlayer.pause();
                player = new MediaPlayer();
                player.setAudioStreamType(AudioManager.STREAM_MUSIC);
                player.setDataSource(query.get("url"));
                player.setOnCompletionListener(mp -> {});
                player.prepare();
                player.start();
                break;
            case "/music/play": {
                stopPlayback();
                String trackId = query.get("id");
                if (trackId == null) return MusicPlayer.playQuery(query.getOrDefault("q", ""));
                return MusicPlayer.playId(trackId);
            }
            case "/music/next":
                return MusicPlayer.next();
            case "/music/prev":
                return MusicPlayer.prev();
            case "/music/pause":
                return MusicPlayer.pause();
            case "/music/resume":
                return MusicPlayer.resume();
            case "/music/stop":
                return MusicPlayer.stop();
            case "/music/status":
                return MusicPlayer.status();
            case "/stop":
                stopPlayback();
                MusicPlayer.stop();
                break;
            case "/home": {
                Intent home = new Intent(app, ConversationActivity.class)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
                app.startActivity(home);
                break;
            }
            case "/launch": {
                String pkg = query.get("pkg");
                Intent launch = app.getPackageManager().getLaunchIntentForPackage(pkg);
                if (launch == null) return "{\"ok\":false,\"error\":\"no launcher for " + pkg + "\"}";
                app.startActivity(launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
                break;
            }
            default:
                return "{\"ok\":false,\"error\":\"unknown action\"}";
        }
        return "{\"ok\":true,\"volume\":" + audio.getStreamVolume(AudioManager.STREAM_MUSIC) + "}";
    }

    /** Hardware and runtime snapshot; every field degrades to empty instead of failing. */
    private static String deviceInfo(AudioManager audio) {
        JSONObject out = new JSONObject();
        try {
            out.put("ok", true);
            out.put("model", Build.MODEL);
            out.put("brand", Build.BRAND);
            out.put("android", Build.VERSION.RELEASE);
            out.put("sdk", Build.VERSION.SDK_INT);
            out.put("cores", Runtime.getRuntime().availableProcessors());
            out.put("cpu", firstLine("/proc/cpuinfo", "Hardware"));
            out.put("load", readText("/proc/loadavg").split(" ")[0]);
            long[] mem = memInfo();
            out.put("mem_total_kb", mem[0]);
            out.put("mem_avail_kb", mem[1]);
            StatFs stat = new StatFs(app.getFilesDir().getAbsolutePath());
            out.put("data_total_mb", stat.getBlockCountLong() * stat.getBlockSizeLong() / 1048576L);
            out.put("data_free_mb", stat.getAvailableBlocksLong() * stat.getBlockSizeLong() / 1048576L);
            out.put("uptime_s", SystemClock.elapsedRealtime() / 1000L);
            out.put("temp_c", maxThermalCentiC() / 100.0);
            out.put("volume", audio.getStreamVolume(AudioManager.STREAM_MUSIC));
            out.put("volume_max", audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC));
            out.put("playing", player != null);
            out.put("music", MusicPlayer.playing());
            out.put("ip", localIpv4());
        } catch (Exception e) {
            Log.w(TAG, "INFO " + e.getClass().getSimpleName());
        }
        return out.toString();
    }

    /** Whitelisted root shell for system-level actions; rejects shell metacharacters. */
    private static String shell(String cmd) throws Exception {
        if (cmd.isEmpty()) return "{\"ok\":false,\"error\":\"missing cmd\"}";
        for (char bad : new char[] {';', '|', '&', '>', '<', '`', '$', '\n', '\r'})
            if (cmd.indexOf(bad) >= 0) return "{\"ok\":false,\"error\":\"metachar\"}";
        String[] allowed = {"am ", "pm ", "settings ", "dumpsys ", "svc ", "wm ", "input ", "cmd ", "logcat -c", "reboot", "getprop ", "setprop "};
        boolean ok = false;
        for (String prefix : allowed) if (cmd.startsWith(prefix)) ok = true;
        if (!ok) return "{\"ok\":false,\"error\":\"not allowed\"}";
        String su = null;
        for (String candidate : new String[] {"/system/xbin/su", "/system/bin/su", "/sbin/su"})
            if (new File(candidate).canExecute()) { su = candidate; break; }
        if (su == null) return "{\"ok\":false,\"error\":\"no su\"}";
        Process process = Runtime.getRuntime().exec(new String[] {su, "-c", cmd});
        StringBuilder text = new StringBuilder();
        StringBuilder err = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(process.getInputStream()))) {
            String line;
            while ((line = reader.readLine()) != null && text.length() < 4000) text.append(line).append('\n');
        }
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(process.getErrorStream()))) {
            String line;
            while ((line = reader.readLine()) != null && err.length() < 800) err.append(line).append('\n');
        }
        process.waitFor();
        JSONObject out = new JSONObject();
        out.put("ok", true);
        out.put("code", process.exitValue());
        out.put("out", text.toString().trim());
        if (err.length() > 0) out.put("err", err.toString().trim());
        return out.toString();
    }

    private static String readText(String path) {
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(new FileInputStream(path), "UTF-8"))) {
            StringBuilder text = new StringBuilder();
            String line;
            while ((line = reader.readLine()) != null && text.length() < 8192) text.append(line).append('\n');
            return text.toString();
        } catch (Exception e) {
            return "";
        }
    }

    private static String firstLine(String path, String key) {
        for (String line : readText(path).split("\n"))
            if (line.startsWith(key)) return line.substring(line.indexOf(':') + 1).trim();
        return "";
    }

    private static long[] memInfo() {
        long total = 0, avail = 0;
        for (String line : readText("/proc/meminfo").split("\n")) {
            String[] parts = line.split("\\s+");
            if (parts.length < 2) continue;
            if (parts[0].equals("MemTotal:")) total = Long.parseLong(parts[1]);
            if (parts[0].equals("MemAvailable:")) avail = Long.parseLong(parts[1]);
        }
        return new long[] {total, avail};
    }

    private static long maxThermalCentiC() {
        long max = 0;
        File[] zones = new File("/sys/class/thermal").listFiles();
        if (zones == null) return 0;
        for (File zone : zones) {
            try {
                String type = readText(new File(zone, "type").getAbsolutePath()).trim();
                if (!type.startsWith("cpu") && !type.startsWith("soc") && !type.equals("mtktscpu")) continue;
                max = Math.max(max, Long.parseLong(readText(new File(zone, "temp").getAbsolutePath()).trim()));
            } catch (Exception ignored) {}
        }
        return max;
    }

    private static String localIpv4() {
        try {
            java.util.Enumeration<java.net.NetworkInterface> interfaces = java.net.NetworkInterface.getNetworkInterfaces();
            while (interfaces.hasMoreElements()) {
                java.net.NetworkInterface card = interfaces.nextElement();
                if (!card.isUp() || card.isLoopback()) continue;
                java.util.Enumeration<java.net.InetAddress> addresses = card.getInetAddresses();
                while (addresses.hasMoreElements()) {
                    InetAddress address = addresses.nextElement();
                    if (address instanceof java.net.Inet4Address && !address.isLoopbackAddress())
                        return address.getHostAddress();
                }
            }
        } catch (Exception ignored) {}
        return "";
    }

    private static void stopPlayback() {
        MediaPlayer current = player;
        player = null;
        if (current == null) return;
        try { current.stop(); } catch (Exception ignored) {}
        try { current.release(); } catch (Exception ignored) {}
    }
}
