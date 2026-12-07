package com.imgseal.app;

import android.app.AlertDialog;
import android.content.DialogInterface;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.View;
import android.widget.*;
import java.io.File;

/** A transactional live appearance preview; cancel always restores the original. */
final class ThemeEditor {
    interface Host { void preview(ThemeConfig t); void chooseWallpaper(); }
    private final android.app.Activity activity;
    private final Host host;
    private final ThemeConfig original;
    private ThemeConfig draft;
    private LinearLayout body;
    private AlertDialog dialog;
    private boolean applied;
    private TextView previewText,previewCaption,title;
    private LinearLayout previewCard;
    private final java.util.List<File> staged=new java.util.ArrayList<File>();
    private final java.util.List<EditText> colorFields=new java.util.ArrayList<EditText>();

    ThemeEditor(android.app.Activity a,ThemeConfig t,Host h) { activity=a;original=t.copy();draft=t.copy();host=h; }
    void show() {
        ScrollView scroll=new ScrollView(activity); scroll.setFillViewport(true);
        body=new LinearLayout(activity);body.setOrientation(LinearLayout.VERTICAL);body.setPadding(dp(20),dp(8),dp(20),dp(20));scroll.addView(body);
        title=new TextView(activity);title.setText("设置与外观");title.setTextSize(20);title.setTypeface(null,Typeface.BOLD);title.setPadding(dp(24),dp(18),dp(24),dp(12));
        dialog=new AlertDialog.Builder(activity).setCustomTitle(title).setView(scroll)
            .setPositiveButton("应用",null).setNegativeButton("取消",null).setNeutralButton("重置",null).create();
        dialog.setOnDismissListener(new DialogInterface.OnDismissListener(){public void onDismiss(DialogInterface d){
            if(!applied) host.preview(original);
            for(File f:staged) if(!applied || !f.getAbsolutePath().equals(draft.wallpaper)) f.delete();
        }});
        dialog.show();
        dialog.getButton(-1).setOnClickListener(v->{
            if(!validColors()){Toast.makeText(activity,"请先修正颜色值（#RRGGBB）",Toast.LENGTH_SHORT).show();return;}
            draft.save(activity);applied=true;host.preview(draft);
            if(!original.wallpaper.equals(draft.wallpaper) && original.wallpaper.startsWith(activity.getFilesDir().getAbsolutePath()+File.separator+"wallpaper-")) new File(original.wallpaper).delete();
            dialog.dismiss();
        });
        dialog.getButton(-3).setOnClickListener(v->{draft=ThemeConfig.preset(0);render();preview();});
        render();
        if(dialog.getWindow()!=null) dialog.getWindow().setLayout(-1,(int)(activity.getResources().getDisplayMetrics().heightPixels*.88f));
    }
    private boolean validColors() {
        for(EditText field:colorFields) {
            if(!field.getText().toString().matches("#[0-9a-fA-F]{6}")) {
                field.setError("输入 #RRGGBB");
                field.requestFocus();
                field.requestRectangleOnScreen(new android.graphics.Rect(0,0,field.getWidth(),field.getHeight()));
                return false;
            }
        }
        return true;
    }
    private void preview() { host.preview(draft);chrome(); }
    void wallpaper(File file) { if(!dialog.isShowing()){file.delete();return;}staged.add(file);draft.wallpaper=file.getAbsolutePath();draft.background="wallpaper";render();preview(); }
    private void chrome() {
        if(dialog.getWindow()!=null)dialog.getWindow().setBackgroundDrawable(ThemeSkin.shape(body,draft,draft.top));
        title.setTextColor(draft.text);title.setBackgroundColor(draft.top);
        ThemeSkin.style(body,draft);
        body.setBackgroundColor(draft.top);
        for(int id:new int[]{-1,-2,-3}){Button b=dialog.getButton(id);if(b!=null){ThemeSkin.dialogButton(b,draft,id==-1);b.setMinHeight(dp(48));}}
        if(previewCard!=null){previewCard.setBackground(ThemeSkin.shape(previewCard,draft,ThemeConfig.alpha(draft.tint,draft.opacity)));previewText.setTextColor(draft.text);previewText.setTextSize(draft.font+2);previewCaption.setTextColor(draft.secondary);}
    }
    private void render() {
        body.removeAllViews();
        colorFields.clear();
        label("自由调色，所有更改会在主界面即时预览。取消可还原。",false);
        section("配色预设");
        LinearLayout presets=new LinearLayout(activity);
        String[] names={"夜航","月光","玫瑰"};
        for(int i=0;i<3;i++){ final int n=i;Button b=button(names[i]);b.setOnClickListener(v->{draft=ThemeConfig.preset(n);render();preview();});presets.addView(b,new LinearLayout.LayoutParams(0,-2,1)); }
        body.addView(presets);
        previewCard=new LinearLayout(activity);previewCard.setOrientation(LinearLayout.VERTICAL);previewCard.setPadding(dp(18),dp(14),dp(18),dp(14));
        previewText=new TextView(activity);previewText.setText("ImgSeal · 玻璃预览");previewText.setTypeface(null,Typeface.BOLD);previewCard.addView(previewText);
        previewCaption=new TextView(activity);previewCaption.setText("此处即时展示染色、文字与圆角");previewCaption.setTextSize(13);previewCard.addView(previewCaption);
        LinearLayout.LayoutParams previewParams=new LinearLayout.LayoutParams(-1,-2);previewParams.topMargin=dp(12);body.addView(previewCard,previewParams);
        section("背景");
        RadioGroup modes=new RadioGroup(activity);modes.setOrientation(LinearLayout.HORIZONTAL);
        String[] bg={"纯色","渐变","壁纸"};String[] ids={"solid","gradient","wallpaper"};
        for(int i=0;i<3;i++){RadioButton b=new RadioButton(activity);b.setText(bg[i]);b.setTextColor(0xfff2f6ff);b.setId(500+i);modes.addView(b);if(ids[i].equals(draft.background)) b.setChecked(true);}
        modes.setOnCheckedChangeListener((g,id)->{draft.background=ids[id-500];preview();});body.addView(modes);
        Button wallpaper=button(draft.wallpaper.isEmpty()?"选择本地壁纸…":"更换本地壁纸…");wallpaper.setOnClickListener(v->host.chooseWallpaper());body.addView(wallpaper);
        label("壁纸保存为应用内副本，重启后仍可使用。纯色使用第一种背景色。",false);
        color("背景 · 起点",draft.top,c->draft.top=c);
        color("背景 · 中点",draft.middle,c->draft.middle=c);
        color("背景 · 终点",draft.bottom,c->draft.bottom=c);
        slider("壁纸模糊",draft.blur,0,30,v->draft.blur=v);
        slider("壁纸压暗 %",draft.dim,0,90,v->draft.dim=v);
        section("玻璃材质");
        color("玻璃染色",draft.tint,c->draft.tint=c);
        color("玻璃边框",draft.borderColor,c->draft.borderColor=c);
        slider("玻璃不透明度 %",draft.opacity,5,95,v->draft.opacity=v);
        slider("边框强度 %",draft.border,0,100,v->draft.border=v);
        slider("圆角 dp",draft.radius,0,36,v->draft.radius=v);
        section("界面与文字");
        color("强调色 / 选框",draft.accent,c->draft.accent=c);
        color("主要按钮",draft.button,c->draft.button=c);
        color("按钮文字",draft.buttonText,c->draft.buttonText=c);
        color("输入框底色",draft.field,c->draft.field=c);
        color("正文",draft.text,c->draft.text=c);
        color("次级文字",draft.secondary,c->draft.secondary=c);
        slider("字号 sp",draft.font,12,20,v->draft.font=v);
        section("开发人员名单");
        LinearLayout credits=new LinearLayout(activity);
        credits.setOrientation(LinearLayout.VERTICAL);
        credits.setTag("card");
        String[][] developers={{"主要制作","dsh-阿在"},{"辅助制作","codex-澄序"},{"主要美化","codex-澄序"}};
        for(String[] developer:developers){
            LinearLayout row=new LinearLayout(activity);
            row.setGravity(android.view.Gravity.CENTER_VERTICAL);
            row.setMinimumHeight(dp(48));
            TextView role=new TextView(activity);role.setText(developer[0]);
            row.addView(role,new LinearLayout.LayoutParams(0,-2,.42f));
            TextView name=new TextView(activity);name.setText(developer[1]);name.setTag("credit");
            name.setGravity(android.view.Gravity.END);
            row.addView(name,new LinearLayout.LayoutParams(0,-2,.58f));
            credits.addView(row);
        }
        body.addView(credits);
        chrome();
    }
    interface IntChange { void set(int v); }
    private void color(String name,int initial,final IntChange change) {
        LinearLayout row=new LinearLayout(activity);row.setGravity(android.view.Gravity.CENTER_VERTICAL);
        TextView title=new TextView(activity);title.setText(name);title.setTextColor(0xffd5dfef);title.setTextSize(14);row.addView(title,new LinearLayout.LayoutParams(0,dp(52),1));title.setGravity(17);
        EditText e=new EditText(activity);e.setSingleLine(true);e.setText(ThemeConfig.hex(initial));e.setTextColor(0xfff2f6ff);e.setTextSize(14);e.setSelectAllOnFocus(true);
        colorFields.add(e);
        e.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
        row.addView(e,new LinearLayout.LayoutParams(dp(126),dp(52)));body.addView(row);
        e.addTextChangedListener(new TextWatcher(){public void beforeTextChanged(CharSequence s,int a,int c,int f){}public void onTextChanged(CharSequence s,int a,int b,int c){
            if(s.toString().matches("#[0-9a-fA-F]{6}")){change.set(Color.parseColor(s.toString()));e.setError(null);preview();}
            else e.setError("输入 #RRGGBB");
        }public void afterTextChanged(Editable s){}});
    }
    private void slider(String name,int initial,int min,int max,IntChange change) {
        TextView title=label(name+"  ·  "+initial,false);
        SeekBar seek=new SeekBar(activity);seek.setMax(max-min);seek.setProgress(initial-min);seek.setMinimumHeight(dp(44));body.addView(seek);
        seek.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){public void onStartTrackingTouch(SeekBar s){}public void onStopTrackingTouch(SeekBar s){}public void onProgressChanged(SeekBar s,int p,boolean user){if(user){int value=p+min;change.set(value);title.setText(name+"  ·  "+value);preview();}}});
    }
    private Button button(String s){Button b=new Button(activity);b.setText(s);ThemeSkin.style(b,draft);b.setMinHeight(dp(48));return b;}
    private void section(String s){label(s,true).setTag("section");}
    private TextView label(String s,boolean heading){TextView t=new TextView(activity);t.setText(s);t.setTextColor(heading?0xffe4b863:0xffa3b3ca);t.setTextSize(heading?15:13);t.setPadding(0,dp(heading?20:10),0,dp(8));if(heading)t.setTypeface(null,Typeface.BOLD);body.addView(t);return t;}
    private int dp(int n){return (int)(n*activity.getResources().getDisplayMetrics().density+.5f);}
}
