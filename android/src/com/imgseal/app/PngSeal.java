package com.imgseal.app;

import android.graphics.Bitmap;

import org.json.JSONArray;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

import javax.crypto.Cipher;
import javax.crypto.Mac;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * ImgSeal 的 Android 解密端。
 *
 * 密文格式与桌面版 imgseal_gui.py 完全一致：
 *   payload = "IMGSEAL1"            8 bytes  ASCII
 *           + uint32 big-endian     header 长度
 *           + header                UTF-8 JSON {"w":W,"h":H,"rects":[[x1,y1,x2,y2],...]}
 *           + salt                  16 bytes
 *           + nonce                 12 bytes
 *           + ct                    AES-256-GCM 密文（含 16 字节 tag）
 *
 *   AAD  = uint32(header 长度) + header
 *   key  = PBKDF2-HMAC-SHA256(password 的 UTF-8 字节, salt, 200000 轮, 32 字节)
 *   raw  = 各矩形区域的 RGB 像素按 rects 顺序首尾相接（行优先，每像素 3 字节）
 *
 * 注意：不能用 PBEKeySpec 派生密钥 —— 它按 PKCS#5 把每个 char 截成低 8 位，
 * 中文密码会与 Python 的 password.encode("utf-8") 不一致，这里自己实现 PBKDF2。
 */
public final class PngSeal {

    static final String CHUNK_KEYWORD = "imgseal";
    static final byte[] MAGIC = "IMGSEAL1".getBytes(StandardCharsets.US_ASCII);
    static final int PBKDF2_ROUNDS = 200_000;
    static final int KEY_BYTES = 32;

    private PngSeal() {}

    public static class Rect {
        public int x1, y1, x2, y2;
        Rect(int a, int b, int c, int d) { x1 = a; y1 = b; x2 = c; y2 = d; }
        public int w() { return x2 - x1; }
        public int h() { return y2 - y1; }
    }

    public static class Payload {
        public int w, h;
        public List<Rect> rects = new ArrayList<Rect>();
        byte[] headerBytes;
        byte[] salt, nonce, ct;
        int hlen;
    }

    public static class SealException extends Exception {
        public SealException(String m) { super(m); }
    }

    // ---------------------------------------------------------------- PNG 读取

    /**
     * 从 PNG 字节流里取 imgseal 的 base64 文本。
     *
     * Pillow 的 PngInfo.add_text 写的是 tEXt 块，格式为 "keyword\0text"，
     * 所以找的是 tEXt 里 keyword == "imgseal" 的那一段，不是找一个叫 imgseal 的块类型。
     */
    static String readChunkText(byte[] png) {
        if (png == null || png.length < 8) return null;
        final byte[] sig = {(byte) 0x89, 'P', 'N', 'G', '\r', '\n', 0x1A, '\n'};
        for (int i = 0; i < 8; i++) {
            if (png[i] != sig[i]) return null;
        }
        int p = 8;
        while (p + 12 <= png.length) {
            long lenL = readU32(png, p);
            if (lenL < 0 || lenL > Integer.MAX_VALUE) return null;
            int len = (int) lenL;
            p += 4;
            String type = new String(png, p, 4, StandardCharsets.US_ASCII);
            p += 4;
            if (len > png.length - p) return null;

            if ("tEXt".equals(type) || "iTXt".equals(type)) {
                int nul = -1;
                for (int i = p; i < p + len; i++) {
                    if (png[i] == 0) { nul = i; break; }
                }
                if (nul > 0) {
                    String kw = new String(png, p, nul - p, StandardCharsets.ISO_8859_1);
                    if (CHUNK_KEYWORD.equals(kw)) {
                        int textStart = nul + 1;
                        // iTXt: keyword\0 compressionFlag compressionMethod languageTag\0 translatedKeyword\0 text
                        if ("iTXt".equals(type)) {
                            if (textStart + 2 > p + len) return null;
                            int compFlag = png[textStart] & 0xFF;
                            textStart += 2;
                            while (textStart < p + len && png[textStart] != 0) textStart++;
                            textStart++;
                            while (textStart < p + len && png[textStart] != 0) textStart++;
                            textStart++;
                            if (compFlag != 0) return null; // 本工具从不压缩
                        }
                        if (textStart > p + len) return null;
                        return new String(png, textStart, (p + len) - textStart,
                                StandardCharsets.US_ASCII).trim();
                    }
                }
            }
            p += len + 4;
            if ("IEND".equals(type)) break;
        }
        return null;
    }

    static long readU32(byte[] b, int off) {
        return ((long) (b[off] & 0xFF) << 24)
                | ((long) (b[off + 1] & 0xFF) << 16)
                | ((long) (b[off + 2] & 0xFF) << 8)
                | (long) (b[off + 3] & 0xFF);
    }

    static void writeU32(byte[] b, int off, int v) {
        b[off] = (byte) ((v >>> 24) & 0xFF);
        b[off + 1] = (byte) ((v >>> 16) & 0xFF);
        b[off + 2] = (byte) ((v >>> 8) & 0xFF);
        b[off + 3] = (byte) (v & 0xFF);
    }

    // ------------------------------------------------------------- payload 解析

