package yio.tro.antiyoy.gameplay;

import yio.tro.antiyoy.gameplay.rules.GameRules;

import java.util.ArrayList;
import java.util.ArrayDeque;
import java.util.Arrays;
import java.util.ListIterator;
import java.util.Random;

public class MapGeneratorGeneric extends MapGenerator {

    boolean flagNeutrals;


    public MapGeneratorGeneric(GameController gameController) {
        super(gameController);
    }


    @Override
    public void generateMap(Random random, Hex[][] field) {
        setValues(random, field);

        beginGeneration();

        if (GameRules.terrainSettings != null) {
            long start = System.nanoTime();
            generateLivingTerrain(GameRules.terrainSettings);
            if(!placeFairProvinces()){
                if(GameRules.terrainSettings.connectedLand) {
                    // Regenerate the whole continent if the starting provinces do
                    // not fit. Never fill water or add links to an existing mask.
                    boolean placed=false;
                    TerrainSettings settings=GameRules.terrainSettings;
                    for(int attempt=1;attempt<=3&&!placed;attempt++) {
                        for(Hex h:getActiveHexes()) {
                            h.active=false;
                            h.setFraction(GameRules.NEUTRAL_FRACTION);
                        }
                        getActiveHexes().clear();
                        terrainSeed=random.nextLong();
                        generateConnectedTerrain(settings,terrainCandidates(),Math.min(95,settings.land+5*attempt));
                        placed=placeFairProvinces();
                    }
                    if(!placed)throw new IllegalStateException("Not enough space for factions");
                } else {
                    // Preserve the historical fixed benchmark generation.
                    for(Hex h:getActiveHexes())h.setFraction(GameRules.NEUTRAL_FRACTION);
                    ArrayList<Hex> fallback=terrainCandidates();
                    for(Hex h:fallback)activateLivingHex(h);
                    if(!placeFairProvinces())throw new IllegalStateException("Not enough space for factions");
                }
            }
            addClusteredTrees(GameRules.terrainSettings);
            endGeneration();
            System.out.println("Terrain generation: " + getActiveHexes().size() + " tiles, " +
                    ((System.nanoTime()-start)/1000000) + " ms");
            return;
        }
        createLand();
        addTrees();

        while (!hasGreenProvince()) {
            genericBalance();
        }

        endGeneration();
    }


    private long terrainSeed;
    private void generateLivingTerrain(TerrainSettings settings) {
        terrainSeed = random.nextLong();
        ArrayList<Hex> candidates = terrainCandidates();
        if (candidates.isEmpty()) throw new IllegalStateException("No terrain candidates");
        if(settings.connectedLand) {
            generateConnectedTerrain(settings,candidates,settings.land);
            return;
        }
        double aspect=boundWidth/(double)boundHeight;
        double[] elevations=new double[candidates.size()];
        for (int i=0;i<candidates.size();i++) {
            Hex hex=candidates.get(i);
            elevations[i]=TerrainNoise.elevation(terrainSeed,hex.pos.x/boundWidth,hex.pos.y/boundHeight,settings,aspect);
        }
        double[] sorted=elevations.clone();
        Arrays.sort(sorted);
        int target=Math.max(1,sorted.length*settings.land/100);
        double cutoff=sorted[Math.max(0,sorted.length-target)];
        double riverWidth=Math.max(.006,0.82*gameController.fieldManager.hexSize/Math.min(boundWidth,boundHeight));
        for (int i=0;i<candidates.size();i++) {
            Hex hex=candidates.get(i);
            if(elevations[i]<cutoff) continue;
            double x=hex.pos.x/boundWidth,y=hex.pos.y/boundHeight;
            if(TerrainNoise.lake(terrainSeed,x,y,settings,aspect)||TerrainNoise.river(terrainSeed,x,y,settings,riverWidth))continue;
            activateLivingHex(hex);
        }
        int countries=GameRules.fractionsQuantity-(GameRules.fractionsQuantity>GameRules.NEUTRAL_FRACTION?1:0);
        // Legacy terrain for the fixed historical benchmark. Keep its output unchanged.
        // Avoid unplayable one-cell islands, in one linear pass.
        for(Hex h:getActiveHexes()) if(h.numberOfActiveHexesNearby()==0) h.active=false;
        for (java.util.Iterator<Hex> it=getActiveHexes().iterator();it.hasNext();) if(!it.next().active)it.remove();
        // Keep enough land even for extreme water settings. Fill only high-scoring candidates
        // until there is room for all starting countries, not the entire map.
        if (getActiveHexes().size() < countries*7) {
            for(int i=0; i<candidates.size(); i++){
                if(elevations[i]>=cutoff-.08 && !candidates.get(i).active) activateLivingHex(candidates.get(i));
            }
        }
        if(getActiveHexes().size()<countries*4){
            for(Hex h:candidates)if(!h.active)activateLivingHex(h);
        }
    }

