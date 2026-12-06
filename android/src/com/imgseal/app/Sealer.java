package com.imgseal.app;

import android.graphics.Bitmap;
import android.graphics.Rect;
import android.util.Base64;

import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.List;
import java.util.zip.CRC32;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * 封存：打码 + AES-256-GCM 加密 + 把密文写进 PNG 的 tEXt 块。
 * 输出与桌面版（Python）逐字节兼容，两边可以互相解开。
 */
final class Sealer {

    static final int MODE_MOSAIC = 0;
    static final int MODE_BLUR = 1;
    static final int MODE_SOLID = 2;

    /** 打开后会往 logcat 打像素采样，只在排查跨端色差时开。 */
    static final boolean DEBUG = false;

    private Sealer() {}

    /* ---------------- 打码 ---------------- */

    /** 原地把 Rect 区域打码。strength = 块大小（像素）。 */
    static void maskInPlace(Bitmap bmp, Rect r, int mode, int strength) {
        int W = bmp.getWidth(), H = bmp.getHeight();
        int x1 = Math.max(0, r.left), y1 = Math.max(0, r.top);
        int x2 = Math.min(W, r.right), y2 = Math.min(H, r.bottom);
        int w = x2 - x1, h = y2 - y1;
        if (w < 2 || h < 2) return;

        int[] px = new int[w * h];
        bmp.getPixels(px, 0, w, x1, y1, w, h);

        if (mode == MODE_SOLID) {
            for (int i = 0; i < px.length; i++) px[i] = 0xFF282828;
            bmp.setPixels(px, 0, w, x1, y1, w, h);
            return;
        }

        int block = (mode == MODE_BLUR) ? Math.max(2, strength / 3) : Math.max(2, strength);
        mosaicise(px, w, h, block);

        bmp.setPixels(px, 0, w, x1, y1, w, h);
    }

    private static void mosaicise(int[] px, int w, int h, int block) {
        for (int by = 0; by < h; by += block) {
            for (int bx = 0; bx < w; bx += block) {
                int ex = Math.min(bx + block, w), ey = Math.min(by + block, h);
                long sr = 0, sg = 0, sb = 0;
                int n = 0;
                for (int y = by; y < ey; y++) {
                    int row = y * w;
                    for (int x = bx; x < ex; x++) {
                        int c = px[row + x];
                        sr += (c >> 16) & 0xFF;
                        sg += (c >> 8) & 0xFF;
                        sb += c & 0xFF;
                        n++;
                    }
                }
                int avg = 0xFF000000
                        | ((int) (sr / n) << 16)
                        | ((int) (sg / n) << 8)
                        | (int) (sb / n);
                for (int y = by; y < ey; y++) {
                    int row = y * w;
                    for (int x = bx; x < ex; x++) px[row + x] = avg;
                }
            }
        }
    }

    /* ---------------- 构造密文 ---------------- */

