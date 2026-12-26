package yio.tro.antiyoy.gameplay;

import yio.tro.antiyoy.stuff.LanguagesManager;

public class LevelSize {

    public static final int SMALL = 1;
    public static final int MEDIUM = 2;
    public static final int BIG = 4;
    public static final int HUGE = 9;
    public static final int GRAND = 16;
    public static final int VAST = 36;
    public static final int WORLD = 64;
    public static final int SIZE_COUNT = 7;

    public static int fromIndex(int index) {
        switch (index) {
            case 1: return MEDIUM;
            case 2: return BIG;
            case 3: return HUGE;
            case 4: return GRAND;
            case 5: return VAST;
            case 6: return WORLD;
            default: return SMALL;
        }
    }

    public static int columns(int size) {
        if (size == MEDIUM) return 2;
        if (size == BIG) return 2;
        if (size == HUGE) return 3;
        if (size == GRAND) return 4;
        if (size == VAST) return 6;
        if (size == WORLD) return 8;
        return 1;
    }

    public static int rows(int size) {
        return size == MEDIUM ? 1 : columns(size);
    }

    public static boolean isExtended(int size) {
        return size == GRAND || size == VAST || size == WORLD;
    }


    public static String convertToString(int index) {
        switch (index) {
            default:
            case 0:
                return LanguagesManager.getInstance().getString("small");
            case 1:
                return LanguagesManager.getInstance().getString("medium");
            case 2:
                return LanguagesManager.getInstance().getString("big");
            case 3:
                return LanguagesManager.getInstance().getString("huge");
            case 4: return yio.tro.antiyoy.stuff.ModLabels.get("Grand", "Сверхбольшая") + " (4×4)";
            case 5: return yio.tro.antiyoy.stuff.ModLabels.get("Vast", "Обширная") + " (6×6)";
            case 6: return yio.tro.antiyoy.stuff.ModLabels.get("World", "Мировая") + " (8×8)";
        }
    }
}
