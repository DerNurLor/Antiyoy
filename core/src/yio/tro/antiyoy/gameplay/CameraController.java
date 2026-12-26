package yio.tro.antiyoy.gameplay;

import com.badlogic.gdx.Gdx;
import com.badlogic.gdx.graphics.OrthographicCamera;
import yio.tro.antiyoy.*;
import yio.tro.antiyoy.gameplay.data_storage.EncodeableYio;
import yio.tro.antiyoy.gameplay.rules.GameRules;
import yio.tro.antiyoy.stuff.GraphicsYio;
import yio.tro.antiyoy.stuff.PointYio;
import yio.tro.antiyoy.stuff.RectangleYio;
import yio.tro.antiyoy.stuff.Yio;

import java.util.ArrayList;

public class CameraController implements EncodeableYio{

    public static final double ZOOM_CATCH_DISTANCE = 0.002;
    YioGdxGame yioGdxGame;
    GameController gameController;
    OrthographicCamera orthoCam;
    boolean blockDragMovement, kineticsEnabled, touched;
    int w, h;
    float boundWidth, boundHeight, zoomMinimum, zoomMaximum;
    public float camDx, camDy, camDz, viewZoomLevel, targetZoomLevel;
    long touchDownTime, lastTapTime;
    public RectangleYio field; // bounds of level
    public RectangleYio frame; // what is visible
    RectangleYio lastMultiTouch, currentMultiTouch;
    double zoomValues[][], kineticsSpeed;
    PointYio touchPos, position, viewPosition, defaultDragBounds, backVisBounds;
    PointYio delta, kinetics, actualDragBounds;
    private PointYio initialTouch;
    private float sensitivityModifier;
    PointYio tempPoint;
    private boolean focusPending;
    private float focusX,focusY;


    public CameraController(GameController gameController) {
        this.gameController = gameController;
        yioGdxGame = gameController.yioGdxGame;
        w = (int) GraphicsYio.width;
        h = (int) GraphicsYio.height;

        touchPos = new PointYio();
        position = new PointYio();
        initialTouch = new PointYio();
        viewPosition = new PointYio();
        field = new RectangleYio();
        frame = new RectangleYio();
        currentMultiTouch = new RectangleYio();
        lastMultiTouch = new RectangleYio();
        defaultDragBounds = new PointYio();
        backVisBounds = new PointYio();
        delta = new PointYio();
        kinetics = new PointYio();
        actualDragBounds = new PointYio();
        tempPoint = new PointYio();

        zoomMinimum = 0.5f;
        kineticsSpeed = 0.01 * w;
        kineticsEnabled = false;
    }


    public void initLevels(int levelSize) {
        zoomValues = new double[][]{
                {0.8, 1.3, 1.1},
                {0.8, 1.3, 2.0},
                {0.8, 1.3, 2.1},
                {0.8, 1.3, 3.2}
        };

        updateUpperZoomLimit(levelSize);
    }


    public void updateUpperZoomLimit(int levelSize) {
        if (LevelSize.isExtended(levelSize)) {
            setZoomMaximum(Math.max(LevelSize.columns(levelSize), LevelSize.rows(levelSize))*1.10);
            return;
        }
        int zIndex = 0;
        switch (levelSize) {
            case LevelSize.SMALL:
                zIndex = 0;
                break;
            case LevelSize.MEDIUM:
                zIndex = 1;
                break;
            case LevelSize.BIG:
                zIndex = 2;
                break;
            case LevelSize.HUGE:
                zIndex = 3;
                break;
        }

        setZoomMaximum(zoomValues[zIndex][2]);
    }


    public void init(int levelSize) {
        initLevels(levelSize);

        if (orthoCam != null) {
            forceCameraMovementToRealPosition();
        }
    }


    private void forceCameraMovementToRealPosition() {
        for (int i = 0; i < 20; i++) {
            move();
        }
    }


    private void updateCurrentMultiTouch() {
        int first=gameController.getTouchPointer(0), second=gameController.getTouchPointer(1);
        if(first<0 || second<0)return;
        float x1=gameController.getTouchX(first),y1=gameController.getTouchY(first);
        float x2=gameController.getTouchX(second),y2=gameController.getTouchY(second);
        currentMultiTouch.set((x1+x2)*.5f,(y1+y2)*.5f,x2-x1,y2-y1);
    }


    private void updateLastMultiTouch() {
        lastMultiTouch.setBy(currentMultiTouch);
    }


