package com.imgseal.app;

import android.app.Activity;
import android.content.ClipData;
import android.content.ContentValues;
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
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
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
    private static final int REQ_PICK_SEAL_BATCH = 1005;
    private static final int REQ_PICK_VSEAL = 1006;

    private static final int STRENGTH = 16;
    private static final int REQ_WALLPAPER = 1070;
    private ThemeConfig theme;
    private GlassDialogs dialogs;
    private PasswordBook passwords;
    private ThemeEditor themeEditor;
    private ThemeBackdrop backdrop;
    private LinearLayout rootView;

    /* 页签 */
    private LinearLayout pageSeal, pageOpen;
    private LinearLayout pageGrid, pageFraming;
    private LinearLayout gridBox;
    private TextView frameTitle;
    private Button framePrev, frameNext, frameBack;

    // 批量加密：每张图各自一组框，索引一一对应
    private final List<Uri> bUris = new ArrayList<Uri>();
    private final List<List<Rect>> bBoxes = new ArrayList<List<Rect>>();
    private int bIdx = -1;
    private Bitmap bCurBmp;
    private RegionView bRegion;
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

    /* 视频页（只做解密 + 存密码） */
    private LinearLayout pageVideo;
    private LinearLayout kindRow;
    private LinearLayout tabRow;
    private TextView vidStatus;
    private ImageView vidCover;
    private EditText vidPw;
    private Button vidUnlockBtn, tabImgKind, tabVidKind;
    private boolean videoMode = false;
    private boolean sealMode = true;
    private Uri vidUri;
    private VidSealer.Header vidHeader;
    private int incomingRequest = 0, videoRequest = 0;
    private boolean videoUnlockBusy = false;

    private final Handler ui = new Handler(Looper.getMainLooper());

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        theme = ThemeConfig.load(this);
        dialogs=new GlassDialogs(this,theme);passwords=new PasswordBook(this,dialogs);
        setContentView(buildUi());
        applyTheme(theme);
        switchTab(true);
        switchKind(false);
        refreshButtons();
        handleIncoming(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIncoming(intent);
    }

    private void handleIncoming(Intent intent) {
        if (!IncomingFile.accepts(intent)) return;
        if (videoUnlockBusy) {
            dialogs.builder().setTitle("视频正在解密")
                    .setMessage("请等待当前视频解密完成，再从 QQ 打开下一个文件。")
                    .setPositiveButton("好", null).show();
            return;
        }
        final int request = ++incomingRequest;
        final Uri uri;
        try { uri = IncomingFile.uri(intent); }
        catch (Exception e) { incomingError(e); return; }
        new Thread(() -> {
            try {
                final int kind = IncomingFile.kind(getContentResolver(), uri);
                ui.post(() -> {
                    if (request != incomingRequest || isFinishing() || isDestroyed()) return;
                    if (kind == IncomingFile.VIDEO) {
                        switchKind(true);
                        loadVideoHeader(uri);
                    } else {
                        switchKind(false);
                        switchTab(false);
                        new Thread(() -> loadSealed(uri)).start();
                    }
                });
            } catch (Exception e) {
                ui.post(() -> { if (request == incomingRequest && !isFinishing() && !isDestroyed()) incomingError(e); });
            }
        }).start();
    }

    private void incomingError(Exception e) {
        String message = e instanceof SecurityException
                ? "来源应用没有授予文件读取权限，或临时权限已失效。请回到 QQ 文件页，再点“其他应用打开”并选择 ImgSeal。无需进入 Android/data 目录。"
                : String.valueOf(e.getMessage());
        dialogs.builder().setTitle("无法打开共享文件").setMessage(message)
                .setPositiveButton("知道了", null).show();
    }

    /* ------------------------------------------------------------------ UI */

    private View buildUi() {
        LinearLayout root = new LinearLayout(this);
        rootView = root;
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.parseColor("#15161a"));
        int pad = dp(14);
        root.setPadding(pad, pad, pad, pad);

        LinearLayout heading = new LinearLayout(this);
        heading.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = new TextView(this);
        title.setText("ImgSeal");
        title.setTag("brand");
        title.setTextColor(Color.parseColor("#e6e8ef"));
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20);
        title.setGravity(Gravity.CENTER_VERTICAL);
        heading.addView(title,new LinearLayout.LayoutParams(0,dp(48),1f));
        Button appearance = new Button(this); appearance.setText("设置  ☷");
        appearance.setContentDescription("打开设置、外观与开发人员名单");
        appearance.setOnClickListener(v -> openThemeEditor());
        heading.addView(appearance,new LinearLayout.LayoutParams(dp(100),dp(48)));
        root.addView(heading);
        TextView subtitle = hint("图片局部加密 · 视频解锁");
        subtitle.setGravity(Gravity.LEFT);root.addView(subtitle);

        // 图片 / 视频 两级切换
        LinearLayout kinds = new LinearLayout(this);
        kinds.setOrientation(LinearLayout.HORIZONTAL);
        kinds.setPadding(0, dp(6), 0, 0);
        kindRow = kinds;
        tabImgKind = new Button(this);
        tabImgKind.setText("图片");
        tabImgKind.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { switchKind(false); }
        });
        kinds.addView(tabImgKind, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        tabVidKind = new Button(this);
        tabVidKind.setText("视频");
        tabVidKind.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { switchKind(true); }
        });
        kinds.addView(tabVidKind, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        root.addView(kinds);

        LinearLayout tabs = new LinearLayout(this);
        tabs.setOrientation(LinearLayout.HORIZONTAL);
        tabs.setPadding(0, dp(8), 0, dp(8));
        tabRow = tabs;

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
        pageGrid = buildGridPage();
        pageFraming = buildFramingPage();
        pageVideo = buildVideoPage();
        root.addView(pageSeal, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        root.addView(pageOpen, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        root.addView(pageGrid, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        root.addView(pageFraming, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));
        root.addView(pageVideo, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        sealBtn.setTag("primary");unlockBtn.setTag("primary");vidUnlockBtn.setTag("primary");
        for(LinearLayout page : new LinearLayout[]{pageSeal,pageOpen,pageGrid,pageFraming,pageVideo}) page.setTag("card");
        return root;
    }

    private void switchTab(boolean seal) {
        sealMode = seal;
        if (videoMode) return;
        pageGrid.setVisibility(View.GONE);
        pageFraming.setVisibility(View.GONE);
        pageSeal.setVisibility(seal ? View.VISIBLE : View.GONE);
        pageOpen.setVisibility(seal ? View.GONE : View.VISIBLE);
        refreshSegments();
    }

    private void switchKind(boolean video) {
        videoMode = video;
        tabRow.setVisibility(video ? View.GONE : View.VISIBLE);
        if (video) {
            pageSeal.setVisibility(View.GONE);
            pageOpen.setVisibility(View.GONE);
            pageGrid.setVisibility(View.GONE);
            pageFraming.setVisibility(View.GONE);
            pageVideo.setVisibility(View.VISIBLE);
        } else {
            pageVideo.setVisibility(View.GONE);
            switchTab(sealMode);
        }
        refreshSegments();
    }

    private void showPage(int which) {
        pageSeal.setVisibility(which == 0 ? View.VISIBLE : View.GONE);
        pageOpen.setVisibility(which == 1 ? View.VISIBLE : View.GONE);
        pageGrid.setVisibility(which == 2 ? View.VISIBLE : View.GONE);
        pageFraming.setVisibility(which == 3 ? View.VISIBLE : View.GONE);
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
        p.addView(passwords.bar(pwSeal));

        sealBtn = new Button(this);
        sealBtn.setText("封存并保存");
        sealBtn.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { doSeal(); }
        });
        LinearLayout.LayoutParams bl = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        bl.topMargin = dp(8);
        p.addView(sealBtn, bl);

        Button batch = new Button(this);
        batch.setText("批量加密…");
        batch.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { pickSealBatch(); }
        });
        LinearLayout.LayoutParams bl2 = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        bl2.topMargin = dp(6);
        p.addView(batch, bl2);

        return p;
    }

    /* ------------------------------------------------------- 批量加密页面 */

    private LinearLayout buildGridPage() {
        LinearLayout p = new LinearLayout(this);
        p.setOrientation(LinearLayout.VERTICAL);

        p.addView(hint("点一张图去画框。画完可以「下一张」，也可以回这里点别的。"));

        ScrollView sv = new ScrollView(this);
        gridBox = new LinearLayout(this);
        gridBox.setOrientation(LinearLayout.VERTICAL);
        gridBox.setPadding(0, dp(8), 0, dp(8));
        sv.addView(gridBox);
        LinearLayout.LayoutParams sp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f);
        sp.topMargin = dp(6);
        p.addView(sv, sp);

        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);

        Button cancel = new Button(this);
        cancel.setText("取消");
        cancel.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { stopBatch(false); }
        });
        bar.addView(cancel, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        Button all = new Button(this);
        all.setText("封存全部");
        all.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { sealAllBatch(); }
        });
        bar.addView(all, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        p.addView(bar);
        return p;
    }

    private LinearLayout buildFramingPage() {
        LinearLayout p = new LinearLayout(this);
        p.setOrientation(LinearLayout.VERTICAL);

        frameTitle = hint("第 1 / 1 张");
        p.addView(frameTitle);

        bRegion = new RegionView(this);
        bRegion.setBackgroundColor(Color.parseColor("#0f1014"));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f);
        lp.topMargin = dp(8);
        lp.bottomMargin = dp(8);
        p.addView(bRegion, lp);

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);

        framePrev = new Button(this);
        framePrev.setText("上一张");
        framePrev.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { gotoFrame(bIdx - 1); }
        });
        row.addView(framePrev, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        Button clear = new Button(this);
        clear.setText("清空这张");
        clear.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) {
                bRegion.clearBoxes();
                updateFrameTitle();
            }
        });
        row.addView(clear, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        frameNext = new Button(this);
        frameNext.setText("下一张");
        frameNext.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { gotoFrame(bIdx + 1); }
        });
        row.addView(frameNext, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        p.addView(row);

        frameBack = new Button(this);
        frameBack.setText("返回平铺");
        frameBack.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { stopBatch(true); }
        });
        LinearLayout.LayoutParams bl = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        bl.topMargin = dp(6);
        p.addView(frameBack, bl);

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
        p.addView(passwords.bar(pwOpen));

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
        if(theme!=null)ThemeSkin.style(e,theme);
        return e;
    }

    private void openThemeEditor() {
        themeEditor=new ThemeEditor(this,theme,new ThemeEditor.Host(){
            public void preview(ThemeConfig t){applyTheme(t);}
            public void chooseWallpaper(){
                Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT);i.addCategory(Intent.CATEGORY_OPENABLE);i.setType("image/*");
                startActivityForResult(i,REQ_WALLPAPER);
            }
        });
        themeEditor.show();
    }

    private void applyTheme(ThemeConfig value) {
        theme=value.copy();
        if(backdrop==null)backdrop=new ThemeBackdrop(theme);else backdrop.update(theme);
        rootView.setBackground(backdrop);ThemeSkin.style(rootView,theme);
        dialogs.apply(theme);
        getWindow().setStatusBarColor(theme.top);getWindow().setNavigationBarColor(theme.top);
        refreshSegments();
    }

    private void refreshSegments() {
        if(theme==null || tabSeal==null)return;
        ThemeSkin.segment(tabImgKind,!videoMode,theme);ThemeSkin.segment(tabVidKind,videoMode,theme);
        ThemeSkin.segment(tabSeal,sealMode,theme);ThemeSkin.segment(tabOpen,!sealMode,theme);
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

    /* --------------------------------------------------------- 批量加密 */

    private void pickSealBatch() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("image/*");
        i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        startActivityForResult(i, REQ_PICK_SEAL_BATCH);
    }

    private void enterBatchSeal(List<Uri> uris) {
        bUris.clear();
        bBoxes.clear();
        bUris.addAll(uris);
        for (int i = 0; i < uris.size(); i++) bBoxes.add(new ArrayList<Rect>());
        bIdx = -1;
        bCurBmp = null;
        buildGrid();
        showPage(2);
    }

    private void buildGrid() {
        gridBox.removeAllViews();
        LinearLayout row = null;
        for (int i = 0; i < bUris.size(); i++) {
            if (i % 3 == 0) {
                row = new LinearLayout(this);
                row.setOrientation(LinearLayout.HORIZONTAL);
                gridBox.addView(row);
            }
            row.addView(cellFor(i), new LinearLayout.LayoutParams(0,
                    ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        }
    }

    private View cellFor(final int idx) {
        LinearLayout cell = new LinearLayout(this);
        cell.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(4);
        cell.setPadding(pad, pad, pad, pad);

        final ImageView iv = new ImageView(this);
        iv.setScaleType(ImageView.ScaleType.CENTER_CROP);
        iv.setBackgroundColor(Color.parseColor("#0f1014"));
        cell.addView(iv, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(92)));

        int n = bBoxes.get(idx).size();
        final TextView cap = new TextView(this);
        cap.setText((idx + 1) + (n > 0 ? " · " + n + "框" : ""));
        cap.setTextColor(n > 0 ? Color.parseColor("#7CE38B") : Color.parseColor("#8A8A8A"));
        cap.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11);
        cap.setGravity(Gravity.CENTER);
        cell.addView(cap);

        cell.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { gotoFrame(idx); }
        });

        new Thread(new Runnable() {
            public void run() {
                final Bitmap b = decode(bUris.get(idx), 480);
                if (b != null) ui.post(new Runnable() {
                    public void run() { iv.setImageBitmap(b); }
                });
            }
        }).start();

        ThemeSkin.style(cell,theme);
        return cell;
    }

    private void gotoFrame(int idx) {
        if (bUris.isEmpty()) return;
        if (idx < 0) idx = 0;
        if (idx >= bUris.size()) idx = bUris.size() - 1;
        saveCurrentBoxes();
        bIdx = idx;
        showPage(3);
        final int target = idx;
        new Thread(new Runnable() {
            public void run() {
                final Bitmap b = decode(bUris.get(target), 2048);
                ui.post(new Runnable() {
                    public void run() {
                        bCurBmp = b;
                        bRegion.setBitmap(b);
                        bRegion.restoreBoxes(bBoxes.get(target));
                        updateFrameTitle();
                    }
                });
            }
        }).start();
    }

    private void saveCurrentBoxes() {
        if (bIdx < 0 || bIdx >= bBoxes.size()) return;
        List<Rect> keep = bBoxes.get(bIdx);
        keep.clear();
        for (Rect r : bRegion.boxes()) keep.add(new Rect(r));
    }

    private void updateFrameTitle() {
        if (bIdx < 0) return;
        int n = bRegion.boxes().size();
        frameTitle.setText("第 " + (bIdx + 1) + " / " + bUris.size()
                + " 张   ·   本张 " + n + " 个框");
        framePrev.setEnabled(bIdx > 0);
        frameNext.setEnabled(bIdx < bUris.size() - 1);
    }

    private void stopBatch(boolean toGrid) {
        saveCurrentBoxes();
        if (toGrid) {
            buildGrid();
            showPage(2);
        } else {
            bUris.clear();
            bBoxes.clear();
            bIdx = -1;
            bCurBmp = null;
            showPage(0);
            statusSeal.setText("已取消批量加密");
        }
    }

    private void sealAllBatch() {
        saveCurrentBoxes();
        final List<Integer> todo = new ArrayList<Integer>();
        for (int i = 0; i < bBoxes.size(); i++) {
            if (!bBoxes.get(i).isEmpty()) todo.add(i);
        }
        if (todo.isEmpty()) {
            toast("还没有任何一张画了框");
            return;
        }
        passwords.prompt("封存 " + todo.size() + " 张","密码（这批统一用这个）",pw -> runBatchSeal(todo,pw));
    }

    private void runBatchSeal(final List<Integer> todo, final String pw) {
        toast("开始处理 " + todo.size() + " 张…");
        new Thread(new Runnable() {
            public void run() {
                final StringBuilder errs = new StringBuilder();
                int ok = 0, fail = 0;
                for (int k = 0; k < todo.size(); k++) {
                    int i = todo.get(k);
                    try {
                        Bitmap b = decode(bUris.get(i), 4096);
                        if (b == null) throw new Exception("解不开这张图");
                        byte[] out = Sealer.seal(b, bBoxes.get(i), pw, mode, STRENGTH);
                        saveBytes(out, "imgseal_sealed_" + System.currentTimeMillis() + ".png");
                        ok++;
                    } catch (Exception e) {
                        fail++;
                        errs.append("\n· ").append(nameOf(bUris.get(i)))
                                .append("：").append(e.getMessage());
                    }
                    final int cur = k + 1;
                    final int total = todo.size();
                    ui.post(new Runnable() {
                        public void run() { toast("处理中 " + cur + " / " + total); }
                    });
                }
                final int fok = ok, ffail = fail;
                ui.post(new Runnable() {
                    public void run() {
                        dialogs.builder()
                                .setTitle("批量封存完成")
                                .setMessage("成功 " + fok + " 张\n失败 " + ffail + " 张\n\n"
                                        + "已存到 相册/Pictures/ImgSeal/"
                                        + (ffail > 0 ? errs.toString() : ""))
                                .setPositiveButton("好", null)
                                .show();
                        bUris.clear();
                        bBoxes.clear();
                        bIdx = -1;
                        bCurBmp = null;
                        showPage(0);
                    }
                });
            }
        }).start();
    }

    private Bitmap decode(Uri uri, int maxSide) {
        try {
            InputStream in = getContentResolver().openInputStream(uri);
            BitmapFactory.Options o = new BitmapFactory.Options();
            o.inJustDecodeBounds = true;
            BitmapFactory.decodeStream(in, null, o);
            in.close();
            if (o.outWidth <= 0 || o.outHeight <= 0) return null;
            int s = 1;
            while (Math.max(o.outWidth, o.outHeight) / s > maxSide) s *= 2;
            BitmapFactory.Options o2 = new BitmapFactory.Options();
            o2.inSampleSize = s;
            o2.inPreferredConfig = Bitmap.Config.ARGB_8888;
            in = getContentResolver().openInputStream(uri);
            Bitmap b = BitmapFactory.decodeStream(in, null, o2);
            in.close();
            return b;
        } catch (Exception e) {
            return null;
        }
    }

    private String nameOf(Uri u) {
        String s = u.getLastPathSegment();
        if (s == null) return "?";
        int p = s.lastIndexOf('/');
        return p >= 0 ? s.substring(p + 1) : s;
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

    /* --------------------------------------------------------------- 视频页 */

    private LinearLayout buildVideoPage() {
        LinearLayout p = new LinearLayout(this);
        p.setOrientation(LinearLayout.VERTICAL);

        vidStatus = hint("选一个 .vseal 文件，封面会直接显示（打码），输密码才能播");
        p.addView(vidStatus);

        Button pick = new Button(this);
        pick.setText("选择 .vseal");
        pick.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { pickVideoSeal(); }
        });
        p.addView(pick);

        Button qqHelp = new Button(this);
        qqHelp.setText("从 QQ 打开文件 · 操作说明");
        qqHelp.setOnClickListener(v -> dialogs.builder().setTitle("从 QQ 直接解密")
                .setMessage("1. 在 QQ 中下载并打开收到的 .vseal 文件。\n\n2. 点击“其他应用打开”，选择 ImgSeal。\n\n3. 进入本页后输入密码，或选择已存密码，点“解密并播放”。\n\nQQ 会临时授权这个文件，无需移动文件或进入 Android/data。也支持将封存 PNG 原文件交给 ImgSeal。若权限失效，请从 QQ 重新打开。")
                .setPositiveButton("明白了", null).show());
        p.addView(qqHelp);

        vidCover = new ImageView(this);
        vidCover.setScaleType(ImageView.ScaleType.FIT_CENTER);
        vidCover.setBackgroundColor(Color.parseColor("#0f1014"));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f);
        lp.topMargin = dp(8);
        lp.bottomMargin = dp(8);
        p.addView(vidCover, lp);

        vidPw = passwordField("密码");
        p.addView(vidPw);

        p.addView(passwords.bar(vidPw));
        vidUnlockBtn = new Button(this);
        vidUnlockBtn.setText("解密并播放");
        vidUnlockBtn.setOnClickListener(v -> doVideoUnlock());
        p.addView(vidUnlockBtn);
        p.setVisibility(View.GONE);
        return p;
    }

    private void pickVideoSeal() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType("*/*");
        startActivityForResult(i, REQ_PICK_VSEAL);
    }

    private void loadVideoHeader(final Uri uri) {
        final int request = ++videoRequest;
        vidUri = null;
        vidHeader = null;
        vidCover.setImageDrawable(null);
        vidUnlockBtn.setEnabled(false);
        vidStatus.setText("正在读取封存视频…");
        new Thread(new Runnable() {
            public void run() {
                try {
                    final VidSealer.Header h = VidSealer.readHeader(getContentResolver(), uri);
                    ui.post(new Runnable() {
                        public void run() {
                            if (request != videoRequest || isFinishing() || isDestroyed()) return;
                            vidUri = uri;
                            vidHeader = h;
                            vidUnlockBtn.setEnabled(true);
                            vidStatus.setText(h.name + "   "
                                    + String.format("%.1f", h.dur) + "s   "
                                    + h.w + "x" + h.h + "   密码解锁后播放");
                            if (h.cover != null) vidCover.setImageBitmap(h.cover);
                            else vidCover.setImageDrawable(null);
                        }
                    });
                } catch (final Exception e) {
                    ui.post(new Runnable() {
                        public void run() {
                            if (request != videoRequest || isFinishing() || isDestroyed()) return;
                            vidStatus.setText("文件读取失败，请重新打开");
                            incomingError(e);
                        }
                    });
                }
            }
        }).start();
    }

    private void doVideoUnlock() {
        if (videoUnlockBusy) return;
        if (vidUri == null || vidHeader == null) { toast("先选一个 .vseal 文件"); return; }
        final Uri source = vidUri;
        final String pw = vidPw.getText().toString();
        if (pw.isEmpty()) { toast("输入密码"); return; }
        vidUnlockBtn.setEnabled(false);
        videoUnlockBusy = true;
        vidStatus.setText("正在解密…");
        new Thread(new Runnable() {
            public void run() {
                try {
                    final File out = VidSealer.unseal(MainActivity.this, source, pw);
                    ui.post(new Runnable() {
                        public void run() {
                            vidUnlockBtn.setEnabled(true);
                            videoUnlockBusy = false;
                            vidStatus.setText("已解密：" + out.getName());
                            saveVideoToAlbum(out, out.getName());
                            playVideo(out);
                        }
                    });
                } catch (final Exception e) {
                    android.util.Log.e("ImgSeal", "vid unseal fail", e);
                    ui.post(new Runnable() {
                        public void run() {
                            vidUnlockBtn.setEnabled(true);
                            videoUnlockBusy = false;
                            vidStatus.setText("解密失败");
                            String msg = (e instanceof SecurityException)
                                    ? e.getMessage() : ("解密失败：" + e.getMessage());
                            toast(String.valueOf(msg));
                        }
                    });
                }
            }
        }).start();
    }

    private void saveVideoToAlbum(File src, String name) {
        InputStream is = null;
        OutputStream os = null;
        try {
            ContentValues cv = new ContentValues();
            cv.put(MediaStore.Video.Media.DISPLAY_NAME, name);
            cv.put(MediaStore.Video.Media.MIME_TYPE, "video/mp4");
            cv.put(MediaStore.Video.Media.RELATIVE_PATH, "Movies/ImgSeal");
            Uri uri = getContentResolver().insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, cv);
            if (uri == null) { toast("相册写入被拒绝"); return; }
            is = new FileInputStream(src);
            os = getContentResolver().openOutputStream(uri);
            byte[] buf = new byte[65536];
            int n;
            while ((n = is.read(buf)) > 0) os.write(buf, 0, n);
            toast("已保存到相册 Movies/ImgSeal/" + name);
        } catch (Exception e) {
            toast("保存到相册失败：" + e.getMessage());
        } finally {
            try { if (is != null) is.close(); } catch (Exception ignored) {}
            try { if (os != null) os.close(); } catch (Exception ignored) {}
        }
    }

    private void playVideo(File f) {
        try {
            Uri u = VideoFileProvider.uriFor(f.getName());
            Intent i = new Intent(Intent.ACTION_VIEW);
            i.setDataAndType(u, "video/mp4");
            i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            startActivity(i);
        } catch (Exception e) {
            toast("没有能播放视频的应用：" + e.getMessage());
        }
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
        if(req==REQ_WALLPAPER) {
            if(res==RESULT_OK && data!=null && data.getData()!=null && themeEditor!=null) {
                final Uri uri=data.getData();
                new Thread(() -> {
                    File copy=new File(getFilesDir(),"wallpaper-"+System.nanoTime()+".img");
                    try {
                        try(InputStream check=getContentResolver().openInputStream(uri)) {
                            BitmapFactory.Options o=new BitmapFactory.Options();o.inJustDecodeBounds=true;
                            BitmapFactory.decodeStream(check,null,o);
                            if(o.outWidth<=0 || o.outHeight<=0)throw new Exception("不是可读取的图片");
                        }
                        try(InputStream in=getContentResolver().openInputStream(uri);OutputStream out=new java.io.FileOutputStream(copy)) {
                            byte[] buf=new byte[65536];int n;long total=0;
                            while((n=in.read(buf))!=-1){total+=n;if(total>40*1024*1024)throw new Exception("壁纸请小于 40 MB");out.write(buf,0,n);}
                        }
                        ui.post(() -> {if(themeEditor!=null)themeEditor.wallpaper(copy);else copy.delete();});
                    }catch(Exception e){copy.delete();ui.post(() -> toast("壁纸读取失败："+e.getMessage()));}
                }).start();
            }
            return;
        }
        if (res != RESULT_OK || data == null) return;

        if (req == REQ_PICK_SEAL_BATCH) {
            List<Uri> picked = new ArrayList<Uri>();
            ClipData cd0 = data.getClipData();
            if (cd0 != null) {
                for (int i = 0; i < cd0.getItemCount(); i++) picked.add(cd0.getItemAt(i).getUri());
            } else if (data.getData() != null) {
                picked.add(data.getData());
            }
            if (picked.isEmpty()) { toast("没选中任何图片"); return; }
            enterBatchSeal(picked);
            return;
        }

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
        } else if (req == REQ_PICK_VSEAL) {
            loadVideoHeader(uri);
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
                            dialogs.builder()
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
        passwords.prompt("批量解密 " + uris.size() + " 张","批量密码（所有图用同一个）",pw -> runBatch(uris,pw));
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
                        dialogs.builder()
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
