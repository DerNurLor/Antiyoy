package yio.tro.antiyoy.ai.master;

import yio.tro.antiyoy.ai.Difficulty;
import yio.tro.antiyoy.gameplay.GameController;
import yio.tro.antiyoy.gameplay.Hex;
import yio.tro.antiyoy.gameplay.Province;
import yio.tro.antiyoy.gameplay.rules.FiscalPolicy;
import yio.tro.antiyoy.gameplay.rules.CountryLedger;
import yio.tro.antiyoy.gameplay.rules.ResourceEconomy;
import yio.tro.antiyoy.gameplay.Obj;
import yio.tro.antiyoy.gameplay.rules.GameRules;

/** Strategic profiles use the original MasterAI legal movement and combat machinery. */
public final class AiStrategic extends AiMaster {
    private final int mode;

    public AiStrategic(GameController controller, int fraction, int mode) {
        super(controller, fraction);
        this.mode = mode;
    }

    @Override
    public void perform() {
        if (GameRules.usesResourceEconomy()) chooseFiscalPolicy();
        if (GameRules.usesNationalEconomy()) manageBankLoan();
        super.perform();
    }

    /** One deliberate credit decision per national turn. Never borrow to refinance overdue interest. */
    private void manageBankLoan() {
        CountryLedger ledger = GameRules.countryLedger;
        Province biggest = null, richest = null;
        long forecast = 0;
        int lands = 0;
        for (Province province : fieldManager.provinces) {
            if (province.getFraction() != fraction) continue;
            lands += province.hexList.size();
            forecast += province.getProfit();
            if (biggest == null || province.hexList.size() > biggest.hexList.size()) biggest=province;
            if (richest == null || province.money > richest.money) richest=province;
        }
        if (biggest == null) return;
        int chunk = ledger.chunk(lands), debt = ledger.debt(fraction);
        if (debt > 0 && richest.money >= chunk*2 && forecast > 0) {
            gameController.changeBankLoan(richest, false, false);
        } else if (debt == 0 && biggest.money < GameRules.PRICE_UNIT && forecast >= Math.max(4,chunk/10) &&
                biggest.hexList.size() >= 5) {
            gameController.changeBankLoan(biggest, true, false);
        }
    }

    private void chooseFiscalPolicy() {
        int best = FiscalPolicy.get(GameRules.fiscalPolicyCode, fraction);
        long bestScore = Long.MIN_VALUE;
        long treasury = 0;
        for (Province province : fieldManager.provinces) {
            if (province.getFraction() == fraction) treasury += province.money;
        }
        long[] projected = new long[3];
        for (Province province : fieldManager.provinces) {
            if (province.getFraction() != fraction) continue;
            ResourceEconomy.Budget balanced=province.getRawResourceBudget(FiscalPolicy.BALANCED,true);
            for (int policy=0;policy<=2;policy++) {
                ResourceEconomy.Budget budget=balanced.withFiscalPolicy(province.hexList.size(),policy);
                if (GameRules.usesNationalEconomy()) budget=budget.withMarket(province.getStockSettlement(budget,policy).market);
                projected[policy]+=budget.net();
            }
        }
        for (int policy = 0; policy <= 2; policy++) {
            long score = projected[policy];
            if (mode == Difficulty.ECONOMIST && policy == FiscalPolicy.LOW) score += 1;
            if (treasury < 20 && policy == FiscalPolicy.HIGH) score += 1;
            if (policy == FiscalPolicy.get(GameRules.fiscalPolicyCode, fraction)) score += 1;
            if (score > bestScore) { bestScore = score; best = policy; }
        }
        gameController.changeFiscalPolicy(fraction, best, false);
    }

    private int profile() {
        return StrategicPolicy.chooseProfile(mode, profit,
                (int) defenseManager.getThirst(), adjacentNeutralLandsQuantity, firstLine.size());
    }

    private boolean emergency() {
        return currentProvince.hexList.size() < 5 || defenseManager.getThirst() >= 5;
    }

    @Override
    int getActionBudget() {
        return Math.min(20, 9 + currentProvince.hexList.size() / 24);
    }

    @Override
    void updateMoneyStats() {
        super.updateMoneyStats();
        if (!currentProvince.usesExtendedEconomy()) profit = currentProvince.getProfit();
    }

    private ResourceEconomy.Budget planningBudget;
    private int planningCalls;

    @Override
    void performForSingleProvince(Province province) {
        planningCalls=0;
        super.performForSingleProvince(province);
    }

