package yio.tro.antiyoy.gameplay;

import java.util.ArrayDeque;
import java.util.Arrays;

/** Repairs a generated land mask on the actual six-neighbor hex graph. */
public final class TerrainConnectivity {
    private TerrainConnectivity() {}

    /**
     * Remove tiny isolated islands and connect substantial land masses with
     * paths minimizing the number of water cells converted to land.
     * Each row of neighbors contains six indices (or -1 outside the candidates).
     * No additional random numbers are consumed. Time and memory are linear
     * in the number of candidates, including the minimum-land fallback.
     */
    public static void repair(boolean[] land, int[] neighbors, int minimumLand, int preferredSeed) {
        int n = land.length;
        if (n == 0) return;
        int[] component = new int[n], size = new int[n], queue = new int[n];
        Arrays.fill(component, -1);
        int components = 0, largest = -1, total = 0;
        for (int i=0;i<n;i++) {
            if (!land[i] || component[i]>=0) continue;
            int head=0, tail=0;
            component[i]=components;
            queue[tail++]=i;
            while (head<tail) {
                int cell=queue[head++];
                for(int j=0;j<6;j++) {
                    int next=neighbors[cell*6+j];
                    if(next<0||!land[next]||component[next]>=0) continue;
                    component[next]=components;
                    queue[tail++]=next;
                }
            }
            size[components]=tail;
            total+=tail;
            if(largest<0||tail>size[largest]) largest=components;
            components++;
        }
        if (largest<0) {
            // Extreme lake/river settings can leave no initial land.
            land[preferredSeed]=true;
        } else if (components>1) {
            // Scale the speck threshold gently, keeping real land masses even on WORLD.
            int threshold=Math.max(3,Math.min(12,(total+199)/200));
            boolean[] keep=new boolean[components];
            int retained=0;
            for(int i=0;i<components;i++) {
                keep[i]=i==largest||size[i]>=threshold;
                if(keep[i])retained++;
            }
            for(int i=0;i<n;i++) {
                if(land[i]&&!keep[component[i]])land[i]=false;
            }
            if(retained>1) {
                connect(land, neighbors, component, keep, largest);
            }
        }
        grow(land, neighbors, Math.min(n,Math.max(1,minimumLand)), queue);
    }

    private static void connect(boolean[] land, int[] neighbors, int[] component,
                                boolean[] keep, int largest) {
        int n=land.length;
        int[] distance=new int[n], parent=new int[n], best=new int[keep.length];
        boolean[] settled=new boolean[n], joined=new boolean[n];
        Arrays.fill(distance,Integer.MAX_VALUE);
        Arrays.fill(parent,-1);
        Arrays.fill(best,-1);
        ArrayDeque<Integer> deque=new ArrayDeque<>();
        for(int i=0;i<n;i++) {
            if(component[i]!=largest)continue;
            distance[i]=0;
            joined[i]=true;
            deque.addLast(i);
        }
        // 0-1 BFS: traveling over existing land costs zero, filling water costs one.
        while(!deque.isEmpty()) {
            int cell=deque.removeFirst();
            if(settled[cell])continue;
            settled[cell]=true;
            for(int j=0;j<6;j++) {
                int next=neighbors[cell*6+j];
                if(next<0||settled[next])continue;
                int cost=land[next]?0:1;
                int d=distance[cell]+cost;
                if(d>=distance[next])continue;
                distance[next]=d;
                parent[next]=cell;
                if(cost==0)deque.addFirst(next);
                else deque.addLast(next);
            }
        }
        for(int i=0;i<n;i++) {
            int c=component[i];
            if(c<0||!keep[c]||c==largest)continue;
            if(distance[i]==Integer.MAX_VALUE) {
                // A disconnected candidate area cannot legally be bridged.
                land[i]=false;
                continue;
            }
            if(best[c]<0||distance[i]<distance[best[c]])best[c]=i;
        }
        for(int c=0;c<best.length;c++) {
            int cell=best[c];
            while(cell>=0&&!joined[cell]) {
                land[cell]=true;
                joined[cell]=true;
                cell=parent[cell];
            }
        }
    }

    private static void grow(boolean[] land, int[] neighbors, int minimumLand, int[] queue) {
        int tail=0;
        for(int i=0;i<land.length;i++)if(land[i])queue[tail++]=i;
        // Only add cells adjacent to connected land; never create fresh islands.
        for(int head=0;head<tail&&tail<minimumLand;head++) {
            int cell=queue[head];
            for(int j=0;j<6&&tail<minimumLand;j++) {
                int next=neighbors[cell*6+j];
                if(next<0||land[next])continue;
                land[next]=true;
                queue[tail++]=next;
            }
        }
    }
}