    private ArrayList<Hex> terrainCandidates() {
        ArrayList<Hex> candidates = new ArrayList<>();
        for (int i=0;i<fWidth;i++) for (int j=0;j<fHeight;j++) {
            Hex hex=field[i][j];
            if (isHexInsideBounds(hex)) candidates.add(hex);
        }
        return candidates;
    }

    private void generateConnectedTerrain(TerrainSettings settings,ArrayList<Hex> candidates,int landPercent) {
        int n=candidates.size();
        double aspect=boundWidth/(double)boundHeight;
        double riverWidth=Math.max(.006,0.82*gameController.fieldManager.hexSize/Math.min(boundWidth,boundHeight));
        double[] elevation=new double[n],water=new double[n];
        int[][] index=new int[fWidth][fHeight];
        int[] neighbors=new int[n*6];
        Arrays.fill(neighbors,-1);
        for(int i=0;i<n;i++) {
            Hex h=candidates.get(i);
            index[h.index1][h.index2]=i+1;
            double x=h.pos.x/boundWidth,y=h.pos.y/boundHeight;
            elevation[i]=TerrainNoise.continentalElevation(terrainSeed,x,y,settings,aspect);
            water[i]=Math.max(TerrainNoise.lakeStrength(terrainSeed,x,y,settings,aspect),
                    TerrainNoise.riverStrength(terrainSeed,x,y,settings,riverWidth,aspect));
        }
        for(int i=0;i<n;i++)for(int dir=0;dir<6;dir++) {
            Hex near=candidates.get(i).getAdjacentHex(dir);
            if(near==null||near.isNullHex())continue;
            neighbors[i*6+dir]=index[near.index1][near.index2]-1;
        }
        int countries=GameRules.fractionsQuantity-(GameRules.fractionsQuantity>GameRules.NEUTRAL_FRACTION?1:0);
        boolean[] land=TerrainConnectivity.generate(elevation,water,neighbors,n*landPercent/100,countries*7);
        for(int i=0;i<n;i++)if(land[i])activateLivingHex(candidates.get(i));
    }

    private void activateLivingHex(Hex hex){
        if(hex.active)return;
        hex.active=true;
        hex.setFraction(GameRules.NEUTRAL_FRACTION);
        getActiveHexes().add(hex);
    }

    private boolean placeFairProvinces() {
        int[][] distance=new int[fWidth][fHeight];
        for(int[] row:distance)Arrays.fill(row,Integer.MAX_VALUE);
        ArrayDeque<Hex> queue=new ArrayDeque<>();
        int countries=GameRules.fractionsQuantity-(GameRules.fractionsQuantity>GameRules.NEUTRAL_FRACTION?1:0);
        int quantity=Math.max(1,Math.min(getProvincesQuantity(),getActiveHexes().size()/Math.max(1,countries*9)));
        for(int round=0;round<quantity;round++){
            for(int f=0;f<GameRules.fractionsQuantity;f++){
                if(f==GameRules.NEUTRAL_FRACTION)continue;
                Hex seed=null;
                int best=-1,ties=0;
                for(Hex h:getActiveHexes()){
                    if(!h.isNeutral()||!hasFreeNeighbor(h))continue;
                    int d=distance[h.index1][h.index2];
                    if(d>best){best=d;seed=h;ties=1;}
                    else if(d==best && random.nextInt(++ties)==0)seed=h;
                }
                if(seed==null){
                    return round!=0;
                }
                ArrayList<Hex> region=new ArrayList<>(5);
                seed.setFraction(f); region.add(seed);
                int budget=quantity==1 && getActiveHexes().size()<countries*9?2:5;
                for(int at=0;at<region.size()&&region.size()<budget;at++){
                    Hex h=region.get(at);
                    int offset=random.nextInt(6);
                    for(int i=0;i<6&&region.size()<budget;i++){
                        Hex near=h.getAdjacentHex((i+offset)%6);
                        if(near==null||near.isNullHex()||!near.active||!near.isNeutral())continue;
                        near.setFraction(f);region.add(near);
                    }
                }
                // Incremental multi-source BFS. Only vertices whose distance improves are revisited.
                for(Hex h:region){
                    distance[h.index1][h.index2]=0;
                    queue.addLast(h);
                }
                while(!queue.isEmpty()){
                    Hex h=queue.removeFirst();int next=distance[h.index1][h.index2]+1;
                    for(int i=0;i<6;i++){
                        Hex near=h.getAdjacentHex(i);
                        if(near==null||near.isNullHex()||!near.active)continue;
                        if(distance[near.index1][near.index2]<=next)continue;
                        distance[near.index1][near.index2]=next;queue.addLast(near);
                    }
                }
            }
        }
        return true;
    }

