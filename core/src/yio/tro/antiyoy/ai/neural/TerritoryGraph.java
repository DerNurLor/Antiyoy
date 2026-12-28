package yio.tro.antiyoy.ai.neural;

import java.util.Arrays;

/** Actual hex adjacency analysis; no hand-written actions or planning scores.
 * Iterative Tarjan traversal is safe even on WORLD-sized connected territories.
 */
public final class TerritoryGraph {
    private TerritoryGraph(){}
    public static final class Result {
        public final boolean[] cut;
        public final int[] distance;
        public final int components,largest;
        Result(boolean[] cut,int[] distance,int components,int largest){
            this.cut=cut;this.distance=distance;this.components=components;this.largest=largest;
        }
    }
    public static Result analyze(int[][] edges,boolean[] frontier){
        int n=edges.length;if(frontier.length!=n)throw new IllegalArgumentException("Invalid graph");
        int[] disc=new int[n],low=new int[n],parent=new int[n],next=new int[n],children=new int[n],stack=new int[n],distance=new int[n];
        Arrays.fill(parent,-1);Arrays.fill(distance,-1);
        boolean[] cut=new boolean[n];int clock=0,components=0,largest=0;
        for(int root=0;root<n;root++){
            if(disc[root]!=0)continue;components++;int size=1,top=0;stack[0]=root;disc[root]=low[root]=++clock;
            while(top>=0){
                int u=stack[top];
                if(next[u]<edges[u].length){
                    int v=edges[u][next[u]++];
                    if(v<0)continue;
                    if(v>=n)throw new IllegalArgumentException("Invalid neighbor");
                    if(disc[v]==0){parent[v]=u;children[u]++;disc[v]=low[v]=++clock;stack[++top]=v;size++;}
                    else if(v!=parent[u])low[u]=Math.min(low[u],disc[v]);
                }else{
                    top--;int p=parent[u];
                    if(p<0)cut[u]=children[u]>1;
                    else{low[p]=Math.min(low[p],low[u]);if(parent[p]>=0&&low[u]>=disc[p])cut[p]=true;}
                }
            }
            largest=Math.max(largest,size);
        }
        int head=0,tail=0;
        for(int i=0;i<n;i++)if(frontier[i]){distance[i]=0;stack[tail++]=i;}
        while(head<tail){
            int u=stack[head++];
            for(int v:edges[u])if(v>=0&&distance[v]<0){distance[v]=distance[u]+1;stack[tail++]=v;}
        }
        return new Result(cut,distance,components,largest);
    }
}
