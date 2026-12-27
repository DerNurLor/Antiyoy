package yio.tro.antiyoy.gameplay;

import yio.tro.antiyoy.stuff.Fonts;
import yio.tro.antiyoy.YioGdxGame;
import yio.tro.antiyoy.gameplay.rules.GameRules;
import yio.tro.antiyoy.gameplay.rules.ResourceEconomy;
import yio.tro.antiyoy.gameplay.rules.CountryLedger;
import yio.tro.antiyoy.gameplay.rules.StockEconomy;
import yio.tro.antiyoy.gameplay.rules.RouteSupply;
import yio.tro.antiyoy.gameplay.rules.FiscalPolicy;
import yio.tro.antiyoy.gameplay.diplomacy.DiplomacyManager;
import yio.tro.antiyoy.gameplay.diplomacy.DiplomaticEntity;
import yio.tro.antiyoy.gameplay.diplomacy.DiplomaticRelation;
import yio.tro.antiyoy.stuff.PointYio;

import java.util.*;

/**
 * Created by yiotro on 27.05.2015.
 */
public class Province {

    public static final int DEFAULT_MONEY = 10;
    public int money;
    public ArrayList<Hex> hexList, tempList;
    private GameController gameController;
    public String name;
    public float nameWidth;
    PointYio tempPoint;


    public Province(GameController gameController, ArrayList<Hex> hexList) {
        this.gameController = gameController;
        this.hexList = new ArrayList<>(hexList);
        tempList = new ArrayList<>();
        money = DEFAULT_MONEY;
        tempPoint = new PointYio();
    }


    void placeCapitalInRandomPlace(Random random) {
        if (GameRules.replayMode) return;

        Hex randomPlace = getFreeHex(random);
        if (randomPlace == null) {
            randomPlace = getAnyHexExceptTowers(random);
        }
        if (randomPlace == null) {
            randomPlace = getRandomHex(random);
        }

        yio.tro.antiyoy.ai.neural.NeuralRuntime.Session session=yio.tro.antiyoy.ai.neural.NeuralRuntime.session;
        if(session!=null&&session.events.active()){
            if(randomPlace.objectInside!=Obj.TOWN){
                session.events.loseBuilding(randomPlace.fraction,randomPlace.objectInside);
                if(gameController.turn!=randomPlace.fraction)session.events.destroyBuilding(gameController.turn,randomPlace.objectInside);
            }
            if(randomPlace.containsUnit()){
                session.events.add(randomPlace.fraction,yio.tro.antiyoy.ai.neural.TrainingEvents.Kind.UNIT_LOSS,randomPlace.unit.strength);
                if(gameController.turn!=randomPlace.fraction)session.events.add(gameController.turn,yio.tro.antiyoy.ai.neural.TrainingEvents.Kind.ENEMY_UNIT,randomPlace.unit.strength);
            }
        }
        gameController.cleanOutHex(randomPlace);
        gameController.addSolidObject(randomPlace, Obj.TOWN);
        gameController.replayManager.onCitySpawned(randomPlace);
        gameController.addAnimHex(randomPlace);
        gameController.updateCacheOnceAfterSomeTime();
        randomPlace.previousFraction = randomPlace.fraction;
        randomPlace.animFactor.setValues(0, 0);
        randomPlace.animFactor.appear(1, 2);
        updateName();
    }


    boolean hasCapital() {
        for (Hex hex : hexList) {
            if (hex.objectInside == Obj.TOWN) {
                return true;
            }
        }
        return false;
    }


    public Hex getStrongTower() {
        for (Hex hex : hexList) {
            if (hex.objectInside == Obj.STRONG_TOWER) {
                return hex;
            }
        }
        return null;
    }


    public Hex getCapital() {
        for (Hex hex : hexList) {
            if (hex.objectInside != Obj.TOWN) continue;
            return hex;
        }
        return hexList.get(0);
    }


    public Hex getRandomHex() {
        return getRandomHex(gameController.random);
    }


    public Hex getRandomHex(Random random) {
        return hexList.get(random.nextInt(hexList.size()));
    }


    private Hex getAnyHexExceptTowers(Random random) {
        tempList.clear();
        for (Hex hex : hexList) {
            if (hex.containsTower()) continue;
            tempList.add(hex);
        }
        if (tempList.size() == 0) return null;
        return tempList.get(random.nextInt(tempList.size()));
    }


