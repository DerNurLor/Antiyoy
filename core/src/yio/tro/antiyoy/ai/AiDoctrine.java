package yio.tro.antiyoy.ai;

/** Difficulty controls planning effort, threat anticipation and fiscal discipline. */
public final class AiDoctrine {
    public final int tier, actions, radius, horizon, searches;
    public final double defense, economy, tactical;
    public final AiPersonality personality;
    public AiDoctrine(int difficulty,AiPersonality personality) {
        this.personality=personality;
        tier= tier(difficulty);
        actions=new int[]{3,5,8,11,15,19,24}[tier];
        radius=new int[]{0,1,3,4,5,6,8}[tier];
        horizon=new int[]{2,2,3,4,5,6,7}[tier];
        searches=new int[]{0,0,1,2,3,4,5}[tier];
        defense=(.65+.15*tier)*personality.defense*(difficulty==Difficulty.GUARDIAN?1.35:1);
        economy=(.75+.13*tier)*personality.economy*(difficulty==Difficulty.ECONOMIST?1.35:1);
        tactical=(.55+.18*tier)*personality.aggression*(difficulty==Difficulty.CONQUEROR?1.3:1);
    }
    public static int tier(int d) {
        switch(d){case Difficulty.EASY:return 0;case Difficulty.NORMAL:return 1;case Difficulty.HARD:return 2;
            case Difficulty.EXPERT:case Difficulty.BALANCER:return 3;case Difficulty.ADAPTIVE:return 5;
            case Difficulty.NEURAL:case Difficulty.GRANDMASTER:return 6;default:return 4;}
    }
    public double threat(int immediate,int distant,int recruit,double tension,double growth) {
        return tension*(immediate+.09*tier*distant+.07*tier*recruit+Math.max(0,growth)*.05*tier);
    }
    public int reserve(int lands) {return (int)Math.round(Math.min(30,lands/4.0+1.5*tier)*personality.caution);}
    public boolean finances(int lands,int cash,int profit,int price,int upkeep,boolean urgent) {
        if(price>cash)return false;
        int net=profit-upkeep;
        // Never knowingly bankrupt the state next turn. Let valid income investments repair deficits.
        if(cash-price+net<0)return false;
        if(upkeep<=0)return true;
        int turns=urgent?1:Math.max(2,horizon-1);
        int reserve=urgent||lands<5?0:reserve(lands);
        if(net>=0)return cash-price+net>=Math.min(reserve,Math.max(0,cash/3));
        return cash-price+(long)net*turns>=reserve;
    }
}
