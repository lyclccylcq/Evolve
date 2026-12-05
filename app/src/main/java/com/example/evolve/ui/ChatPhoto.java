package com.example.evolve.ui;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Matrix;
import android.media.ExifInterface;
import android.util.Base64;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.util.UUID;

/** 私有相机文件、采样解码和有界 JPEG。磁盘和图片操作由聊天的后台线程调用。 */
final class ChatPhoto {
    static final int MAX_BYTES = 640 * 1024;
    private static final int MAX_SIDE = 1600;
    private static final long MAX_AGE_MS = 24 * 60 * 60 * 1000L;

    private ChatPhoto() {}

    static File directory(Context context) {
        return new File(context.getCacheDir(), "chat_photos");
    }

    static File create(Context context, String prefix) throws IOException {
        File dir = directory(context);
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("无法创建照片目录");
        File file = new File(dir, prefix + UUID.randomUUID() + ".jpg");
        if (!file.createNewFile()) throw new IOException("无法创建照片文件");
        return file;
    }

    static File restore(Context context, String name) {
        if (name == null || !name.matches("(?:capture|ready)-[a-f0-9-]{36}\\.jpg")) return null;
        File file = new File(directory(context), name);
        return file.isFile() ? file : null;
    }

    static void prune(Context context, File photo, File capture) {
        File[] files = directory(context).listFiles();
        if (files == null) return;
        long cutoff = System.currentTimeMillis() - MAX_AGE_MS;
        for (File file : files) {
            if (!file.equals(photo) && !file.equals(capture) && file.lastModified() < cutoff) delete(file);
        }
    }

    static void delete(File file) {
        if (file != null) file.delete();
    }

    static void clearDrafts(Context context) {
        File[] files = directory(context).listFiles();
        if (files == null) return;
        for (File file : files) {
            if (file.getName().matches("(?:capture|ready)-[a-f0-9-]{36}\\.jpg")) delete(file);
        }
    }

    static File prepare(Context context, File source) throws IOException {
        Bitmap bitmap = null;
        File result = null;
        try {
            if (source.length() == 0 || source.length() > 50L * 1024 * 1024) {
                throw new IOException("照片无法读取");
            }
            BitmapFactory.Options options = new BitmapFactory.Options();
            options.inJustDecodeBounds = true;
            BitmapFactory.decodeFile(source.getPath(), options);
            if (options.outWidth <= 0 || options.outHeight <= 0) throw new IOException("照片无法读取");
            options.inSampleSize = 1;
            while (Math.max(options.outWidth, options.outHeight) / options.inSampleSize > MAX_SIDE * 2) {
                options.inSampleSize *= 2;
            }
            options.inJustDecodeBounds = false;
            options.inPreferredConfig = Bitmap.Config.ARGB_8888;
            bitmap = BitmapFactory.decodeFile(source.getPath(), options);
            if (bitmap == null) throw new IOException("照片无法读取");

            Matrix matrix = orientation(new ExifInterface(source.getPath()).getAttributeInt(
                    ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL));
            Bitmap oriented = Bitmap.createBitmap(bitmap, 0, 0, bitmap.getWidth(), bitmap.getHeight(), matrix, true);
            if (oriented != bitmap) {
                bitmap.recycle();
                bitmap = oriented;
            }
            int side = Math.max(bitmap.getWidth(), bitmap.getHeight());
            if (side > MAX_SIDE) {
                Bitmap scaled = scale(bitmap, (float) MAX_SIDE / side);
                bitmap.recycle();
                bitmap = scaled;
            }

            byte[] jpeg = jpeg(bitmap, 85);
            int quality = 85;
            while (jpeg.length > MAX_BYTES && quality > 40) {
                quality -= 15;
                jpeg = jpeg(bitmap, quality);
            }
            while (jpeg.length > MAX_BYTES && Math.max(bitmap.getWidth(), bitmap.getHeight()) > 400) {
                Bitmap scaled = scale(bitmap, 0.75f);
                bitmap.recycle();
                bitmap = scaled;
                jpeg = jpeg(bitmap, 70);
            }
            if (jpeg.length > MAX_BYTES) throw new IOException("照片太大");
            result = create(context, "ready-");
            try (FileOutputStream output = new FileOutputStream(result)) {
                output.write(jpeg);
            }
            return result;
        } catch (IOException | RuntimeException | OutOfMemoryError error) {
            delete(result);
            throw new IOException("照片处理失败，请重新拍摄");
        } finally {
            if (bitmap != null) bitmap.recycle();
        }
    }

    private static Bitmap scale(Bitmap bitmap, float factor) {
        return Bitmap.createScaledBitmap(bitmap, Math.max(1, Math.round(bitmap.getWidth() * factor)),
                Math.max(1, Math.round(bitmap.getHeight() * factor)), true);
    }

    private static byte[] jpeg(Bitmap bitmap, int quality) throws IOException {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        if (!bitmap.compress(Bitmap.CompressFormat.JPEG, quality, output)) throw new IOException("照片压缩失败");
        return output.toByteArray();
    }

    private static Matrix orientation(int value) {
        Matrix matrix = new Matrix();
        switch (value) {
            case ExifInterface.ORIENTATION_FLIP_HORIZONTAL: matrix.setScale(-1, 1); break;
            case ExifInterface.ORIENTATION_ROTATE_180: matrix.setRotate(180); break;
            case ExifInterface.ORIENTATION_FLIP_VERTICAL: matrix.setScale(1, -1); break;
            case ExifInterface.ORIENTATION_TRANSPOSE: matrix.setRotate(90); matrix.postScale(-1, 1); break;
            case ExifInterface.ORIENTATION_ROTATE_90: matrix.setRotate(90); break;
            case ExifInterface.ORIENTATION_TRANSVERSE: matrix.setRotate(-90); matrix.postScale(-1, 1); break;
            case ExifInterface.ORIENTATION_ROTATE_270: matrix.setRotate(-90); break;
            default: break;
        }
        return matrix;
    }

    static Bitmap preview(File file) throws IOException {
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inSampleSize = 4;
        Bitmap bitmap = BitmapFactory.decodeFile(file.getPath(), options);
        if (bitmap == null) throw new IOException("照片无法读取，请重新拍摄");
        return bitmap;
    }

    static String base64(File file) throws IOException {
        try (FileInputStream input = new FileInputStream(file);
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            int count;
            while ((count = input.read(buffer)) != -1) {
                if (output.size() + count > MAX_BYTES) throw new IOException("照片太大，请重新拍摄");
                output.write(buffer, 0, count);
            }
            if (output.size() == 0) throw new IOException("照片无法读取，请重新拍摄");
            return Base64.encodeToString(output.toByteArray(), Base64.NO_WRAP);
        }
    }
}
