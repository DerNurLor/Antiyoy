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

    // Linear DFS articulation check: deleting any individual land tile must
    // leave all remaining land connected. This detects artificial narrow bridges.
    static boolean noChokepoints(boolean[] land,int[] adj) {
        int n=land.length,start=-1;
        for(int i=0;i<n;i++)if(land[i]){start=i;break;}
        if(start<0)return false;
        int[] seen=new int[n],low=new int[n],parent=new int[n],dir=new int[n],stack=new int[n];
        Arrays.fill(parent,-1);
        int size=1,time=1,children=0;
        stack[0]=start;seen[start]=low[start]=time;
        while(size>0) {
            int v=stack[size-1];
            if(dir[v]==6) {
                size--;
                int p=parent[v];
                if(p>=0) {
                    low[p]=Math.min(low[p],low[v]);
                    if(p!=start&&low[v]>=seen[p])return false;
                }
                continue;
            }
            int next=adj[v*6+dir[v]++];
            if(next<0||!land[next]||next==parent[v])continue;
            if(seen[next]>0) {low[v]=Math.min(low[v],seen[next]);continue;}
            if(v==start)children++;
            parent[next]=v;seen[next]=low[next]=++time;stack[size++]=next;
        }
        return children<=1&&time==count(land);
    }

    static void examples() {
        int w=18,h=14,n=w*h;
        int[] adj=grid(w,h);
        double[] elevation=new double[n],water=new double[n];
        // An entire reserved water stripe with high land peaks on both sides.
        // Generate only one coast, not a path or a bridge between them.
        for(int y=0;y<h;y++)for(int x=0;x<w;x++){
            elevation[y*w+x]=x<7?1:.8;
            water[y*w+x]=x>=7&&x<=9?1:0;
        }
        boolean[] coast=TerrainConnectivity.generate(elevation,water,adj,80,40);
        check(count(coast)==80&&connected(coast,adj)&&noChokepoints(coast,adj),"Coast not playable");
        for(int i=0;i<n;i++)if(coast[i])check(i%w<7,"Reserved water or detached coast activated");

        // A genuine inland lake is surrounded without filling its water.
        Arrays.fill(water,0);Arrays.fill(elevation,1);
        int lake=7*w+9;
        water[lake]=water[lake+1]=water[lake+w]=water[lake+w+1]=1;
        boolean[] basin=TerrainConnectivity.generate(elevation,water,adj,n-4,10);
        check(count(basin)==n-4&&noChokepoints(basin,adj),"Lake coast not playable");
        for(int i=0;i<n;i++)if(water[i]>0)check(!basin[i],"Lake filled");

        // Insufficient dry area: regenerate from scratch at a lower water level.
        Arrays.fill(water,.6);
        boolean[] dry=TerrainConnectivity.generate(elevation,water,adj,30,50);
        check(count(dry)==50&&noChokepoints(dry,adj),"Minimum land override failed");
        check(Arrays.equals(dry,TerrainConnectivity.generate(elevation,water,adj,30,50)),"Water retry nondeterministic");

        // Disconnected graph outside map bounds: do not activate unreachable land.
        int[] disconnected=grid(w,h);
        for(int i=0;i<n;i++)for(int j=0;j<6;j++){
            int next=disconnected[i*6+j];
            if(next>=0&&((i%w<9)!=(next%w<9)))disconnected[i*6+j]=-1;
        }
        Arrays.fill(water,0);
        boolean[] one=TerrainConnectivity.generate(elevation,water,disconnected,n,10);
        check(count(one)==n/2&&noChokepoints(one,disconnected),"Impossible target created disconnected land");

        check(TerrainSettings.DEFAULT.connectedLand,"Normal maps must default to connected");
        check(!new TerrainSettings(60,50,20,1,65,false).connectedLand,"Benchmark legacy mode");
    }

    static boolean[] noisy(int w,int h,long seed,TerrainSettings settings,int minimum,int[] adj) {
        int n=w*h;
        double[] elevations=new double[n],water=new double[n];
        double aspect=w/(double)h;
        double riverWidth=Math.max(.006,.82/Math.min(w,h));
        for(int y=0;y<h;y++)for(int x=0;x<w;x++){
            double nx=(x+.5)/w,ny=(y+.5)/h;
            int i=y*w+x;
            elevations[i]=TerrainNoise.continentalElevation(seed,nx,ny,settings,aspect);
            water[i]=Math.max(TerrainNoise.lakeStrength(seed,nx,ny,settings,aspect),
                    TerrainNoise.riverStrength(seed,nx,ny,settings,riverWidth,aspect));
        }
        return TerrainConnectivity.generate(elevations,water,adj,n*settings.land/100,minimum);
    }

    static int coastline(boolean[] land,int[] adj) {
        int edges=0;
        for(int i=0;i<land.length;i++)if(land[i])for(int j=0;j<6;j++){
            int v=adj[i*6+j];
            if(v<0||!land[v])edges++;
        }
        return edges;
    }

    static void naturalWater() {
        int w=96,h=96,n=w*h;
        int[] adj=grid(w,h);
        TerrainSettings none=new TerrainSettings(65,50,0,0,65);
        TerrainSettings rough=new TerrainSettings(65,100,0,0,65);
        TerrainSettings smooth=new TerrainSettings(65,0,0,0,65);
        TerrainSettings wet=new TerrainSettings(65,50,100,4,65);
        int roughEdges=0,smoothEdges=0,wetEdges=0,dryEdges=0,changed=0;
        for(int seed=0;seed<20;seed++){
            boolean[] d=noisy(w,h,seed*71L,none,20,adj),r=noisy(w,h,seed*71L,wet,20,adj);
            check(count(d)==count(r),"Water settings unexpectedly reduced playable area");
            if(!Arrays.equals(d,r))changed++;
            wetEdges+=coastline(r,adj);dryEdges+=coastline(d,adj);
            roughEdges+=coastline(noisy(w,h,seed*71L,rough,20,adj),adj);
            smoothEdges+=coastline(noisy(w,h,seed*71L,smooth,20,adj),adj);
        }
        check(changed>=18,"Water controls have little effect");
        check(wetEdges>dryEdges,"Water controls must add coastlines");
        check(roughEdges>smoothEdges,"Roughness must increase coastline variation");
        // Each single river enters from one side, never passes through the
        // opposite border. Check with ample sampling across the whole border.
        TerrainSettings river=new TerrainSettings(60,50,0,1,65);
        for(int seed=0;seed<16;seed++)for(int p=0;p<=200;p++){
            double t=p/200.0,x=0,y=0;
            switch(seed&3){case 0:x=1;y=t;break;case 1:x=t;y=1;break;
                case 2:x=0;y=t;break;case 3:x=t;y=0;break;}
            check(TerrainNoise.riverStrength(seed,x,y,river,.015,1)==0,"River crosses entire map");
        }
        System.out.println("Coastline edges: wet="+wetEdges+", dry="+dryEdges+", rough="+roughEdges+", smooth="+smoothEdges);
    }

    // Actual engine layout: the grid is skewed, then clipped to the
    // rectangular screen-space bounds, unlike the axial parallelograms above.
    static int clippedMaps() {
        int maps=0;
        for(double screenHeight:new double[]{1.6667,.625}) {
            for(int[] size:new int[][]{{1,1},{2,1},{2,2},{3,3},{4,4},{6,6},{8,8}}) {
                double width=size[0],height=size[1]*screenHeight;
                double stepX=.075,stepY=Math.sqrt(3)*.05;
                double origin=-1.1*screenHeight;
                if(size[0]>=4)origin=Math.min(origin,-width/Math.sqrt(3)-3*stepY);
                int w=size[0]<4?85:Math.max(85,(int)Math.ceil((height-origin)/stepY)+4);
                int h=size[0]<4?55:Math.max(55,(int)Math.ceil(width/stepX)+4);
                int[] raw=grid(w,h),index=new int[w*h];
                Arrays.fill(index,-1);
                int n=0;
                for(int j=0;j<h;j++)for(int i=0;i<w;i++){
                    double x=stepX*j,y=origin+stepY*(i+.5*j);
                    if(x>.1&&x<width-.1&&y>.15*screenHeight&&y<height-.1*screenHeight)index[j*w+i]=n++;
                }
                int[] adj=new int[n*6];Arrays.fill(adj,-1);
                for(int k=0;k<index.length;k++)if(index[k]>=0)for(int d=0;d<6;d++){
                    int next=raw[k*6+d];
                    if(next>=0)adj[index[k]*6+d]=index[next];
                }
                for(int seed=0;seed<20;seed++){
                    TerrainSettings p=new TerrainSettings(35+seed*7%51,seed*29%101,seed*41%101,seed%5,65);
                    int target=Math.min(n,Math.max(n*p.land/100,(size[0]>=4?16:6)*7));
                    double[] elevation=new double[n],water=new double[n];
                    for(int j=0;j<h;j++)for(int i=0;i<w;i++){
                        int k=index[j*w+i];if(k<0)continue;
                        double x=stepX*j/width,y=(origin+stepY*(i+.5*j))/height,aspect=width/height;
                        elevation[k]=TerrainNoise.continentalElevation(seed*7919L,x,y,p,aspect);
                        water[k]=Math.max(TerrainNoise.lakeStrength(seed*7919L,x,y,p,aspect),
                                TerrainNoise.riverStrength(seed*7919L,x,y,p,Math.max(.006,.041/Math.min(width,height)),aspect));
                    }
                    boolean[] land=TerrainConnectivity.generate(elevation,water,adj,target,target);
                    check(count(land)==target,"Engine-shaped field: wrong density "+width+"x"+height+" seed "+seed);
                    check(noChokepoints(land,adj),"Engine-shaped field: disconnected land or narrow bridge");
                    maps++;
                }
            }
        }
        return maps;
    }

    public static void main(String[] args) {
        examples();
        naturalWater();
        int maps=0;
        long started=System.nanoTime();
        for(int[] dim:new int[][]{{12,18},{22,32},{32,44},{44,64},{64,96},{96,128},{144,192}}){
            int w=dim[0],h=dim[1],n=w*h;
            int[] adj=grid(w,h);
            for(int seed=0;seed<80;seed++){
                TerrainSettings settings=new TerrainSettings(35+seed%51,seed*17%101,seed*31%101,seed%5,65);
                int minimum=Math.min(n,7*(2+seed%17));
                boolean[] land=noisy(w,h,seed*7919L+17,settings,minimum,adj);
                int target=Math.max(n*settings.land/100,minimum);
                check(connected(land,adj),"Disconnected terrain "+w+"x"+h+" seed "+seed);
                check(noChokepoints(land,adj),"Single-tile bridge "+w+"x"+h+" seed "+seed);
                check(count(land)==target,"Incorrect land density "+w+"x"+h+" seed "+seed+" count "+count(land)+" vs "+target);
                check(Arrays.equals(land,noisy(w,h,seed*7919L+17,settings,minimum,adj)),"Nondeterministic terrain");
                maps++;
            }
        }
        int clipped=clippedMaps();
        System.out.println("Continental generator PASS: "+maps+" axial and "+clipped+" engine-shaped maps, "+checks+" checks, "+(System.nanoTime()-started)/1000000+" ms");
    }
}
