package org.telegram.ui;

import android.content.Context;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;
import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.MelgramConfig;
import org.telegram.ui.ActionBar.Theme;
import org.telegram.ui.Components.UItem;
import org.telegram.ui.Components.UniversalAdapter;
import org.telegram.ui.Components.UniversalFragment;
import java.util.ArrayList;

/** Telegram-native settings rows with a live, theme-aware message preview. */
public final class MelgramAppearanceFragment extends UniversalFragment {
    private static final int DIM = 1, MARK = 2, REPLIES = 3;
    private static final int[] COLORS = {0, 0xffff3030, 0xffe53935, 0xffd81b60,
        0xffba24ce, 0xff8e44ec, 0xff5945e7, 0xff2667e8};
    private static final String[] NAMES = {"Цвет темы", "Красный", "Алый", "Розовый",
        "Пурпурный", "Фиолетовый", "Индиго", "Синий"};
    private LinearLayout preview, deleted, palette;
    private TextView stamp, quote;
    private Context context;

    @Override public View createView(Context context) {
        this.context = context;
        createPreview();
        createPalette();
        return super.createView(context);
    }

    @Override protected CharSequence getTitle() { return "Кастомизация"; }

    @Override protected void fillItems(ArrayList<UItem> items, UniversalAdapter adapter) {
        items.add(UItem.asHeader("Персонализация"));
        items.add(UItem.asCustom(preview, 190));
        items.add(UItem.asCheck(REPLIES, "Отключить цветные ответы").setChecked(MelgramConfig.get(MelgramConfig.NO_COLORED_REPLIES)).setEnabled(MelgramConfig.isAvailable("plain_replies")));
        items.add(UItem.asCheck(DIM, "Полупрозрачные удалёнки").setChecked(MelgramConfig.get(MelgramConfig.HISTORY_DIM_DELETED)));
        items.add(UItem.asCheck(MARK, "Метка удалёнок").setChecked(MelgramConfig.get(MelgramConfig.HISTORY_DELETE_MARK)));
        items.add(UItem.asCustom(palette, 58));
        items.add(UItem.asShadow("Цвет и прозрачность применяются к сохранённым сообщениям. Для отображения включи историю и показ удалений в чате."));
    }

    @Override protected void onClick(UItem item, View view, int position, float x, float y) {
        String key = item.id == DIM ? MelgramConfig.HISTORY_DIM_DELETED : item.id == MARK ? MelgramConfig.HISTORY_DELETE_MARK : item.id == REPLIES && MelgramConfig.isAvailable("plain_replies") ? MelgramConfig.NO_COLORED_REPLIES : null;
        if (key == null) return;
        MelgramConfig.set(key, !MelgramConfig.get(key));
        updatePreview();
        listView.adapter.update(true);
    }

    @Override protected boolean onLongClick(UItem item, View view, int position, float x, float y) { return false; }

    private int dp(float v) { return AndroidUtilities.dp(v); }
    private GradientDrawable shape(int color, int radius) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(dp(radius));
        return d;
    }
    private TextView text(String value, int size, int color) {
        TextView t = new TextView(context);
        t.setText(value);
        t.setTextSize(size);
        t.setTextColor(color);
        t.setIncludeFontPadding(false);
        return t;
    }
    private LinearLayout bubble(int color) {
        LinearLayout l = new LinearLayout(context);
        l.setOrientation(LinearLayout.VERTICAL);
        l.setPadding(dp(12), dp(8), dp(12), dp(8));
        l.setBackground(shape(color, 15));
        return l;
    }
    private void createPreview() {
        preview = new LinearLayout(context);
        preview.setOrientation(LinearLayout.VERTICAL);
        preview.setGravity(Gravity.CENTER_VERTICAL);
        preview.setPadding(dp(12), dp(8), dp(12), dp(8));
        preview.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundGray));
        int in = Theme.getColor(Theme.key_chat_messageTextIn);
        int out = Theme.getColor(Theme.key_chat_messageTextOut);
        LinearLayout sent = bubble(Theme.getColor(Theme.key_chat_outBubble));
        sent.addView(text("Почему Melgram лучше?", 15, out));
        TextView sentTime = text("10:19  ✓✓", 11, Theme.getColor(Theme.key_chat_outTimeText));
        sentTime.setGravity(Gravity.END);
        sent.addView(sentTime);
        LinearLayout.LayoutParams right = new LinearLayout.LayoutParams(-2,-2);
        right.gravity = Gravity.END;
        right.bottomMargin = dp(8);
        preview.addView(sent,right);
        deleted = bubble(Theme.getColor(Theme.key_chat_inBubble));
        quote = text("│ Почему Melgram лучше?", 12, Theme.getColor(Theme.key_windowBackgroundWhiteBlueText));
        quote.setPadding(0,0,0,dp(5));
        deleted.addView(quote);
        deleted.addView(text("Потому что можно настроить всё под себя.", 15, in));
        stamp = text("", 12, Theme.getColor(Theme.key_chat_inTimeText));
        stamp.setGravity(Gravity.END);
        deleted.addView(stamp);
        LinearLayout.LayoutParams left = new LinearLayout.LayoutParams(-2,-2);
        left.gravity = Gravity.START;
        preview.addView(deleted,left);
        updatePreview();
    }
    private void createPalette() {
        palette = new LinearLayout(context);
        palette.setGravity(Gravity.CENTER);
        palette.setPadding(dp(10),dp(6),dp(10),dp(6));
        palette.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundWhite));
        updatePalette();
    }
    private void updatePalette() {
        palette.removeAllViews();
        int chosen = MelgramConfig.getInt(MelgramConfig.HISTORY_DELETE_COLOR, 0);
        for (int i=0;i<COLORS.length;i++) {
            final int color = COLORS[i];
            android.widget.FrameLayout slot = new android.widget.FrameLayout(context);
            View dot = new View(context);
            int visible = color == 0 ? Theme.getColor(Theme.key_chat_inTimeText) : color;
            GradientDrawable bg = shape(visible, 50);
            if (chosen == color) bg.setStroke(dp(3), Theme.getColor(Theme.key_windowBackgroundWhiteBlackText));
            dot.setBackground(bg);
            android.widget.FrameLayout.LayoutParams circle = new android.widget.FrameLayout.LayoutParams(dp(32),dp(32),Gravity.CENTER);
            slot.addView(dot,circle);
            slot.setContentDescription(NAMES[i]);
            slot.setSelected(chosen == color);
            slot.setOnClickListener(v -> {
                MelgramConfig.setInt(MelgramConfig.HISTORY_DELETE_COLOR,color);
                updatePalette();
                updatePreview();
            });
            palette.addView(slot,new LinearLayout.LayoutParams(0,-1,1));
        }
    }
    private void updatePreview() {
        deleted.setAlpha(MelgramConfig.deletedBubbleAlpha(true));
        stamp.setText(MelgramTimestampMarks.preview(true, "10:19"));
        quote.setTextColor(Theme.getColor(MelgramConfig.get(MelgramConfig.NO_COLORED_REPLIES) ? Theme.key_chat_inReplyNameText : Theme.key_windowBackgroundWhiteBlueText));
    }
}
