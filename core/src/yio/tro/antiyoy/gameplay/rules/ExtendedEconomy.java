package yio.tro.antiyoy.gameplay.rules;

/** Integer-only rules, independent of graphics and RNG. */
public final class ExtendedEconomy {
    private ExtendedEconomy() {}

    public static int administration(int lands) {
        return Math.max(0, lands - 12) / 8 + Math.max(0, lands - 60) / 6;
    }

    public static int commerce(int lands, int farmConnections) {
        return Math.max(0, Math.min(lands / 4, farmConnections));
    }

    public static long forecast(int treasury, int netPerTurn, int purchase, int turns) {
        return (long) treasury - purchase + (long) netPerTurn * Math.max(0, turns);
    }

    public static boolean canFinance(int treasury, int net, int purchase, int extraUpkeep, int turns, int reserve) {
        if (purchase < 0 || treasury < purchase) return false;
        long remaining = (long) treasury - purchase;
        long finalBalance = remaining + ((long) net - extraUpkeep) * Math.max(0, turns);
        return Math.min(remaining, finalBalance) >= Math.max(0, reserve);
    }
}
