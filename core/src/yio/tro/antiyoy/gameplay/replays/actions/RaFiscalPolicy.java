package yio.tro.antiyoy.gameplay.replays.actions;

import yio.tro.antiyoy.gameplay.FieldManager;
import yio.tro.antiyoy.gameplay.GameController;
import yio.tro.antiyoy.gameplay.rules.GameRules;
import yio.tro.antiyoy.gameplay.rules.FiscalPolicy;

public final class RaFiscalPolicy extends RepAction {
    private int fraction, policy;
    public RaFiscalPolicy(int fraction, int policy) { this.fraction = fraction; this.policy = policy; }
    @Override public void initType() { type = FISCAL_POLICY; }
    @Override public String saveInfo() { return fraction + " " + policy; }
    @Override public void loadInfo(FieldManager fieldManager, String source) {
        java.util.ArrayList<String> tokens = convertSourceStringToList(source);
        fraction = Integer.parseInt(tokens.get(0));
        policy = Integer.parseInt(tokens.get(1));
    }
    @Override public void perform(GameController gameController) {
        GameRules.fiscalPolicyCode = FiscalPolicy.set(GameRules.fiscalPolicyCode, fraction, policy);
    }
}
