package yio.tro.antiyoy.gameplay;

/** Deterministic continuous value noise in screen-independent map coordinates. */
public final class TerrainNoise {
    private TerrainNoise() {}
    private static long hash(long seed, int x, int y) {
        long z = seed ^ (0x9E3779B97F4A7C15L * x) ^ (0xD1B54A32D192ED03L * y);
        z = (z ^ (z >>> 30)) * 0xBF58476D1CE4E5B9L;
        z = (z ^ (z >>> 27)) * 0x94D049BB133111EBL;
        return z ^ (z >>> 31);
    }
    private static double value(long seed, int x, int y) {
        return (hash(seed, x, y) >>> 11) * 0x1.0p-53;
    }
    private static double smooth(double t) { return t*t*(3-2*t); }
    private static double mix(double a, double b, double t) { return a+(b-a)*t; }
    public static double noise(long seed, double x, double y) {
        int ix=(int)Math.floor(x), iy=(int)Math.floor(y);
        double fx=smooth(x-ix), fy=smooth(y-iy);
        return mix(mix(value(seed,ix,iy),value(seed,ix+1,iy),fx),
                   mix(value(seed,ix,iy+1),value(seed,ix+1,iy+1),fx),fy);
    }
    public static double elevation(long seed, double x, double y, TerrainSettings p, double aspect) {
        double scale=2.3+2.7*p.roughness/100.0;
        double nx=(x-0.5)*Math.max(1,aspect)*scale, ny=(y-0.5)*Math.max(1,1/aspect)*scale;
        double rough=p.roughness/100.0;
        double n=(1.0-0.4*rough)*noise(seed,nx,ny)
            +0.28*rough*noise(seed+199,nx*2.7,ny*2.7)
            +0.12*rough*noise(seed+617,nx*6.2,ny*6.2);
        // Keep the coastline away from the screen/map boundary, without forcing a circle.
        double edge=Math.max(Math.abs(x-.5),Math.abs(y-.5))*2;
        return n - 0.26*Math.pow(edge,3);
    }
    public static boolean lake(long seed,double x,double y,TerrainSettings p,double aspect) {
        if(p.lakes==0) return false;
        double nx=x*8*Math.max(1,aspect),ny=y*8*Math.max(1,1/aspect);
        return noise(seed+12347,nx,ny) > 1.0-0.22*p.lakes/100.0;
    }
    public static boolean river(long seed,double x,double y,TerrainSettings p,double minWidth) {
        if(p.rivers==0) return false;
        boolean horizontal=(seed&1)==0;
        double along=horizontal?x:y, across=horizontal?y:x;
        for(int i=0;i<p.rivers;i++) {
            double center=(i+1.0)/(p.rivers+1.0);
            double bend=(noise(seed+7133L*i+731,along*3.4,1.3)-.5)*.24
                       +(noise(seed+8911L*i+122,along*8,2.1)-.5)*.08;
            if(Math.abs(across-center-bend) < minWidth) return true;
        }
        return false;
    }
    public static double forestChance(long seed,double x,double y,double density,TerrainSettings p,double aspect) {
        if(density<=0) return 0;
        if(density>=1) return 1;
        double n=noise(seed+9343,x*12*Math.max(1,aspect),y*12*Math.max(1,1/aspect));
        return Math.max(0,Math.min(1,density+(n-.5)*1.6*p.forestClustering/100.0));
    }
}
