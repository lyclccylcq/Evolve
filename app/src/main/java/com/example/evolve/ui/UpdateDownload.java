package com.example.evolve.ui;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Locale;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.Response;

/** One worker per APK. A partial file belongs to a specific version and SHA-256. */
final class UpdateDownload {
    interface Source {
        Call<ResponseBody> request(String range);
    }

    static final int RETRIES = 3;
    private static final Pattern RANGE = Pattern.compile("bytes (\\d+)-(\\d+)/(\\d+)", Pattern.CASE_INSENSITIVE);
    private static final Pattern CACHE = Pattern.compile("Evolve-(\\d+)(?:\\.apk|-[0-9a-f]{64}\\.part)");
    final File target;
    final File part;
    final long total;
    private final String digest;
    private final Source source;
    private final int backoffMs;
    private volatile boolean paused;
    private volatile Call<ResponseBody> current;
    private volatile long done;
    private volatile long lastData;
    private volatile String stage = "准备下载…";
    private volatile int attempt;
    private final Rate rate = new Rate();

    UpdateDownload(File dir, int version, long size, String sha256, Source source, int backoffMs) {
        if (size <= 0 || version <= 0 || sha256 == null || !sha256.matches("[0-9A-Fa-f]{64}")) {
            throw new IllegalArgumentException("安装包信息不完整，请重新检查更新");
        }
        this.total = size;
        this.digest = sha256.toLowerCase(Locale.ROOT);
        this.source = source;
        this.backoffMs = backoffMs;
        target = new File(dir, "Evolve-" + version + ".apk");
        part = new File(dir, "Evolve-" + version + "-" + digest + ".part");
        done = Math.min(part.length(), total);
    }

    static boolean obsolete(String name, int installed) {
        Matcher m = CACHE.matcher(name);
        if (!m.matches()) return name.endsWith(".part") || name.endsWith(".apk");
        try {
            return Integer.parseInt(m.group(1)) <= installed;
        } catch (NumberFormatException ignored) {
            return true;
        }
    }

    synchronized void pause() {
        paused = true;
        Call<ResponseBody> request = current;
        if (request != null) request.cancel();
        notifyAll();
    }

    boolean isPaused() {
        return paused;
    }

    long downloaded() {
        return done;
    }

    private static long now() {
        return TimeUnit.NANOSECONDS.toMillis(System.nanoTime());
    }

    // Called on each UI tick, including when the socket has stopped delivering bytes.
    String status() {
        String message = stage;
        if (message != null) return message;
        long time = now();
        if (time - lastData >= 4000) return "暂时没有收到数据，等待自动重连…";
        return rate.describe(time, done, total);
    }

    static final class Rate {
        private long since, start;
        private double speed;

        synchronized void reset(long time, long position) {
            since = time;
            start = position;
            speed = 0;
        }

        synchronized String describe(long time, long position, long size) {
            if (position >= size) return "正在校验安装包…";
            if (position < start) reset(time, position);
            long elapsed = time - since;
            if (elapsed >= 500) {
                double sample = (position - start) * 1000.0 / elapsed;
                speed = speed == 0 ? sample : speed * 0.5 + sample * 0.5;
                since = time;
                start = position;
            }
            if (speed < 1) return "正在测量下载速度…";
            long seconds = (long) Math.ceil((size - position) / speed);
            String eta = seconds < 60 ? seconds + " 秒" : seconds / 60 + " 分 " + seconds % 60 + " 秒";
            String label = speed >= 1048576 ? String.format(Locale.US, "%.1f MB/s", speed / 1048576)
                    : String.format(Locale.US, "%.1f KB/s", speed / 1024);
            return label + "  ·  预计剩余 " + eta;
        }
    }

    private static final class Stop extends IOException {
        Stop(String message) { super(message); }
    }

    private static final class BadRange extends IOException {}

