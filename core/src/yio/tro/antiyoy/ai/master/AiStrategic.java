package yio.tro.antiyoy.ai.master;

import yio.tro.antiyoy.ai.*;
import yio.tro.antiyoy.gameplay.GameController;
import yio.tro.antiyoy.gameplay.Hex;
import yio.tro.antiyoy.gameplay.Province;
import yio.tro.antiyoy.gameplay.rules.FiscalPolicy;
import yio.tro.antiyoy.gameplay.rules.CountryLedger;
import yio.tro.antiyoy.gameplay.rules.ResourceEconomy;
import yio.tro.antiyoy.gameplay.Obj;
import yio.tro.antiyoy.gameplay.rules.GameRules;

/** Strategic profiles use the original MasterAI legal movement and combat machinery. */
public class AiStrategic extends AiMaster {
    private final int mode;
    final AiDoctrine doctrine;
    final AiPersonality personality;
    final OpponentForecast forecast;
    double danger, exposed, towerScore, fortScore;
    int army, towers, farms, maxThreat;
    Hex towerSite, fortSite, farmSite, unitSite;
    public int farmsBuilt, towersBuilt, fortsBuilt, recruitsBuilt, forecasts, plans;
    public AiPersonality getPersonality(){return personality;}

    public AiStrategic(GameController controller, int fraction, int mode) {
        this(controller,fraction,mode,null);
    }

    protected AiStrategic(GameController controller,int fraction,int mode,AiPersonality personality) {
        super(controller,fraction);
        this.mode=mode;
        this.personality=personality!=null?personality:AiPersonality.forFaction(GameRules.aiSeed,fraction,GameRules.aiStyle);
        doctrine=new AiDoctrine(mode,this.personality);
        forecast=new OpponentForecast(controller,fraction,doctrine);
    }

    @Override
    public void perform() {
        forecast.update(); forecasts++;
        if (GameRules.usesResourceEconomy()) chooseFiscalPolicy();
        if (GameRules.usesNationalEconomy()) manageBankLoan();
        try { super.perform(); } finally { forecast.release(); }
    }