    Province getSnapshotCopy() {
        Province copy = new Province(gameController, hexList);
        copy.money = money;
//        copy.capital = capital.getSnapshotCopy();
        return copy;
    }


    private Hex getFreeHex(Random random) {
        tempList.clear();
        for (Hex hex : hexList) {
            if (!hex.isFree()) continue;
            tempList.add(hex);
        }
        if (tempList.size() == 0) return null;
        return tempList.get(random.nextInt(tempList.size()));
    }


    public int getProfit() {
        return getOperatingProfit(true) + getDotations() - getInterestShare();
    }


    public int getOperatingProfit(boolean includeForeignTrade) {
        int result = getIncome() - getTaxes() + getCommerceIncome() - getAdministrationCost();
        if (GameRules.usesResourceEconomy()) {
            result += getResourceBudget(getFiscalPolicy(), includeForeignTrade).net();
        }
        return result;
    }

    public int getFiscalPolicy() {
        return FiscalPolicy.get(GameRules.fiscalPolicyCode, getFraction());
    }

    public ResourceEconomy.Budget getResourceBudget() {
        return getResourceBudget(getFiscalPolicy(), true);
    }

    public int getCountryLands() {
        int lands = 0, faction = getFraction();
        for (Province province : gameController.fieldManager.provinces) {
            if (province.getFraction() == faction) lands += province.hexList.size();
        }
        return lands;
    }

    public int countryShare(int total) {
        int before = 0, all = 0, faction = getFraction();
        boolean found = false;
        for (Province province : gameController.fieldManager.provinces) {
            if (province.getFraction() != faction) continue;
            if (province == this) found = true;
            if (!found) before += province.hexList.size();
            all += province.hexList.size();
        }
        return found ? CountryLedger.share(total, before, hexList.size(), all) : 0;
    }

    public int getInterestShare() {
        return GameRules.usesNationalEconomy() ? countryShare(GameRules.countryLedger.interest(getFraction())) : 0;
    }

    public StockEconomy.Settlement getStockSettlement(ResourceEconomy.Budget budget, int policy) {
        int faction = getFraction();
        return StockEconomy.settle(hexList.size(),
                countryShare(GameRules.countryLedger.food(faction)),
                countryShare(GameRules.countryLedger.materials(faction)),
                budget.foodBalance, budget.materialBalance, policy);
    }

    public ResourceEconomy.Budget getResourceBudget(int policy, boolean includeForeignTrade) {
        ResourceEconomy.Budget raw = getRawResourceBudget(policy, includeForeignTrade);
        if (!GameRules.usesNationalEconomy() || hexList.isEmpty()) return raw;
        return raw.withMarket(getStockSettlement(raw, policy).market);
    }

