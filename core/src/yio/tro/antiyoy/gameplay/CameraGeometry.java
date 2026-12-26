package yio.tro.antiyoy.gameplay;

/** Screen/world geometry independent of rendering, used by camera and navigation. */
public final class CameraGeometry {
    private CameraGeometry() {}
    public static float clamp(float value,float min,float max){return Math.max(min,Math.min(max,value));}
    public static float dragBound(float map,float viewport,float zoom) {
        return Math.max(0, (map-viewport*zoom)*.5f + Math.min(viewport*zoom*.1f,map*.08f));
    }
    public static float fit(float mapWidth,float mapHeight,float w,float h) {
        return Math.max(mapWidth/Math.max(1,w),mapHeight/Math.max(1,h))*1.06f;
    }
    public static float screen(float world,float frameStart,float zoom){return (world-frameStart)/Math.max(.001f,zoom);}
    public static float pinch(float zoom,float previous,float current,float min,float max){
        if(previous<1 || current<1)return zoom;
        return clamp(zoom*previous/current,min,max);
    }
}
