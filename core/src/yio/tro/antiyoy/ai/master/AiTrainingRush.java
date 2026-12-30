package yio.tro.antiyoy.ai.master;

import yio.tro.antiyoy.ai.AiPersonality;
import yio.tro.antiyoy.ai.Difficulty;
import yio.tro.antiyoy.gameplay.GameController;
import yio.tro.antiyoy.gameplay.rules.GameRules;

/** Training-only opponent. Pressures with cheap units in the opening,
 * then falls back to a strong aggressive strategic personality.
 * All purchases and attacks still pass the real engine's legality/finance checks. */
public final class AiTrainingRush extends AiStrategic {
    private int ownTurns,openingTowers;
    private final boolean fortified;
    public AiTrainingRush(GameController gc,int faction,boolean militarist,boolean fortified) {
        super(gc,faction,Difficulty.GRANDMASTER,militarist?AiPersonality.MILITARIST:AiPersonality.CONQUEROR);
        this.fortified=fortified;
    }
    public int getOpeningTowers(){return openingTowers;}
    @Override public void perform() {
        ownTurns++;
        int before=towersBuilt+fortsBuilt;
        super.perform();
        if(ownTurns<=12)openingTowers+=towersBuilt+fortsBuilt-before;
    }
    @Override void updateActionThirst(MasterAction action) {
        super.updateActionThirst(action);
        if(ownTurns<=12) {
            if(action.maType==MaType.attack)action.thirst*=1.8;
            if(action.maType==MaType.peacefully_expand)action.thirst*=1.3;
        }
    }
    @Override void updateSpendingThirst(PossibleSpending spending) {
        super.updateSpendingThirst(spending);
        if(ownTurns>12)return;
        // Don't encourage purchasing units which the local province cannot sustain.
        if(spending.psType==PsType.unit1&&(adjacentNeutralLandsQuantity>0||danger>.4)&&profit>0)
            spending.thirst=1.65*spending.thirst+1.2;
        if(spending.psType==PsType.farm&&profit>4&&farms>0)spending.thirst*=.75;
        // A separate practice opponent combines rank-1 attacks with early
        // defensive strongpoints. Only boost purchases already approved by
        // AiStrategic's real site, affordability and solvency checks.
        if(fortified&&spending.thirst>0&&danger>.4){
            if(spending.psType==PsType.tower1&&profit>GameRules.TAX_TOWER&&towerScore>=.7)
                spending.thirst=Math.min(20,1.8*spending.thirst+1.25);
            if(spending.psType==PsType.tower2&&profit>GameRules.TAX_STRONG_TOWER&&maxThreat>=2)
                spending.thirst=Math.min(20,1.4*spending.thirst+.5);
        }
    }
}
