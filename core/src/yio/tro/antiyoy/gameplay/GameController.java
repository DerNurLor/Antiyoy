package yio.tro.antiyoy.gameplay;

import yio.tro.antiyoy.SettingsManager;
import yio.tro.antiyoy.YioGdxGame;
import yio.tro.antiyoy.ai.AbstractAi;
import yio.tro.antiyoy.ai.AiFactory;
import yio.tro.antiyoy.gameplay.campaign.CampaignProgressManager;
import yio.tro.antiyoy.gameplay.data_storage.DecodeManager;
import yio.tro.antiyoy.gameplay.data_storage.EncodeManager;
import yio.tro.antiyoy.gameplay.data_storage.GameSaver;
import yio.tro.antiyoy.gameplay.data_storage.ImportManager;
import yio.tro.antiyoy.gameplay.editor.EditorSaveSystem;
import yio.tro.antiyoy.gameplay.editor.LevelEditorManager;
import yio.tro.antiyoy.gameplay.highlight.HighlightManager;
import yio.tro.antiyoy.gameplay.loading.LoadingManager;
import yio.tro.antiyoy.gameplay.loading.LoadingParameters;
import yio.tro.antiyoy.gameplay.loading.LoadingType;
import yio.tro.antiyoy.gameplay.messages.MessagesManager;
import yio.tro.antiyoy.gameplay.replays.ReplayManager;
import yio.tro.antiyoy.gameplay.rules.GameRules;
import yio.tro.antiyoy.gameplay.rules.Ruleset;
import yio.tro.antiyoy.gameplay.rules.RulesetGeneric;
import yio.tro.antiyoy.gameplay.rules.RulesetSlay;
import yio.tro.antiyoy.gameplay.touch_mode.TouchMode;
import yio.tro.antiyoy.menu.ButtonYio;
import yio.tro.antiyoy.menu.scenes.Scenes;
import yio.tro.antiyoy.stuff.Fonts;
import yio.tro.antiyoy.stuff.GraphicsYio;
import yio.tro.antiyoy.stuff.PointYio;
import yio.tro.antiyoy.stuff.Yio;

import java.util.ArrayList;
import java.util.Random;


public class GameController {

    public DebugActionsManager debugActionsManager;
    public YioGdxGame yioGdxGame;

    public final SelectionManager selectionManager;
    public final FieldManager fieldManager;
    public CameraController cameraController;
    public final AiFactory aiFactory;

    public Random random, predictableRandom;
    public boolean letsUpdateCacheByAnim;
    public boolean updateWholeCache;
    public long currentTime;
    public boolean checkToMarch;
    public boolean ignoreMarch;
    public int turn;
    private int leagueRounds;
    private boolean leagueNextPending, leagueFinished;
    private final long[] leagueAiNanos = new long[GameRules.MAX_FRACTIONS_QUANTITY];
    private final int[] leagueAiTurns = new int[GameRules.MAX_FRACTIONS_QUANTITY];
    private final int[] leagueBankruptcies = new int[GameRules.MAX_FRACTIONS_QUANTITY];

    public boolean isLeagueFinished() { return leagueFinished; }
    public int getLeagueRounds() { return leagueRounds; }
    private long timeToUpdateCache;
    boolean readyToEndTurn;
    boolean proposedSurrender;
    public boolean backgroundVisible;
    private ArrayList<AbstractAi> aiList;
    public ArrayList<Unit> unitList;
    public int marchDelay;
    public int playersNumber;
    public String balanceString;
    public String currentPriceString;
    public LoadingParameters initialParameters;
    public float priceStringWidth;
    public MapGenerator mapGeneratorSlay;
    public MapGeneratorGeneric mapGeneratorGeneric;
    public Unit jumperUnit;
    public MatchStatistics matchStatistics;
    public GameSaver gameSaver;
    public Forefinger forefinger;
    public TutorialScript tutorialScript;
    public LevelEditorManager levelEditorManager;
    public int currentTouchCount;
    private final boolean[] fingerActive = new boolean[32];
    private final float[] fingerX = new float[32], fingerY = new float[32];
    private boolean multiTouchGesture;
    public int getTouchPointer(int ordinal) {
        for(int i=0;i<fingerActive.length;i++) if(fingerActive[i] && ordinal--==0)return i;
        return -1;
    }
    public float getTouchX(int pointer){return fingerX[pointer];}
    public float getTouchY(int pointer){return fingerY[pointer];}
    public Ruleset ruleset;
    ClickDetector clickDetector;
    public PointYio touchPoint;
    public PointYio convertedTouchPoint;
    public SnapshotManager snapshotManager;
    public SpeedManager speedManager;
    public ReplayManager replayManager;
    public NamingManager namingManager;
    public SkipLevelManager skipLevelManager;
    public LevelSizeManager levelSizeManager;
    public ColorsManager colorsManager;
    public EncodeManager encodeManager;
    public DecodeManager decodeManager;
    public ImportManager importManager;
    public EditorSaveSystem editorSaveSystem;
    public TouchMode touchMode;
    ArrayList<TouchMode> dyingTms;
    public MessagesManager messagesManager;
    public HighlightManager highlightManager;
    public FinishGameManager finishGameManager;
    private boolean readyToApplyDebugPause;


