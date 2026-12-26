package yio.tro.antiyoy.gameplay;

import java.util.HashSet;

public final class WorldNavigationProbe {
    private static void check(boolean b,String description) {
        if(!b)throw new AssertionError(description);
    }
    private static void settle(CameraController c){for(int i=0;i<100;i++)c.move();}
    public static void run(GameController gc){
        CameraController c=gc.cameraController;
        HashSet<Integer> nations=new HashSet<>();
        for(Province p:gc.fieldManager.provinces)nations.add(p.getFraction());
        check(nations.size()==16,"Expected 16 active countries, got "+nations.size());
        c.fitEntireMap();
        check(c.frame.width>=c.boundWidth-.1 && c.frame.height>=c.boundHeight-.1,"Overview doesn't fit map");
        c.setTargetZoomLevel(1.3f);settle(c);
        double initial=c.position.x;
        gc.touchDown(260,400,3,0);
        gc.touchDragged(160,400,3);
        settle(c);gc.touchUp(160,400,3,0);c.stop();settle(c);
        check(Math.abs(c.position.x-initial)>10,"Single finger didn't drag");
        gc.touchDown(140,400,3,0);
        gc.touchDown(260,400,7,0);
        float zoom=c.getTargetZoomLevel();
        gc.touchDragged(340,400,7);
        check(c.getTargetZoomLevel()<zoom,"Pinch didn't zoom");
        gc.touchUp(340,400,7,0);
        initial=c.position.x;
        gc.touchDragged(100,400,3);
        settle(c);gc.touchUp(100,400,3,0);
        c.stop();settle(c);
        check(Math.abs(c.position.x-initial)>5,"Drag after pinch failed");
        c.focusOwnProvince(0);settle(c);
        check(c.isPosInViewFrame(gc.fieldManager.getBiggestProvince(0).getCapital().pos,0),"Home capital not in frame");
        check(gc.currentTouchCount==0,"Stale map touches");
        System.out.println("WORLD NAVIGATION PASS: 16 nations, overview, drag, pinch, drag after pinch, home");
    }
}
