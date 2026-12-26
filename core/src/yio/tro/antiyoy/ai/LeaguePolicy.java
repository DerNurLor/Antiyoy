package yio.tro.antiyoy.ai;

/** Six-match round robin of profile-to-seat assignments, preserving the same map seed. */
public final class LeaguePolicy {
    public static final int MATCHES = 6, MAX_ROUNDS = 150;
    private static final int[] PROFILES = { Difficulty.MASTER, Difficulty.STRATEGIST, Difficulty.ECONOMIST,
            Difficulty.CONQUEROR, Difficulty.GUARDIAN, Difficulty.ADAPTIVE };
    private LeaguePolicy() {}
    public static int profile(int faction, int neutral, int matchIndex) {
        int seat = faction > neutral ? faction-1 : faction;
        int index = (seat + matchIndex) % PROFILES.length;
        return PROFILES[index < 0 ? index + PROFILES.length : index];
    }
    /** Only an actual sole surviving faction is a win, including at the round cap. */
    public static int winner(int[] provinces, int neutral) {
        int alive=-1;
        for (int i=0;i<provinces.length;i++) {
            if (i==neutral || provinces[i]<=0) continue;
            if (alive>=0) return -1;
            alive=i;
        }
        return alive;
    }
    public static int aliveCount(int[] provinces, int neutral) {
        int alive=0;
        for (int i=0;i<provinces.length;i++) if (i!=neutral && provinces[i]>0) alive++;
        return alive;
    }
}