    public GameController(YioGdxGame yioGdxGame) {
        this.yioGdxGame = yioGdxGame;
        random = new Random();
        predictableRandom = new Random(0);
        CampaignProgressManager.getInstance();
        selectionManager = new SelectionManager(this);
        marchDelay = 500;
        cameraController = new CameraController(this);
        unitList = new ArrayList<>();
        dyingTms = new ArrayList<>();

        editorSaveSystem = new EditorSaveSystem(this);
        decodeManager = new DecodeManager(this);
        importManager = new ImportManager(this);
        encodeManager = new EncodeManager(this);
        colorsManager = new ColorsManager(this);
        mapGeneratorSlay = new MapGenerator(this);
        convertedTouchPoint = new PointYio();
        mapGeneratorGeneric = new MapGeneratorGeneric(this);
        aiList = new ArrayList<>();
        initialParameters = new LoadingParameters();
        touchPoint = new PointYio();
        snapshotManager = new SnapshotManager(this);
        fieldManager = new FieldManager(this);
        jumperUnit = new Unit(this, fieldManager.nullHex, 0);
        speedManager = new SpeedManager(this);
        replayManager = new ReplayManager(this);
        namingManager = new NamingManager(this);
        levelSizeManager = new LevelSizeManager(this);

        matchStatistics = new MatchStatistics();
        gameSaver = new GameSaver(this);
        forefinger = new Forefinger(this);
        levelEditorManager = new LevelEditorManager(this);
        aiFactory = new AiFactory(this);
        debugActionsManager = new DebugActionsManager(this);
        clickDetector = new ClickDetector();
        skipLevelManager = new SkipLevelManager(this);
        messagesManager = new MessagesManager(this);
        highlightManager = new HighlightManager(this);
        finishGameManager = new FinishGameManager(this);

        LoadingManager.getInstance().setGameController(this);
        TouchMode.createModes(this);
        touchMode = null;
    }


    void takeAwaySomeMoneyToAchieveBalance() {
        // so the problem is that all players except first
        // get income in the first turn
        updateRuleset();
        for (Province province : fieldManager.provinces) {
            if (province.getFraction() == 0) continue; // first player is not getting income at first turn
            province.money -= province.getOperatingProfit(false);
        }
    }


    private void checkForAloneUnits() {
        for (int i = unitList.size() - 1; i >= 0; i--) {
            Unit unit = unitList.get(i);
            if (isCurrentTurn(unit.getFraction()) && unit.currentHex.numberOfFriendlyHexesNearby() == 0) {
                fieldManager.killUnitByStarvation(unit.currentHex);
            }
        }
    }


    private void checkForBankrupts() {
        for (Province province : fieldManager.provinces) {
            if (isCurrentTurn(province.getFraction())) {
                if (province.money < 0) {
                    if (GameRules.leagueMode && turn >= 0 && turn < leagueBankruptcies.length) leagueBankruptcies[turn]++;
                    if(yio.tro.antiyoy.ai.neural.NeuralRuntime.session!=null)
                        yio.tro.antiyoy.ai.neural.NeuralRuntime.session.events.add(turn,yio.tro.antiyoy.ai.neural.TrainingEvents.Kind.BANKRUPTCY,1);
                    province.money = 0;
                    fieldManager.killEveryoneByStarvation(province);
                }
            }
        }
    }


    public void move() {
        if (leagueNextPending) {
            // Loading is deferred to the next normal game-loop iteration.
            LoadingParameters next = new LoadingParameters();
            next.copyFrom(initialParameters);
            next.leagueMatchIndex++;
            next.fiscalPolicyCode = 0;
            next.countryLedger = "";
            leagueNextPending = false;
            LoadingManager.getInstance().startGame(next);
            return;
        }
        updateCurrentTime();
        matchStatistics.increaseTimeCount();
        cameraController.move();

        finishGameManager.checkImmediateConquest();
        checkForAiToMove();
        finishGameManager.checkImmediateConquest();
        checkToEndTurn();
        checkToUpdateCacheByAnim();

        doCheckAnimHexes();

        moveCheckToMarch();
        moveUnits();
        fieldManager.move();
        selectionManager.moveSelections();

        jumperUnit.moveJumpAnim();
        fieldManager.moveZoneManager.move();
        selectionManager.getBlackoutFactor().move();
        selectionManager.moveDefenseTips();
        levelEditorManager.move();

        fieldManager.moveZoneManager.checkToClear();
        selectionManager.tipFactor.move();
        moveTouchMode();

        fieldManager.moveResponseAnimHex();
        moveTutorialStuff();
        namingManager.move();
        skipLevelManager.move();
        messagesManager.move();
        highlightManager.move();
    }


    private void moveTouchMode() {
        if (touchMode != null) {
            touchMode.move();
        }

        for (int i = dyingTms.size() - 1; i >= 0; i--) {
            TouchMode dtm = dyingTms.get(i);
            dtm.move();
            if (dtm.isReadyToBeRemoved()) {
                dyingTms.remove(dtm);
            }
        }
    }


    private void updateCurrentTime() {
        currentTime = System.currentTimeMillis();
    }


    private void doCheckAnimHexes() {
        if (!fieldManager.letsCheckAnimHexes) return;
        if (currentTime <= fieldManager.timeToCheckAnimHexes) return;
        if (!doesCurrentTurnEndDependOnAnimHexes()) return;

        fieldManager.checkAnimHexes();
    }


    private void moveTutorialStuff() {
        if (GameRules.tutorialMode) {
            forefinger.move();
            tutorialScript.move();
        }
    }


    private void checkForAiToMove() {
        if (leagueFinished || readyToEndTurn || finishGameManager.isFinished()) return;

        if (GameRules.replayMode) {
            replayManager.performStep();
            return; // AI can't do anything by itself in replays
        }

        if (isPlayerTurn()) return;
        performAiMove();
    }


    private void performAiMove() {
        long start = GameRules.leagueMode ? System.nanoTime() : 0;
        yio.tro.antiyoy.ai.neural.NeuralRuntime.Session session=yio.tro.antiyoy.ai.neural.NeuralRuntime.session;
        if(session!=null&&session.events.active())session.buildingDefense.survived(turn,session.events);
        aiList.get(turn).perform();
        if(session!=null&&session.events.active())session.buildingDefense.remember(this,turn);
        if (GameRules.leagueMode && turn >= 0 && turn < leagueAiNanos.length) {
            leagueAiNanos[turn] += System.nanoTime() - start;
            leagueAiTurns[turn]++;
        }
        updateCacheOnceAfterSomeTime();
        applyReadyToEndTurn();
    }


    public void applyReadyToEndTurn() {
        readyToEndTurn = true;
    }


    public void onInitialSnapshotRecreated() {
        turn = 0;
        readyToEndTurn = false;
        prepareCertainUnitsToMove();
    }


    private void moveUnits() {
        for (Unit unit : unitList) {
            unit.moveJumpAnim();
            unit.move();
        }
    }