    /** One deliberate credit decision per national turn. Never borrow to refinance overdue interest. */
    void manageBankLoan() {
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

    void chooseFiscalPolicy() {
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
            if (policy == FiscalPolicy.LOW && doctrine.economy > 1.4 && treasury > 30) score += 2;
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
        return currentProvince.hexList.size() < 5 || defenseManager.getThirst() >= 5 || exposed >= 3;
    }

    @Override
    int getActionBudget() {
        return Math.min(doctrine.actions+6, doctrine.actions + currentProvince.hexList.size()/28);
    }

    @Override
    void updateMoneyStats() {
        super.updateMoneyStats();
        if (!currentProvince.usesExtendedEconomy()) profit = currentProvince.getProfit();
    }

    ResourceEconomy.Budget planningBudget;
    final double[] candidateEstimates=new double[PsType.values().length];
    private int planningCalls;

    @Override
    void performForSingleProvince(Province province) {
        planningCalls=0; danger=exposed=0;
        super.performForSingleProvince(province);
    }

    void surveyProvince() {
        forecast.invalidateRisk();
        danger=exposed=towerScore=fortScore=0;army=towers=farms=maxThreat=0;
        towerSite=fortSite=farmSite=unitSite=null;
        double bestFarm=-Double.MAX_VALUE,bestUnit=-Double.MAX_VALUE;
        for(Hex h:currentProvince.hexList){
            if(h.containsUnit())army+=h.unit.strength;
            if(h.objectInside==Obj.FARM)farms++;
            if(h.objectInside==Obj.TOWER)towers+=2;
            if(h.objectInside==Obj.STRONG_TOWER)towers+=3;
            double risk=forecast.risk(h), gap=forecast.exposure(h);
            danger+=Math.min(3,risk);exposed+=Math.min(4,gap);maxThreat=Math.max(maxThreat,(int)Math.ceil(risk));
            if(h.isEmpty()){
                double score=(h.aiData.firstLine||h.aiData.secondLine)?forecast.towerGain(h,2):0;
                if(score>towerScore){towerScore=score;towerSite=h;}
                score=(h.aiData.firstLine||h.aiData.secondLine)?forecast.towerGain(h,3):0;
                if(score>fortScore){fortScore=score;fortSite=h;}
                if(isHexSuitableForNewFarm(h)){
                    score=h.aiData.attractiveness-risk*1.6-(h.aiData.firstLine?1.5:0);
                    if(score>bestFarm){bestFarm=score;farmSite=h;}
                }
                score=risk*1.6+gap+(h.aiData.firstLine?1:0)+h.aiData.attractiveness;
                if(score>bestUnit){bestUnit=score;unitSite=h;}
            } else if(h.objectInside==Obj.TOWER && !h.containsUnit()){
                double score=forecast.towerGain(h,3)*1.12;
                if(score>fortScore){fortScore=score;fortSite=h;}
            }
        }
        // Normalize so very large countries are not forced to spend solely on defense.
        double scale=Math.max(1,Math.sqrt(Math.max(1,firstLine.size()))*.65);
        danger/=scale;exposed/=scale;
    }

    @Override
    void updatePossibleSpendings() {
        surveyProvince();
        planningBudget=GameRules.usesResourceEconomy()?currentProvince.getRawResourceBudget(currentProvince.getFiscalPolicy(),true):null;
        try {
            for(PossibleSpending spending:possibleSpendings){
                spending.valid=isSpendingValid(spending.psType);
                spending.thirst=0;
                if(spending.valid)updateSpendingThirst(spending);
                candidateEstimates[spending.psType.ordinal()]=spending.thirst;
            }
            if(!useLookahead() || planningCalls++>=doctrine.searches)return;
            boolean[] legal=new boolean[LookaheadPlanner.ACTIONS];legal[LookaheadPlanner.HOLD]=true;
            for(PossibleSpending spending:possibleSpendings) if(spending.valid && spending.thirst>=1)legal[planningAction(spending.psType)]=true;
            int[] upkeep=new int[4];
            for(int i=1;i<=4;i++)upkeep[i-1]=gameController.ruleset.getUnitTax(i)
                +(planningBudget==null?0:currentProvince.estimateRecruitmentResourceCost(i,planningBudget));
            boolean[] future=legal.clone();
            future[LookaheadPlanner.FARM]=farmSite!=null;
            future[LookaheadPlanner.TOWER]=towerSite!=null;
            future[LookaheadPlanner.STRONG_TOWER]=fortSite!=null;
            for(int i=0;i<4;i++)future[LookaheadPlanner.UNIT1+i]=unitSite!=null;
            // Exposure accounts for actual local coverage, not just the number of buildings.
            int projectedDanger=army+towers+(int)Math.ceil(exposed*2+Math.min(5,danger*.18));
            LookaheadPlanner.Input input=new LookaheadPlanner.Input(money,profit,currentProvince.getCurrentFarmPrice(),
                GameRules.FARM_INCOME+(planningBudget!=null&&planningBudget.foodBalance<0?2:0),currentProvince.hexList.size(),
                adjacentNeutralLandsQuantity,projectedDanger,army,towers,doctrine.horizon,upkeep,legal,future);
            double[] scores=LookaheadPlanner.evaluate(input);plans++;
            int best=LookaheadPlanner.best(scores);
            for(PossibleSpending spending:possibleSpendings){
                if(!spending.valid||spending.thirst<1)continue;
                int action=planningAction(spending.psType);
                if(best==action)spending.thirst*=1.30;
                else if(scores[action]<scores[LookaheadPlanner.HOLD]-3 && !emergency())spending.thirst*=.68;
            }
        }finally{planningBudget=null;}
    }

    boolean useLookahead(){return true;}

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
        return doctrine.finances(currentProvince.hexList.size(),currentProvince.money,profit,price,upkeep,emergency());
    }

