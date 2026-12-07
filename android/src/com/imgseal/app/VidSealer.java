package com.imgseal.app;

import android.content.ContentResolver;
import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.util.Base64;

import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

import javax.crypto.Cipher;
import javax.crypto.CipherInputStream;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * 视频封存文件（.vseal）的读取与解密。
 *
 * 容器结构与桌面版一致：
 *   MAGIC(8 "VIDSEAL1") + headerLen(4, big-endian) + header(JSON)
 *   + salt(16) + nonce(12) + ciphertext + tag(16)
 *
 * header 里有原文件名、时长、宽高，以及「已经打码的封面 PNG」（base64）。
 */
final class VidSealer {

    static final byte[] MAGIC = "VIDSEAL1".getBytes(StandardCharsets.US_ASCII);

    static class Header {
        String name = "video.mp4";
        long size;
        double dur;
        int w, h;
        Bitmap cover;
    }

    private VidSealer() {}

    /** 只读文件头（不解密），用于显示打码封面。 */
    static Header readHeader(ContentResolver cr, Uri uri) throws Exception {
        InputStream raw = cr.openInputStream(uri);
        if (raw == null) throw new IOException("打不开文件");
        DataInputStream d = new DataInputStream(new BufferedInputStream(raw, 1 << 16));
        try {
            byte[] magic = new byte[8];
            d.readFully(magic);
            if (!Arrays.equals(magic, MAGIC)) throw new IllegalArgumentException("不是 VidSeal 文件");
            int hlen = d.readInt();
            if (hlen <= 0 || hlen > 8 << 20) throw new IllegalArgumentException("文件头异常");
            byte[] hb = new byte[hlen];
            d.readFully(hb);
            return parseHeader(hb);
        } finally {
            try { d.close(); } catch (Exception ignored) {}
        }
    }

    private static Header parseHeader(byte[] hb) throws Exception {
        JSONObject o = new JSONObject(new String(hb, StandardCharsets.UTF_8));
        Header h = new Header();
        h.name = o.optString("name", "video.mp4");
        h.size = o.optLong("size", 0);
        h.dur = o.optDouble("dur", 0);
        h.w = o.optInt("w", 0);
        h.h = o.optInt("h", 0);
        JSONObject cover = o.optJSONObject("cover");
        if (cover != null) {
            String b64 = cover.optString("png", "");
            if (!b64.isEmpty()) {
                try {
                    byte[] png = Base64.decode(b64, Base64.DEFAULT);
                    h.cover = BitmapFactory.decodeByteArray(png, 0, png.length);
                } catch (Exception ignored) {}
            }
        }
        return h;
    }

    /** 解密整段视频到 cacheDir/vid/，返回文件。密码错会抛异常。 */
    static File unseal(Context ctx, Uri uri, String password) throws Exception {
        InputStream raw = ctx.getContentResolver().openInputStream(uri);
        if (raw == null) throw new IOException("打不开文件");
        DataInputStream d = new DataInputStream(new BufferedInputStream(raw, 1 << 16));

        byte[] magic = new byte[8];
        d.readFully(magic);
        if (!Arrays.equals(magic, MAGIC)) throw new IllegalArgumentException("不是 VidSeal 文件");
        int hlen = d.readInt();
        if (hlen <= 0 || hlen > 8 << 20) throw new IllegalArgumentException("文件头异常");
        byte[] hb = new byte[hlen];
        d.readFully(hb);
        byte[] salt = new byte[16];
        d.readFully(salt);
        byte[] nonce = new byte[12];
        d.readFully(nonce);

        Header h = parseHeader(hb);

        byte[] key = PngSeal.pbkdf2(password.getBytes(StandardCharsets.UTF_8), salt,
                PngSeal.PBKDF2_ROUNDS, 32);
        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.DECRYPT_MODE, new SecretKeySpec(key, "AES"),
                new GCMParameterSpec(128, nonce));

        byte[] aad = new byte[4 + hlen];
        aad[0] = (byte) (hlen >>> 24);
        aad[1] = (byte) (hlen >>> 16);
        aad[2] = (byte) (hlen >>> 8);
        aad[3] = (byte) hlen;
        System.arraycopy(hb, 0, aad, 4, hlen);
        c.updateAAD(aad);

        File dir = new File(ctx.getCacheDir(), "vid");
        if (!dir.exists()) dir.mkdirs();
        File out = new File(dir, safeName(h.name));

        CipherInputStream cis = new CipherInputStream(d, c);
        try {
            OutputStream os = new FileOutputStream(out);
            try {
                byte[] buf = new byte[1 << 16];
                int n;
                while ((n = cis.read(buf)) > 0) {
                    os.write(buf, 0, n);
                }
                os.flush();
            } finally {
                try { os.close(); } catch (Exception ignored) {}
            }
        } catch (IOException ioe) {
            android.util.Log.e("ImgSeal", "vid unseal io", ioe);
            out.delete();
            String m = String.valueOf(ioe.getMessage());
            if (m.contains("BAD_DECRYPT") || m.contains("AEADBadTag") || m.contains("Tag")) {
                throw new SecurityException("密码不对，或者文件被改过");
            }
            throw ioe;
        } finally {
            try { cis.close(); } catch (Exception ignored) {}
            try { d.close(); } catch (Exception ignored) {}
        }
        return out;
    }

    private static String safeName(String name) {
        String n = name == null ? "video.mp4" : name;
        int i = n.lastIndexOf('/');
        if (i >= 0) n = n.substring(i + 1);
        n = n.replaceAll("[\\\\:*?\"<>|]", "_").trim();
        if (n.isEmpty()) n = "video.mp4";
        if (n.length() > 80) {
            String ext = "";
            int dot = n.lastIndexOf('.');
            if (dot > 0) { ext = n.substring(dot); n = n.substring(0, Math.min(dot, 60)); }
            n = n + ext;
        }
        return n;
    }
}
