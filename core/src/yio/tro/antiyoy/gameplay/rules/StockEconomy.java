package yio.tro.antiyoy.gameplay.rules;

/** Exact per-turn resource balance. Shares of national reserves are used locally,
 * and remaining reserves are returned to the nation after all provinces settle. */
public final class StockEconomy {
    private StockEconomy() {}
    public static final class Flow {
        public final int stock, imported, exported, discarded;
        Flow(int stock, int imported, int exported, int discarded) {
            this.stock = stock; this.imported = imported; this.exported = exported; this.discarded = discarded;
        }
    }
    public static final class Settlement {
        public final Flow food, materials;
        public final int market;
        Settlement(Flow food, Flow materials, int market) {
            this.food = food; this.materials = materials; this.market = market;
        }
    }
    public static Flow flow(int stock, int balance, int target, int capacity, int saleLimit) {
        long total = (long)Math.max(0, stock) + balance;
        if (total < 0) return new Flow(0, (int)Math.min(Integer.MAX_VALUE, -total), 0, 0);
        // Never sell older reserves just to refill the treasury; sell current surplus above target.
        int sold = (int)Math.min(Math.min(Math.max(0, balance), Math.max(0, saleLimit)), Math.max(0, total - Math.max(0,target)));
        long remaining = total - sold;
        int saved = (int)Math.min(Math.max(0, capacity), remaining);
        return new Flow(saved, 0, sold, (int)Math.min(Integer.MAX_VALUE, remaining - saved));
    }
    public static Settlement settle(int lands, int food, int materials, int foodBalance, int materialBalance, int policy) {
        lands = Math.max(0, lands);
        Flow f = flow(food, foodBalance, (lands+1)/2, lands*2, lands/5);
        Flow m = flow(materials, materialBalance, (lands+2)/3, lands, lands/6);
        long revenue = (long)FiscalPolicy.marketRevenue(f.exported + m.exported, policy) - 2L*f.imported - m.imported;
        return new Settlement(f, m, (int)Math.max(Integer.MIN_VALUE, Math.min(Integer.MAX_VALUE, revenue)));
    }
}
