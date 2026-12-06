package com.imgseal.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ContentValues;
import android.content.DialogInterface;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.Rect;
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
import java.util.ArrayList;
import java.util.List;

/**
 * ImgSeal Android 端。
 *
 * 加密页：选图 -> 手指画框 -> 打码 -> 输密码 -> 封存成 PNG（密文写进图里）-> 存相册。
 * 解密页：单张解锁 / 批量解锁。密文优先取 PNG 内嵌块；内嵌块不在时单张可以手动选 .key。
 * 批量只处理带内嵌块的图 —— Android 分区存储不允许凭一张图去读同目录的其他文件。
 */
public class MainActivity extends Activity {

    private static final int REQ_PICK_IMG = 1001;
    private static final int REQ_PICK_KEY = 1002;
    private static final int REQ_PICK_SEAL_SRC = 1003;
    private static final int REQ_PICK_BATCH = 1004;

    private static final int STRENGTH = 16;

    /* 页签 */
    private LinearLayout pageSeal, pageOpen;
    private Button tabSeal, tabOpen;

    /* 加密页 */
    private TextView statusSeal;
    private RegionView region;
    private EditText pwSeal;
    private Button modeBtn, clearBtn, sealBtn;
    private int mode = Sealer.MODE_MOSAIC;
    private Bitmap srcBmp;

    /* 解密页 */
    private TextView statusOpen;
    private ImageView preview;
    private EditText pwOpen;
    private Button unlockBtn, saveBtn, keyBtn, batchBtn;

    private byte[] imgBytes;
    private byte[] payload;
    private Bitmap maskedBmp;
    private Bitmap resultBmp;

