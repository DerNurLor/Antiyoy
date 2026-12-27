package yio.tro.antiyoy.ai;

import yio.tro.antiyoy.stuff.LanguagesManager;

public class Difficulty {

    public static final int EASY = 0;
    public static final int NORMAL = 1;
    public static final int HARD = 2;
    public static final int EXPERT = 3;
    public static final int BALANCER = 4;
    public static final int MASTER = 5;
    public static final int STRATEGIST = 6;
    public static final int ECONOMIST = 7;
    public static final int CONQUEROR = 8;
    public static final int GUARDIAN = 9;
    public static final int ADAPTIVE = 10;
    public static final int LEAGUE = 11;
    public static final int GRANDMASTER = 12;
    public static final int NEURAL = 13;
    public static final int COUNT = 14;


    public static String convertToString(int sliderIndex) {
        String localizedString = getLocalizedString(sliderIndex);
        return localizedString.substring(0, 1).toLowerCase() + localizedString.substring(1);
    }


    private static String getLocalizedString(int sliderIndex) {
        LanguagesManager instance = LanguagesManager.getInstance();
        switch (sliderIndex) {
            default:
            case EASY:
                return instance.getString("easy");
            case NORMAL:
                return instance.getString("normal");
            case HARD:
                return instance.getString("hard");
            case EXPERT:
                return instance.getString("expert");
            case BALANCER:
                return instance.getString("balancer");
            case MASTER:
                return instance.getString("master");
            case STRATEGIST: return yio.tro.antiyoy.stuff.ModLabels.get("Strategist", "Стратег");
            case ECONOMIST: return yio.tro.antiyoy.stuff.ModLabels.get("Economist", "Экономист");
            case CONQUEROR: return yio.tro.antiyoy.stuff.ModLabels.get("Conqueror", "Завоеватель");
            case GUARDIAN: return yio.tro.antiyoy.stuff.ModLabels.get("Guardian", "Защитник");
            case ADAPTIVE: return yio.tro.antiyoy.stuff.ModLabels.get("Adaptive", "Адаптивный");
            case NEURAL: return yio.tro.antiyoy.stuff.ModLabels.get("Neural AI", "Нейросеть");
            case GRANDMASTER: return yio.tro.antiyoy.stuff.ModLabels.get("Grandmaster", "Гроссмейстер");
            case LEAGUE: return yio.tro.antiyoy.stuff.ModLabels.get("AI League (0 players)", "Лига ИИ (0 игроков)");
        }
    }
}