    static Payload parse(byte[] payload) throws SealException {
        if (payload == null) throw new SealException("没有封存数据");
        if (payload.length < MAGIC.length + 4 + 16 + 12) {
            throw new SealException("封存数据太短，不是完整的 ImgSeal 数据");
        }
        for (int i = 0; i < MAGIC.length; i++) {
            if (payload[i] != MAGIC[i]) {
                throw new SealException("封存数据格式不对（不是 ImgSeal 生成的）");
            }
        }
        Payload pl = new Payload();
        int p = MAGIC.length;
        pl.hlen = (int) readU32(payload, p);
        p += 4;
        if (pl.hlen <= 0 || p + pl.hlen + 16 + 12 > payload.length) {
            throw new SealException("封存数据头部长度异常");
        }
        pl.headerBytes = new byte[pl.hlen];
        System.arraycopy(payload, p, pl.headerBytes, 0, pl.hlen);
        p += pl.hlen;
        pl.salt = new byte[16];
        System.arraycopy(payload, p, pl.salt, 0, 16);
        p += 16;
        pl.nonce = new byte[12];
        System.arraycopy(payload, p, pl.nonce, 0, 12);
        p += 12;
        pl.ct = new byte[payload.length - p];
        System.arraycopy(payload, p, pl.ct, 0, pl.ct.length);

        try {
            JSONObject j = new JSONObject(new String(pl.headerBytes, StandardCharsets.UTF_8));
            pl.w = j.getInt("w");
            pl.h = j.getInt("h");
            JSONArray ra = j.getJSONArray("rects");
            for (int i = 0; i < ra.length(); i++) {
                JSONArray r = ra.getJSONArray(i);
                pl.rects.add(new Rect(r.getInt(0), r.getInt(1), r.getInt(2), r.getInt(3)));
            }
        } catch (Exception e) {
            throw new SealException("封存数据头部无法解析");
        }
        if (pl.w <= 0 || pl.h <= 0 || pl.rects.isEmpty()) {
            throw new SealException("封存数据里没有有效区域");
        }
        return pl;
    }

    // ------------------------------------------------------------------ PBKDF2

    /** 自己实现 PBKDF2-HMAC-SHA256，保证与 Python 的 password.encode("utf-8") 一致。 */
    static byte[] pbkdf2(byte[] password, byte[] salt, int rounds, int dkLen)
            throws Exception {
        if (dkLen > 32) throw new IllegalArgumentException("dkLen > 32 需要多块拼接");
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(password, "HmacSHA256"));

        byte[] block = new byte[salt.length + 4];
        System.arraycopy(salt, 0, block, 0, salt.length);
        writeU32(block, salt.length, 1);   // 单块，i = 1

        byte[] u = mac.doFinal(block);
        byte[] out = u.clone();
        for (int i = 1; i < rounds; i++) {
            u = mac.doFinal(u);
            for (int j = 0; j < out.length; j++) out[j] ^= u[j];
        }
        byte[] dk = new byte[dkLen];
        System.arraycopy(out, 0, dk, 0, dkLen);
        return dk;
    }

    // ------------------------------------------------------------------ 解密

    static byte[] decryptRaw(Payload pl, String password) throws SealException {
        try {
            byte[] key = pbkdf2(password.getBytes(StandardCharsets.UTF_8),
                    pl.salt, PBKDF2_ROUNDS, KEY_BYTES);

            byte[] aad = new byte[4 + pl.hlen];
            writeU32(aad, 0, pl.hlen);
            System.arraycopy(pl.headerBytes, 0, aad, 4, pl.hlen);

            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.DECRYPT_MODE,
                    new SecretKeySpec(key, "AES"),
                    new GCMParameterSpec(128, pl.nonce));
            c.updateAAD(aad);
            return c.doFinal(pl.ct);
        } catch (Exception e) {
            throw new SealException("密码错，或文件被改过（AES-GCM 校验失败）");
        }
    }

    /** 把解出的 RGB 原始像素贴回打码图上，返回新 Bitmap。 */
    static Bitmap applyRaw(Bitmap masked, Payload pl, byte[] raw) throws SealException {
        if (masked.getWidth() != pl.w || masked.getHeight() != pl.h) {
            throw new SealException("图片尺寸与封存记录不符（" + masked.getWidth() + "x"
                    + masked.getHeight() + " vs " + pl.w + "x" + pl.h + "）");
        }
        int need = 0;
        for (int i = 0; i < pl.rects.size(); i++) {
            Rect r = pl.rects.get(i);
            need += r.w() * r.h() * 3;
        }
        if (raw.length != need) {
            throw new SealException("解出的像素数与区域不符（" + raw.length + " vs " + need + "）");
        }

        Bitmap out = masked.copy(Bitmap.Config.ARGB_8888, true);
        int[] px = new int[pl.w * pl.h];
        out.getPixels(px, 0, pl.w, 0, 0, pl.w, pl.h);

        int off = 0;
        for (int i = 0; i < pl.rects.size(); i++) {
            Rect r = pl.rects.get(i);
            for (int y = 0; y < r.h(); y++) {
                int rowBase = (r.y1 + y) * pl.w + r.x1;
                for (int x = 0; x < r.w(); x++) {
                    int R = raw[off] & 0xFF;
                    int G = raw[off + 1] & 0xFF;
                    int B = raw[off + 2] & 0xFF;
                    off += 3;
                    px[rowBase + x] = 0xFF000000 | (R << 16) | (G << 8) | B;
                }
            }
        }
        out.setPixels(px, 0, pl.w, 0, 0, pl.w, pl.h);
        return out;
    }

    /** 一步到位：给了 payload 和密码，直接返回还原后的 Bitmap。 */
    public static Bitmap restore(byte[] payload, Bitmap masked, String password)
            throws SealException {
        Payload pl = parse(payload);
        byte[] raw = decryptRaw(pl, password);
        return applyRaw(masked, pl, raw);
    }
}
