package com.imgseal.app;

import android.app.Activity;
import android.content.ContentValues;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.text.InputType;
import android.util.Base64;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;

/**
 * ImgSeal Android 端：选一张封存图 -> 自动找密文 -> 输密码 -> 还原 -> 存相册。
 *
 * 「自动找 key」在本平台的实现：优先读 PNG 里的内嵌块（原文件传输时密文就在图里，
 * 什么都不用找）；内嵌块不在时退回到用户手动选 .key。Android 的分区存储不允许
 * 应用凭一张图去读同目录的其他文件，所以没有第三级自动查找。
 */
public class MainActivity extends Activity {

    private static final int REQ_PICK_IMG = 1001;
    private static final int REQ_PICK_KEY = 1002;

    private TextView status;
    private ImageView preview;
    private EditText password;
    private Button unlockBtn, saveBtn, keyBtn;

    private byte[] imgBytes;         // 原始文件字节，用来解析 PNG 块
    private byte[] payload;          // 找到的封存数据
    private String payloadSource = "";
    private Bitmap maskedBmp;        // 打码图（也是还原的底图）
    private Bitmap resultBmp;        // 还原后的图

    private final Handler ui = new Handler(Looper.getMainLooper());

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(buildUi());
        refreshButtons();
    }

    // ------------------------------------------------------------------ UI

    private View buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#15161a"));
        int pad = dp(16);
        root.setPadding(pad, pad, pad, pad);

        TextView title = new TextView(this);
        title.setText("ImgSeal");
        title.setTextColor(Color.parseColor("#e6e8ef"));
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 22);
        title.setGravity(Gravity.CENTER);
        root.addView(title);

        status = new TextView(this);
        status.setText("选一张 _sealed.png，或把图片拖进来");
        status.setTextColor(Color.parseColor("#9aa0b4"));
        status.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        status.setGravity(Gravity.CENTER);
        status.setPadding(0, dp(6), 0, dp(10));
        root.addView(status);

        Button pick = new Button(this);
        pick.setText("选择图片");
        pick.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { pickImage(); }
        });
        root.addView(pick);

        preview = new ImageView(this);
        preview.setScaleType(ImageView.ScaleType.FIT_CENTER);
        preview.setBackgroundColor(Color.parseColor("#0f1014"));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f);
        lp.topMargin = dp(10);
        lp.bottomMargin = dp(10);
        preview.setLayoutParams(lp);
        root.addView(preview);

        password = new EditText(this);
        password.setHint("密码");
        password.setInputType(InputType.TYPE_CLASS_TEXT
                | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        password.setTextColor(Color.parseColor("#e6e8ef"));
        password.setHintTextColor(Color.parseColor("#6a6f80"));
        password.setBackgroundColor(Color.parseColor("#22232b"));
        password.setPadding(dp(12), dp(10), dp(12), dp(10));
        root.addView(password);

        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setPadding(0, dp(10), 0, 0);

        keyBtn = new Button(this);
        keyBtn.setText("选 .key");
        keyBtn.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { pickKey(); }
        });
        bar.addView(keyBtn, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        unlockBtn = new Button(this);
        unlockBtn.setText("解锁");
        unlockBtn.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { doUnlock(); }
        });
        bar.addView(unlockBtn, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        saveBtn = new Button(this);
        saveBtn.setText("存相册");
        saveBtn.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { doSave(); }
        });
        bar.addView(saveBtn, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        root.addView(bar);
        return root;
    }

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density);
    }

    private void refreshButtons() {
        unlockBtn.setEnabled(payload != null && maskedBmp != null);
        saveBtn.setEnabled(resultBmp != null);
        keyBtn.setEnabled(imgBytes != null && payload == null);
    }

    // --------------------------------------------------------------- 选图

    private void pickImage() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("image/*");
        startActivityForResult(i, REQ_PICK_IMG);
    }

    private void pickKey() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("*/*");
        startActivityForResult(i, REQ_PICK_KEY);
    }

    @Override
    protected void onActivityResult(int req, int res, Intent data) {
        super.onActivityResult(req, res, data);
        if (res != RESULT_OK || data == null || data.getData() == null) return;
        final Uri uri = data.getData();

        if (req == REQ_PICK_IMG) {
            new Thread(new Runnable() {
                public void run() { loadImage(uri); }
            }).start();
        } else if (req == REQ_PICK_KEY) {
            new Thread(new Runnable() {
                public void run() { loadKey(uri); }
            }).start();
        }
    }

    private void loadImage(Uri uri) {
        try {
            byte[] bytes = readAll(uri);
            final Bitmap bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.length);
            if (bmp == null) {
                finishWith("这不是一张能打开的图片");
                return;
            }
            String b64 = PngSeal.readChunkText(bytes);
            byte[] pl = null;
            if (b64 != null && b64.length() > 0) {
                try {
                    pl = Base64.decode(b64, Base64.DEFAULT);
                } catch (Exception ignored) { }
            }
            final byte[] found = pl;
            ui.post(new Runnable() {
                public void run() {
                    imgBytes = bytes;
                    payload = found;
                    payloadSource = found != null ? "图内嵌" : "";
                    maskedBmp = bmp;
                    resultBmp = null;
                    preview.setImageBitmap(bmp);
                    if (found != null) {
                        status.setText("找到密文（图内嵌），输密码解锁");
                    } else {
                        status.setText("这张图里没有密文 —— 点「选 .key」挑同名的 key 文件");
                    }
                    refreshButtons();
                }
            });
        } catch (Exception e) {
            finishWith("读图失败：" + e.getMessage());
        }
    }

    private void loadKey(Uri uri) {
        try {
            byte[] bytes = readAll(uri);
            if (bytes.length < 20 || bytes[0] != 'I') {
                finishWith("这个文件不是 ImgSeal 的 .key");
                return;
            }
            final byte[] pl = bytes;
            ui.post(new Runnable() {
                public void run() {
                    payload = pl;
                    payloadSource = ".key 文件";
                    status.setText("已加载 key 文件，输密码解锁");
                    refreshButtons();
                }
            });
        } catch (Exception e) {
            finishWith("读 key 失败：" + e.getMessage());
        }
    }

    private byte[] readAll(Uri uri) throws Exception {
        InputStream in = getContentResolver().openInputStream(uri);
        if (in == null) throw new Exception("打不开这个文件");
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        byte[] buf = new byte[65536];
        int n;
        while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
        in.close();
        return bos.toByteArray();
    }

    // -------------------------------------------------------------- 解锁

    private void doUnlock() {
        final String pw = password.getText().toString();
        if (payload == null) { toast("还没有密文"); return; }
        if (maskedBmp == null) { toast("先选图片"); return; }
        if (pw.length() == 0) { toast("请输入密码"); return; }

        status.setText("解密中（20 万轮 PBKDF2，需要几秒）…");
        unlockBtn.setEnabled(false);

        final byte[] pl = payload;
        final Bitmap base = maskedBmp;
        new Thread(new Runnable() {
            public void run() {
                try {
                    final Bitmap out = PngSeal.restore(pl, base, pw);
                    ui.post(new Runnable() {
                        public void run() {
                            resultBmp = out;
                            preview.setImageBitmap(out);
                            status.setText("解锁成功 ✓  可以存相册了");
                            refreshButtons();
                        }
                    });
                } catch (PngSeal.SealException e) {
                    final String msg = e.getMessage();
                    ui.post(new Runnable() {
                        public void run() {
                            status.setText(msg);
                            refreshButtons();
                        }
                    });
                }
            }
        }).start();
    }

    // -------------------------------------------------------------- 保存

    private void doSave() {
        if (resultBmp == null) return;
        try {
            String name = "imgseal_unlocked_" + System.currentTimeMillis() + ".png";
            ContentValues cv = new ContentValues();
            cv.put(MediaStore.Images.Media.DISPLAY_NAME, name);
            cv.put(MediaStore.Images.Media.MIME_TYPE, "image/png");
            if (android.os.Build.VERSION.SDK_INT >= 29) {
                cv.put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/ImgSeal");
            }
            Uri uri = getContentResolver()
                    .insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, cv);
            if (uri == null) { toast("存不进相册"); return; }
            OutputStream os = getContentResolver().openOutputStream(uri);
            resultBmp.compress(Bitmap.CompressFormat.PNG, 100, os);
            os.flush();
            os.close();
            status.setText("已存到 相册/Pictures/ImgSeal/" + name);
            toast("已存相册");
        } catch (Exception e) {
            toast("保存失败：" + e.getMessage());
        }
    }

    // -------------------------------------------------------------- 杂项

    private void finishWith(final String msg) {
        ui.post(new Runnable() {
            public void run() { status.setText(msg); refreshButtons(); }
        });
    }

    private void toast(String m) {
        Toast.makeText(this, m, Toast.LENGTH_SHORT).show();
    }
}
