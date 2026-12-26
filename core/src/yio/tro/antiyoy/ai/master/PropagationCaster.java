package yio.tro.antiyoy.ai.master;

import yio.tro.antiyoy.ai.AbstractAi;
import yio.tro.antiyoy.gameplay.Hex;

import java.util.ArrayList;

public abstract class PropagationCaster {

    AbstractAi abstractAi;
    ArrayList<Hex> propagationList;
    private static long nextEpoch;
    private long epoch;


    public PropagationCaster(AbstractAi abstractAi) {
        this.abstractAi = abstractAi;
        propagationList = new ArrayList<>();
    }


    public abstract boolean isPropagationAllowed(Hex src, Hex dst);


    public abstract void onHexReached(Hex previousHex, Hex hex);


    public void perform(Hex start, int depth) {
        resetFlags();

        propagationList.add(start);
        start.aiData.propCastValue = depth;
        start.aiData.propCastEpoch = epoch;

        applyMainCycle();
    }


    public void perform(ArrayList<Hex> launchList, int depth) {
        resetFlags();

        propagationList.addAll(launchList);
        for (Hex hex : launchList) {
            hex.aiData.propCastValue = depth;
            hex.aiData.propCastEpoch = epoch;
        }

        applyMainCycle();
    }


    private void applyMainCycle() {
        for (int cursor = 0; cursor < propagationList.size(); cursor++) {
            Hex hex = propagationList.get(cursor);
            if (hex.aiData.propCastValue == 0) continue;

            for (int dir = 0; dir < 6; dir++) {
                Hex adjacentHex = hex.getAdjacentHex(dir);
                if (adjacentHex == null) continue;
                if (!adjacentHex.active) continue;
                if (adjacentHex.isNullHex()) continue;
                if (adjacentHex.aiData.propCastEpoch == epoch) continue;
                if (!isPropagationAllowed(hex, adjacentHex)) continue;
                propagationList.add(adjacentHex);
                adjacentHex.aiData.propCastValue = hex.aiData.propCastValue - 1;
                adjacentHex.aiData.propCastEpoch = epoch;
                onHexReached(hex, adjacentHex);
            }
        }
    }


    private void resetFlags() {
        propagationList.clear();
        // All casters share this generation counter on the game's single update thread.
        epoch = ++nextEpoch;
    }
}
