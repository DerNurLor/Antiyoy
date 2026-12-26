package yio.tro.antiyoy.gameplay.rules;

import java.util.Arrays;

/** Multi-source breadth first search over real friendly, connected map cells. */
public final class RouteSupply {
    private RouteSupply() {}
    public interface Neighbors { int get(int cell, int direction); }
    public static int[] distances(int cells, int[] depots, Neighbors neighbors) {
        int[] distance = new int[cells], queue = new int[cells];
        Arrays.fill(distance, -1);
        int head=0, tail=0;
        for (int depot : depots) {
            if (depot < 0 || depot >= cells || distance[depot] >= 0) continue;
            distance[depot] = 0;
            queue[tail++] = depot;
        }
        while (head < tail) {
            int cell = queue[head++];
            for (int direction=0; direction<6; direction++) {
                int next = neighbors.get(cell, direction);
                if (next < 0 || next >= cells || distance[next] >= 0) continue;
                distance[next] = distance[cell]+1;
                queue[tail++] = next;
            }
        }
        return distance;
    }
    public static int unitCost(int strength, int distance, boolean threatened) {
        int bands = distance < 0 ? 4 : Math.min(3, (Math.max(0, distance-4)+3)/4);
        return Math.max(0,strength) * (bands + (threatened && distance > 4 ? 1 : 0));
    }
    public static int borderWeight(int base, int distance) {
        if (distance < 0) return 0;
        if (distance <= 8) return Math.max(0,base) * 2;
        if (distance <= 16) return Math.max(0,base);
        return 0;
    }
}
