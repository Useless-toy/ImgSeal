package com.imgseal.app;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Rect;
import android.graphics.RectF;
import android.view.MotionEvent;
import android.view.View;

import java.util.ArrayList;
import java.util.List;

/**
 * 显示一张图，手指拖动画矩形框。
 * 框的坐标始终存在「原图像素空间」，与视图缩放无关。
 * 轻点（不拖动）落在某个框上，就把它删掉。
 */
class RegionView extends View {

    private static final float DRAG_SLOP = 10f;

    private Bitmap bmp;
    private final List<Rect> boxes = new ArrayList<>();

    private final Paint pFrame = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pFill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pHint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pImg = new Paint(Paint.FILTER_BITMAP_FLAG);

    private final RectF dst = new RectF();
    private float scale = 1f;

    private float downX, downY;
    private Rect drawing;

    RegionView(Context c) {
        super(c);
        pFrame.setStyle(Paint.Style.STROKE);
        pFrame.setStrokeWidth(4f);
        pFrame.setColor(0xFFFF3B60);

        pFill.setStyle(Paint.Style.FILL);
        pFill.setColor(0x3DFF3B60);

        pHint.setColor(0xFF8A8A8A);
        pHint.setTextSize(36f);
        pHint.setTextAlign(Paint.Align.CENTER);
    }

    void setTheme(int accent,int secondary,int font) {
        pFrame.setColor(accent);pFill.setColor(ThemeConfig.alpha(accent,20));pHint.setColor(secondary);
        pHint.setTextSize(font*getResources().getDisplayMetrics().scaledDensity);
        invalidate();
    }

    void setBitmap(Bitmap b) {
        bmp = b;
        boxes.clear();
        drawing = null;
        layoutImage();
        invalidate();
    }

    Bitmap bitmap() { return bmp; }

    List<Rect> boxes() { return boxes; }

    void clearBoxes() {
        boxes.clear();
        drawing = null;
        invalidate();
    }

    /** 换图后把这张图自己那组框装回去（批量加密逐张切换时用）。 */
    void restoreBoxes(List<Rect> list) {
        boxes.clear();
        if (list != null) boxes.addAll(list);
        drawing = null;
        invalidate();
    }

    /* ---------- 布局 ---------- */

    private void layoutImage() {
        if (bmp == null || getWidth() == 0 || getHeight() == 0) return;
        float sx = (float) getWidth() / bmp.getWidth();
        float sy = (float) getHeight() / bmp.getHeight();
        scale = Math.min(sx, sy);
        float w = bmp.getWidth() * scale;
        float h = bmp.getHeight() * scale;
        float l = (getWidth() - w) / 2f;
        float t = (getHeight() - h) / 2f;
        dst.set(l, t, l + w, t + h);
    }

    @Override
    protected void onSizeChanged(int w, int h, int ow, int oh) {
        super.onSizeChanged(w, h, ow, oh);
        layoutImage();
    }

    /* ---------- 绘制 ---------- */

    @Override
    protected void onDraw(Canvas c) {
        if (bmp == null) {
            float cx=getWidth()/2f,cy=getHeight()/2f;
            float line=pHint.getFontSpacing()*1.3f;
            c.drawText("＋",cx,cy-line,pHint);
            c.drawText("选择图片，开始保护隐私",cx,cy+12,pHint);
            c.drawText("拖动画框 · 轻点选框可移除",cx,cy+line+12,pHint);
            return;
        }
        c.drawBitmap(bmp, null, dst, pImg);

        for (Rect r : boxes) drawBox(c, r);
        if (drawing != null) drawBox(c, drawing);
    }

    private void drawBox(Canvas c, Rect r) {
        RectF f = toView(r);
        c.drawRect(f, pFill);
        c.drawRect(f, pFrame);
    }

    private RectF toView(Rect r) {
        return new RectF(
                dst.left + r.left * scale,
                dst.top + r.top * scale,
                dst.left + r.right * scale,
                dst.top + r.bottom * scale);
    }

    private int imgX(float v) {
        return Math.round((v - dst.left) / scale);
    }

    private int imgY(float v) {
        return Math.round((v - dst.top) / scale);
    }

    /* ---------- 触摸 ---------- */

    @Override
    public boolean onTouchEvent(MotionEvent e) {
        if (bmp == null) return false;

        switch (e.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                downX = e.getX();
                downY = e.getY();
                drawing = null;
                return true;

            case MotionEvent.ACTION_MOVE:
                if (Math.abs(e.getX() - downX) > DRAG_SLOP
                        || Math.abs(e.getY() - downY) > DRAG_SLOP) {
                    drawing = makeRect(downX, downY, e.getX(), e.getY());
                    invalidate();
                }
                return true;

            case MotionEvent.ACTION_UP:
                if (drawing != null && drawing.width() > 4 && drawing.height() > 4) {
                    boxes.add(drawing);
                } else {
                    removeAt(e.getX(), e.getY());
                }
                drawing = null;
                invalidate();
                return true;

            case MotionEvent.ACTION_CANCEL:
                drawing = null;
                invalidate();
                return true;
        }
        return super.onTouchEvent(e);
    }

    private Rect makeRect(float x1, float y1, float x2, float y2) {
        int W = bmp.getWidth(), H = bmp.getHeight();
        int l = clamp(imgX(Math.min(x1, x2)), 0, W);
        int r = clamp(imgX(Math.max(x1, x2)), 0, W);
        int t = clamp(imgY(Math.min(y1, y2)), 0, H);
        int b = clamp(imgY(Math.max(y1, y2)), 0, H);
        return new Rect(l, t, r, b);
    }

    /** 轻点删除命中的框（从后往前，先删最上层）。 */
    private void removeAt(float vx, float vy) {
        for (int i = boxes.size() - 1; i >= 0; i--) {
            RectF f = toView(boxes.get(i));
            if (f.contains(vx, vy)) {
                boxes.remove(i);
                return;
            }
        }
    }

    private static int clamp(int v, int lo, int hi) {
        return v < lo ? lo : (v > hi ? hi : v);
    }
}
