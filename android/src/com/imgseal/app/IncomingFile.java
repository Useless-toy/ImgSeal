package com.imgseal.app;

import android.content.ClipData;
import android.content.ContentResolver;
import android.content.Intent;
import android.net.Uri;
import java.io.IOException;
import java.io.InputStream;
import java.util.Arrays;

/** Reads only the individual file granted by the sending app; no directory access. */
final class IncomingFile {
    static final int VIDEO = 1, PNG = 2;
    private static final byte[] PNG_MAGIC = {(byte)137,80,78,71,13,10,26,10};

    static boolean accepts(Intent intent) {
        return intent != null && (Intent.ACTION_VIEW.equals(intent.getAction())
                || Intent.ACTION_SEND.equals(intent.getAction()));
    }

    static Uri uri(Intent intent) {
        Uri result = null;
        if (Intent.ACTION_SEND.equals(intent.getAction())) {
            android.os.Parcelable stream = intent.getParcelableExtra(Intent.EXTRA_STREAM);
            if (stream instanceof Uri) result = (Uri)stream;
        }
        if (result == null) result = intent.getData();
        if (result == null) {
            ClipData clip = intent.getClipData();
            if (clip != null && clip.getItemCount() > 0) result = clip.getItemAt(0).getUri();
        }
        if (result == null) throw new IllegalArgumentException("没有收到文件，请在 QQ 文件页重新选择“其他应用打开”。");
        if (!"content".equalsIgnoreCase(result.getScheme())) {
            throw new IllegalArgumentException("来源应用没有提供可授权的文件，请从 QQ 的“其他应用打开”重新导入。");
        }
        return result;
    }

    static int kind(ContentResolver resolver, Uri uri) throws IOException {
        byte[] head = new byte[8];
        try (InputStream in = resolver.openInputStream(uri)) {
            if (in == null) throw new IOException("来源应用没有提供文件内容");
            int count = 0, n;
            while (count < head.length && (n = in.read(head, count, head.length-count)) != -1) {
                if (n == 0) { int value=in.read(); if(value == -1)break; head[count++]=(byte)value; }
                else count += n;
            }
            if (count == head.length) {
                if (Arrays.equals(head, VidSealer.MAGIC)) return VIDEO;
                if (Arrays.equals(head, PNG_MAGIC)) return PNG;
            }
        }
        throw new IllegalArgumentException("这个文件不是封存视频或 PNG 图片。请选择 .vseal 文件或 ImgSeal 封存的 PNG 原文件。");
    }
}