    public void onTouchDown(int x, int y) {
        touched = gameController.currentTouchCount > 0;
        focusPending=false;

        // initial touch with one finger
        if (gameController.currentTouchCount == 1) {
            touchDownTime = gameController.currentTime;
            blockDragMovement = false;
            kineticsEnabled = false;
            initialTouch.set(x, y);
            touchPos.set(x, y);
            delta.set(0, 0);
        }

        // multi touch
        if (gameController.currentTouchCount >= 2) {
            blockDragMovement = true;
            updateCurrentMultiTouch();
            updateLastMultiTouch();
        }
    }


    public void onTouchDrag(int x, int y) {
        sensitivityModifier = 1.4f * SettingsManager.sensitivity;
        delta.x = sensitivityModifier * (touchPos.x - x) * viewZoomLevel;
        delta.y = sensitivityModifier * (touchPos.y - y) * viewZoomLevel;

        if (!blockDragMovement) {
            position.x += delta.x;
            position.y += delta.y;

            applyBoundsToPosition();
        }

        touchPos.set(x, y);

        // pinch to zoom
        if (gameController.currentTouchCount == 2) {
            updateCurrentMultiTouch();

            double currentDistance = Yio.distance(0, 0, currentMultiTouch.width, currentMultiTouch.height);
            double lastDistance = Yio.distance(0, 0, lastMultiTouch.width, lastMultiTouch.height);
            float previous = targetZoomLevel;
            float next = CameraGeometry.pinch(previous,(float)lastDistance,(float)currentDistance,zoomMinimum,zoomMaximum);
            // Preserve the point beneath the gesture midpoint while panning and zooming.
            position.x += (float)((lastMultiTouch.x-currentMultiTouch.x)*viewZoomLevel+
                    (lastMultiTouch.x-w*.5f)*(previous-next));
            position.y += (float)((lastMultiTouch.y-currentMultiTouch.y)*viewZoomLevel+
                    (lastMultiTouch.y-h*.5f)*(previous-next));
            setTargetZoomLevel(next);
            applyBoundsToPosition();

            updateLastMultiTouch();
        }
    }


    public void setTargetZoomLevel(float targetZoomLevel) {
        this.targetZoomLevel = CameraGeometry.clamp(targetZoomLevel,zoomMinimum,zoomMaximum);
    }


    public void setTargetZoomToMax() {
        setTargetZoomLevel(0.9f * zoomMaximum);
    }


    public void changeZoomLevel(double zoomDelta) {
        targetZoomLevel += zoomDelta;
        if (targetZoomLevel < zoomMinimum) targetZoomLevel = zoomMinimum;
        if (targetZoomLevel > zoomMaximum) targetZoomLevel = zoomMaximum;
    }


    private void applyBoundsToPosition() {
        if (position.x > actualDragBounds.x) position.x = actualDragBounds.x;
        if (position.x < -actualDragBounds.x) position.x = -actualDragBounds.x;
        if (position.y > actualDragBounds.y) position.y = actualDragBounds.y;
        if (position.y < -actualDragBounds.y) position.y = -actualDragBounds.y;
    }


    public void onTouchUp(int x, int y) {
        if (!touched) return;
        touched = gameController.currentTouchCount > 0;

        if (gameController.currentTouchCount > 0) {
            int p=gameController.getTouchPointer(0);
            if(p>=0)touchPos.set(gameController.getTouchX(p),gameController.getTouchY(p));
            blockDragMovement=gameController.currentTouchCount>=2;
            if(blockDragMovement){updateCurrentMultiTouch();updateLastMultiTouch();}
            delta.set(0,0);
            kineticsEnabled=false;
            return;
        }
        double speed = Yio.distance(0, 0, delta.x, delta.y);

        if (!blockDragMovement && (speed > kineticsSpeed || touchWasQuick())) {
            kineticsEnabled = true;
            kinetics.x = delta.x;
            kinetics.y = delta.y;
        }

        touchPos.set(x, y);
    }


    private boolean touchWasQuick() {
        return System.currentTimeMillis() - touchDownTime < 200;
    }


    void move() {
        moveZoom();
        updateDragBounds();
        if(focusPending){
            position.set(focusX,focusY);
            if(Math.abs(targetZoomLevel-viewZoomLevel)<.003f) focusPending=false;
        }
        applyBoundsToPosition();
        moveKinetics();
        moveDrag();
        updateField();
        updateFrame();
        updateBackgroundVisibility();
    }


    private void updateDragBounds() {
        actualDragBounds.set(CameraGeometry.dragBound(boundWidth,w,viewZoomLevel),
                CameraGeometry.dragBound(boundHeight,h,viewZoomLevel));

        if (actualDragBounds.x < 0) {
            actualDragBounds.x = 0;
        }

        if (actualDragBounds.y < 0) {
            actualDragBounds.y = 0;
        }
    }


