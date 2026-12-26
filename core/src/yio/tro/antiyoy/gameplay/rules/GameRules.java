package yio.tro.antiyoy.gameplay.rules;

public class GameRules {

    public static final int MAX_FRACTIONS_QUANTITY = 17;
    public static final int NEUTRAL_FRACTION = 7;
    public static final int UNIT_MOVE_LIMIT = 4;

    public static final int PRICE_UNIT = 10;
    public static final int PRICE_TOWER = 15;
    public static final int PRICE_FARM = 12;
    public static final int PRICE_STRONG_TOWER = 35;

    public static final int PRICE_TREE = 10;
    public static final int FARM_INCOME = 4;
    public static final int TREE_CUT_REWARD = 3;

    public static final int TAX_TOWER = 1;
    public static final int TAX_STRONG_TOWER = 6;
    public static final int TAX_UNIT_GENERIC_1 = 2;
    public static final int TAX_UNIT_GENERIC_2 = 6;
    public static final int TAX_UNIT_GENERIC_3 = 18;
    public static final int TAX_UNIT_GENERIC_4 = 36;

    public static int fractionsQuantity = 5;
    public static boolean slayRules = false;
    public static boolean extendedEconomy;
    public static int economyRevision;
    public static int fiscalPolicyCode;
    public static final CountryLedger countryLedger = new CountryLedger();

    public static boolean usesNationalEconomy() {
        return usesResourceEconomy() && economyRevision >= 3;
    }

    public static boolean usesResourceEconomy() {
        return extendedEconomy && !slayRules && economyRevision >= 2;
    }

    public static int getEconomyRevision() {
        return extendedEconomy && !slayRules ? economyRevision : 0;
    }

    public static void applyEconomy(int revision, int code) {
        applyEconomy(revision, code, "");
    }

    public static void applyEconomy(int revision, int code, String ledger) {
        economyRevision = revision >= 1 && revision <= 3 ? revision : 0;
        extendedEconomy = economyRevision > 0;
        fiscalPolicyCode = economyRevision >= 2 ? FiscalPolicy.normalize(code) : 0;
        countryLedger.decode(economyRevision == 3 ? ledger : "");
    }
    public static boolean tutorialMode;
    public static boolean campaignMode;
    public static boolean inEditorMode;
    public static int difficulty;
    public static int aiStyle = -1, aiSeed;
    public static boolean aiOnlyMode;
    public static boolean leagueMode;
    public static int leagueMatchIndex;
    public static boolean replayMode;
    public static int editorChosenColor;
    public static boolean fogOfWarEnabled;
    public static boolean diplomacyEnabled;
    public static boolean userLevelMode;
    public static String ulKey;
    public static boolean editorFog;
    public static boolean editorDiplomacy;
    public static boolean editorColorFixApplied;
    public static int editorSlotNumber;
    public static int genProvinces;
    public static double treesSpawnChance;
    public static yio.tro.antiyoy.gameplay.TerrainSettings terrainSettings;
    public static boolean diplomaticRelationsLocked;


    public static void defaultValues() {
        applyEconomy(0, 0);
        tutorialMode = false;
        campaignMode = false;
        inEditorMode = false;
        aiOnlyMode = false;
        leagueMode = false;
        aiStyle = -1; aiSeed = 0;
        leagueMatchIndex = 0;
        replayMode = false;
        fogOfWarEnabled = false;
        diplomacyEnabled = false;
        userLevelMode = false;
        editorChosenColor = 1;
        ulKey = null;
        editorFog = false;
        editorDiplomacy = false;
        editorColorFixApplied = false;
        diplomaticRelationsLocked = false;
        editorSlotNumber = -1;
        genProvinces = 0;
        treesSpawnChance = 0.1;
        terrainSettings = null;
    }


    public static void setFractionsQuantity(int fractionsQuantity) {
        if (fractionsQuantity < 0) {
            fractionsQuantity = 0;
        }

        GameRules.fractionsQuantity = Math.min(MAX_FRACTIONS_QUANTITY, fractionsQuantity);
    }


    public static void setDifficulty(int difficulty) {
        GameRules.difficulty = difficulty;
    }


    public static void setSlayRules(boolean slay_rules) {
        GameRules.slayRules = slay_rules;
    }


    public static void setEditorChosenColor(int editorChosenColor) {
        GameRules.editorChosenColor = editorChosenColor;
    }


    public static void setFogOfWarEnabled(boolean fogOfWarEnabled) {
        GameRules.fogOfWarEnabled = fogOfWarEnabled;
    }


    public static void setDiplomacyEnabled(boolean diplomacyEnabled) {
        GameRules.diplomacyEnabled = diplomacyEnabled;
    }


    public static void setDiplomaticRelationsLocked(boolean diplomaticRelationsLocked) {
        GameRules.diplomaticRelationsLocked = diplomaticRelationsLocked;
    }
}
