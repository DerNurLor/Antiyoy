package yio.tro.antiyoy.gameplay;

import java.util.Arrays;

/** Constructs a continent from a single triangle of land, never joins islands. */
public final class TerrainConnectivity {
    private TerrainConnectivity() {}

    /**
     * Water is reserved before land grows. A tile can only join the continent
     * when it has at least two existing land neighbors. Starting with a triangle
     * makes the entire land graph connected even after deletion of any one tile.
     * If water leaves too little room, discard the attempt and regenerate with
     * smaller water features. No paths through water or detached land are added.
     *
     * Neighbors are the six cyclic hex directions, -1 outside the candidates.
     * Water strengths are in [0,1], where zero means no reserved water.
     */
    public static boolean[] generate(double[] elevation, double[] water, int[] neighbors,
                                     int targetLand, int minimumLand) {
        int n=elevation.length;
        int target=Math.min(n,Math.max(Math.min(3,n),Math.max(targetLand,minimumLand)));
        boolean[] best=new boolean[n];
        if(n==0)return best;
        int bestCount=0;
        // First honor all planned water. Each further attempt is a fresh continent,
        // with narrower rivers and smaller lakes, not a repair of the old mask.
        for(double waterLevel:new double[]{0,.25,.5,.75,1}) {
            Growth growth=new Growth(elevation,water,neighbors,waterLevel);
            int count=growth.build(target);
            if(count>bestCount) {
                best=growth.land;
                bestCount=count;
            }
            if(count>=target)return growth.land;
        }
        // Only possible on a degenerate candidate graph (e.g. isolated strips).
        // Never create a disconnected world to satisfy an impossible density.
        return best;
    }

    private static final class Growth {
        final double[] elevation, water;
        final double waterLevel;
        final int[] neighbors;
        final boolean[] land;
        final byte[] contact;
        final int[] heap, position;
        int size;

        Growth(double[] elevation,double[] water,int[] neighbors,double waterLevel) {
            this.elevation=elevation;
            this.water=water;
            this.neighbors=neighbors;
            this.waterLevel=waterLevel;
            int n=elevation.length;
            land=new boolean[n];
            contact=new byte[n];
            heap=new int[n];
            position=new int[n];
            Arrays.fill(position,-1);
        }

        boolean dry(int tile) {
            return tile>=0 && water[tile]<=waterLevel;
        }

        int build(int target) {
            // Find the highest-scoring *triangle*, not three unrelated peaks.
            int a=-1,b=-1,c=-1,highest=-1;
            double best=Double.NEGATIVE_INFINITY;
            for(int i=0;i<land.length;i++) {
                if(!dry(i))continue;
                if(highest<0||elevation[i]>elevation[highest])highest=i;
                for(int d=0;d<6;d++) {
                    int j=neighbors[i*6+d],k=neighbors[i*6+(d+1)%6];
                    if(!dry(j)||!dry(k)||j<i||k<i)continue;
                    double score=elevation[i]+elevation[j]+elevation[k];
                    if(score>best) {best=score;a=i;b=j;c=k;}
                }
            }
            if(a<0) {
                if(highest>=0){land[highest]=true;return 1;}
                return 0;
            }
            // Mark all three before exposing frontier entries.
            land[a]=land[b]=land[c]=true;
            expose(a);expose(b);expose(c);
            int count=3;
            while(count<target&&size>0) {
                int next=pop();
                land[next]=true;
                count++;
                expose(next);
            }
            return count;
        }

        void expose(int tile) {
            for(int d=0;d<6;d++) {
                int next=neighbors[tile*6+d];
                if(!dry(next)||land[next])continue;
                if(++contact[next]<2)continue;
                // Indexed max heap: each frontier tile has only one entry.
                // The cohesion bonus favors wide shores over narrow fingers.
                if(position[next]<0) {
                    position[next]=size;
                    heap[size++]=next;
                }
                raise(position[next]);
            }
        }

        boolean higher(int a,int b) {
            double sa=elevation[a]+.045*contact[a],sb=elevation[b]+.045*contact[b];
            return sa>sb || (sa==sb && a<b);
        }

        void raise(int i) {
            int tile=heap[i];
            while(i>0) {
                int p=(i-1)/2;
                if(!higher(tile,heap[p]))break;
                heap[i]=heap[p];position[heap[i]]=i;i=p;
            }
            heap[i]=tile;position[tile]=i;
        }

        int pop() {
            int result=heap[0],last=heap[--size];
            position[result]=-1;
            if(size==0)return result;
            int i=0;
            while(2*i+1<size) {
                int child=2*i+1;
                if(child+1<size&&higher(heap[child+1],heap[child]))child++;
                if(!higher(heap[child],last))break;
                heap[i]=heap[child];position[heap[i]]=i;i=child;
            }
            heap[i]=last;position[last]=i;
            return result;
        }
    }
}