    public void setIgnoreMarch(boolean ignoreMarch) {
        this.ignoreMarch = ignoreMarch;
    }


    private void moveCheckToMarch() {
        if (!SettingsManager.longTapToMove) return;
        if (ignoreMarch) return;
        if (!checkToMarch) return;
        if (!checkConditionsToMarch()) return;

        checkToMarch = false;
        fieldManager.updateFocusedHex();
        selectionManager.setSelectedUnit(null);
        if (fieldManager.focusedHex != null && fieldManager.focusedHex.active) {
            fieldManager.marchUnitsToHex(fieldManager.focusedHex);
        }
    }


    boolean checkConditionsToMarch() {
        if (currentTouchCount != 1) return false;
        if (currentTime - cameraController.touchDownTime <= marchDelay) return false;
        if (!cameraController.touchedAsClick()) return false;

        return true;
    }


    private void checkToUpdateCacheByAnim() {
        if (!isReadyToUpdateCache()) return;

        letsUpdateCacheByAnim = false;

        updateCache();
        updateFogOfWar();

        updateWholeCache = false;
    }


    private boolean isReadyToUpdateCache() {
        if (!letsUpdateCacheByAnim) return false;
        if (currentTime <= timeToUpdateCache) return false;
        if (!doesCurrentTurnEndDependOnAnimHexes()) return false;
        if (isSomethingMoving()) return false;

        return true;
    }


    private void updateFogOfWar() {
        if (!GameRules.fogOfWarEnabled) return;

        fieldManager.fogOfWarManager.updateFog();
    }


    private void updateCache() {
        if (updateWholeCache) {
            yioGdxGame.gameView.updateCacheLevelTextures();
        } else {
            yioGdxGame.gameView.updateCacheNearAnimHexes();
        }
    }


    private boolean canEndTurn() {
        if (finishGameManager.isFinished()) return false;
        if (isInEditorMode()) return false;
        if (!readyToEndTurn) return false;
        if (!cameraController.checkConditionsToEndTurn()) return false;
        if (speedManager.getSpeed() == SpeedManager.SPEED_PAUSED) return false;

        if (doesCurrentTurnEndDependOnAnimHexes()) {
            return fieldManager.animHexes.size() == 0;
        } else {
            return true;
        }
    }


    private boolean doesCurrentTurnEndDependOnAnimHexes() {
        if (DebugFlags.testMode) return false;
        if (isPlayerTurn()) return true;

        if (speedManager.getSpeed() == SpeedManager.SPEED_FAST_FORWARD) {
            return isCurrentTurn(0);
        }

        return true;
    }


    public boolean haveToAskToEndTurn() {
        if (GameRules.tutorialMode) return false;

        return SettingsManager.cautiosEndTurnEnabled && fieldManager.atLeastOneUnitIsReadyToMove();
    }


    private void checkToEndTurn() {
        if (!canEndTurn()) return;

        HumanExperience.commit(HumanExperience.before(this,NeuralLegalActions.END,null,null,null));
        int reviewActor=turn;
        readyToEndTurn = false;
        endTurnActions();
        if (leagueNextPending || leagueFinished || finishGameManager.isFinished()) return;
        turn = getNextTurnIndex();
        turnStartActions();
        MatchReview.turnEnded(this,reviewActor);
    }


    public void prepareCertainUnitsToMove() {
        for (Unit unit : unitList) {
            if (!isUnitValidForMovement(unit)) continue;
            unit.setReadyToMove(true);
            unit.startJumping();
        }
    }


    public boolean isUnitValidForMovement(Unit unit) {
        if (!isCurrentTurn(unit.getFraction())) return false;
        if (unit.currentHex.numberOfFriendlyHexesNearby() == 0) return false;
        return true;
    }


    public void stopAllUnitsFromJumping() {
        for (Unit unit : unitList) {
            unit.stopJumping();
        }
    }


    private void checkToEndGame() {
        finishGameManager.perform();
    }


    public static int maxNumberFromArray(int array[]) {
        int max = array[0];
        for (int i = 1; i < array.length; i++) {
            if (array[i] > max) max = array[i];
        }
        return max;
    }


    public void forceGameEnd() {
        int playerHexCount[] = fieldManager.getPlayerHexCount();
        int maxNumber = maxNumberFromArray(playerHexCount);
        int winnerFraction = 0;
        for (int i = 0; i < playerHexCount.length; i++) {
            if (maxNumber == playerHexCount[i]) {
                winnerFraction = i;
                break;
            }
        }

        fieldManager.clearProvincesList();
        ArrayList<Hex> hexList = new ArrayList<>();
        for (Hex activeHex : fieldManager.activeHexes) {
            if (activeHex.fraction == winnerFraction) {
                hexList.add(activeHex);
                break;
            }
        }
        fieldManager.provinces.add(new Province(this, hexList));

        checkToEndGame();
    }


    public void resetCurrentTouchCount() {
        currentTouchCount = 0;
        java.util.Arrays.fill(fingerActive,false);
        multiTouchGesture=false;
    }


    public void resetProgress() {
        CampaignProgressManager.getInstance().resetProgress();

        yioGdxGame.selectedLevelIndex = 1;
    }


    private void endTurnActions() {
        if (GameRules.leagueMode) {
            updateLeague();
        } else checkToEndGame();
        if (leagueNextPending || leagueFinished || finishGameManager.isFinished()) {
            replayManager.onTurnEnded();
            return;
        }
        ruleset.onTurnEnd();
        replayManager.onTurnEnded();
        fieldManager.diplomacyManager.onTurnEnded();

        for (Unit unit : unitList) {
            unit.setReadyToMove(false);
            unit.stopJumping();
        }
        checkToApplyDebugPause();
    }


