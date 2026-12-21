package com.example.evolve.ui;

import android.content.res.Resources;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.widget.ImageView;

import com.example.evolve.R;

/** 与内置图集的行列一一对应。服务端只保存稳定的 ID，未知 ID 显示第一款。 */
final class PixelAvatars {
    static final int COLUMNS = 3;
    private static final String[] IDS = {"tabby", "panda", "rabbit", "shiba", "wolf", "frog",
            "red_panda", "black_cat", "bear"};
    private static final String[] NAMES = {"橘猫", "熊猫", "白兔", "柴犬", "灰狼", "青蛙", "小熊猫", "黑猫", "棕熊"};
    private final Bitmap[] tiles = new Bitmap[IDS.length];

    static int count() { return IDS.length; }
    static String id(int i) { return IDS[i]; }
    static String name(int i) { return NAMES[i]; }

    static int index(String value) {
        for (int i = 0; i < IDS.length; i++) {
            if (IDS[i].equals(value)) return i;
        }
        return 0;
    }

    void bind(ImageView image, int index) {
        if (tiles[index] == null) {
            Resources res = image.getResources();
            Bitmap atlas = BitmapFactory.decodeResource(res, R.drawable.pixel_avatars);
            int side = atlas.getWidth() / COLUMNS;
            for (int i = 0; i < IDS.length; i++) {
                tiles[i] = Bitmap.createBitmap(atlas, i % COLUMNS * side, i / COLUMNS * side, side, side);
            }
        }
        image.setImageBitmap(tiles[index]);
    }
}
