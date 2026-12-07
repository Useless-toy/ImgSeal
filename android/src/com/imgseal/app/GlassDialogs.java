package com.imgseal.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ArrayAdapter;
import android.widget.TextView;
import java.util.ArrayList;
import java.util.List;

/** Central skin for every app-owned modal; system file/player UIs remain native. */
final class GlassDialogs {
    private final Activity activity;
    private ThemeConfig theme;
    private final List<AlertDialog> open=new ArrayList<AlertDialog>();
    GlassDialogs(Activity a,ThemeConfig t){activity=a;theme=t;}
    void apply(ThemeConfig t){theme=t;for(AlertDialog d:new ArrayList<AlertDialog>(open))skin(d);}
    Builder builder(){return new Builder();}
    private void skin(AlertDialog d){
        if(d.getWindow()==null)return;
        View decor=d.getWindow().getDecorView();
        d.getWindow().setBackgroundDrawable(ThemeSkin.shape(decor,theme,theme.top));
        ThemeSkin.style(decor,theme);
        TextView message=(TextView)d.findViewById(android.R.id.message);
        if(message!=null)message.setTextColor(theme.text);
        for(int id:new int[]{-1,-2,-3})if(d.getButton(id)!=null){
            ThemeSkin.dialogButton(d.getButton(id),theme,id==-1);
        }
        if(d.getListView()!=null){d.getListView().setBackgroundColor(android.graphics.Color.TRANSPARENT);d.getListView().setDividerHeight(0);}
    }
    final class Builder extends AlertDialog.Builder {
        Builder(){super(activity);}
        @Override public Builder setTitle(CharSequence value){
            TextView title=new TextView(activity);title.setText(value);title.setTag("dialogtitle");
            title.setPadding(ThemeSkin.dp(title,22),ThemeSkin.dp(title,20),ThemeSkin.dp(title,22),ThemeSkin.dp(title,12));
            super.setCustomTitle(title);return this;
        }
        @Override public Builder setItems(CharSequence[] items,DialogInterface.OnClickListener listener){
            ArrayAdapter<CharSequence> adapter=new ArrayAdapter<CharSequence>(activity,android.R.layout.simple_list_item_1,items){
                @Override public View getView(int position,View convert,ViewGroup parent){
                    TextView v=(TextView)super.getView(position,convert,parent);ThemeSkin.style(v,theme);
                    v.setTextColor(theme.text);v.setMinHeight(ThemeSkin.dp(v,52));return v;
                }
            };
            super.setAdapter(adapter,listener);return this;
        }
        @Override public AlertDialog show(){
            AlertDialog d=super.create();
            d.setOnDismissListener(which->open.remove(d));
            open.add(d);d.show();skin(d);return d;
        }
    }
}
