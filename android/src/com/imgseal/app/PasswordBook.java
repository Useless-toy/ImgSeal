package com.imgseal.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.text.InputType;
import android.view.ViewGroup;
import android.widget.*;

/** Shared password controls. PwStore remains the single unchanged storage format. */
final class PasswordBook {
    interface Accepted { void run(String password); }
    private final Activity activity;
    private final GlassDialogs dialogs;
    PasswordBook(Activity a,GlassDialogs d){activity=a;dialogs=d;}
    LinearLayout bar(final EditText input){
        LinearLayout bar=new LinearLayout(activity);
        String[] labels={"已存密码","保存密码","管理"};
        for(int i=0;i<labels.length;i++){
            final int action=i;Button b=new Button(activity);b.setText(labels[i]);
            b.setOnClickListener(v->{if(action==0)pick(input);else if(action==1)save(input);else manage();});
            bar.addView(b,new LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1f));
        }
        return bar;
    }
    private LinearLayout column(){LinearLayout p=new LinearLayout(activity);p.setOrientation(LinearLayout.VERTICAL);int n=ThemeSkin.dp(p,18);p.setPadding(n,n/2,n,n);return p;}
    void prompt(String title,String hint,Accepted accepted){
        EditText input=new EditText(activity);input.setHint(hint);input.setSingleLine(true);
        input.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
        LinearLayout content=column();content.addView(input);content.addView(bar(input));
        AlertDialog d=dialogs.builder().setTitle(title).setView(content).setPositiveButton("开始",null).setNegativeButton("取消",null).show();
        d.getButton(-1).setOnClickListener(v->{String pw=input.getText().toString();if(pw.isEmpty()){input.setError("请输入密码");input.requestFocus();return;}d.dismiss();accepted.run(pw);});
    }
    private void info(String title,String message){dialogs.builder().setTitle(title).setMessage(message).setPositiveButton("好",null).show();}
    private void pick(EditText input){
        final String[] names=PwStore.names(activity);
        if(names.length==0){info("密码簿为空","先输入密码，再点「保存密码」。所有图片、视频与批量页面共用此密码簿。");return;}
        dialogs.builder().setTitle("选择已存密码").setItems(names,(d,w)->{String pw=PwStore.get(activity,names[w]);if(pw!=null){input.setText(pw);input.setError(null);}}).setNegativeButton("取消",null).show();
    }
    private void save(final EditText input){
        final String password=input.getText().toString();
        if(password.isEmpty()){input.setError("先输入要保存的密码");input.requestFocus();return;}
        final EditText name=new EditText(activity);name.setHint("密码名称（最多 24 字）");name.setSingleLine(true);
        name.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(24)});
        LinearLayout content=column();TextView note=new TextView(activity);note.setText("命名后，可在任何加密或解密页面选用。");content.addView(note);content.addView(name);
        final AlertDialog editor=dialogs.builder().setTitle("保存密码").setView(content).setPositiveButton("保存",null).setNegativeButton("取消",null).show();
        editor.getButton(-1).setOnClickListener(v->{
            final String label=name.getText().toString().trim();
            if(label.isEmpty()){name.setError("请输入密码名称");name.requestFocus();return;}
            if(PwStore.get(activity,label)!=null){
                dialogs.builder().setTitle("替换同名密码？").setMessage("「"+label+"」已存在。替换后，所有页面会使用新保存的密码。")
                    .setPositiveButton("替换",(d,w)->persist(label,password,editor)).setNegativeButton("取消",null).show();
            }else persist(label,password,editor);
        });
    }
    private void persist(String name,String password,AlertDialog editor){
        try{PwStore.save(activity,name,password);editor.dismiss();Toast.makeText(activity,"已保存「"+name+"」",Toast.LENGTH_SHORT).show();}
        catch(Exception e){info("保存失败",String.valueOf(e.getMessage()));}
    }
    private void manage(){
        final String[] names=PwStore.names(activity);
        if(names.length==0){info("密码簿为空","尚未保存密码。");return;}
        dialogs.builder().setTitle("管理密码 · 选择要删除的条目").setItems(names,(d,w)->{
            final String name=names[w];
            dialogs.builder().setTitle("删除已存密码？").setMessage("从所有页面的密码簿中删除「"+name+"」？已填写的密码与已封存文件不受影响。")
                .setPositiveButton("删除",(confirm,which)->{PwStore.delete(activity,name);Toast.makeText(activity,"已删除「"+name+"」",Toast.LENGTH_SHORT).show();})
                .setNegativeButton("取消",null).show();
        }).setNegativeButton("关闭",null).show();
    }
}
