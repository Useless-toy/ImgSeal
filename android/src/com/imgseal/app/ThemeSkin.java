package com.imgseal.app;

import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.*;
import android.view.View;
import android.view.ViewGroup;
import android.widget.*;

final class ThemeSkin {
    static GradientDrawable shape(View v,ThemeConfig t,int color) {
        GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(v,t.radius));
        d.setStroke(dp(v,1),ThemeConfig.alpha(t.borderColor,t.border));return d;
    }
    static int dp(View v,int n){return Math.round(v.getResources().getDisplayMetrics().density*n);}
    static void style(View v,ThemeConfig t) {
        if(v instanceof TextView) {
            TextView text=(TextView)v;
            boolean title="brand".equals(v.getTag());
            text.setTextSize(title?25:t.font);
            text.setTextColor(t.secondary);
            if(title){text.setTextColor(t.text);text.setTypeface(null,Typeface.BOLD);}
            if("dialogtitle".equals(v.getTag())){text.setTextSize(t.font+4);text.setTextColor(t.text);text.setTypeface(null,Typeface.BOLD);}
            if("section".equals(v.getTag())){text.setTextColor(t.accent);text.setTypeface(null,Typeface.BOLD);}
            if("credit".equals(v.getTag())){text.setTextColor(t.text);text.setTypeface(null,Typeface.BOLD);}
        }
        if(v instanceof EditText){
            EditText e=(EditText)v;e.setTextColor(t.text);e.setHintTextColor(t.secondary);
            e.setBackground(shape(v,t,ThemeConfig.alpha(t.field,85)));e.setMinHeight(dp(v,50));
            e.setPadding(dp(v,16),dp(v,10),dp(v,16),dp(v,10));
        } else if(v instanceof Button) {
            Button b=(Button)v;boolean primary="primary".equals(b.getTag());
            b.setAllCaps(false);b.setMinHeight(dp(v,46));b.setMinimumHeight(dp(v,46));b.setMinWidth(0);b.setMinimumWidth(0);
            b.setPadding(dp(v,10),dp(v,7),dp(v,10),dp(v,7));b.setTypeface(null,Typeface.BOLD);
            int fg=primary?t.buttonText:t.text;
            b.setTextColor(new ColorStateList(new int[][]{new int[]{-android.R.attr.state_enabled},new int[]{}},new int[]{ThemeConfig.alpha(t.secondary,55),fg}));
            StateListDrawable bg=new StateListDrawable();
            bg.addState(new int[]{-android.R.attr.state_enabled},shape(v,t,ThemeConfig.alpha(t.tint,30)));
            bg.addState(new int[]{},shape(v,t,primary?t.button:ThemeConfig.alpha(t.tint,75)));
            b.setBackgroundTintList(null);b.setBackground(new RippleDrawable(ColorStateList.valueOf(ThemeConfig.alpha(t.accent,25)),bg,null));
            if(v.getLayoutParams() instanceof LinearLayout.LayoutParams){LinearLayout.LayoutParams p=(LinearLayout.LayoutParams)v.getLayoutParams();p.setMargins(dp(v,3),dp(v,3),dp(v,3),dp(v,3));v.setLayoutParams(p);}
        } else if(v instanceof ImageView || v instanceof RegionView) {
            v.setBackground(shape(v,t,ThemeConfig.alpha(t.top,65)));v.setClipToOutline(true);
            if(v instanceof RegionView)((RegionView)v).setTheme(t.accent,t.secondary,t.font);
        }
        if("card".equals(v.getTag())) {v.setBackground(shape(v,t,ThemeConfig.alpha(t.tint,t.opacity)));v.setPadding(dp(v,12),dp(v,10),dp(v,12),dp(v,12));}
        if(v instanceof android.widget.SeekBar){android.widget.SeekBar s=(android.widget.SeekBar)v;s.setProgressTintList(ColorStateList.valueOf(t.accent));s.setThumbTintList(ColorStateList.valueOf(t.accent));}
        if(v instanceof android.widget.RadioButton){((android.widget.RadioButton)v).setButtonTintList(new ColorStateList(new int[][]{new int[]{android.R.attr.state_checked},new int[]{}},new int[]{t.accent,t.secondary}));}
        if(v instanceof ViewGroup){ViewGroup g=(ViewGroup)v;for(int i=0;i<g.getChildCount();i++)style(g.getChildAt(i),t);}
    }
    static void segment(Button b,boolean active,ThemeConfig t) {
        b.setEnabled(true);b.setSelected(active);b.setTextColor(active?ThemeConfig.ink(t.accent):t.secondary);
        b.setBackground(new RippleDrawable(ColorStateList.valueOf(ThemeConfig.alpha(t.accent,25)),shape(b,t,active?t.accent:ThemeConfig.alpha(t.top,45)),null));
    }
    static void dialogButton(Button b,ThemeConfig t,boolean primary) {
        b.setTag(primary?"primary":null);style(b,t);
        b.setMinWidth(dp(b,64));b.setMinimumWidth(dp(b,64));
        if(b.getLayoutParams() instanceof LinearLayout.LayoutParams){LinearLayout.LayoutParams p=(LinearLayout.LayoutParams)b.getLayoutParams();p.topMargin=0;p.bottomMargin=0;b.setLayoutParams(p);}
        // Native button panels expect inset backgrounds; preserve our rounded caps.
        if(b.getParent() instanceof ViewGroup){ViewGroup p=(ViewGroup)b.getParent();p.setClipChildren(false);p.setClipToPadding(false);}
    }
}
