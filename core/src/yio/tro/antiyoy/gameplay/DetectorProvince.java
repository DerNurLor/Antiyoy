package yio.tro.antiyoy.gameplay;

import yio.tro.antiyoy.gameplay.rules.GameRules;

import java.util.ArrayList;
import java.util.IdentityHashMap;

public class DetectorProvince {


    private ArrayList<Hex> provinceList;
    private ArrayList<Hex> propagationList;
    private final IdentityHashMap<Hex, Boolean> visited = new IdentityHashMap<>();
    private Hex tempHex;
    private Hex adjHex;


    public DetectorProvince() {
        provinceList = new ArrayList<Hex>();
        propagationList = new ArrayList<Hex>();
    }


    public ArrayList<Hex> detectProvince(Hex startHex) {
        provinceList.clear();

        propagationList.clear();
        propagationList.add(startHex);
        visited.clear();
        visited.put(startHex, Boolean.TRUE);

        if (startHex.fraction == GameRules.NEUTRAL_FRACTION) {
            provinceList.add(startHex);
            return provinceList;
        }

        for (int cursor = 0; cursor < propagationList.size(); cursor++) {
            tempHex = propagationList.get(cursor);
            provinceList.add(tempHex);

            for (int i = 0; i < 6; i++) {
                adjHex = tempHex.getAdjacentHex(i);
                if (belongsToSameProvince(adjHex)) {
                    visited.put(adjHex, Boolean.TRUE);
                    propagationList.add(adjHex);
                }
            }
        }
        return provinceList;

    }


    private boolean belongsToSameProvince(Hex adjHex) {
        if (adjHex == null) return false;
        if (!adjHex.active) return false;
        if (!adjHex.sameFraction(tempHex)) return false;
        if (visited.containsKey(adjHex)) return false;

        return true;
    }
}