    private void updateLeague() {
        if (leagueNextPending || leagueFinished || GameRules.replayMode) return;
        if (getNextTurnIndex() == 0) leagueRounds++;
        int n = GameRules.MAX_FRACTIONS_QUANTITY;
        int[] provinces = new int[n], territory = new int[n];
        long[] treasury = new long[n], profit = new long[n];
        for (Province province : fieldManager.provinces) {
            int f=province.getFraction();
            if (f<0 || f>=n || f==GameRules.NEUTRAL_FRACTION) continue;
            provinces[f]++;
            territory[f]+=province.hexList.size();
            treasury[f]+=province.money;
        }
        if (yio.tro.antiyoy.ai.LeaguePolicy.aliveCount(provinces, GameRules.NEUTRAL_FRACTION)>1 &&
                leagueRounds<yio.tro.antiyoy.ai.LeaguePolicy.MAX_ROUNDS) return;
        // Only calculate the full economic snapshot when a match has actually ended.
        for (Province province : fieldManager.provinces) {
            int f=province.getFraction();
            if (f>=0 && f<n && f!=GameRules.NEUTRAL_FRACTION) profit[f]+=province.getProfit();
        }
        int winner=yio.tro.antiyoy.ai.LeaguePolicy.winner(provinces, GameRules.NEUTRAL_FRACTION);
        StringBuilder rows=new StringBuilder();
        for (int f=0;f<GameRules.fractionsQuantity && f<n;f++) {
            if (f==GameRules.NEUTRAL_FRACTION) continue;
            int profile=yio.tro.antiyoy.ai.LeaguePolicy.profile(f,GameRules.NEUTRAL_FRACTION,GameRules.leagueMatchIndex);
            rows.append(initialParameters.leagueSeriesId).append(',').append(GameRules.leagueMatchIndex+1).append(',')
                    .append(initialParameters.campaignLevelIndex).append(',').append(leagueRounds).append(',')
                    .append(f).append(',').append(profile).append(',').append(territory[f]).append(',')
                    .append(provinces[f]).append(',').append(treasury[f]).append(',').append(profit[f]).append(',')
                    .append(GameRules.countryLedger.debt(f)).append(',')
                    .append(leagueBankruptcies[f]).append(',').append(leagueAiNanos[f]/1000000L).append(',')
                    .append(leagueAiTurns[f]).append(',')
                    .append(winner<0 ? "draw" : winner==f ? "win" : "loss").append('\n');
        }
        try {
            com.badlogic.gdx.files.FileHandle file=com.badlogic.gdx.Gdx.files.local("antiyoy-league-v031.csv");
            if (!file.exists()) file.writeString("series,match,seed,rounds,faction,profile,lands,provinces,treasury,profit,debt,bankruptcies,ai_ms,ai_turns,result\n", false);
            file.writeString(rows.toString(), true);
        } catch (RuntimeException ex) {
            System.out.println("League CSV write failed: "+ex.getMessage());
        }
        System.out.println("Antiyoy League result:\n"+rows);
        if (GameRules.leagueMatchIndex+1<yio.tro.antiyoy.ai.LeaguePolicy.MATCHES) leagueNextPending=true;
        else {
            leagueFinished=true;
            speedManager.setSpeed(SpeedManager.SPEED_PAUSED);
        }
    }

    private void checkToApplyDebugPause() {
        if (!DebugFlags.pauseAfterEachTurn) return;
        if (!readyToApplyDebugPause) return;
        if (speedManager.getSpeed() == SpeedManager.SPEED_PAUSED) return;
        readyToApplyDebugPause = false;
        speedManager.applyPause();
    }


    private void turnStartActions() {
        selectionManager.deselectAll();

        if (isCurrentTurn(0)) {
            matchStatistics.onTurnMade();
            if (playersNumber == 1) {
                GlobalStatistics.getInstance().updateByMatchStatistics(matchStatistics);
            }
            fieldManager.expandTrees();
            readyToApplyDebugPause = true;
        }

        prepareCertainUnitsToMove();
        fieldManager.transformGraves(); // this must be called before 'check for bankrupts' and after 'expand trees'
        collectTributesAndPayTaxes();
        checkForStarvation();

        checkToUpdateCacheTextures();

        if (isPlayerTurn()) {
            resetCurrentTouchCount();
            snapshotManager.onTurnStart();
            jumperUnit.startJumping();
            checkToSkipTurn();
            fieldManager.fogOfWarManager.updateFog();
        } else {
            for (Hex animHex : fieldManager.animHexes) {
                animHex.animFactor.setValues(1, 0);
            }
        }

        fieldManager.diplomacyManager.onTurnStarted();
        replayManager.recordTreasuries();
        fieldManager.checkToFocusCameraOnCurrentPlayer();

        checkToAutoSave();
    }


    private void checkToUpdateCacheTextures() {
        if (!isCurrentTurn(0)) return;

        yioGdxGame.gameView.updateCacheLevelTextures();
    }


    private void checkToSkipTurn() {
        if (fieldManager.numberOfProvincesWithFraction(turn) != 0) return;
        onEndTurnButtonPressed();
    }


    private void checkForStarvation() {
        if (GameRules.replayMode) return;

        checkForBankrupts();
        checkForAloneUnits();
    }


    public void checkToAutoSave() {
        if (!SettingsManager.autosave) return;
        if (turn != 0) return;
        if (playersNumber <= 0) return;

        performAutosave();
    }


    private void collectTributesAndPayTaxes() {
        if (GameRules.usesNationalEconomy()) {
            collectNationalEconomy();
            return;
        }
        for (Province province : fieldManager.provinces) {
            if (isCurrentTurn(province.getFraction())) province.money += province.getProfit();
        }
    }