    private boolean hasFreeNeighbor(Hex h) {
        for(int i=0;i<6;i++){
            Hex near=h.getAdjacentHex(i);
            if(near!=null&&!near.isNullHex()&&near.active&&near.isNeutral())return true;
        }
        return false;
    }

    private void addClusteredTrees(TerrainSettings p) {
        double aspect=boundWidth/(double)boundHeight;
        for(Hex h:getActiveHexes()){
            if(h.containsObject())continue;
            double chance=TerrainNoise.forestChance(terrainSeed,h.pos.x/boundWidth,h.pos.y/boundHeight,
                    GameRules.treesSpawnChance,p,aspect);
            if(random.nextDouble()<chance)gameController.fieldManager.spawnTree(h);
        }
    }


    // not actually needed right now
    private boolean hasGreenProvince() {
        for (Hex activeHex : getActiveHexes()) {
            if (activeHex.fraction != 0) continue;
            if (activeHex.numberOfFriendlyHexesNearby() < 2) continue;

            return true;
        }

        return false;
    }


    private void genericBalance() {
        makeAllActiveHexesNeutral();
        spawnProvinces();
        cutProvincesToSmallSizes();
        makeSingleHexesIntoProvinces();
        applyBalanceMeasures();
    }


    private void makeAllActiveHexesNeutral() {
        for (Hex activeHex : getActiveHexes()) {
            activeHex.fraction = GameRules.NEUTRAL_FRACTION;
        }

        flagNeutrals = true;
    }


    private void spawnProvinces() {
        int quantity = getProvincesQuantity();
        for (int i = 0; i < quantity; i++) {
            for (int fraction = 0; fraction < GameRules.fractionsQuantity; fraction++) {
                if (fraction == GameRules.NEUTRAL_FRACTION) continue;
                Hex hex = findGoodPlaceForNewProvince();
                if (hex == null) continue;

                hex.setFraction(fraction);
                spawnProvince(hex, 2);
            }
        }
    }


    private void makeSingleHexesIntoProvinces() {
        for (Hex activeHex : getActiveHexes()) {
            if (activeHex.isNeutral()) continue;
            if (activeHex.numberOfFriendlyHexesNearby() > 0) continue;
            int c = 3;
            for (int i = 0; i < 6; i++) {
                Hex adjHex = activeHex.getAdjacentHex(i);
                if (!adjHex.active || !adjHex.isNeutral()) continue;
                adjHex.fraction = activeHex.fraction;
                c--;
                if (c == 0) break;
            }
        }
    }


    @Override
    protected void applyBalanceMeasures() {
        double[] changesArray = getChangesArray();
        if (changesArray == null) return;
        applyChanges(changesArray);
    }


    private double[] getChangesArray() {
        switch (GameRules.fractionsQuantity) {
            default:
                return null;
            case 2:
                return new double[]{-0.4, 0.3};
            case 3:
                return new double[]{-0.5, 0.2, 0.4};
            case 4:
                return new double[]{-0.6, 0.12, 0.3, 0.6};
            case 5:
                return new double[]{-0.5, -0.35, 0.15, 0.32, 0.5};
            case 6:
                return new double[]{-0.6, -0.75, 0.15, 0.25, 0.4, 0.6};
            case 7:
                return new double[]{-0.4, -0.9, 0.2, 0.3, 0.45, 0.6, 0.8};
        }
    }


    private void applyChanges(double[] changes) {
        for (int i = 0; i < changes.length; i++) {
            if (changes[i] == 0) continue;

            if (changes[i] > 0) {
                giveAdvantageToPlayer(i, changes[i]);
            } else {
                giveDisadvantageToPlayer(i, changes[i]);
            }
        }
    }


    private void newButBadBalanceMeasures() {
        double adv_start = 0.3;
        double adv_delta = adv_start / GameRules.fractionsQuantity;
        adv_delta /= 2;
        adv_delta += 0.01;
        double dis_start = 0.25;
        double dis_delta = 0.15;

        double adv = adv_start;
        for (int fraction = GameRules.fractionsQuantity - 1; fraction >= 0; fraction--) {
            giveAdvantageToPlayer(fraction, adv);
            adv -= adv_delta;
            if (adv <= 0) break;
        }

        double dis = dis_start;
        for (int fraction = 0; fraction < GameRules.fractionsQuantity; fraction++) {
            giveDisadvantageToPlayer(fraction, dis);
            dis += dis_delta;
            if (fraction > GameRules.fractionsQuantity / 3) break;
        }
    }