    private final Handler ui = new Handler(Looper.getMainLooper());

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(buildUi());
        switchTab(true);
        refreshButtons();
    }

    /* ------------------------------------------------------------------ UI */

    private View buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#15161a"));
        int pad = dp(14);
        root.setPadding(pad, pad, pad, pad);

        TextView title = new TextView(this);
        title.setText("ImgSeal");
        title.setTextColor(Color.parseColor("#e6e8ef"));
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20);
        title.setGravity(Gravity.CENTER);
        root.addView(title);

        LinearLayout tabs = new LinearLayout(this);
        tabs.setOrientation(LinearLayout.HORIZONTAL);
        tabs.setPadding(0, dp(8), 0, dp(8));

        tabSeal = new Button(this);
        tabSeal.setText("加密");
        tabSeal.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { switchTab(true); }
        });
        tabs.addView(tabSeal, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        tabOpen = new Button(this);
        tabOpen.setText("解密");
        tabOpen.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { switchTab(false); }
        });
        tabs.addView(tabOpen, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        root.addView(tabs);

        pageSeal = buildSealPage();
        pageOpen = buildOpenPage();
        root.addView(pageSeal, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        root.addView(pageOpen, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        return root;
    }

    private void switchTab(boolean seal) {
        pageSeal.setVisibility(seal ? View.VISIBLE : View.GONE);
        pageOpen.setVisibility(seal ? View.GONE : View.VISIBLE);
        tabSeal.setEnabled(!seal);
        tabOpen.setEnabled(seal);
    }

    private LinearLayout buildSealPage() {
        LinearLayout p = new LinearLayout(this);
        p.setOrientation(LinearLayout.VERTICAL);

        statusSeal = hint("选一张图，然后在图上拖出要遮住的地方");
        p.addView(statusSeal);

        Button pick = new Button(this);
        pick.setText("选图片");
        pick.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { pickSealSource(); }
        });
        p.addView(pick);

        region = new RegionView(this);
        region.setBackgroundColor(Color.parseColor("#0f1014"));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f);
        lp.topMargin = dp(8);
        lp.bottomMargin = dp(8);
        p.addView(region, lp);

        LinearLayout tools = new LinearLayout(this);
        tools.setOrientation(LinearLayout.HORIZONTAL);

        modeBtn = new Button(this);
        modeBtn.setText("马赛克");
        modeBtn.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { cycleMode(); }
        });
        tools.addView(modeBtn, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        clearBtn = new Button(this);
        clearBtn.setText("清空框");
        clearBtn.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) {
                region.clearBoxes();
                statusSeal.setText("框已清空");
            }
        });
        tools.addView(clearBtn, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        p.addView(tools);

        pwSeal = passwordField("密码（加密用）");
        p.addView(pwSeal);

        sealBtn = new Button(this);
        sealBtn.setText("封存并保存");
        sealBtn.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { doSeal(); }
        });
        LinearLayout.LayoutParams bl = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        bl.topMargin = dp(8);
        p.addView(sealBtn, bl);

        return p;
    }

    private LinearLayout buildOpenPage() {
        LinearLayout p = new LinearLayout(this);
        p.setOrientation(LinearLayout.VERTICAL);

        statusOpen = hint("选一张封存图，或点「批量解密」多选");
        p.addView(statusOpen);

        LinearLayout picks = new LinearLayout(this);
        picks.setOrientation(LinearLayout.HORIZONTAL);

        Button pick = new Button(this);
        pick.setText("选择图片");
        pick.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { pickSealed(); }
        });
        picks.addView(pick, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        batchBtn = new Button(this);
        batchBtn.setText("批量解密…");
        batchBtn.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { pickBatch(); }
        });
        picks.addView(batchBtn, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        p.addView(picks);

        preview = new ImageView(this);
        preview.setScaleType(ImageView.ScaleType.FIT_CENTER);
        preview.setBackgroundColor(Color.parseColor("#0f1014"));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f);
        lp.topMargin = dp(8);
        lp.bottomMargin = dp(8);
        p.addView(preview, lp);

        pwOpen = passwordField("密码");
        p.addView(pwOpen);

        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setPadding(0, dp(8), 0, 0);

        keyBtn = new Button(this);
        keyBtn.setText("选 .KEY");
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

        p.addView(bar);
        return p;
    }

    private TextView hint(String text) {
        TextView t = new TextView(this);
        t.setText(text);
        t.setTextColor(Color.parseColor("#9aa0b4"));
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        t.setGravity(Gravity.CENTER);
        t.setPadding(0, dp(4), 0, dp(8));
        return t;
    }

    private EditText passwordField(String hintText) {
        EditText e = new EditText(this);
        e.setHint(hintText);
        e.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        e.setTextColor(Color.parseColor("#e6e8ef"));
        e.setHintTextColor(Color.parseColor("#6a6f80"));
        e.setBackgroundColor(Color.parseColor("#22232b"));
        e.setPadding(dp(12), dp(8), dp(12), dp(8));
        return e;
    }

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density);
    }

    private void refreshButtons() {
        if (unlockBtn == null) return;
        unlockBtn.setEnabled(payload != null && maskedBmp != null);
        saveBtn.setEnabled(resultBmp != null);
        keyBtn.setEnabled(imgBytes != null && payload == null);
        sealBtn.setEnabled(srcBmp != null);
    }

    private void cycleMode() {
        mode = (mode + 1) % 3;
        modeBtn.setText(mode == Sealer.MODE_MOSAIC ? "马赛克"
                : mode == Sealer.MODE_BLUR ? "模糊" : "纯色块");
    }

    /* ------------------------------------------------------------- 选文件 */

    private void pickSealSource() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("image/*");
        startActivityForResult(i, REQ_PICK_SEAL_SRC);
    }

    private void pickSealed() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("image/*");
        startActivityForResult(i, REQ_PICK_IMG);
    }

    private void pickBatch() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("image/*");
        i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        startActivityForResult(i, REQ_PICK_BATCH);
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
        if (res != RESULT_OK || data == null) return;

        if (req == REQ_PICK_BATCH) {
            List<Uri> uris = new ArrayList<Uri>();
            ClipData cd = data.getClipData();
            if (cd != null) {
                for (int i = 0; i < cd.getItemCount(); i++) uris.add(cd.getItemAt(i).getUri());
            } else if (data.getData() != null) {
                uris.add(data.getData());
            }
            if (uris.isEmpty()) { toast("没选中任何图片"); return; }
            askBatchPassword(uris);
            return;
        }

        final Uri uri = data.getData();
        if (uri == null) return;

        if (req == REQ_PICK_SEAL_SRC) {
            new Thread(new Runnable() {
                public void run() { loadSealSource(uri); }
            }).start();
        } else if (req == REQ_PICK_IMG) {
            new Thread(new Runnable() {
                public void run() { loadSealed(uri); }
            }).start();
        } else if (req == REQ_PICK_KEY) {
            new Thread(new Runnable() {
                public void run() { loadKey(uri); }
            }).start();
        }
    }

    /* --------------------------------------------------------------- 加密 */

    private void loadSealSource(Uri uri) {
        try {
            // 必须显式要 ARGB_8888：默认可能解码成 RGB_565（每通道丢 3~2 位），
            // getPixels() 拿到的是量化后的颜色，还原出来就跟原图对不上了。
            BitmapFactory.Options o = new BitmapFactory.Options();
            o.inPreferredConfig = Bitmap.Config.ARGB_8888;
            o.inPreferredColorSpace = android.graphics.ColorSpace.get(
                    android.graphics.ColorSpace.Named.SRGB);
            final Bitmap bmp = BitmapFactory.decodeStream(
                    getContentResolver().openInputStream(uri), null, o);
            if (bmp == null) { sealStatus("这张图打不开"); return; }
            ui.post(new Runnable() {
                public void run() {
                    srcBmp = bmp;
                    region.setBitmap(bmp);
                    statusSeal.setText("在图上拖出要遮的地方，可以框多个；点框可删掉");
                    refreshButtons();
                }
            });
        } catch (Exception e) {
            sealStatus("读图失败：" + e.getMessage());
        }
    }

    private void doSeal() {
        if (srcBmp == null) { toast("先选图片"); return; }
        List<Rect> boxes = new ArrayList<Rect>(region.boxes());
        if (boxes.isEmpty()) { toast("先在图上拖出一个框"); return; }
        final String pw = pwSeal.getText().toString();
        if (pw.length() == 0) { toast("请输入密码"); return; }

        sealBtn.setEnabled(false);
        statusSeal.setText("封存中…");

        final List<Rect> rects = boxes;
        final int m = mode;
        new Thread(new Runnable() {
            public void run() {
                try {
                    byte[] png = Sealer.seal(srcBmp, rects, pw, m, STRENGTH);
                    String name = "imgseal_sealed_" + System.currentTimeMillis() + ".png";
                    saveBytes(png, name);
                    final String msg = "已封存并保存到 相册/Pictures/ImgSeal/\n" + name
                            + "\n\n文件里已含密文，用「文件」方式发出去，对方输密码就能看。";
                    ui.post(new Runnable() {
                        public void run() {
                            new AlertDialog.Builder(MainActivity.this)
                                    .setTitle("封存完成")
                                    .setMessage(msg)
                                    .setPositiveButton("好", null)
                                    .show();
                            statusSeal.setText("封存完成 ✓");
                            refreshButtons();
                        }
                    });
                } catch (final Exception e) {
                    ui.post(new Runnable() {
                        public void run() {
                            statusSeal.setText("封存失败：" + e.getMessage());
                            refreshButtons();
                        }
                    });
                }
            }
        }).start();
    }

    /* --------------------------------------------------------------- 解密 */

    private void loadSealed(Uri uri) {
        try {
            byte[] bytes = readAll(uri);
            BitmapFactory.Options o = new BitmapFactory.Options();
            o.inPreferredConfig = Bitmap.Config.ARGB_8888;
            o.inPreferredColorSpace = android.graphics.ColorSpace.get(
                    android.graphics.ColorSpace.Named.SRGB);
            final Bitmap bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.length, o);
            if (bmp == null) { openStatus("这不是一张能打开的图片"); return; }

            String b64 = PngSeal.readChunkText(bytes);
            byte[] pl = null;
            if (b64 != null && b64.length() > 0) {
                try { pl = Base64.decode(b64, Base64.DEFAULT); } catch (Exception ignored) { }
            }
            final byte[] found = pl;
            ui.post(new Runnable() {
                public void run() {
                    imgBytes = bytes;
                    payload = found;
                    maskedBmp = bmp;
                    resultBmp = null;
                    preview.setImageBitmap(bmp);
                    statusOpen.setText(found != null
                            ? "找到密文（图内嵌），输密码解锁"
                            : "这张图里没有密文 —— 点「选 .KEY」挑同名的 key 文件");
                    refreshButtons();
                }
            });
        } catch (Exception e) {
            openStatus("读图失败：" + e.getMessage());
        }
    }

    private void loadKey(Uri uri) {
        try {
            byte[] bytes = readAll(uri);
            if (bytes.length < 20 || bytes[0] != 'I') {
                openStatus("这个文件不是 ImgSeal 的 .key");
                return;
            }
            final byte[] pl = bytes;
            ui.post(new Runnable() {
                public void run() {
                    payload = pl;
                    statusOpen.setText("已加载 key 文件，输密码解锁");
                    refreshButtons();
                }
            });
        } catch (Exception e) {
            openStatus("读 key 失败：" + e.getMessage());
        }
    }

    private void doUnlock() {
        if (payload == null) { toast("还没有密文"); return; }
        if (maskedBmp == null) { toast("先选图片"); return; }
        final String pw = pwOpen.getText().toString();
        if (pw.length() == 0) { toast("请输入密码"); return; }

        statusOpen.setText("解密中（20 万轮 PBKDF2，需要几秒）…");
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
                            statusOpen.setText("解锁成功 ✓  可以存相册了");
                            refreshButtons();
                        }
                    });
                } catch (PngSeal.SealException e) {
                    openStatus(e.getMessage());
                }
            }
        }).start();
    }

    /* ----------------------------------------------------------- 批量解密 */

    private void askBatchPassword(final List<Uri> uris) {
        final EditText input = passwordField("批量密码（所有图用同一个）");
        new AlertDialog.Builder(this)
                .setTitle("批量解密 " + uris.size() + " 张")
                .setView(input)
                .setPositiveButton("开始", new DialogInterface.OnClickListener() {
                    public void onClick(DialogInterface d, int w) {
                        String pw = input.getText().toString();
                        if (pw.length() == 0) { toast("密码不能为空"); return; }
                        runBatch(uris, pw);
                    }
                })
                .setNegativeButton("取消", null)
                .show();
    }

    private void runBatch(final List<Uri> uris, final String pw) {
        switchTab(false);
        batchBtn.setEnabled(false);
        statusOpen.setText("批量解密 0/" + uris.size());

        new Thread(new Runnable() {
            public void run() {
                int ok = 0, noData = 0, badPw = 0, err = 0;
                final StringBuilder skipped = new StringBuilder();
                for (int i = 0; i < uris.size(); i++) {
                    final int idx = i;
                    ui.post(new Runnable() {
                        public void run() {
                            statusOpen.setText("批量解密 " + (idx + 1) + "/" + uris.size() + "…");
                        }
                    });
                    try {
                        byte[] bytes = readAll(uris.get(i));
                        String b64 = PngSeal.readChunkText(bytes);
                        if (b64 == null || b64.length() == 0) {
                            noData++;
                            if (skipped.length() < 300) skipped.append("·缺密文\n");
                            continue;
                        }
                        byte[] pl = Base64.decode(b64, Base64.DEFAULT);
                        BitmapFactory.Options o = new BitmapFactory.Options();
                        o.inPreferredConfig = Bitmap.Config.ARGB_8888;
                        Bitmap bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.length, o);
                        if (bmp == null) { err++; continue; }
                        Bitmap out = PngSeal.restore(pl, bmp, pw);
                        saveBitmap(out, "imgseal_unlocked_" + System.currentTimeMillis() + ".png");
                        out.recycle();
                        bmp.recycle();
                        ok++;
                    } catch (PngSeal.SealException e) {
                        badPw++;
                    } catch (Exception e) {
                        err++;
                    }
                }

                final int fOk = ok, fNoData = noData, fBadPw = badPw, fErr = err;
                ui.post(new Runnable() {
                    public void run() {
                        StringBuilder sb = new StringBuilder();
                        sb.append("成功 ").append(fOk).append(" 张\n");
                        if (fNoData > 0) sb.append("缺密文 ").append(fNoData).append(" 张\n");
                        if (fBadPw > 0) sb.append("密码错 ").append(fBadPw).append(" 张\n");
                        if (fErr > 0) sb.append("出错 ").append(fErr).append(" 张\n");
                        if (fOk > 0) sb.append("\n已存到 相册/Pictures/ImgSeal/");
                        if (fNoData > 0) {
                            sb.append("\n\n缺密文的图没有内嵌数据，可能是被平台压缩过。")
                              .append("需要它们的话，用单张解锁 + 「选 .KEY」。");
                        }
                        new AlertDialog.Builder(MainActivity.this)
                                .setTitle("批量解密完成")
                                .setMessage(sb.toString())
                                .setPositiveButton("好", null)
                                .show();
                        statusOpen.setText("批量完成：成功 " + fOk + " / " + uris.size());
                        batchBtn.setEnabled(true);
                    }
                });
            }
        }).start();
    }

    /* --------------------------------------------------------------- 保存 */

    private void doSave() {
        if (resultBmp == null) return;
        try {
            String name = "imgseal_unlocked_" + System.currentTimeMillis() + ".png";
            saveBitmap(resultBmp, name);
            statusOpen.setText("已存到 相册/Pictures/ImgSeal/" + name);
            toast("已存相册");
        } catch (Exception e) {
            toast("保存失败：" + e.getMessage());
        }
    }

    private void saveBitmap(Bitmap bmp, String name) throws Exception {
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        bmp.compress(Bitmap.CompressFormat.PNG, 100, bos);
        saveBytes(bos.toByteArray(), name);
    }

    private void saveBytes(byte[] data, String name) throws Exception {
        ContentValues cv = new ContentValues();
        cv.put(MediaStore.Images.Media.DISPLAY_NAME, name);
        cv.put(MediaStore.Images.Media.MIME_TYPE, "image/png");
        if (android.os.Build.VERSION.SDK_INT >= 29) {
            cv.put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/ImgSeal");
        }
        Uri uri = getContentResolver()
                .insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, cv);
        if (uri == null) throw new Exception("相册拒绝了这次写入");
        OutputStream os = getContentResolver().openOutputStream(uri);
        if (os == null) throw new Exception("打不开输出流");
        os.write(data);
        os.flush();
        os.close();
    }

    /* --------------------------------------------------------------- 杂项 */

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

    private void sealStatus(final String msg) {
        ui.post(new Runnable() {
            public void run() { statusSeal.setText(msg); refreshButtons(); }
        });
    }

    private void openStatus(final String msg) {
        ui.post(new Runnable() {
            public void run() { statusOpen.setText(msg); refreshButtons(); }
        });
    }

    private void toast(String m) {
        Toast.makeText(this, m, Toast.LENGTH_SHORT).show();
    }
}
