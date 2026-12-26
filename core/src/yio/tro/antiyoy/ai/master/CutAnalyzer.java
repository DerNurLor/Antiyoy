package yio.tro.antiyoy.ai.master;

import java.util.Arrays;
import yio.tro.antiyoy.gameplay.rules.RouteSupply;

/** Iterative Tarjan DFS: number of cells cut off from the original capital
 * if a specific cell is captured. O(cells+edges), no recursive stack overflow. */
public final class CutAnalyzer {
    private CutAnalyzer() {}
    public static int[] detached(int cells, int capital, RouteSupply.Neighbors graph) {
        int[] cut=new int[cells];
        if (capital<0 || capital>=cells) return cut;
        int[] seen=new int[cells], low=new int[cells], parent=new int[cells], size=new int[cells];
        int[] edge=new int[cells], stack=new int[cells];
        Arrays.fill(seen,-1);
        Arrays.fill(parent,-1);
        int timer=0, top=0;
        stack[0]=capital;
        seen[capital]=low[capital]=timer++;
        size[capital]=1;
        while(top>=0) {
            int v=stack[top];
            if(edge[v]<6) {
                int next=graph.get(v,edge[v]++);
                if(next<0 || next>=cells || next==v) continue;
                if(seen[next]<0) {
                    parent[next]=v;
                    seen[next]=low[next]=timer++;
                    size[next]=1;
                    stack[++top]=next;
                } else if (next!=parent[v]) low[v]=Math.min(low[v],seen[next]);
            } else {
                top--;
                int up=parent[v];
                if(up>=0) {
                    size[up]+=size[v];
                    low[up]=Math.min(low[up],low[v]);
                    if(low[v]>=seen[up]) cut[up]+=size[v];
                }
            }
        }
        // The capital's own removal is already given a direct strategic value by the caller.
        cut[capital]=0;
        return cut;
    }
}
