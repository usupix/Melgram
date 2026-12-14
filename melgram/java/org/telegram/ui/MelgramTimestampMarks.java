package org.telegram.ui;

import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.text.Layout;
import android.text.Spannable;
import android.text.SpannableString;
import android.text.style.ReplacementSpan;
import org.telegram.messenger.MelgramConfig;

/** Measured inline marks, independent of Telegram's shared timestamp paint. */
public final class MelgramTimestampMarks {
    private static final char DELETE = '\uE100', EDIT = '\uE101';
    private MelgramTimestampMarks() {}

    public static CharSequence decorate(CharSequence value) {
        if (value == null) return null;
        SpannableString result = null;
        for (int i = 0; i < value.length(); i++) {
            char ch = value.charAt(i);
            if (ch != DELETE && ch != EDIT) continue;
            if (result == null) result = new SpannableString(value);
            result.setSpan(new Mark(ch == DELETE), i, i + 1, Spannable.SPAN_EXCLUSIVE_EXCLUSIVE);
        }
        return result == null ? value : result;
    }

    public static int measure(CharSequence value, android.text.TextPaint paint) {
        if (value == null) return 0;
        if (value instanceof android.text.Spanned &&
            ((android.text.Spanned)value).getSpans(0, value.length(), Mark.class).length > 0) {
            return (int)Math.ceil(Layout.getDesiredWidth(value, paint));
        }
        return (int)Math.ceil(paint.measureText(value, 0, value.length()));
    }

    public static CharSequence preview(boolean deleted, String time) {
        return decorate((deleted && MelgramConfig.get(MelgramConfig.HISTORY_DELETE_MARK)
                ? String.valueOf(DELETE) + " " : "") + time);
    }

    private static final class Mark extends ReplacementSpan {
        private final boolean deleted;
        private final Paint icon = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF rect = new RectF();
        Mark(boolean deleted) { this.deleted = deleted; }

        @Override public int getSize(Paint paint, CharSequence text, int start, int end, Paint.FontMetricsInt fm) {
            return Math.max(1, (int)Math.ceil(paint.getTextSize()));
        }

        @Override public void draw(Canvas canvas, CharSequence text, int start, int end, float x,
                                   int top, int y, int bottom, Paint paint) {
            float size = paint.getTextSize();
            int custom = deleted ? MelgramConfig.getInt(MelgramConfig.HISTORY_DELETE_COLOR, 0) : 0;
            icon.setColor(custom == 0 ? paint.getColor() : custom);
            icon.setAlpha(paint.getAlpha());
            icon.setStyle(Paint.Style.FILL);
            canvas.save();
            canvas.translate(x, y + (paint.ascent()+paint.descent()-size)/2f);
            canvas.scale(size/24f, size/24f);
            if (deleted) {
                rect.set(6, 8, 18, 22);
                canvas.drawRoundRect(rect, 2, 2, icon);
                rect.set(3, 5, 21, 7);
                canvas.drawRoundRect(rect, 1, 1, icon);
                rect.set(9, 2, 15, 5);
                canvas.drawRoundRect(rect, 1, 1, icon);
            } else {
                canvas.rotate(45, 12, 12);
                rect.set(9, 3, 15, 17);
                canvas.drawRoundRect(rect, 1, 1, icon);
                android.graphics.Path tip = new android.graphics.Path();
                tip.moveTo(9,18); tip.lineTo(15,18); tip.lineTo(12,23); tip.close();
                canvas.drawPath(tip, icon);
            }
            canvas.restore();
        }
    }
}
