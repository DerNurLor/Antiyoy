package yio.tro.antiyoy.ai.master;

import java.util.ArrayList;
import java.util.Arrays;

/** Small deterministic beam search over explicitly abstracted purchase sequences.
 * It plans economic/defense commitments, not exact opponent moves. */
public final class LookaheadPlanner {
    public static final int HOLD = 0, FARM = 1, UNIT1 = 2, UNIT2 = 3, UNIT3 = 4, UNIT4 = 5, TOWER = 6, STRONG_TOWER = 7;
    public static final int ACTIONS = 8, BEAM = 8;
    private static final double INVALID = -1e12;
    private LookaheadPlanner() {}

    public static final class Input {
        public final int treasury, profit, farmPrice, farmGain, territory, neutral, danger, army, towers, horizon;
        public final int[] unitUpkeep;
        public final boolean[] legal, futureLegal;
        public Input(int treasury, int profit, int farmPrice, int farmGain, int territory, int neutral,
                     int danger, int army, int towers, int horizon, int[] unitUpkeep, boolean[] legal, boolean[] futureLegal) {
            if (unitUpkeep.length != 4 || legal.length != ACTIONS || futureLegal.length != ACTIONS)
                throw new IllegalArgumentException("Invalid action arrays");
            this.treasury=treasury; this.profit=profit; this.farmPrice=Math.max(0,farmPrice);
            this.farmGain=Math.max(0,farmGain); this.territory=Math.max(1,territory);
            this.neutral=Math.max(0,neutral); this.danger=Math.max(0,danger);
            this.army=Math.max(0,army); this.towers=Math.max(0,towers);
            this.horizon=Math.max(2,Math.min(7,horizon));
            this.unitUpkeep=unitUpkeep.clone(); this.legal=legal.clone(); this.legal[HOLD]=true;
            this.futureLegal=futureLegal.clone(); this.futureLegal[HOLD]=true;
        }
    }

    private static final class Node {
        long money, profit;
        int army, towers, farms, gained;
        double risk;
        Node(Input in) { money=in.treasury; profit=in.profit; army=in.army; towers=in.towers; }
        Node(Node n) {
            money=n.money; profit=n.profit; army=n.army; towers=n.towers;
            farms=n.farms; gained=n.gained; risk=n.risk;
        }
    }
    private static double score(Node n, Input in) {
        double remainingThreat = Math.max(0,in.danger - n.army - n.towers);
        return n.money*0.16 + n.profit*1.6 + n.gained*4.5 + n.farms*1.5
                + Math.min(n.army + n.towers, in.danger+3)*1.5 - n.risk*(in.danger>=6 ? 7.0 : 3.0) - remainingThreat*(in.danger>=6 ? 9.0 : 5.0);
    }
    private static Node step(Node n, Input in, int action) {
        int cost = 0, change=0, military=0, tower=0, farm=0;
        switch (action) {
            case FARM: cost=in.farmPrice+2*n.farms; change=in.farmGain; farm=1; break;
            case UNIT1: case UNIT2: case UNIT3: case UNIT4:
                military=action-UNIT1+1; cost=military*10; change=-Math.max(0,in.unitUpkeep[military-1]); break;
            case TOWER: tower=2; cost=15; change=-1; break;
            case STRONG_TOWER: tower=4; cost=35; change=-6; break;
            default: break;
        }
        if (action != HOLD && n.money < cost) return null;
        if (farm>0 && n.farms>=Math.max(1,in.territory/3)) return null;
        if (tower>0 && n.towers>=Math.max(2,in.territory)) return null;
        Node next = new Node(n);
        next.money-=cost; next.profit+=change; next.army+=military; next.towers+=tower; next.farms+=farm;
        // The modeled expansion is deliberately capped by observed neutral frontier.
        int gain = Math.min(Math.max(0,in.neutral-next.gained), Math.max(0,Math.min(3,next.army/3)));
        next.gained+=gain;
        next.profit+=gain;
        next.risk+=Math.max(0,in.danger-next.army-next.towers);
        next.money+=next.profit;
        // Do not plan insolvent purchases. A failing hold remains comparable as a last resort.
        if (next.money < 0 && action != HOLD) return null;
        if (next.money < 0) next.risk+=10+Math.min(100,-next.money);
        return next;
    }
    public static double[] evaluate(Input in) {
        double[] scores=new double[ACTIONS];
        Arrays.fill(scores, INVALID);
        Node initial=new Node(in);
        for (int first=0;first<ACTIONS;first++) {
            if (!in.legal[first]) continue;
            Node initialStep=step(initial,in,first);
            if (initialStep==null) continue;
            ArrayList<Node> beam=new ArrayList<>();
            beam.add(initialStep);
            for (int depth=1;depth<in.horizon;depth++) {
                ArrayList<Node> successors=new ArrayList<>();
                for (Node node:beam) for (int action=0;action<ACTIONS;action++) {
                    if (!in.futureLegal[action]) continue;
                    Node next=step(node,in,action);
                    if (next!=null) successors.add(next);
                }
                java.util.Collections.sort(successors, (a,b)->Double.compare(score(b,in),score(a,in)));
                beam=new ArrayList<>(successors.subList(0, Math.min(BEAM, successors.size())));
                if (beam.isEmpty()) break;
            }
            if (!beam.isEmpty()) scores[first]=score(beam.get(0),in);
        }
        return scores;
    }

    public static int best(double[] scores) {
        int best=HOLD;
        for (int i=1;i<scores.length;i++) if (scores[i]>scores[best]) best=i;
        return best;
    }
}