    private void collectNationalEconomy() {
        yio.tro.antiyoy.gameplay.rules.CountryLedger ledger = GameRules.countryLedger;
        long food = 0, materials = 0;
        int due = ledger.interest(turn), paid = 0, lands = 0, prefix = 0;
        ArrayList<Province> nation = new ArrayList<>();
        java.util.IdentityHashMap<Hex,Province> ownership = null;
        for (Province province : fieldManager.provinces) {
            if (!isCurrentTurn(province.getFraction())) continue;
            nation.add(province);
            lands += province.hexList.size();
        }
        // All quotas use the identical pre-turn inventory; no province can consume it twice.
        for (Province province : nation) {
            int area=province.hexList.size(), policy=province.getFiscalPolicy();
            yio.tro.antiyoy.gameplay.rules.ResourceEconomy.Budget raw=province.getRawResourceBudget(policy,true);
            yio.tro.antiyoy.gameplay.rules.StockEconomy.Settlement stocks=
                    yio.tro.antiyoy.gameplay.rules.StockEconomy.settle(area,
                            yio.tro.antiyoy.gameplay.rules.CountryLedger.share(ledger.food(turn),prefix,area,lands),
                            yio.tro.antiyoy.gameplay.rules.CountryLedger.share(ledger.materials(turn),prefix,area,lands),
                            raw.foodBalance,raw.materialBalance,policy);
            prefix+=area;
            long next=(long)province.money+province.getIncome()-province.getTaxes()+province.getCommerceIncome()
                    -province.getAdministrationCost()+province.getDotations()+raw.withMarket(stocks.market).net();
            province.money=(int)Math.max(Integer.MIN_VALUE,Math.min(Integer.MAX_VALUE,next));
            if (province.money>=0 && !GameRules.replayMode && GameRules.diplomacyEnabled &&
                    (stocks.food.imported>0 || stocks.materials.imported>0)) {
                if (ownership==null) {
                    ownership=new java.util.IdentityHashMap<>();
                    for (Province owner : fieldManager.provinces) {
                        for (Hex hex : owner.hexList) ownership.put(hex,owner);
                    }
                }
                settleAllianceImports(province,stocks.food.imported,stocks.materials.imported,ownership);
            }
            food+=stocks.food.stock;
            materials+=stocks.materials.stock;
        }
        // Allocate expected interest by land, then cover unpaid shares with solvent provinces.
        prefix=0;
        for (Province province : nation) {
            int area=province.hexList.size();
            int quota=yio.tro.antiyoy.gameplay.rules.CountryLedger.share(due,prefix,area,lands);
            prefix+=area;
            int contribution=Math.min(due-paid,Math.min(Math.max(0,province.money),quota));
            province.money-=contribution;
            paid+=contribution;
        }
        for (Province province : nation) {
            int contribution=Math.min(due-paid,Math.max(0,province.money));
            province.money-=contribution;
            paid+=contribution;
            if (paid==due) break;
        }
        ledger.setStocks(turn,food,materials);
        if (!nation.isEmpty()) ledger.settleInterest(turn,paid);
    }


    void updateCacheOnceAfterSomeTime() {
        letsUpdateCacheByAnim = true;
        timeToUpdateCache = System.currentTimeMillis() + 30;
    }


    private void settleAllianceImports(Province buyer, int food, int materials,
                                       java.util.IdentityHashMap<Hex,Province> ownership) {
        yio.tro.antiyoy.gameplay.rules.CountryLedger ledger = GameRules.countryLedger;
        yio.tro.antiyoy.gameplay.diplomacy.DiplomacyManager manager=fieldManager.diplomacyManager;
        yio.tro.antiyoy.gameplay.diplomacy.DiplomaticEntity me=manager.getEntity(buyer.getFraction());
        if (me==null || !me.alive) return;
        // Discover the actual adjacent foreign provinces, without scanning the whole map for every partner.
        java.util.HashSet<Province> seen=new java.util.HashSet<>();
        ArrayList<Province> sellers=new ArrayList<>();
        for (Hex hex : buyer.hexList) {
            for (int direction=0;direction<6;direction++) {
                Hex neighbor=hex.getAdjacentHex(direction);
                if (neighbor==null || !neighbor.active || neighbor.fraction==buyer.getFraction() ||
                        neighbor.fraction==GameRules.NEUTRAL_FRACTION) continue;
                yio.tro.antiyoy.gameplay.diplomacy.DiplomaticEntity partner=manager.getEntity(neighbor.fraction);
                if (partner==null || !partner.alive || me.getRelation(partner)!=
                        yio.tro.antiyoy.gameplay.diplomacy.DiplomaticRelation.FRIEND) continue;
                Province seller=ownership.get(neighbor);
                if (seller!=null && seen.add(seller)) sellers.add(seller);
            }
        }
        // Stable ordering prevents a change in adjacency iteration from changing financial results.
        java.util.Collections.sort(sellers, (a,b)->{
            Hex x=a.getCapital(), y=b.getCapital();
            int col=Integer.compare(x.index1,y.index1);
            return col!=0 ? col : Integer.compare(x.index2,y.index2);
        });
        for (Province seller : sellers) {
            if (food<=0 && materials<=0) break;
            int faction=seller.getFraction(), lands=seller.getCountryLands();
            yio.tro.antiyoy.gameplay.rules.AlliedTrade.Sale sale=
                yio.tro.antiyoy.gameplay.rules.AlliedTrade.offer(ledger.food(faction),ledger.materials(faction),lands,
                        food,materials, (long)Integer.MAX_VALUE-seller.money);
            if (sale.payment==0) continue;
            ledger.setStocks(faction,ledger.food(faction)-sale.food,ledger.materials(faction)-sale.materials);
            seller.money+=sale.payment;
            food-=sale.food; materials-=sale.materials;
        }
    }


    public void onEndTurnButtonPressed() {
        cameraController.onEndTurnButtonPressed();

        if (!isPlayerTurn()) return;

        if (isInMultiplayerMode()) {
            endTurnInMultiplayerMode();
        } else {
            applyReadyToEndTurn();
        }
    }


    private void endTurnInMultiplayerMode() {
        if (!SettingsManager.cautiosEndTurnEnabled) {
            applyReadyToEndTurn();
            return;
        }

        Scenes.sceneTurnStartDialog.create();

        int nextTurnIndex = turn;
        while (fieldManager.hasAtLeastOneProvince()) {
            nextTurnIndex = getNextTurnIndex(nextTurnIndex);
            if (isPlayerTurn(nextTurnIndex) && fieldManager.numberOfProvincesWithFraction(nextTurnIndex) > 0) {
                break;
            }
        }

        Scenes.sceneTurnStartDialog.dialog.setColor(getColorByFraction(nextTurnIndex));
    }


    public boolean isInMultiplayerMode() {
        return playersNumber > 1;
    }