    @Override
    void updatePossibleSpendings() {
        if (!GameRules.usesNationalEconomy()) {
            super.updatePossibleSpendings();
            return;
        }
        planningBudget = currentProvince.getRawResourceBudget(currentProvince.getFiscalPolicy(), true);
        try {
            super.updatePossibleSpendings();
            if (emergency() || planningCalls++ >= 5) return; // bound search work per province
            boolean[] legal = new boolean[LookaheadPlanner.ACTIONS];
            legal[LookaheadPlanner.HOLD] = true;
            for (PossibleSpending spending : possibleSpendings) {
                if (spending.valid && spending.thirst >= 1) legal[planningAction(spending.psType)] = true;
            }
            int[] upkeep = new int[4];
            for (int i=1;i<=4;i++) upkeep[i-1]=gameController.ruleset.getUnitTax(i)
                    + currentProvince.estimateRecruitmentResourceCost(i, planningBudget);
            int army=0, towers=0;
            for (Hex hex : currentProvince.hexList) {
                if (hex.containsUnit()) army+=hex.unit.strength;
                if (hex.objectInside==Obj.TOWER) towers+=2;
                if (hex.objectInside==Obj.STRONG_TOWER) towers+=4;
            }
            int danger=(int)Math.ceil(defenseManager.getThirst()*2);
            boolean[] future=legal.clone();
            for (Hex hex : currentProvince.hexList) {
                if (isHexSuitableForNewFarm(hex)) future[LookaheadPlanner.FARM]=true;
                if (hex.isFree()) {
                    future[LookaheadPlanner.UNIT1]=true;
                    future[LookaheadPlanner.TOWER]=true;
                }
            }
            LookaheadPlanner.Input input = new LookaheadPlanner.Input(money,profit,currentProvince.getCurrentFarmPrice(),
                    GameRules.FARM_INCOME + (planningBudget.foodBalance<0 ? 2 : 0), currentProvince.hexList.size(),
                    adjacentNeutralLandsQuantity,danger,army,towers,StrategicPolicy.horizon(profile()),upkeep,legal,future);
            double[] scores=LookaheadPlanner.evaluate(input);
            int best=LookaheadPlanner.best(scores);
            for (PossibleSpending spending : possibleSpendings) {
                if (!spending.valid || spending.thirst < 1) continue;
                int action=planningAction(spending.psType);
                if (best==action) spending.thirst*=1.6;
                else if (scores[action]<scores[LookaheadPlanner.HOLD]-2) spending.thirst*=0.45;
                else spending.thirst*=0.9;
            }
        } finally { planningBudget=null; }
    }

    private int planningAction(PsType type) {
        switch (type) {
            case farm: return LookaheadPlanner.FARM;
            case tower1: return LookaheadPlanner.TOWER;
            case tower2: return LookaheadPlanner.STRONG_TOWER;
            default: return LookaheadPlanner.UNIT1+type.ordinal();
        }
    }

    @Override
    boolean canAffordTaxChange(int taxChange) {
        return canAffordPurchase(0, taxChange);
    }

    @Override
    boolean canAffordPurchase(int price, int upkeep) {
        if (GameRules.usesResourceEconomy() && price > 0 && upkeep > 0 && price % GameRules.PRICE_UNIT == 0) {
            int strength = price / GameRules.PRICE_UNIT;
            if (strength <= 4) upkeep += planningBudget != null ?
                    currentProvince.estimateRecruitmentResourceCost(strength, planningBudget) :
                    currentProvince.estimateRecruitmentResourceCost(strength);
        }
        return StrategicPolicy.canSpend(profile(), currentProvince.hexList.size(),
                currentProvince.money, profit, price, upkeep, emergency());
    }

    @Override
    boolean isSpendingValid(PsType type) {
        if (!super.isSpendingValid(type)) return false;
        int price, upkeep;
        switch (type) {
            case unit1: case unit2: case unit3: case unit4:
                int strength = type.ordinal() + 1;
                price = GameRules.PRICE_UNIT * strength;
                upkeep = gameController.ruleset.getUnitTax(strength);
                break;
            case farm:
                price = currentProvince.getCurrentFarmPrice();
                upkeep = 0;
                break;
            case tower1:
                price = GameRules.PRICE_TOWER;
                upkeep = GameRules.TAX_TOWER;
                break;
            case tower2:
                price = GameRules.PRICE_STRONG_TOWER;
                upkeep = GameRules.TAX_STRONG_TOWER;
                break;
            default: return true;
        }
        return canAffordPurchase(price, upkeep);
    }

    @Override
    void updateActionThirst(MasterAction action) {
        super.updateActionThirst(action);
        int profile = profile();
        if (action.maType == MaType.defend) {
            action.thirst *= profile == Difficulty.GUARDIAN ? 1.8 : 1.15;
        } else if (action.maType == MaType.attack) {
            action.thirst *= profile == Difficulty.CONQUEROR ? 1.8 :
                    profile == Difficulty.GUARDIAN || profile == Difficulty.ECONOMIST ? 0.65 : 1.2;
        } else if (action.maType == MaType.peacefully_expand) {
            action.thirst *= profile == Difficulty.ECONOMIST ? 1.4 : 1.15;
        }
        if (emergency() && action.maType == MaType.defend) action.thirst += 2;
    }

