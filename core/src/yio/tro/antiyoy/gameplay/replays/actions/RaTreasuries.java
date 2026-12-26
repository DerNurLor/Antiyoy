package yio.tro.antiyoy.gameplay.replays.actions;

import yio.tro.antiyoy.gameplay.FieldManager;
import yio.tro.antiyoy.gameplay.GameController;
import yio.tro.antiyoy.gameplay.Hex;
import yio.tro.antiyoy.gameplay.Province;
import yio.tro.antiyoy.gameplay.rules.GameRules;

/** Checkpoint of actual balances at turn boundaries, including diplomatic transfers. */
public final class RaTreasuries extends RepAction {
    private String data = "";
    public RaTreasuries() {}
    public RaTreasuries(FieldManager fieldManager) {
        StringBuilder builder = new StringBuilder();
        for (Province province : fieldManager.provinces) {
            Hex capital = province.getCapital();
            if (builder.length() > 0) builder.append(',');
            builder.append(capital.index1).append(' ').append(capital.index2).append(' ').append(province.money);
        }
        data = (GameRules.usesNationalEconomy() ? GameRules.countryLedger.encode() + "|" : "") + builder;
    }
    @Override public void initType() { type = TREASURIES; }
    @Override public String saveInfo() { return data; }
    @Override public void loadInfo(FieldManager fieldManager, String source) { data = source; }
    @Override public void perform(GameController gameController) {
        if (data.isEmpty()) return;
        String balances = data;
        int split = data.indexOf('|');
        if (split >= 0) {
            if (GameRules.usesNationalEconomy()) GameRules.countryLedger.decode(data.substring(0, split));
            balances = data.substring(split+1);
        }
        for (String token : balances.split(",")) {
            String[] parts = token.split(" ");
            if (parts.length != 3) continue;
            Hex hex = gameController.fieldManager.getHex(Integer.parseInt(parts[0]), Integer.parseInt(parts[1]));
            if (hex == null || !hex.active) continue;
            Province province = gameController.fieldManager.getProvinceByHex(hex);
            if (province != null) province.money = Integer.parseInt(parts[2]);
        }
    }
}
