package yio.tro.antiyoy.gameplay.rules;

/** One trit per faction, balanced is zero for old saves and new games. */
public final class FiscalPolicy {
    public static final int BALANCED = 0, LOW = 1, HIGH = 2;
    public static final int FACTIONS = 17;
    public static final int MAX_CODE = 129140162;
    private FiscalPolicy() {}

    public static int normalize(int code) {
        return code >= 0 && code <= MAX_CODE ? code : 0;
    }

    private static int place(int faction) {
        int value = 1;
        for (int i = 0; i < faction; i++) value *= 3;
        return value;
    }

    public static int get(int code, int faction) {
        if (faction < 0 || faction >= FACTIONS) return BALANCED;
        return (normalize(code) / place(faction)) % 3;
    }

    public static int set(int code, int faction, int policy) {
        code = normalize(code);
        if (faction < 0 || faction >= FACTIONS || policy < 0 || policy > 2) return code;
        return code + (policy - get(code, faction)) * place(faction);
    }

    public static int parse(String value) {
        try { return Integer.parseInt(value); } catch (NumberFormatException ignored) { return 0; }
    }

    public static int taxAdjustment(int population, int policy) {
        if (policy == LOW) return -Math.max(0, population) / 6;
        if (policy == HIGH) return Math.max(0, population) / 4;
        return 0;
    }

    public static int marketRevenue(int base, int policy) {
        if (policy == LOW) return base + base / 2;
        if (policy == HIGH) return base / 2;
        return base;
    }
}
