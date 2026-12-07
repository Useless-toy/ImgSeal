package com.imgseal.app;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * 手机端的密码簿：SharedPreferences 里存 [{"name":..,"password":..}]。
 * 只在应用私有目录，其它应用读不到；没有做二次加密（手机锁屏是第一道）。
 */
final class PwStore {

    private static final String FILE = "imgseal_pw";
    private static final String KEY = "list";

    private PwStore() {}

    private static SharedPreferences sp(Context c) {
        return c.getSharedPreferences(FILE, Context.MODE_PRIVATE);
    }

    static String[] names(Context c) {
        try {
            JSONArray arr = new JSONArray(sp(c).getString(KEY, "[]"));
            String[] out = new String[arr.length()];
            for (int i = 0; i < arr.length(); i++) {
                out[i] = arr.getJSONObject(i).optString("name", "");
            }
            return out;
        } catch (Exception e) {
            return new String[0];
        }
    }

    static String get(Context c, String name) {
        if (name == null || name.isEmpty()) return null;
        try {
            JSONArray arr = new JSONArray(sp(c).getString(KEY, "[]"));
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.getJSONObject(i);
                if (name.equals(o.optString("name"))) return o.optString("password", null);
            }
        } catch (Exception ignored) {}
        return null;
    }

    static void save(Context c, String name, String password) throws Exception {
        JSONArray old = new JSONArray(sp(c).getString(KEY, "[]"));
        JSONArray out = new JSONArray();
        boolean replaced = false;
        for (int i = 0; i < old.length(); i++) {
            JSONObject o = old.getJSONObject(i);
            if (name.equals(o.optString("name"))) {
                o.put("password", password);
                replaced = true;
            }
            out.put(o);
        }
        if (!replaced) {
            out.put(new JSONObject().put("name", name).put("password", password));
        }
        sp(c).edit().putString(KEY, out.toString()).apply();
    }

    static void delete(Context c, String name) {
        try {
            JSONArray old = new JSONArray(sp(c).getString(KEY, "[]"));
            JSONArray out = new JSONArray();
            for (int i = 0; i < old.length(); i++) {
                JSONObject o = old.getJSONObject(i);
                if (!name.equals(o.optString("name"))) out.put(o);
            }
            sp(c).edit().putString(KEY, out.toString()).apply();
        } catch (Exception ignored) {}
    }
}