    private void moveKinetics() {
        if (!kineticsEnabled) return;

        if (Yio.distance(0, 0, kinetics.x, kinetics.y) < 0.5 * kineticsSpeed) {
            kineticsEnabled = false;
        }

        position.x += kinetics.x;
        position.y += kinetics.y;

        applyBoundsToPosition();

        kinetics.x *= 0.85;
        kinetics.y *= 0.85;
    }


    private void updateBackgroundVisibility() {
        backVisBounds.setBy(defaultDragBounds);
        backVisBounds.x -= 0.5 * w * viewZoomLevel;
        backVisBounds.y -= 0.5 * h * viewZoomLevel;

        if (Math.abs(position.x) > backVisBounds.x || Math.abs(position.y) > backVisBounds.y) {
            gameController.setBackgroundVisible(true);
        } else {
            gameController.setBackgroundVisible(false);
        }
    }


    private void updateField() {
        field.x = 0.5f * w - orthoCam.position.x / orthoCam.zoom;
        field.y = 0.5f * h - orthoCam.position.y / orthoCam.zoom;
        field.width = boundWidth / orthoCam.zoom;
        field.height = boundHeight / orthoCam.zoom;
    }


    private void moveZoom() {
        camDz = 0.2f * (targetZoomLevel - viewZoomLevel);
        if (Math.abs(targetZoomLevel - viewZoomLevel) < ZOOM_CATCH_DISTANCE) return;

        viewZoomLevel += camDz;
        yioGdxGame.gameView.orthoCam.zoom = viewZoomLevel;
        yioGdxGame.gameView.updateCam();
        updateDragBounds(); // bounds may change on zoom
    }


    public boolean isPosInViewFrame(PointYio pos, float offset) {
        if (pos.x < frame.x - offset) return false;
        if (pos.x > frame.x + frame.width + offset) return false;
        if (pos.y < frame.y - offset) return false;
        if (pos.y > frame.y + frame.height + offset) return false;
        return true;
    }


    public boolean isRectangleInViewFrame(RectangleYio pos, float offset) {
        if (pos.x + pos.width < frame.x - offset) return false;
        if (pos.x > frame.x + frame.width + offset) return false;
        if (pos.y + pos.height < frame.y - offset) return false;
        if (pos.y > frame.y + frame.height + offset) return false;

        return true;
    }


    public void stop() {
        position.setBy(viewPosition);

        camDx = 0;
        camDy = 0;

        kinetics.set(0, 0);
        kineticsEnabled=false;
    }


    void moveDrag() {
        camDx = 0.5f * (position.x - viewPosition.x);
        camDy = 0.5f * (position.y - viewPosition.y);

        viewPosition.x += camDx;
        viewPosition.y += camDy;

        yioGdxGame.gameView.orthoCam.translate(camDx, camDy);
        yioGdxGame.gameView.updateCam();
    }


    public void setBounds(float width, float height) {
        boundWidth = width;
        boundHeight = height;
        defaultDragBounds.set(boundWidth / 2, boundHeight / 2);
    }


    public void setZoomMaximum(double zoomMaximum) {
        this.zoomMaximum = (float) zoomMaximum;
    }


    void createCamera() {
        gameController.yioGdxGame.gameView.createOrthoCam();
        orthoCam = gameController.yioGdxGame.gameView.orthoCam;
        orthoCam.zoom = viewZoomLevel;

        orthoCam.translate(
                (gameController.levelSizeManager.boundWidth - GraphicsYio.width) / 2,
                (gameController.levelSizeManager.boundHeight - GraphicsYio.height) / 2
        ); // focus camera of center

        gameController.yioGdxGame.gameView.updateCam();
        updateFrame();


//        orthoCam = yioGdxGame.gameView.orthoCam;
//        orthoCam.translate((boundWidth - w) / 2, (boundHeight - h) / 2); // focus camera of center
//        targetZoomLevel = orthoCam.zoom;
//        updateFrame();

        forceCameraMovementToRealPosition();
    }


    void defaultValues() {
        viewZoomLevel = 1;
        targetZoomLevel = 1;
        touched=false; focusPending=false; blockDragMovement=false; kineticsEnabled=false; delta.set(0,0);
        position.set(0, 0);
        viewPosition.setBy(position);
    }