    public void defaultValues() {
        HumanExperience.invalidate(this,"reset");
        leagueRounds=0;
        leagueNextPending=false;
        leagueFinished=false;
        java.util.Arrays.fill(leagueAiNanos,0);
        java.util.Arrays.fill(leagueAiTurns,0);
        java.util.Arrays.fill(leagueBankruptcies,0);
        resetCurrentTouchCount();
        cameraController.defaultValues();
        ignoreMarch = false;
        readyToEndTurn = false;
        fieldManager.defaultValues();
        selectionManager.defaultValues();
        turn = 0;
        jumperUnit.startJumping();

        matchStatistics.defaultValues();
        speedManager.defaultValues();
        replayManager.defaultValues();
        GameRules.defaultValues();
        namingManager.defaultValues();
        skipLevelManager.defaultValues();
        colorsManager.defaultValues();
        levelEditorManager.defaultValues();
        messagesManager.defaultValues();
        finishGameManager.defaultValues();

        proposedSurrender = false;
        backgroundVisible = true;
        readyToApplyDebugPause = true;
        resetTouchMode();
    }


    public void setPlayersNumber(int playersNumber) {
        this.playersNumber = playersNumber;
    }


    public void initTutorial() {
        SettingsManager.fastConstructionEnabled = false;

        if (GameRules.slayRules) {
            tutorialScript = new TutorialScriptSlayRules(this);
        } else {
            tutorialScript = new TutorialScriptGenericRules(this);
        }
        tutorialScript.createTutorialGame();
        GameRules.tutorialMode = true;
    }


    public int convertSliderIndexToColorOffset(int sliderIndex, int fractionsQuantity) {
        if (sliderIndex == 0) { // random
            return predictableRandom.nextInt(Math.min(fractionsQuantity, GameRules.NEUTRAL_FRACTION));
        }
        return sliderIndex - 1;
    }


    public void onEndCreation() {
        snapshotManager.clear();
        fieldManager.createPlayerHexCount();
        updateRuleset();
        createCamera();
        fieldManager.onEndCreation();
        yio.tro.antiyoy.ai.neural.NeuralRuntime.beginMatch();
        aiFactory.createAiList(GameRules.difficulty);
        yio.tro.antiyoy.ai.neural.NeuralRuntime.localMatchCreated(this);
        selectionManager.deselectAll();
        replayManager.onEndCreation();
        namingManager.onEndCreation();
        skipLevelManager.onEndCreation();
        messagesManager.onEndCreation();
        finishGameManager.onEndCreation();
    }


    public void checkToApplyAdditionalData() {
        levelEditorManager.checkToApplyAdditionalData();
        messagesManager.checkToApplyAdditionalData();
        finishGameManager.checkToApplyAdditionalData();
    }


    public void checkToEnableAiOnlyMode() {
        if (playersNumber != 0) return;
        GameRules.aiOnlyMode = true;
    }


    public void updateInitialParameters(LoadingParameters parameters) {
        initialParameters.copyFrom(parameters);
    }


    private void sayArray(int array[]) {
        System.out.print("[ ");
        for (int i = 0; i < array.length; i++) {
            System.out.print(array[i] + " ");
        }
        System.out.println("]");
    }


    public void createCamera() {
        cameraController.createCamera();
    }


    public void debugActions() {
        debugActionsManager.debugActions();
    }


    public boolean areCityNamesEnabled() {
        return SettingsManager.cityNamesEnabled;
    }


    void selectAdjacentHexes(Hex startHex) {
        selectionManager.selectAdjacentHexes(startHex);
    }


    public void addSolidObject(Hex hex, int type) {
        fieldManager.addSolidObject(hex, type);
    }


    public void cleanOutHex(Hex hex) {
        fieldManager.cleanOutHex(hex);
    }


    public int getColorByFraction(int fraction) {
        return colorsManager.getColorByFraction(fraction);
    }


    private void performAutosave() {
        yioGdxGame.saveSystem.performAutosave();
    }


    public boolean changeFiscalPolicy(int fraction, int policy, boolean undoable) {
        if (!GameRules.usesResourceEconomy() || GameRules.replayMode || GameRules.inEditorMode ||
                !isCurrentTurn(fraction) || fraction == GameRules.NEUTRAL_FRACTION || readyToEndTurn) return false;
        int oldCode = GameRules.fiscalPolicyCode;
        int newCode = yio.tro.antiyoy.gameplay.rules.FiscalPolicy.set(oldCode, fraction, policy);
        if (newCode == oldCode) return false;
        if (undoable) {
            if (!isPlayerTurn()) return false;
            takeSnapshot();
        }
        GameRules.fiscalPolicyCode = newCode;
        replayManager.onFiscalPolicyChanged(fraction, policy);
        MatchReview.action(this,fraction,NeuralLegalActions.TAX,null,null);
        return true;
    }

    /** Local treasury receives/pays a nationally backed bank loan. */
    public boolean changeBankLoan(Province province, boolean borrow, boolean undoable) {
        if (!GameRules.usesNationalEconomy() || GameRules.replayMode || GameRules.inEditorMode ||
                readyToEndTurn || province == null || !fieldManager.provinces.contains(province) ||
                !isCurrentTurn(province.getFraction()) || province.getFraction() == GameRules.NEUTRAL_FRACTION ||
                (undoable && !isPlayerTurn())) return false;
        int faction = province.getFraction(), lands = province.getCountryLands();
        yio.tro.antiyoy.gameplay.rules.CountryLedger ledger = GameRules.countryLedger;
        int chunk = ledger.chunk(lands), amount;
        if (borrow) {
            amount = (int)Math.min(chunk, Math.min(ledger.creditRoom(faction, lands),
                    (long)Integer.MAX_VALUE - province.money));
        } else amount = Math.min(chunk, Math.min(ledger.debt(faction), Math.max(0, province.money)));
        if (amount <= 0) return false;
        if (undoable) takeSnapshot();
        if (borrow) province.money += ledger.borrow(faction, lands, amount);
        else province.money -= ledger.repay(faction, amount);
        replayManager.recordTreasuries();
        MatchReview.action(this,faction,borrow?NeuralLegalActions.BORROW:NeuralLegalActions.REPAY,null,province.getCapital());
        return true;
    }