    public ResourceEconomy.Budget getRawResourceBudget(int policy, boolean includeForeignTrade) {
        if (!GameRules.usesResourceEconomy() || hexList.isEmpty()) return ResourceEconomy.EMPTY;
        int farms = 0, forests = 0, towers = 0, strongTowers = 0, army = 0, supply = 0, borders = 0;
        int fraction = getFraction();
        Hex capital = getCapital();
        int[] relationWeights = new int[GameRules.MAX_FRACTIONS_QUANTITY];
        boolean hasTrade = false;
        if (includeForeignTrade && GameRules.diplomacyEnabled) {
            DiplomacyManager manager = gameController.fieldManager.diplomacyManager;
            DiplomaticEntity me = manager.getEntity(fraction);
            if (me != null && me.alive) {
                for (int i = 0; i < relationWeights.length; i++) {
                    if (i == fraction || i == GameRules.NEUTRAL_FRACTION) continue;
                    DiplomaticEntity partner = manager.getEntity(i);
                    if (partner == null || !partner.alive) continue;
                    int relation = me.getRelation(partner);
                    relationWeights[i] = relation == DiplomaticRelation.FRIEND ? 2 :
                            relation == DiplomaticRelation.NEUTRAL ? 1 : 0;
                    hasTrade |= relationWeights[i] > 0;
                }
            }
        }
        final boolean routed = GameRules.usesNationalEconomy();
        int[] routeDistance = null;
        if (routed && (hasTrade || countUnits(-1) > 0)) routeDistance = getSupplyDistance(capital);
        for (int index = 0; index < hexList.size(); index++) {
            Hex hex = hexList.get(index);
            int distanceToDepot = routeDistance == null ? -1 : routeDistance[index];
            if (hex.objectInside == Obj.FARM) farms++;
            if (hex.containsTree()) forests++;
            if (hex.objectInside == Obj.TOWER) towers++;
            if (hex.objectInside == Obj.STRONG_TOWER) strongTowers++;
            boolean unit = hex.containsUnit();
            boolean localFarm = hex.objectInside == Obj.FARM;
            boolean threatened = false;
            if (hasTrade || unit) {
                for (int dir = 0; dir < 6; dir++) {
                    Hex next = hex.getAdjacentHex(dir);
                    if (next == null || !next.active) continue;
                    if (unit && next.fraction == fraction && next.objectInside == Obj.FARM) localFarm = true;
                    if (next.fraction >= 0 && next.fraction < relationWeights.length &&
                            next.fraction != fraction && next.fraction != GameRules.NEUTRAL_FRACTION &&
                            next.containsUnit() && relationWeights[next.fraction] == 0) threatened = true;
                    if (hasTrade && next.fraction >= 0 && next.fraction < relationWeights.length) {
                        int weight = relationWeights[next.fraction];
                        borders += routed ? RouteSupply.borderWeight(weight, distanceToDepot) : weight;
                    }
                }
            }
            if (unit) {
                int strength = hex.unit.strength;
                army += strength;
                int distance = ResourceEconomy.hexDistance(hex.index1, hex.index2, capital.index1, capital.index2);
                supply += routed ? RouteSupply.unitCost(strength, distanceToDepot, threatened) :
                        ResourceEconomy.supplyCost(strength, distance, localFarm);
            }
        }
        return ResourceEconomy.calculate(hexList.size(), farms, forests, towers, strongTowers,
                army, routed ? borders / 2 : borders, supply, policy);
    }

    // Geometry-only cache: unit movement, cash, relations and taxes do not affect BFS.
    // Validate membership identities, order and depot flags exactly before reusing a result.
    private Hex[] routeCells;
    private boolean[] routeDepots;
    private int[] routeDistances;

    private int[] getSupplyDistance(Hex capital) {
        int n=hexList.size();
        boolean same=routeCells!=null && routeCells.length==n;
        if (same) for (int i=0;i<n;i++) {
            Hex h=hexList.get(i);
            if (routeCells[i]!=h || routeDepots[i]!=(h==capital || h.objectInside==Obj.FARM)) {
                same=false; break;
            }
        }
        if (same) return routeDistances;
        final IdentityHashMap<Hex,Integer> membership=new IdentityHashMap<>();
        routeCells=new Hex[n];
        routeDepots=new boolean[n];
        int[] depots=new int[n];
        int count=0;
        for (int i=0;i<n;i++) {
            Hex h=hexList.get(i);
            membership.put(h,i);
            routeCells[i]=h;
            routeDepots[i]=h==capital || h.objectInside==Obj.FARM;
            if (routeDepots[i]) depots[count++]=i;
        }
        routeDistances=RouteSupply.distances(n, Arrays.copyOf(depots,count), (cell,direction)->{
            Integer index=membership.get(routeCells[cell].getAdjacentHex(direction));
            return index==null ? -1 : index;
        });
        return routeDistances;
    }

    public int estimateRecruitmentResourceCost(int strength) {
        if (!GameRules.usesResourceEconomy()) return 0;
        if (GameRules.usesNationalEconomy()) {
            return estimateRecruitmentResourceCost(strength, getRawResourceBudget(getFiscalPolicy(), true));
        }
        return ResourceEconomy.recruitmentResourceCost(hexList.size(), getResourceBudget(), strength, getFiscalPolicy());
    }

