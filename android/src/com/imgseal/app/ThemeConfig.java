package com.imgseal.app;

import android.content.Context;
import android.graphics.Color;
import org.json.JSONObject;

/** Appearance only. Passwords and sealed media never enter these preferences. */
final class ThemeConfig {
    int top=0xff080e1a, middle=0xff101d32, bottom=0xff1d324b;
    int tint=0xff21344f, accent=0xffe4b863, button=0xffe4b863;
    int text=0xfff2f6ff, secondary=0xffa3b3ca;
    int buttonText=0xff101827, field=0xff21344f, borderColor=0xfff2f6ff;
    int opacity=64, border=18, radius=22, font=14, blur=12, dim=35;
    String background="gradient", wallpaper="";

    static ThemeConfig preset(int n) {
        ThemeConfig t=new ThemeConfig();
        if(n==1) { t.top=0xff172438; t.middle=0xff263d57; t.bottom=0xff486481;
            t.tint=0xff385676; t.accent=0xffa9d9ed; t.button=t.accent; }
        if(n==2) { t.top=0xff21121e; t.middle=0xff3a2236; t.bottom=0xff62415b;
            t.tint=0xff56354c; t.accent=0xffefb6c4; t.button=t.accent; }
        return t;
    }
    JSONObject json() {
        JSONObject j=new JSONObject();
        try {
            j.put("top",top).put("middle",middle).put("bottom",bottom).put("tint",tint)
             .put("accent",accent).put("button",button).put("text",text).put("secondary",secondary)
             .put("buttonText",buttonText).put("field",field).put("borderColor",borderColor)
             .put("opacity",opacity).put("border",border).put("radius",radius).put("font",font)
             .put("blur",blur).put("dim",dim).put("background",background).put("wallpaper",wallpaper);
        } catch(Exception ignored) { }
        return j;
    }
    static ThemeConfig parse(String s) {
        ThemeConfig t=new ThemeConfig();
        try {
            JSONObject j=new JSONObject(s);
            t.top=j.optInt("top",t.top); t.middle=j.optInt("middle",t.middle); t.bottom=j.optInt("bottom",t.bottom);
            t.tint=j.optInt("tint",t.tint); t.accent=j.optInt("accent",t.accent); t.button=j.optInt("button",t.button);
            t.text=j.optInt("text",t.text); t.secondary=j.optInt("secondary",t.secondary);
            t.buttonText=j.optInt("buttonText",t.buttonText);t.field=j.optInt("field",t.field);t.borderColor=j.optInt("borderColor",t.borderColor);
            t.opacity=clamp(j.optInt("opacity",t.opacity),5,95); t.border=clamp(j.optInt("border",t.border),0,100);
            t.radius=clamp(j.optInt("radius",t.radius),0,36); t.font=clamp(j.optInt("font",t.font),12,20);
            t.blur=clamp(j.optInt("blur",t.blur),0,30); t.dim=clamp(j.optInt("dim",t.dim),0,90);
            t.background=j.optString("background",t.background); t.wallpaper=j.optString("wallpaper","");
        } catch(Exception ignored) { }
        return t;
    }
    static int clamp(int v,int a,int b) { return Math.max(a,Math.min(v,b)); }
    ThemeConfig copy() { return parse(json().toString()); }
    static ThemeConfig load(Context c) { return parse(c.getSharedPreferences("imgseal_appearance",0).getString("theme","{}")); }
    void save(Context c) { c.getSharedPreferences("imgseal_appearance",0).edit().putString("theme",json().toString()).apply(); }
    static int alpha(int c,int percent) { return (c & 0x00ffffff) | ((percent*255/100)<<24); }
    static String hex(int c) { return String.format("#%06X",c & 0xffffff); }
    static int ink(int c) { return (Color.red(c)*299+Color.green(c)*587+Color.blue(c)*114)>150000 ? 0xff101827 : 0xfff2f6ff; }
}
