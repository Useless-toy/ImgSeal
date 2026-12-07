package com.imgseal.app;

import android.graphics.*;
import android.graphics.drawable.Drawable;
import java.io.File;

/** Bounded wallpaper decoding and a separable box blur, compatible with API 29. */
final class ThemeBackdrop extends Drawable {
    private ThemeConfig theme;
    private Bitmap source, blurred;
    private String path="";
    private int lastBlur=-1;
    private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
    ThemeBackdrop(ThemeConfig t) { update(t); }
    void update(ThemeConfig t) {
        theme=t.copy();
        if(!path.equals(t.wallpaper)) {
            path=t.wallpaper; source=null; blurred=null; lastBlur=-1;
            if(new File(path).isFile()) {
                BitmapFactory.Options o=new BitmapFactory.Options(); o.inJustDecodeBounds=true;
                BitmapFactory.decodeFile(path,o); o.inJustDecodeBounds=false; o.inSampleSize=1;
                while(Math.max(o.outWidth,o.outHeight)/o.inSampleSize>1200) o.inSampleSize*=2;
                source=BitmapFactory.decodeFile(path,o);
            }
        }
        if(source!=null && lastBlur!=t.blur) {
            lastBlur=t.blur;
            if(t.blur==0) blurred=source;
            else {
                float scale=Math.min(1f,360f/Math.max(source.getWidth(),source.getHeight()));
                Bitmap small=Bitmap.createScaledBitmap(source,Math.max(1,(int)(source.getWidth()*scale)),Math.max(1,(int)(source.getHeight()*scale)),true);
                int w=small.getWidth(),h=small.getHeight(); int[] a=new int[w*h],b=new int[w*h];
                small.getPixels(a,0,w,0,0,w,h);
                int r=Math.max(1,t.blur/2);
                for(int pass=0;pass<2;pass++) {
                    for(int y=0;y<h;y++) for(int x=0;x<w;x++) {
                        int rr=0,gg=0,bb=0,n=0;
                        for(int k=-r;k<=r;k++) {
                            int xx=pass==0?Math.max(0,Math.min(w-1,x+k)):x;
                            int yy=pass==1?Math.max(0,Math.min(h-1,y+k)):y;
                            int c=a[yy*w+xx]; rr+=Color.red(c); gg+=Color.green(c); bb+=Color.blue(c); n++;
                        }
                        b[y*w+x]=Color.rgb(rr/n,gg/n,bb/n);
                    }
                    int[] swap=a;a=b;b=swap;
                }
                blurred=Bitmap.createBitmap(a,w,h,Bitmap.Config.ARGB_8888);
            }
        }
        invalidateSelf();
    }
    @Override public void draw(Canvas c) {
        Rect r=getBounds();
        paint.setShader(new LinearGradient(0,0,r.width(),r.height(),new int[]{theme.top,theme.middle,theme.bottom},null,Shader.TileMode.CLAMP));
        if("solid".equals(theme.background)) { paint.setShader(null);paint.setColor(theme.top); }
        c.drawRect(r,paint); paint.setShader(null);
        if("wallpaper".equals(theme.background) && blurred!=null) {
            float s=Math.max((float)r.width()/blurred.getWidth(),(float)r.height()/blurred.getHeight());
            float w=blurred.getWidth()*s,h=blurred.getHeight()*s;
            c.drawBitmap(blurred,null,new RectF((r.width()-w)/2,(r.height()-h)/2,(r.width()+w)/2,(r.height()+h)/2),paint);
            c.drawColor(ThemeConfig.alpha(Color.BLACK,theme.dim));
        } else {
            paint.setShader(new RadialGradient(r.width()*.88f,r.height()*.12f,Math.max(1,r.width()*.8f),ThemeConfig.alpha(theme.accent,12),Color.TRANSPARENT,Shader.TileMode.CLAMP));
            c.drawRect(r,paint);paint.setShader(null);
        }
    }
    public void setAlpha(int a) { }
    public void setColorFilter(ColorFilter f) { }
    public int getOpacity() { return PixelFormat.OPAQUE; }
}