    public int estimateRecruitmentResourceCost(int strength, ResourceEconomy.Budget budget) {
        if (GameRules.usesNationalEconomy()) {
            int faction = getFraction(), policy = getFiscalPolicy(), lands = hexList.size();
            int food = countryShare(GameRules.countryLedger.food(faction));
            int material = countryShare(GameRules.countryLedger.materials(faction));
            StockEconomy.Settlement before = StockEconomy.settle(lands, food, material, budget.foodBalance, budget.materialBalance, policy);
            StockEconomy.Settlement after = StockEconomy.settle(lands, food, material,
                    budget.foodBalance - strength, budget.materialBalance - (strength+1)/2, policy);
            // Reserve consumption matters even if it temporarily avoids paying import fees.
            return Math.max(0, before.market - after.market) + Math.max(0, before.food.stock - after.food.stock) / 2
                    + Math.max(0, before.materials.stock - after.materials.stock) / 2;
        }
        return ResourceEconomy.recruitmentResourceCost(hexList.size(), budget, strength, getFiscalPolicy());
    }

    public boolean usesExtendedEconomy() {
        return GameRules.extendedEconomy && !GameRules.slayRules;
    }


    public int getCommerceIncome() {
        if (!usesExtendedEconomy()) return 0;
        int connections = 0;
        for (Hex hex : hexList) {
            if (hex.objectInside != Obj.FARM) continue;
            for (int dir = 0; dir < 6; dir++) {
                Hex neighbor = hex.getAdjacentHex(dir);
                if (neighbor == null || !neighbor.active || neighbor.fraction != hex.fraction) continue;
                if (neighbor.objectInside == Obj.FARM) connections++;
            }
        }
        // Every adjacent pair is counted exactly twice.
        return yio.tro.antiyoy.gameplay.rules.ExtendedEconomy.commerce(hexList.size(), connections / 2);
    }


    public int getAdministrationCost() {
        if (!usesExtendedEconomy()) return 0;
        return yio.tro.antiyoy.gameplay.rules.ExtendedEconomy.administration(hexList.size());
    }


    public long forecastTreasury(int turns) {
        return yio.tro.antiyoy.gameplay.rules.ExtendedEconomy.forecast(money, getProfit(), 0, turns);
    }


    public String getProfitString() {
        int balance = getProfit();
        if (balance > 0) return "+" + balance;
        return "" + balance;
    }


    public int getIncome() {
        int income = 0;

        for (Hex hex : hexList) {
            income += gameController.ruleset.getHexIncome(hex);
        }

        return income;
    }


    public boolean containsTrees() {
        for (Hex hex : hexList) {
            if (hex.containsTree()) return true;
        }
        return false;
    }


    public int countUnits(int strength) {
        int c = 0;
        for (Hex hex : hexList) {
            if (!hex.hasUnit()) continue;
            if (strength != -1 && hex.unit.strength != strength) continue;
            c++;
        }
        return c;
    }


    public int countObjects(int objType) {
        int c = 0;
        for (Hex hex : hexList) {
            if (hex.objectInside != objType) continue;
            c++;
        }
        return c;
    }


    public int getTaxes() {
        int taxes = 0;

        for (Hex hex : hexList) {
            taxes += gameController.ruleset.getHexTax(hex);
        }

        return taxes;
    }


    public int getUnitsTaxes() {
        int sum = 0;
        for (Hex hex : hexList) {
            if (!hex.containsUnit()) continue;
            sum += gameController.ruleset.getUnitTax(hex.unit.strength);
        }
        return sum;
    }


    public int getTowerTaxes() {
        int sum = 0;
        for (Hex hex : hexList) {
            if (!hex.containsTower()) continue;
            sum += gameController.ruleset.getHexTax(hex);
        }
        return sum;
    }


    public int getDotations() {
        if (!GameRules.diplomacyEnabled) return 0;

        return gameController.fieldManager.diplomacyManager.getProvinceDotations(this);
    }


    public float getIncomeCoefficient() {
        int n = 0;
        int fraction = getFraction();

        for (Province province : gameController.fieldManager.provinces) {
            if (province.getFraction() != fraction) continue;

            n++;
        }

        return 1f / (float) n;
    }


    private void clearFromHouses() {
        for (Hex hex : hexList)
            if (hex.objectInside == Obj.TOWN)
                gameController.cleanOutHex(hex);
    }


    public boolean isSelected() {
        if (hexList.size() == 0) return false;
        return hexList.get(0).isSelected();
    }


    public String getName() {
        if (name == null) {
            updateName();
        }
        return name;
    }


    public void updateName() {
        setName(gameController.namingManager.getProvinceName(this));
    }