    @Override
    boolean isSpendingValid(PsType type) {
        if (!super.isSpendingValid(type)) return false;
        if(type==PsType.farm&&farmSite==null)return false;
        if(type==PsType.tower1&&(towerSite==null||towerScore<.7))return false;
        if(type==PsType.tower2&&(doctrine.tier<2||fortSite==null||fortScore<2.1||maxThreat<2))return false;
        if(type.ordinal()<4 && (type!=PsType.unit1&&unitSite==null))return false;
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
    boolean isActionValid(MaType action) {
        if(action==MaType.defend&&doctrine.tier>=2)return true;
        return super.isActionValid(action);
    }

    @Override
    void updateActionThirst(MasterAction action) {
        super.updateActionThirst(action);
        switch(action.maType){
            case defend: action.thirst*=doctrine.defense;break;
            case attack: action.thirst*=doctrine.tactical*(exposed>4?.85:1);break;
            case peacefully_expand: action.thirst*=personality.expansion*(.85+.08*doctrine.tier);break;
            case cut_tree:action.thirst*=doctrine.economy;break;
        }
    }

    @Override
    void updateSpendingThirst(PossibleSpending spending) {
        if(spending.psType==PsType.unit1)super.updateSpendingThirst(spending);
        int size=currentProvince.hexList.size();
        double growth=Math.max(0,Math.max(4,size*.60)-profit);
        switch(spending.psType){
            case farm:
                double recovery=currentProvince.getCurrentFarmPrice()/(double)GameRules.FARM_INCOME;
                spending.thirst=doctrine.economy*Math.max(0,2.4+Math.min(7,growth*.38)-recovery*.27
                    +(planningBudget!=null&&planningBudget.foodBalance<0?2:0));
                if(farms==0)spending.thirst+=1.2*doctrine.economy;
                if(forecast.exposure(farmSite)>1)spending.thirst*=.45;
                break;
            case tower1:
                spending.thirst=doctrine.defense*Math.min(12,towerScore*.85+exposed*.6);
                break;
            case tower2:
                spending.thirst=doctrine.defense*Math.max(0,Math.min(12,fortScore*.8-towerScore*.40+exposed*.45-1.6));
                break;
            default:
                int strength=spending.psType.ordinal()+1;
                double borderNeed=Math.max(0,exposed+danger*.30-army*.55);
                double forceTarget=Math.max(1,Math.min(9,adjacentNeutralLandsQuantity*.5+borderNeed));
                double need=Math.max(0,forceTarget-army*.25);
                if(strength==1)spending.thirst=Math.max(spending.thirst*personality.expansion,
                    (need*.65+Math.min(3,adjacentNeutralLandsQuantity*.3))*personality.expansion);
                else {
                    if(doctrine.tier<1||maxThreat==0||army>Math.max(4,size*.7)) {spending.thirst=0;break;}
                    // Match approaching enemy strength, but don't buy expensive elites to fight peasants.
                    double match=Math.max(0,3-Math.abs(strength-Math.min(4,maxThreat+1))*1.6);
                    spending.thirst= Math.max(0,need*.75+match-strength*.48)*(.55+doctrine.tier*.20)
                        *Math.max(doctrine.defense,doctrine.tactical*.8);
                    if(strength>=3 && doctrine.tier<3)spending.thirst*=.25;
                    if(strength==4 && maxThreat<3)spending.thirst=0;
                }
                if(adjacentNeutralLandsQuantity==0&&danger<.4)spending.thirst*=.1;
                break;
        }
    }
    @Override
    void applyTowerSpending(int targetDefense){
        Hex h=targetDefense==2?towerSite:fortSite;
        if(h!=null&&h.fraction==fraction&&!h.containsUnit()&&(h.isEmpty()||targetDefense==3&&h.objectInside==Obj.TOWER))buildTower(h,targetDefense);
    }
    @Override
    void buildTower(Hex h,int defense){
        if(h==null)return;
        int old=currentProvince.money;
        super.buildTower(h,defense);
        if(currentProvince.money<old){if(defense==2)towersBuilt++;else fortsBuilt++;}
    }
    @Override
    void applyFarmSpending(){
        int old=currentProvince.money;
        super.applyFarmSpending();
        if(currentProvince.money<old)farmsBuilt++;
    }
    @Override
    void buildUnit(Hex h,int strength){
        if(h==null)return;
        super.buildUnit(h,strength);recruitsBuilt++;
    }
    @Override
    Hex getBestPlaceForNewUnit(int strength) {
        if(unitSite!=null&&unitSite.fraction==fraction&&unitSite.isEmpty()&&(strength>1||exposed>2))return unitSite;
        return super.getBestPlaceForNewUnit(strength);
    }

    @Override
    Hex getBestPlaceForNewFarm() {
        Hex best = null;
        double bestScore = -Double.MAX_VALUE;
        boolean commerce = currentProvince.usesExtendedEconomy();
        for (Hex hex : currentProvince.hexList) {
            if (!isHexSuitableForNewFarm(hex)) continue;
            double score = hex.aiData.attractiveness-forecast.risk(hex)*1.6;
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
        if (doctrine.tier < 3 || province.hexList.isEmpty()) return;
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
        if (doctrine.tier >= 3) {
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