    public void takeSnapshot() {
        snapshotManager.takeSnapshot();
    }


    public int mergedUnitStrength(Unit unit1, Unit unit2) {
        return unit1.strength + unit2.strength;
    }


    public boolean canUnitAttackHex(int unitStrength, int unitFraction, Hex hex) {
        if (!GameRules.diplomacyEnabled) {
            return ruleset.canUnitAttackHex(unitStrength, hex);
        }

        return fieldManager.diplomacyManager.canUnitAttackHex(unitStrength, unitFraction, hex);
    }


    boolean canMergeUnits(int strength1, int strength2) {
        return strength1 + strength2 <= 4;
    }


    public boolean mergeUnits(Hex hex, Unit unit1, Unit unit2) {
        if (!ruleset.canMergeUnits(unit1, unit2)) return false;

        fieldManager.cleanOutHex(unit1.currentHex);
        fieldManager.cleanOutHex(unit2.currentHex);
        Unit mergedUnit = fieldManager.addUnit(hex, mergedUnitStrength(unit1, unit2));
        matchStatistics.onUnitsMerged();
        mergedUnit.setReadyToMove(true);
        if (!unit1.isReadyToMove() || !unit2.isReadyToMove()) {
            mergedUnit.setReadyToMove(false);
            mergedUnit.stopJumping();
        }

        return true;
    }


    void tickleMoneySign() {
        ButtonYio coinButton = yioGdxGame.menuControllerYio.getCoinButton();
        coinButton.appearFactor.setValues(1, 0.13);
        coinButton.appearFactor.appear(4, 1);
    }


    public void restartGame() {
        String initialLevelString = fieldManager.initialLevelString;
        if (initialLevelString != null) {
            gameSaver.legacyImportManager.applyFullLevel(initialParameters, initialLevelString);
        }
        LoadingManager.getInstance().startGame(initialParameters);
    }


    public void undoAction() {
        boolean success = snapshotManager.undoAction();

        if (success) {
            resetCurrentTouchCount();
        }
    }


    public void turnOffEditorMode() {
        GameRules.inEditorMode = false;
    }


    void updateCurrentPriceString() {
        currentPriceString = "$" + selectionManager.getCurrentTipPrice();
        priceStringWidth = GraphicsYio.getTextWidth(Fonts.gameFont, currentPriceString);
    }


    void updateBalanceString() {
        if (fieldManager.selectedProvince == null) return;
        balanceString = fieldManager.selectedProvince.getProfitString();
    }


    public Unit addUnit(Hex hex, int strength) {
        return fieldManager.addUnit(hex, strength);
    }


    boolean isSomethingMoving() {
        for (Hex hex : fieldManager.animHexes) {
            if (hex.containsUnit() && hex.unit.moveFactor.get() < 1) return true;
        }
        if (GameRules.inEditorMode && levelEditorManager.isSomethingMoving()) return true;
        return false;
    }


    public LevelEditorManager getLevelEditor() {
        return levelEditorManager;
    }


    public void touchDown(int screenX, int screenY, int pointer, int button) {
        if(pointer<0||pointer>=fingerActive.length||fingerActive[pointer])return;
        if(currentTouchCount==0)multiTouchGesture=false;
        fingerActive[pointer]=true; fingerX[pointer]=screenX; fingerY[pointer]=screenY;
        touchPoint.set(screenX, screenY);
        currentTouchCount++;
        if(currentTouchCount>1){multiTouchGesture=true;checkToMarch=false;clickDetector.cancel();}
        touchMode.touchDownReaction();
        if(!multiTouchGesture)clickDetector.onTouchDown(touchPoint);
    }


    public void detectAndShowMoveZoneForBuildingUnit(int strength) {
        fieldManager.moveZoneManager.detectAndShowMoveZoneForBuildingUnit(strength);
    }


    public void detectAndShowMoveZoneForFarm() {
        fieldManager.moveZoneManager.detectAndShowMoveZoneForFarm();
    }


    public ArrayList<Hex> detectMoveZone(Hex startHex, int strength) {
        return fieldManager.moveZoneManager.detectMoveZone(startHex, strength);
    }


    public ArrayList<Hex> detectMoveZone(Hex startHex, int strength, int moveLimit) {
        return fieldManager.moveZoneManager.detectMoveZone(startHex, strength, moveLimit);
    }


    public void addAnimHex(Hex hex) {
        fieldManager.addAnimHex(hex);
    }


    Province findProvinceCopy(Province src) {
        return fieldManager.findProvinceCopy(src);
    }


    public Province getProvinceByHex(Hex hex) {
        return fieldManager.getProvinceByHex(hex);
    }


    private int getNextTurnIndex(int currentTurn) {
        int next = currentTurn + 1;

        if (next == GameRules.NEUTRAL_FRACTION) {
            next++;
        }

        if (next >= GameRules.fractionsQuantity) {
            next = 0;
        }

        return next;
    }


    private int getNextTurnIndex() {
        return getNextTurnIndex(turn);
    }


    public boolean isPlayerTurn(int turn) {
        return turn < playersNumber;
    }


    public boolean isPlayerTurn() {
        return isPlayerTurn(turn);
    }


    public boolean isCurrentTurn(int fraction) {
        return turn == fraction;
    }


    public void moveUnit(Unit unit, Hex target, Province unitProvince) {
        if (!unit.isReadyToMove()) {
            System.out.println("Someone tried to move unit that is not ready to move: " + unit);
            if (!GameRules.replayMode) return;
        }

        Hex oldHumanHex=unit.currentHex;
        int reviewKind=target.fraction==unit.getFraction()?(target.containsTree()?NeuralLegalActions.CUT:NeuralLegalActions.MOVE):
            target.fraction==GameRules.NEUTRAL_FRACTION?NeuralLegalActions.NEUTRAL:NeuralLegalActions.ATTACK;
        HumanExperience.Pending human=HumanExperience.before(this,reviewKind,unitProvince,unit,target);
        replayManager.onUnitMoved(unit.currentHex, target);
        if (isMovementPeaceful(unit, target)) {
            moveUnitPeacefully(unit, target);
        } else {
            moveUnitWithAttack(unit, target, unitProvince);
        }

        if(oldHumanHex.unit!=unit&&target.containsUnit()&&target.fraction==turn){
            HumanExperience.commit(human);
            MatchReview.action(this,turn,reviewKind,oldHumanHex,target);
        }
        if (isPlayerTurn()) {
            fieldManager.moveZoneManager.hide();
        }
    }


