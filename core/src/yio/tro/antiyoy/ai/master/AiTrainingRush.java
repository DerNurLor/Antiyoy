package yio.tro.antiyoy.ai.master;

import yio.tro.antiyoy.ai.AiPersonality;
import yio.tro.antiyoy.ai.Difficulty;
import yio.tro.antiyoy.gameplay.GameController;

/** Training-only opponent. Pressures with cheap units in the opening,
 * then falls back to a strong aggressive strategic personality.
 * All purchases and attacks still pass the real engine's legality/finance checks. */
public final class AiTrainingRush extends AiStrategic {
    private int ownTurns;
    public AiTrainingRush(GameController gc,int faction,boolean militarist) {
        super(gc,faction,Difficulty.GRANDMASTER,militarist?AiPersonality.MILITARIST:AiPersonality.CONQUEROR);
    }
    @Override public void perform() {
        ownTurns++;
        super.perform();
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
    }
}