    /** null means paused or complete. Installation is allowed only after a successful integrity check. */
    String run() {
        try {
            if (target.exists()) {
                stage = "正在校验安装包…";
                if (valid(target)) {
                    done = total;
                    return null;
                }
                if (paused) return null;
                if (!target.delete()) throw new Stop("无法清理旧安装包，请检查存储空间");
            }
            if (part.length() > total) discard();
            boolean restarted = false;
            while (!paused) {
                long offset = part.length();
                try {
                    if (offset < total) transfer(offset);
                    if (paused) return null;
                    if (part.length() < total) throw new IOException();
                    stage = "正在校验安装包…";
                    if (!valid(part)) {
                        if (paused) return null;
                        discard();
                        if (offset > 0 && !restarted) {
                            restarted = true;
                            continue;
                        }
                        throw new Stop("安装包校验失败，请重新检查版本");
                    }
                    if (!paused && !part.renameTo(target)) throw new Stop("保存安装包失败，请检查存储空间");
                    return null;
                } catch (BadRange invalid) {
                    if (offset == 0 || restarted) throw new Stop("安装包版本或分段信息已变化，请重新检查更新");
                    discard();
                    restarted = true;
                } catch (Stop fatal) {
                    throw fatal;
                } catch (IOException network) {
                    if (paused) return null;
                    if (attempt >= RETRIES) throw new Stop("网络不稳定，自动重连 3 次仍未完成。可稍后继续下载。");
                    attempt++;
                    stage = "连接中断，正在重连 " + attempt + "/" + RETRIES;
                    synchronized (this) {
                        if (!paused && backoffMs > 0) wait((long) backoffMs << (attempt - 1));
                    }
                } finally {
                    current = null;
                }
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return "下载已中断，可稍后继续";
        } catch (Stop e) {
            return e.getMessage();
        } catch (IOException | RuntimeException e) {
            return "无法读取或保存安装包，请检查可用空间";
        }
        return null;
    }

    private void transfer(long offset) throws IOException {
        stage = attempt > 0 ? "正在重连 " + attempt + "/" + RETRIES
                : offset > 0 ? "正在继续上次下载…" : "正在连接更新服务器…";
        Call<ResponseBody> call = source.request(offset > 0 ? "bytes=" + offset + "-" : null);
        current = call;
        if (paused) return;
        Response<ResponseBody> response = call.execute();
        int code = response.code();
        if (!response.isSuccessful()) {
            if (response.errorBody() != null) response.errorBody().close();
            if (code == 416) throw new BadRange();
            if (code >= 500 || code == 408 || code == 429) throw new IOException();
            throw new Stop("更新服务器返回 " + code + "，请重新检查更新");
        }
        try (ResponseBody body = response.body()) {
            if (body == null) throw new BadRange();
            if (code == 206) {
                String header = response.headers().get("Content-Range");
                Matcher range = RANGE.matcher(header == null ? "" : header);
                if (!range.matches() || !range.group(1).equals(Long.toString(offset))
                        || !range.group(2).equals(Long.toString(total - 1))
                        || !range.group(3).equals(Long.toString(total))) throw new BadRange();
            } else if (code == 200) {
                // Some proxies ignore Range. A full response always replaces the prefix.
                offset = 0;
            } else {
                throw new BadRange();
            }
            if (body.contentLength() != -1 && body.contentLength() != total - offset) throw new BadRange();
            if (paused) return;
            done = offset;
            lastData = now();
            rate.reset(lastData, offset);
            stage = null;
            InputStream input = body.byteStream();
            FileOutputStream file;
            try {
                file = new FileOutputStream(part, offset > 0);
            } catch (IOException e) {
                throw new Stop("无法创建安装包，请检查存储空间");
            }
            try (FileOutputStream out = file) {
                byte[] buffer = new byte[64 * 1024];
                while (!paused) {
                    int count = input.read(buffer);
                    if (count < 0 || paused) break;
                    if (count == 0) continue;
                    if (count > total - done) throw new BadRange();
                    try {
                        out.write(buffer, 0, count);
                    } catch (IOException e) {
                        throw new Stop("写入失败，请检查可用空间后继续下载");
                    }
                    done += count;
                    lastData = now();
                }
            }
        }
    }

    private void discard() throws Stop {
        if (part.exists() && !part.delete()) throw new Stop("清理旧下载失败，请检查存储空间");
        done = 0;
    }

    private boolean valid(File file) throws IOException {
        if (file.length() != total) return false;
        try (InputStream in = new FileInputStream(file)) {
            MessageDigest sha = MessageDigest.getInstance("SHA-256");
            byte[] buf = new byte[64 * 1024];
            int n;
            while (!paused && (n = in.read(buf)) != -1) sha.update(buf, 0, n);
            if (paused) return false;
            StringBuilder hex = new StringBuilder();
            for (byte b : sha.digest()) hex.append(String.format(Locale.ROOT, "%02x", b));
            return digest.contentEquals(hex);
        } catch (NoSuchAlgorithmException impossible) {
            throw new AssertionError(impossible);
        }
    }
}