    public void setName(String name) {
        this.name = name;
        nameWidth = 0.5f * YioGdxGame.getTextWidth(Fonts.microFont, name) + 0.1f * gameController.yioGdxGame.gameView.hexViewSize;
    }


    void setCapital(Hex hex) {
        clearFromHouses();
        gameController.addSolidObject(hex, Obj.TOWN);
        updateName();
    }


    boolean hasSomeoneReadyToMove() {
        for (Hex hex : hexList) {
            if (hex.containsUnit() && hex.unit.isReadyToMove()) return true;
        }
        return false;
    }


    public boolean canAiAffordUnit(int strength) {
        return canAiAffordUnit(strength, strength + 1);
    }


    public boolean canAiAffordUnit(int strength, int turnsToSurvive) {
        if (GameRules.diplomacyEnabled) {
            if (!gameController.fieldManager.diplomacyManager.isProvinceAllowedToBuildUnit(this, strength)) {
                return false;
            }
        }

        if (usesExtendedEconomy()) {
            return yio.tro.antiyoy.gameplay.rules.ExtendedEconomy.canFinance(money, getProfit(),
                    GameRules.PRICE_UNIT * strength, gameController.ruleset.getUnitTax(strength) + estimateRecruitmentResourceCost(strength), turnsToSurvive, 0);
        }
        int newIncome = getProfit() - gameController.ruleset.getUnitTax(strength);
        return money + turnsToSurvive * newIncome >= 0;
    }


    public boolean canBuildUnit(int strength) {
        if (GameRules.replayMode) return true;

        return gameController.ruleset.canBuildUnit(this, strength);
    }


    public boolean isNearFraction(int otherFraction) {
        for (Hex hex : hexList) {
            for (int dir = 0; dir < 6; dir++) {
                Hex adjacentHex = hex.getAdjacentHex(dir);
                if (adjacentHex == null) continue;
                if (adjacentHex.isNullHex()) continue;
                if (!adjacentHex.active) continue;
                if (adjacentHex.fraction != otherFraction) continue;
                return true;
            }
        }
        return false;
    }


    public boolean hasMoneyForTower() {
        return money >= GameRules.PRICE_TOWER;
    }


    public boolean hasMoneyForFarm() {
        return money >= getCurrentFarmPrice();
    }


    public int getCurrentFarmPrice() {
        return GameRules.PRICE_FARM + getExtraFarmCost();
    }


    public boolean hasMoneyForStrongTower() {
        return money >= GameRules.PRICE_STRONG_TOWER;
    }


    public boolean hasMoneyForTree() {
        return money >= GameRules.PRICE_TREE;
    }


    public int getExtraFarmCost() {
        int c = 0;

        for (Hex hex : hexList) {
            if (hex.objectInside == Obj.FARM) {
                c += 2;
            }
        }

        return c;
    }


    public boolean equals(Province province) {
        for (Hex hex : hexList) {
            if (!province.containsHex(hex)) return false;
        }

        for (Hex hex : province.hexList) {
            if (!containsHex(hex)) return false;
        }

        return true;
    }


    public boolean containsHex(Hex hex) {
        return hexList.contains(hex);
    }


    public void focusCameraOnThis() {
        tempPoint.reset();

        for (Hex hex : hexList) {
            tempPoint.x += hex.pos.x;
            tempPoint.y += hex.pos.y;
        }

        tempPoint.x /= hexList.size();
        tempPoint.y /= hexList.size();

        gameController.cameraController.focusOnPoint(tempPoint);
    }


    public int getFraction() {
        if (hexList.size() == 0) return -1;
        return hexList.get(0).fraction;
    }


    void addHex(Hex hex) {
        if (containsHex(hex)) return;
        ListIterator iterator = hexList.listIterator();
        iterator.add(hex);
    }


    void setHexList(ArrayList<Hex> list) {
        hexList = new ArrayList<Hex>(list);
    }


    void close() {
        gameController = null;
    }


    public boolean intersects(Province province) {
        for (Hex hex : province.hexList) {
            if (containsHex(hex)) return true;
        }
        return false;
    }


    @Override
    public String toString() {
        StringBuilder builder = new StringBuilder();
        builder.append("[Province" + "(").append(hexList.size()).append(")").append(":");
        for (Hex hex : hexList) {
            builder.append(" ").append(hex);
        }
        builder.append("]");

        return builder.toString();
    }
}
