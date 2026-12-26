package yio.tro.antiyoy.gameplay.rules;

/** Per-turn resource flows; deficits buy imports, limited surpluses can be sold.
 * This is not a stockpile simulation. All values are derived from the board. */
public final class ResourceEconomy {
    private ResourceEconomy() {}

    public static final class Budget {
        public final int population, foodProduced, foodNeeded, materialProduced, materialNeeded;
        public final int foodBalance, materialBalance, market, trade, supply, tax;
        private Budget(int population, int foodProduced, int foodNeeded, int materialProduced,
                       int materialNeeded, int market, int trade, int supply, int tax) {
            this.population = population;
            this.foodProduced = foodProduced;
            this.foodNeeded = foodNeeded;
            this.materialProduced = materialProduced;
            this.materialNeeded = materialNeeded;
            foodBalance = foodProduced - foodNeeded;
            materialBalance = materialProduced - materialNeeded;
            this.market = market;
            this.trade = trade;
            this.supply = supply;
            this.tax = tax;
        }
        public int net() { return market + trade + tax - supply; }
        public Budget withMarket(int newMarket) {
            return new Budget(population, foodProduced, foodNeeded, materialProduced, materialNeeded,
                    newMarket, trade, supply, tax);
        }
        /** Reprice a balanced raw budget without repeating board or route scans. */
        public Budget withFiscalPolicy(int lands, int policy) {
            return new Budget(population, foodProduced, foodNeeded, materialProduced, materialNeeded,
                    ResourceEconomy.market(lands, foodBalance, materialBalance, policy),
                    FiscalPolicy.marketRevenue(trade, policy), supply, FiscalPolicy.taxAdjustment(population, policy));
        }
    }

    public static final Budget EMPTY = new Budget(0, 0, 0, 0, 0, 0, 0, 0, 0);

    /** Axial coordinates matching Antiyoy's six adjacent directions. */
    public static int hexDistance(int i, int j, int otherI, int otherJ) {
        int a = i - otherI, b = j - otherJ;
        return (Math.abs(a) + Math.abs(b) + Math.abs(a + b)) / 2;
    }

    public static int supplyCost(int strength, int distance, boolean localFarm) {
        // First four hexes are free. Beyond that expenses rise every four hexes.
        int bands = Math.min(3, (Math.max(0, distance - 4) + 3) / 4);
        int cost = Math.max(0, strength) * bands;
        return localFarm ? cost / 2 : cost;
    }

    public static int market(int lands, int foodBalance, int materialBalance, int policy) {
        int sales = Math.min(Math.max(0, foodBalance), Math.max(0, lands / 5))
                + Math.min(Math.max(0, materialBalance), Math.max(0, lands / 6));
        int imports = 2 * Math.max(0, -foodBalance) + Math.max(0, -materialBalance);
        return FiscalPolicy.marketRevenue(sales, policy) - imports;
    }

    public static Budget calculate(int lands, int farms, int forests, int towers, int strongTowers,
                                   int armyStrength, int tradeEdges, int supply, int policy) {
        if (lands <= 0) return EMPTY;
        int population = lands + 2 * farms;
        int foodProduced = Math.max(0, lands - forests) + 4 * farms;
        int foodNeeded = (population + 1) / 2 + armyStrength;
        int materialProduced = 2 * forests + farms / 3;
        int materialNeeded = farms / 4 + towers + 2 * strongTowers + (armyStrength + 1) / 2;
        int market = market(lands, foodProduced - foodNeeded, materialProduced - materialNeeded, policy);
        // Friendly borders are weighted twice as heavily as neutral borders by the adapter.
        int trade = FiscalPolicy.marketRevenue(Math.min(lands / 3, Math.max(0, tradeEdges) / 2), policy);
        return new Budget(population, foodProduced, foodNeeded, materialProduced, materialNeeded,
                market, trade, Math.max(0, supply), FiscalPolicy.taxAdjustment(population, policy));
    }

    public static int recruitmentResourceCost(int lands, Budget budget, int strength, int policy) {
        int before = budget.market;
        int after = market(lands, budget.foodBalance - strength,
                budget.materialBalance - (strength + 1) / 2, policy);
        return Math.max(0, before - after);
    }
}