    @Override
    void updateSpendingThirst(PossibleSpending spending) {
        super.updateSpendingThirst(spending);
        int profile = profile();
        if (spending.psType == PsType.farm) {
            double recoveryTurns = currentProvince.getCurrentFarmPrice() / (double) GameRules.FARM_INCOME;
            double targetProfit = Math.max(12, currentProvince.hexList.size() * 0.75);
            double need = Math.max(0, targetProfit - profit);
            spending.thirst = Math.max(0, 2 + need / 5 - recoveryTurns / 4);
            if (profile == Difficulty.ECONOMIST) spending.thirst *= 1.5;
            if (emergency()) spending.thirst = 0;
        } else if (spending.psType == PsType.tower1 || spending.psType == PsType.tower2) {
            if (profile == Difficulty.GUARDIAN) spending.thirst *= 1.6;
        } else if (spending.psType == PsType.unit1) {
            if (profile == Difficulty.CONQUEROR) spending.thirst *= 1.35;
        }
    }

    @Override
    Hex getBestPlaceForNewFarm() {
        Hex best = null;
        double bestScore = -Double.MAX_VALUE;
        boolean commerce = currentProvince.usesExtendedEconomy();
        for (Hex hex : currentProvince.hexList) {
            if (!isHexSuitableForNewFarm(hex)) continue;
            double score = hex.aiData.attractiveness;
            if (hex.aiData.firstLine) score -= 2;
            if (hex.aiData.secondLine) score -= 0.5;
            if (commerce) {
                for (int dir = 0; dir < 6; dir++) {
                    Hex next = hex.getAdjacentHex(dir);
                    if (next != null && next.active && next.fraction == fraction && next.objectInside == Obj.FARM) score += 0.4;
                }
            }
            if (score > bestScore) { best = hex; bestScore = score; }
        }
        return best;
    }

    private Province cutProvince;
    private Hex cutCapital;
    private Hex[] cutCells;
    private java.util.IdentityHashMap<Hex,Integer> cutIndices;
    private int[] detachedCells;

    @Override
    void prepareStrategicTargets(Province province) {
        if (!GameRules.usesNationalEconomy() || province.hexList.isEmpty()) return;
        Hex capital=province.getCapital();
        int n=province.hexList.size();
        boolean same=province==cutProvince && capital==cutCapital && cutCells!=null && cutCells.length==n;
        if(same) for(int i=0;i<n;i++) {
            if(cutCells[i]!=province.hexList.get(i)) { same=false; break; }
        }
        if(same) return;
        cutProvince=province; cutCapital=capital;
        cutCells=province.hexList.toArray(new Hex[0]);
        cutIndices=new java.util.IdentityHashMap<>();
        for(int i=0;i<n;i++) cutIndices.put(cutCells[i],i);
        Integer root=cutIndices.get(capital);
        detachedCells=CutAnalyzer.detached(n,root==null?-1:root,(cell,direction)->{
            Integer next=cutIndices.get(cutCells[cell].getAdjacentHex(direction));
            return next==null?-1:next;
        });
    }

    @Override
    double strategicTargetBonus(Hex hex) {
        double score = 0;
        if (hex.objectInside == Obj.TOWN) score += 0.32;
        if (hex.objectInside == Obj.FARM) score += 0.15;
        int hostileNeighbors = 0;
        int ownedNeighbors = 0;
        for (int dir = 0; dir < 6; dir++) {
            Hex next = hex.getAdjacentHex(dir);
            if (next == null || !next.active) continue;
            if (next.fraction == hex.fraction) hostileNeighbors++;
            if (next.fraction == fraction) ownedNeighbors++;
        }
        // Favor access to hostile land from reinforced friendly borders.
        score += 0.025 * hostileNeighbors + 0.04 * ownedNeighbors;
        if (GameRules.usesNationalEconomy()) {
            // Prefer a supported attack over stretching a narrow single-cell salient.
            if (ownedNeighbors >= 2) score += 0.12;
            if (ownedNeighbors == 1 && hostileNeighbors >= 3) score -= 0.10;
            if (hex.objectInside == Obj.FARM) score += 0.15; // enemy depot
            if (hostileNeighbors == 2 && ownedNeighbors >= 2) score += 0.10; // potential corridor
            Integer index=cutIndices==null ? null : cutIndices.get(hex);
            if(index!=null && detachedCells!=null) {
                int detached=detachedCells[index];
                // Bounded bonus; original movement and defense checks still decide legality.
                score+=Math.min(0.55,0.04*detached);
            }
        }
        return score;
    }
}
