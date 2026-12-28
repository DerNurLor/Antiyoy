import java.util.*;
import yio.tro.antiyoy.gameplay.TerrainConnectivity;
import yio.tro.antiyoy.gameplay.TerrainNoise;
import yio.tro.antiyoy.gameplay.TerrainSettings;

public final class TerrainConnectivityTest {
    static int checks;
    static void check(boolean value, String message) {
        checks++;
        if(!value)throw new AssertionError(message);
    }

    // Axial coordinates; each tile has exactly the six legal hex neighbors.
    static int[] grid(int w,int h) {
        int[] adj=new int[w*h*6];
        Arrays.fill(adj,-1);
        int[] dx={1,1,0,-1,-1,0},dy={0,-1,-1,0,1,1};
        for(int y=0;y<h;y++)for(int x=0;x<w;x++)for(int j=0;j<6;j++){
            int nx=x+dx[j],ny=y+dy[j];
            if(nx>=0&&nx<w&&ny>=0&&ny<h)adj[(y*w+x)*6+j]=ny*w+nx;
        }
        return adj;
    }

    static int count(boolean[] land) {
        int count=0;
        for(boolean b:land)if(b)count++;
        return count;
    }

    static boolean connected(boolean[] land,int[] adj) {
        int start=-1;
        for(int i=0;i<land.length;i++)if(land[i]){start=i;break;}
        if(start<0)return false;
        int[] queue=new int[land.length];
        boolean[] seen=new boolean[land.length];
        int tail=0;
        queue[tail++]=start;seen[start]=true;
        for(int head=0;head<tail;head++)for(int j=0;j<6;j++){
            int next=adj[queue[head]*6+j];
            if(next>=0&&land[next]&&!seen[next]){
                seen[next]=true;queue[tail++]=next;
            }
        }
        return tail==count(land);
    }

    static void examples() {
        int w=9,h=7;
        int[] adj=grid(w,h);
        boolean[] separated=new boolean[w*h];
        for(int y=0;y<h;y++)for(int x=0;x<w;x++)separated[y*w+x]=x<=2||x>=5;
        int before=count(separated);
        TerrainConnectivity.repair(separated,adj,1,0);
        check(connected(separated,adj),"River crossing missing");
        check(count(separated)==before+2,"Crossing should fill only two cells");

        boolean[] lake=new boolean[w*h];Arrays.fill(lake,true);
        lake[3*w+3]=false;lake[3*w+4]=false;
        boolean[] original=lake.clone();
        TerrainConnectivity.repair(lake,adj,1,0);
        check(Arrays.equals(lake,original),"Existing lake must not change");

        boolean[] island=new boolean[w*h];
        for(int y=0;y<3;y++)for(int x=0;x<3;x++)island[y*w+x]=true;
        island[5*w+7]=true;island[5*w+8]=true;
        TerrainConnectivity.repair(island,adj,1,0);
        check(count(island)==9&&connected(island,adj),"Tiny island was not removed");

        boolean[] empty=new boolean[w*h];
        TerrainConnectivity.repair(empty,adj,25,30);
        check(empty[30]&&count(empty)==25&&connected(empty,adj),"Empty map recovery failed");

        // A hypothetical barrier outside map bounds: don't create bridges illegally.
        int[] disconnected=grid(w,h);
        for(int i=0;i<w*h;i++)for(int j=0;j<6;j++){
            int next=disconnected[i*6+j];
            if(next>=0&&((i%w<4)!=(next%w<4)))disconnected[i*6+j]=-1;
        }
        boolean[] two=new boolean[w*h];Arrays.fill(two,true);
        TerrainConnectivity.repair(two,disconnected,1,0);
        check(count(two)==5*h&&connected(two,disconnected),"Unreachable candidate region was retained");
        check(TerrainSettings.DEFAULT.connectedLand,"Normal maps must default to connected");
        check(!new TerrainSettings(60,50,20,1,65,false).connectedLand,"Benchmark legacy mode");
    }

    static boolean[] noisy(int w,int h,long seed,TerrainSettings settings) {
        int n=w*h;
        double[] elevations=new double[n];
        double aspect=w/(double)h;
        for(int y=0;y<h;y++)for(int x=0;x<w;x++)elevations[y*w+x]=TerrainNoise.elevation(seed,(x+.5)/w,(y+.5)/h,settings,aspect);
        double[] sorted=elevations.clone();Arrays.sort(sorted);
        double cutoff=sorted[n-Math.max(1,n*settings.land/100)];
        boolean[] land=new boolean[n];
        double riverWidth=Math.max(.006,.82/Math.min(w,h));
        for(int y=0;y<h;y++)for(int x=0;x<w;x++){
            double nx=(x+.5)/w,ny=(y+.5)/h;
            land[y*w+x]=elevations[y*w+x]>=cutoff&&!TerrainNoise.lake(seed,nx,ny,settings,aspect)&&!TerrainNoise.river(seed,nx,ny,settings,riverWidth);
        }
        return land;
    }

    public static void main(String[] args) {
        examples();
        int maps=0;
        for(int[] dim:new int[][]{{12,18},{22,32},{32,44},{44,64},{64,96},{96,128},{144,192}}){
            int w=dim[0],h=dim[1],n=w*h;
            int[] adj=grid(w,h);
            for(int seed=0;seed<80;seed++){
                TerrainSettings settings=new TerrainSettings(35+seed%51,seed*17%101,seed*31%101,seed%5,65);
                boolean[] land=noisy(w,h,seed*7919L+17,settings), copy=land.clone();
                int minimum=Math.min(n,7*(2+seed%17));
                TerrainConnectivity.repair(land,adj,minimum,n/2);
                check(connected(land,adj),"Disconnected terrain "+w+"x"+h+" seed "+seed);
                check(count(land)>=minimum,"Not enough room");
                TerrainConnectivity.repair(copy,adj,minimum,n/2);
                check(Arrays.equals(land,copy),"Terrain repair not deterministic");
                maps++;
            }
        }
        System.out.println("Terrain connectivity PASS: "+maps+" generated masks, "+checks+" checks");
    }
}