    public void focusOnTheMiddleOfTheLand() {
        FieldManager fieldManager = gameController.fieldManager;
        if (fieldManager == null) return;

        ArrayList<Hex> activeHexes = fieldManager.activeHexes;
        if (activeHexes.size() == 0) return;

        Hex firstHex = activeHexes.get(0);
        float leftX = firstHex.pos.x;
        float rightX = firstHex.pos.x;
        float bottomY = firstHex.pos.y;
        float topY = firstHex.pos.y;

        for (Hex hex : activeHexes) {
            if (GameRules.fogOfWarEnabled && fieldManager.fogOfWarManager.isHexCoveredByFog(hex)) continue;
            if (hex.pos.x < leftX) {
                leftX = hex.pos.x;
            }
            if (hex.pos.x > rightX) {
                rightX = hex.pos.x;
            }
            if (hex.pos.y < bottomY) {
                bottomY = hex.pos.y;
            }
            if (hex.pos.y > topY) {
                topY = hex.pos.y;
            }
        }

        focusOnPoint(
                (leftX + rightX) / 2,
                (bottomY + topY) / 2
        );
        for (int i = 0; i < 100; i++) {
            move();
        }
    }


    void updateFrame() {
        frame.x = (0 - 0.5f * w) * orthoCam.zoom + orthoCam.position.x;
        frame.y = (0 - 0.5f * h) * orthoCam.zoom + orthoCam.position.y;
        frame.width = w * orthoCam.zoom;
        frame.height = h * orthoCam.zoom;
    }


    public double[][] getZoomValues() {
        return zoomValues;
    }


    public void forgetAboutLastTap() {
        lastTapTime = 0;
    }


    public float getTargetZoomLevel() {
        return targetZoomLevel;
    }


    public void focusOnPoint(PointYio position) {
        focusOnPoint(position.x, position.y);
    }


    boolean checkConditionsToEndTurn() {
        if (DebugFlags.testMode) return true;
        if (Math.abs(camDx) > 0.01) return false;
        if (Math.abs(camDy) > 0.01) return false;

        if (Math.abs(targetZoomLevel - viewZoomLevel) > ZOOM_CATCH_DISTANCE) {
            return false;
        }

        return true;
    }


    public void onEndTurnButtonPressed() {
        stop();
        gameController.resetCurrentTouchCount();
    }


    public boolean touchedAsClick() {
        return gameController.touchPoint.distanceTo(initialTouch) < 0.03 * GraphicsYio.width &&
                Math.abs(camDx) < 0.01 * GraphicsYio.width &&
                Math.abs(camDy) < 0.01 * GraphicsYio.width;
    }


    public void focusOnHexList(ArrayList<Hex> hexList) {
        tempPoint.reset();
        for (Hex hex : hexList) {
            tempPoint.add(hex.pos);
        }
        tempPoint.x /= hexList.size();
        tempPoint.y /= hexList.size();
        focusOnPoint(tempPoint);
    }


    public void fitEntireMap() {
        kineticsEnabled=false;
        focusPending=false;
        position.set(0,0);
        setTargetZoomLevel(CameraGeometry.fit(boundWidth,boundHeight,w,h));
        for(int i=0;i<70;i++)move();
    }

    public void focusOwnProvince(int fraction) {
        Province province=gameController.fieldManager.getBiggestProvince(fraction);
        if(province==null)return;
        kineticsEnabled=false;
        Hex capital=province.getCapital();
        focusOnPoint(capital.pos.x, capital.pos.y);
        focusX=position.x;focusY=position.y;focusPending=true;
        setTargetZoomLevel(Math.min(1.35f,zoomMaximum));
    }

    public void focusOnPoint(double x, double y) {
        position.x = (float) (x - gameController.levelSizeManager.boundWidth / 2);
        position.y = (float) (y - gameController.levelSizeManager.boundHeight / 2);
    }


    public String getValuesAsString() {
        return Yio.roundUp((position.x + boundWidth / 2) / GraphicsYio.width, 2) + " " +
                Yio.roundUp((position.y + boundHeight / 2) / GraphicsYio.width, 2) + " " +
                Yio.roundUp(viewZoomLevel, 2);
    }


    @Override
    public String encode() {
        return getValuesAsString();
    }


    @Override
    public void decode(String source) {
        String[] split = source.split(" ");
        float x = Float.valueOf(split[0]);
        float y = Float.valueOf(split[1]);
        float z = Float.valueOf(split[2]);
        x *= GraphicsYio.width;
        x -= boundWidth / 2;
        y *= GraphicsYio.width;
        y -= boundHeight / 2;

        applyImmediately(x, y, z);
    }


    private void applyImmediately(double x, double y, double z) {
        setTargetZoomLevel((float) z);
        for (int i = 0; i < 100; i++) {
            move();
        }
        position.set(x, y);
        for (int i = 0; i < 100; i++) {
            move();
        }
    }
}
