package yio.tro.antiyoy.ai;

import yio.tro.antiyoy.stuff.ModLabels;

/** Stable personalities, independent of difficulty and persisted by match seed. */
public enum AiPersonality {
    CONQUEROR("Conqueror","Завоеватель",1.65,.85,.85,1.35,.8,.55,1.3),
    FORTRESS("Fortress","Крепость",.60,1.8,1.1,.8,1.55,1.1,.8),
    TRADER("Trader","Торговец",.55,1.05,1.8,1.05,1.45,1.5,1.0),
    EXPLORER("Expansionist","Экспансионист",1.10,.85,1.15,1.8,.85,.9,1.2),
    DIPLOMAT("Diplomat","Дипломат",.45,1.15,1.3,1.0,1.4,1.95,.85),
    OPPORTUNIST("Opportunist","Оппортунист",1.35,1.1,1.05,1.1,1.2,.9,1.85),
    ISOLATIONIST("Isolationist","Изоляционист",.25,1.6,1.4,.70,1.65,.65,.65),
    TACTICIAN("Tactician","Тактик",1.3,1.35,1.0,1.0,1.2,1.0,1.5),
    MILITARIST("Militarist","Милитарист",1.85,1.25,.75,1.10,.75,.45,1.10),
    REFORMER("Reformer","Реформатор",.85,1.0,1.65,1.2,1.25,1.1,1.1),
    CAUTIOUS("Cautious","Осторожный",.65,1.45,1.35,.95,1.8,1.3,1.0),
    BALANCED("Balanced","Сбалансированный",1,1,1,1,1,1,1);

    final String en,ru;
    public final double aggression, defense, economy, expansion, caution, diplomacy, opportunism;
    AiPersonality(String en,String ru,double a,double d,double e,double x,double c,double p,double o) {
        this.en=en;this.ru=ru;aggression=a;defense=d;economy=e;expansion=x;caution=c;diplomacy=p;opportunism=o;
    }
    public String label(){return ModLabels.get(en,ru);}
    public static AiPersonality forFaction(int seed,int faction,int style) {
        switch(style) {
            case 0: int rank=faction>7?faction-1:faction;
                return values()[Math.floorMod(Math.floorMod(seed^(seed>>>16),12)+rank*5,12)];
            case 2:return CONQUEROR;
            case 3:return FORTRESS;
            case 4:return TRADER;
            case 5:return DIPLOMAT;
            default:return BALANCED;
        }
    }
    public static String styleLabel(int style){
        switch(style){
            case 1:return BALANCED.label();
            case 2:return CONQUEROR.label();
            case 3:return FORTRESS.label();
            case 4:return TRADER.label();
            case 5:return DIPLOMAT.label();
            default:return ModLabels.get("Mixed (12 types)","Разные (12 типов)");
        }
    }
}