    @Override
    protected void decreaseProvince(ArrayList<Hex> provinceList, double power) {
        int num = (int) (power * provinceList.size());
        for (int i = 0; i < num; i++) {
            Hex hex = findHexToExcludeFromProvince(provinceList);
            provinceList.remove(hex);
            hex.fraction = GameRules.NEUTRAL_FRACTION;
        }
    }


    @Override
    protected void spawnProvince(Hex spawnHex, int startingPotential) {
        spawnHex.genPotential = startingPotential;
        ArrayList<Hex> propagationList = new ArrayList<Hex>();
        propagationList.add(spawnHex);
        while (propagationList.size() > 0) {
            Hex hex = propagationList.get(0);
            propagationList.remove(0);
            if (random.nextInt(startingPotential) > hex.genPotential) continue;
            hex.fraction = spawnHex.fraction;
            if (hex.genPotential == 0) continue;
            for (int i = 0; i < 6; i++) {
                Hex adjHex = hex.getAdjacentHex(i);
                if (!propagationList.contains(adjHex) && adjHex.active && adjHex.fraction == GameRules.NEUTRAL_FRACTION) {
                    adjHex.genPotential = hex.genPotential - 1;
                    propagationList.add(adjHex);
                }
            }
        }
    }


    @Override
    protected void reduceProvinceSize(ArrayList<Hex> provinceList) {
        while (provinceList.size() > SMALL_PROVINCE_SIZE) {
            Hex hex = findHexToExcludeFromProvince(provinceList);
            provinceList.remove(hex);
            hex.fraction = GameRules.NEUTRAL_FRACTION;
        }
    }


    @Override
    protected boolean activateHex(Hex hex, int fraction) {
        if (hex.active) return false;
        hex.active = true;
        hex.setFraction(GameRules.NEUTRAL_FRACTION);
        ListIterator activeIterator = getActiveHexes().listIterator();
        activeIterator.add(hex);
        return true;
    }


    Hex findGoodPlaceForNewProvince() {
        if (allHexesAreNeutral()) {
            return getRandomFreeHex();
        }

        prepareHexesToFindNewProvincePlace();

        boolean expanded;
        int step = 0;
        while (true) {
            expanded = false;
            for (Hex hex : getActiveHexes()) {
                if (hex.moveZoneNumber != step) continue;
                for (int dir = 0; dir < 6; dir++) {
                    Hex adj = hex.getAdjacentHex(dir);
                    if (adj == null) continue;
                    if (adj.isNullHex()) continue;
                    if (!adj.active) continue;
                    if (adj.moveZoneNumber != -1) continue;

                    adj.moveZoneNumber = step + 1;
                    expanded = true;
                }
            }

            if (!expanded) break;
            step++;
        }

        return findHexWithHighestMoveZoneNumber();
    }


    private Hex findHexWithHighestMoveZoneNumber() {
        Hex result = null;

        for (Hex hex : getActiveHexes()) {
            if (result == null || hex.moveZoneNumber > result.moveZoneNumber) {
                result = hex;
            }
        }

        return result;
    }


    private void prepareHexesToFindNewProvincePlace() {
        for (Hex hex : getActiveHexes()) {
            if (hex.isNeutral()) {
                hex.moveZoneNumber = -1;
                continue;
            }

            hex.moveZoneNumber = 0;
        }
    }


    private ArrayList<Hex> getActiveHexes() {
        return gameController.fieldManager.activeHexes;
    }


    private boolean allHexesAreNeutral() {
        if (!flagNeutrals) return false;

        for (Hex activeHex : getActiveHexes()) {
            if (activeHex.isNeutral()) continue;

            flagNeutrals = false;
            return false;
        }

        return true;
    }


    protected Hex getRandomFreeHex() {
        return getActiveHexes().get(random.nextInt(getActiveHexes().size()));
    }


    protected int getProvincesQuantity() {
        if (GameRules.genProvinces > 0) return GameRules.genProvinces;

        switch (gameController.levelSizeManager.levelSize) {
            default:
            case LevelSize.SMALL:
                return 1;
            case LevelSize.MEDIUM:
                return 2;
            case LevelSize.BIG:
                return 3;
            case LevelSize.HUGE:
                return 4;
            case LevelSize.GRAND: return 6;
            case LevelSize.VAST: return 10;
            case LevelSize.WORLD: return 16;
        }
    }
}