    /**
     * payload = MAGIC(8) + u32be(headerLen) + header + salt(16) + nonce(12) + ct
     * header  = {"w":W,"h":H,"rects":[[x1,y1,x2,y2],...]}
     * AAD     = u32be(headerLen) + header
     * ct 的明文 = 各个 rect 的像素，按 rect 顺序、每像素 RGB 三字节
     */
    static byte[] buildPayload(Bitmap src, List<Rect> rects, String password) throws Exception {
        int W = src.getWidth(), H = src.getHeight();

        StringBuilder sb = new StringBuilder(128);
        sb.append("{\"w\":").append(W).append(",\"h\":").append(H).append(",\"rects\":[");
        for (int i = 0; i < rects.size(); i++) {
            Rect r = rects.get(i);
            if (i > 0) sb.append(',');
            sb.append('[').append(r.left).append(',').append(r.top).append(',')
                    .append(r.right).append(',').append(r.bottom).append(']');
        }
        sb.append("]}");
        byte[] header = sb.toString().getBytes(StandardCharsets.UTF_8);

        ByteArrayOutputStream raw = new ByteArrayOutputStream(W * H);
        for (Rect r : rects) {
            int rw = r.width(), rh = r.height();
            if (rw <= 0 || rh <= 0) continue;
            int[] px = new int[rw * rh];
            src.getPixels(px, 0, rw, r.left, r.top, rw, rh);
            if (DEBUG) {
                android.util.Log.d("ImgSealDbg", "rect=" + r + " rw=" + rw + " rh=" + rh
                        + " cfg=" + src.getConfig()
                        + " px[0]=" + Integer.toHexString(px[0])
                        + " px[" + (rw * 160 + 32) + "]=" + Integer.toHexString(px[rw * 160 + 32])
                        + " direct(" + (r.left + 32) + "," + (r.top + 160) + ")="
                        + Integer.toHexString(src.getPixel(r.left + 32, r.top + 160)));
            }
            for (int c : px) {
                raw.write((c >> 16) & 0xFF);
                raw.write((c >> 8) & 0xFF);
                raw.write(c & 0xFF);
            }
        }

        byte[] salt = new byte[16];
        byte[] nonce = new byte[12];
        SecureRandom rnd = new SecureRandom();
        rnd.nextBytes(salt);
        rnd.nextBytes(nonce);

        byte[] key = PngSeal.pbkdf2(
                password.getBytes(StandardCharsets.UTF_8), salt, PngSeal.PBKDF2_ROUNDS, 32);

        Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
        c.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, nonce));

        ByteBuffer aad = ByteBuffer.allocate(4 + header.length);
        aad.putInt(header.length);
        aad.put(header);
        c.updateAAD(aad.array());

        byte[] ct = c.doFinal(raw.toByteArray());

        ByteBuffer out = ByteBuffer.allocate(8 + 4 + header.length + 16 + 12 + ct.length);
        out.put(PngSeal.MAGIC);
        out.putInt(header.length);
        out.put(header);
        out.put(salt);
        out.put(nonce);
        out.put(ct);
        return out.array();
    }

    /* ---------------- PNG tEXt 块 ---------------- */

    /**
     * 在第一个 IDAT 之前插入一个 tEXt 块（keyword\0text）。
     *
     * 必须放在 IDAT 之前：Pillow 只解析到第一个 IDAT 为止就把 info 定下来了，
     * 尾部的 tEXt 要等到 load() 才进 info。桌面版（Pillow 保存）也是这个位置，
     * 放前面两边都能在 open() 后立刻读到。
     */
    static byte[] insertTextChunk(byte[] png, String keyword, String text) {
        int anchor = -1;
        int p = 8;
        while (p + 8 <= png.length) {
            long len = PngSeal.readU32(png, p);
            String type = new String(png, p + 4, 4, StandardCharsets.US_ASCII);
            if ("IDAT".equals(type) || "IEND".equals(type)) {
                anchor = p;
                break;
            }
            p += 12 + (int) len;
        }
        if (anchor < 0) throw new IllegalArgumentException("PNG 结构异常：找不到 IDAT/IEND");

        byte[] data = new byte[keyword.length() + 1 + text.length()];
        System.arraycopy(keyword.getBytes(StandardCharsets.US_ASCII), 0, data, 0, keyword.length());
        data[keyword.length()] = 0;
        byte[] tail = text.getBytes(StandardCharsets.US_ASCII);
        System.arraycopy(tail, 0, data, keyword.length() + 1, tail.length);

        CRC32 crc = new CRC32();
        crc.update("tEXt".getBytes(StandardCharsets.US_ASCII));
        crc.update(data);

        ByteBuffer chunk = ByteBuffer.allocate(12 + data.length);
        chunk.putInt(data.length);
        chunk.put("tEXt".getBytes(StandardCharsets.US_ASCII));
        chunk.put(data);
        chunk.putInt((int) crc.getValue());
        byte[] cb = chunk.array();

        byte[] out = new byte[png.length + cb.length];
        System.arraycopy(png, 0, out, 0, anchor);
        System.arraycopy(cb, 0, out, anchor, cb.length);
        System.arraycopy(png, anchor, out, anchor + cb.length, png.length - anchor);
        return out;
    }

    /* ---------------- 对外入口 ---------------- */

    /** 返回可直接写盘的 PNG 字节。密文取自原图，打码只作用于副本。 */
    static byte[] seal(Bitmap src, List<Rect> rects, String password, int mode, int strength)
            throws Exception {
        if (rects == null || rects.isEmpty()) {
            throw new IllegalArgumentException("没有框选任何区域");
        }

        Bitmap work = src.copy(Bitmap.Config.ARGB_8888, true);
        if (work == null) throw new IllegalStateException("图片复制失败（内存不足）");

        for (Rect r : rects) maskInPlace(work, r, mode, strength);

        byte[] payload = buildPayload(src, rects, password);
        String b64 = Base64.encodeToString(payload, Base64.NO_WRAP);

        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        work.compress(Bitmap.CompressFormat.PNG, 100, bos);
        byte[] png = bos.toByteArray();

        byte[] sealed = insertTextChunk(png, "imgseal", b64);
        work.recycle();
        return sealed;
    }
}
