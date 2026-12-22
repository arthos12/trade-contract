package com.bitdge.app;

import android.content.Context;
import android.graphics.Matrix;
import android.graphics.PointF;
import android.view.GestureDetector;
import android.view.MotionEvent;
import android.view.ScaleGestureDetector;
import android.widget.ImageView;

/** 可缩放平移的 ImageView：捏合缩放 + 双击放大/还原 + 拖动（大图查看器用，零依赖）。 */
public class ZoomView extends ImageView {

    private final Matrix matrix = new Matrix();
    private final ScaleGestureDetector scaleGd;
    private final GestureDetector tapGd;
    private float[] last = new float[2];
    private float scale = 1f, minScale = 1f, maxScale = 5f;
    private boolean zoomed = false;
    private float downX, downY;
    private float accX, accY;
    private Runnable onTapClose;
    private Runnable onPageNext, onPagePrev, onSwipeClose;

    public ZoomView(Context ctx) {
        super(ctx);
        setScaleType(ScaleType.MATRIX);
        scaleGd = new ScaleGestureDetector(ctx, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
            @Override
            public boolean onScale(ScaleGestureDetector d) {
                float ns = scale * d.getScaleFactor();
                ns = Math.max(minScale, Math.min(maxScale, ns));
                matrix.postScale(ns / scale, ns / scale, d.getFocusX(), d.getFocusY());
                scale = ns;
                setImageMatrix(matrix);
                return true;
            }
        });
        tapGd = new GestureDetector(ctx, new GestureDetector.SimpleOnGestureListener() {
            @Override
            public boolean onDoubleTap(MotionEvent e) {
                matrix.reset();
                if (zoomed) {
                    scale = minScale;
                    zoomed = false;
                } else {
                    scale = Math.min(maxScale, 2.5f);
                    zoomed = true;
                }
                matrix.postScale(scale, scale, e.getX(), e.getY());
                setImageMatrix(matrix);
                return true;
            }

            @Override
            public boolean onDown(MotionEvent e) {
                return true;
            }
        });
    }

    public void setOnTapClose(Runnable r) {
        onTapClose = r;
    }

    public void setOnPageNext(Runnable r) { onPageNext = r; }
    public void setOnPagePrev(Runnable r) { onPagePrev = r; }
    public void setOnSwipeClose(Runnable r) { onSwipeClose = r; }

    /** 切换图片时复位缩放。 */
    public void reset() {
        matrix.reset();
        scale = minScale;
        zoomed = false;
        setImageMatrix(matrix);
    }

    public boolean isZoomed() { return zoomed; }

    @Override
    public boolean onTouchEvent(MotionEvent ev) {
        scaleGd.onTouchEvent(ev);
        tapGd.onTouchEvent(ev);
        switch (ev.getActionMasked()) {
            case MotionEvent.ACTION_DOWN:
                downX = ev.getX();
                downY = ev.getY();
                accX = 0;
                accY = 0;
                break;
            case MotionEvent.ACTION_UP:
                float dx = ev.getX() - downX, dy = ev.getY() - downY;
                if (!zoomed) {
                    // 翻页：横向滑动（仿推特左右切图）；下滑关闭；小位移 = 单击关闭
                    if (Math.abs(dx) > 110 && Math.abs(dx) > Math.abs(dy) * 1.4) {
                        if (dx < 0 && onPageNext != null) onPageNext.run();
                        else if (dx > 0 && onPagePrev != null) onPagePrev.run();
                    } else if (dy > 160 && Math.abs(dy) > Math.abs(dx) * 1.4 && onSwipeClose != null) {
                        onSwipeClose.run();
                    } else if (Math.abs(dx) < 24 && Math.abs(dy) < 24 && onTapClose != null) {
                        performClick();
                        onTapClose.run();
                    }
                }
                break;
            default:
                break;
        }
        if (ev.getPointerCount() == 1 && ev.getAction() == MotionEvent.ACTION_MOVE && !scaleGd.isInProgress()) {
            if (zoomed) {
                matrix.postTranslate(ev.getX() - last[0], ev.getY() - last[1]);
                setImageMatrix(matrix);
            } else {
                accX += ev.getX() - last[0];
                accY += ev.getY() - last[1];
            }
        }
        last[0] = ev.getX();
        last[1] = ev.getY();
        return true;
    }

    /** 适配缩放基准：图片加载完成后按视图尺寸把 minScale 设为适应全屏。 */
    public void fitBase() {
        if (getDrawable() == null || getWidth() == 0) return;
        float vw = getWidth(), vh = getHeight();
        float dw = getDrawable().getIntrinsicWidth(), dh = getDrawable().getIntrinsicHeight();
        float s = Math.min(vw / dw, vh / dh);
        minScale = s;
        scale = s;
        matrix.reset();
        float tx = (vw - dw * s) / 2f, ty = (vh - dh * s) / 2f;
        matrix.postScale(s, s);
        matrix.postTranslate(tx, ty);
        setImageMatrix(matrix);
    }
}
