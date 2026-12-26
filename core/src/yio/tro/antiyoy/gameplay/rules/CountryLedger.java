package yio.tro.antiyoy.gameplay.rules;

/** National reserves and bank principal; one independent ledger per faction. */
public final class CountryLedger {
    public static final int MAX = 1000000000;
    private static final int N = FiscalPolicy.FACTIONS;
    private final int[][] values = new int[N][4]; // food, materials, debt, missed interest
    private static boolean valid(int faction) { return faction >= 0 && faction < N; }
    private static int clamp(long amount) { return (int) Math.max(0, Math.min(MAX, amount)); }
    public int food(int f) { return valid(f) ? values[f][0] : 0; }
    public int materials(int f) { return valid(f) ? values[f][1] : 0; }
    public int debt(int f) { return valid(f) ? values[f][2] : 0; }
    public int missed(int f) { return valid(f) ? values[f][3] : 0; }
    public void setStocks(int f, long food, long materials) {
        if (!valid(f)) return;
        values[f][0] = clamp(food);
        values[f][1] = clamp(materials);
    }
    public int creditLimit(int lands) { return lands <= 0 ? 0 : (int)Math.min(5000, Math.max(20, 4L * lands)); }
    public int creditRoom(int f, int lands) {
        return !valid(f) || missed(f) != 0 ? 0 : Math.max(0, creditLimit(lands) - debt(f));
    }
    public int chunk(int lands) { return (int)Math.max(10, Math.min(100, 2L * lands)); }
    public int interest(int f) { return debt(f) == 0 ? 0 : (debt(f) + 19) / 20; }
    public int borrow(int f, int lands, int requested) {
        int amount = Math.max(0, Math.min(requested, creditRoom(f, lands)));
        if (amount > 0) values[f][2] += amount;
        return amount;
    }
    public int repay(int f, int requested) {
        int amount = Math.max(0, Math.min(requested, debt(f)));
        if (amount > 0) {
            values[f][2] -= amount;
            if (values[f][2] == 0) values[f][3] = 0;
        }
        return amount;
    }
    /** Interest is paid once per owned turn. The unpaid balance is capitalized. */
    public void settleInterest(int f, int paid) {
        if (!valid(f)) return;
        int due = interest(f);
        int missing = due - Math.max(0, Math.min(due, paid));
        if (missing > 0) {
            values[f][2] = clamp((long) debt(f) + missing);
            values[f][3] = clamp((long) missed(f) + 1);
        } else values[f][3] = 0;
    }
    /** Exact proportional shares: telescoping integer intervals sum to total. */
    public static int share(int total, int priorLands, int lands, int allLands) {
        if (total <= 0 || allLands <= 0 || priorLands < 0 || lands <= 0 ||
                (long) priorLands + lands > allLands) return 0;
        return (int)((long)total * (priorLands + lands) / allLands - (long) total * priorLands / allLands);
    }
    public void clear() { for (int[] row : values) java.util.Arrays.fill(row, 0); }
    public String encode() {
        StringBuilder builder = new StringBuilder();
        for (int i = 0; i < N; i++) {
            if (i > 0) builder.append('.');
            for (int j = 0; j < 4; j++) {
                if (j > 0) builder.append(':');
                builder.append(values[i][j]);
            }
        }
        return builder.toString();
    }
    /** Reject malformed/oversize payloads atomically; empty means a fresh ledger. */
    public boolean decode(String encoded) {
        clear();
        if (encoded == null || encoded.isEmpty()) return true;
        if (encoded.length() > 900) return false;
        String[] nations = encoded.split("\\.", -1);
        if (nations.length != N && nations.length != 11) return false;
        int[][] parsed = new int[N][4];
        try {
            for (int i = 0; i < nations.length; i++) {
                String[] row = nations[i].split(":", -1);
                if (row.length != 4) return false;
                for (int j = 0; j < 4; j++) {
                    int value = Integer.parseInt(row[j]);
                    if (value < 0 || value > MAX) return false;
                    parsed[i][j] = value;
                }
            }
        } catch (NumberFormatException ex) { return false; }
        for (int i = 0; i < N; i++) System.arraycopy(parsed[i], 0, values[i], 0, 4);
        return true;
    }
}
