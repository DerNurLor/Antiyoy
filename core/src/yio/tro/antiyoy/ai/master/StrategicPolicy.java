package yio.tro.antiyoy.ai.master;

import yio.tro.antiyoy.ai.Difficulty;
import yio.tro.antiyoy.gameplay.rules.ExtendedEconomy;

final class StrategicPolicy {
    private StrategicPolicy() {}

    static int chooseProfile(int mode, int profit, int danger, int neutral, int perimeter) {
        if (mode != Difficulty.ADAPTIVE) return mode;
        if (danger >= 5) return Difficulty.GUARDIAN;
        if (profit < 8) return Difficulty.ECONOMIST;
        if (neutral * 2 < perimeter && profit >= 18) return Difficulty.CONQUEROR;
        return Difficulty.STRATEGIST;
    }

    static int horizon(int mode) {
        if (mode == Difficulty.ECONOMIST) return 6;
        if (mode == Difficulty.CONQUEROR) return 3;
        return 4;
    }

    static int reserve(int mode, int lands) {
        int base = mode == Difficulty.ECONOMIST ? 12 : mode == Difficulty.CONQUEROR ? 2 : 6;
        return base + Math.min(25, lands / 12);
    }

    static boolean canSpend(int mode, int lands, int treasury, int profit, int price, int upkeep, boolean emergency) {
        return ExtendedEconomy.canFinance(treasury, profit, price, upkeep,
                emergency ? 1 : horizon(mode), emergency ? 0 : reserve(mode, lands));
    }
}