    private boolean isMovementPeaceful(Unit unit, Hex target) {
        return unit.currentHex.sameFraction(target);
    }


    private void moveUnitWithAttack(Unit unit, Hex destination, Province unitProvince) {
        if (!destination.canBeAttackedBy(unit) || unitProvince == null) {
            System.out.println("Problem in GameController.moveUnitWithAttack");
            Yio.printStackTrace();
            return;
        }

        fieldManager.setHexFraction(destination, turn); // must be called before object in hex destroyed
        fieldManager.cleanOutHex(destination);
        unit.moveToHex(destination);
        unitProvince.addHex(destination);
        if (isPlayerTurn()) {
            fieldManager.selectedHexes.add(destination);
            updateCacheOnceAfterSomeTime();
        }
    }


    private void moveUnitPeacefully(Unit unit, Hex target) {
        if (!target.containsUnit()) {
            unit.moveToHex(target);
        } else {
            mergeUnits(target, unit, target.unit);
        }

        if (isPlayerTurn()) {
            fieldManager.setResponseAnimHex(target);
        }
    }


    public void onClick() {
        touchMode.onClick();
    }


    public void showFocusedHexInConsole() {
        if (!DebugFlags.showFocusedHexInConsole) return;

        Hex focusedHex = fieldManager.focusedHex;
        YioGdxGame.say("" + focusedHex);
    }


    public void setCheckToMarch(boolean checkToMarch) {
        this.checkToMarch = checkToMarch;
    }


    public void setTouchMode(TouchMode touchMode) {
        if (this.touchMode == touchMode) return;

        if (this.touchMode != null) {
            onTmEnd();
        }

        this.touchMode = touchMode;
        touchMode.onModeBegin();

        if (dyingTms.contains(touchMode)) {
            dyingTms.remove(touchMode);
        }
    }


    public void resetTouchMode() {
        if (isInEditorMode()) {
            setTouchMode(TouchMode.tmEditor);
            return;
        }

        setTouchMode(TouchMode.tmDefault);
    }


    private void onTmEnd() {
        touchMode.kill();
        touchMode.onModeEnd();

        if (!dyingTms.contains(touchMode)) {
            dyingTms.add(touchMode);
        }
    }


    public void cancelCurrentTouch(int screenX, int screenY) {
        resetCurrentTouchCount();
        checkToMarch = false;
        ignoreMarch = true;
        if (clickDetector != null) clickDetector.cancel();
        if (touchMode != null && touchMode.isCameraMovementEnabled() && cameraController != null) {
            cameraController.onTouchUp(screenX, screenY);
            cameraController.stop();
        }
    }


    public void touchUp(int screenX, int screenY, int pointer, int button) {
        if(pointer<0||pointer>=fingerActive.length||!fingerActive[pointer])return;
        fingerActive[pointer]=false;
        touchPoint.set(screenX, screenY);
        currentTouchCount--;

        if (currentTouchCount < 0) {
            currentTouchCount = 0;
        }

        touchMode.touchUpReaction();
        clickDetector.onTouchUp(touchPoint);

        if (!multiTouchGesture && currentTouchCount==0 && clickDetector.isClicked()) {
            onClick();
        }
    }


    public void touchDragged(int screenX, int screenY, int pointer) {
        if(pointer<0||pointer>=fingerActive.length||!fingerActive[pointer])return;
        fingerX[pointer]=screenX;fingerY[pointer]=screenY;
        touchPoint.set(screenX, screenY);

        touchMode.touchDragReaction();
        clickDetector.onTouchDrag(touchPoint);
    }


    public void updateRuleset() {
        if (GameRules.slayRules) {
            ruleset = new RulesetSlay(this);
        } else {
            ruleset = new RulesetGeneric(this);
        }
    }


    public void scrolled(int amount) {
        if (touchMode.onMouseWheelScrolled(amount)) return;

        if (amount == 1) {
            cameraController.changeZoomLevel(0.5);
        } else if (amount == -1) {
            cameraController.changeZoomLevel(-0.6);
        }
    }


    public void close() {
        for (int i = 0; i < fieldManager.fWidth; i++) {
            for (int j = 0; j < fieldManager.fHeight; j++) {
                if (fieldManager.field[i][j] != null) fieldManager.field[i][j].close();
            }
        }
        if (fieldManager.provinces != null) {
            for (Province province : fieldManager.provinces) {
                province.close();
            }
        }

        fieldManager.provinces = null;
        fieldManager.field = null;
        yioGdxGame = null;
    }


    public ArrayList<Unit> getUnitList() {
        return unitList;
    }


    public MapGenerator getMapGeneratorSlay() {
        return mapGeneratorSlay;
    }


    public Random getPredictableRandom() {
        return predictableRandom;
    }


    public MapGeneratorGeneric getMapGeneratorGeneric() {
        return mapGeneratorGeneric;
    }


    public YioGdxGame getYioGdxGame() {
        return yioGdxGame;
    }


    public boolean isInEditorMode() {
        return GameRules.inEditorMode;
    }


    public void onAppPause() {
        if (levelEditorManager != null) {
            levelEditorManager.onAppPause();
        }
    }


    public Random getRandom() {
        return random;
    }


    public long getCurrentTime() {
        return currentTime;
    }


    public MatchStatistics getMatchStatistics() {
        return matchStatistics;
    }


    public int getTurn() {
        return turn;
    }


    public ArrayList<AbstractAi> getAiList() {
        return aiList;
    }


    public void setBackgroundVisible(boolean backgroundVisible) {
        this.backgroundVisible = backgroundVisible;
    }
}
