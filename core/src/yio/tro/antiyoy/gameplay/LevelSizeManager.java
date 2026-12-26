package yio.tro.antiyoy.gameplay;

import yio.tro.antiyoy.stuff.GraphicsYio;
import yio.tro.antiyoy.stuff.PointYio;

public class LevelSizeManager {

    GameController gameController;
    public int levelSize;
    public float boundWidth;
    public float boundHeight;


    public LevelSizeManager(GameController gameController) {
        this.gameController = gameController;
    }


    public void updateBounds() {
        boundWidth = LevelSize.columns(levelSize) * GraphicsYio.width;
        boundHeight = LevelSize.rows(levelSize) * GraphicsYio.height;

        getCameraController().setBounds(boundWidth, boundHeight);
    }


    public boolean isPointInsideLevelBoundsWithOffset(PointYio pointYio, float offset) {
        // bigger offset -> bigger bounds
        if (pointYio.x < getFieldPos().x + getHexSize() / 2 - offset) return false;
        if (pointYio.x > getFieldPos().x + boundWidth + offset) return false;
        if (pointYio.y < getHexSize() / 2 - offset) return false;
        if (pointYio.y > boundHeight + offset) return false;

        return true;
    }


    public boolean isPointInsideLevelBoundsHorizontally(PointYio pointYio) {
        if (pointYio.x < getFieldPos().x + getHexSize() / 2) return false;
        if (pointYio.x > getFieldPos().x + boundWidth) return false;

        return true;
    }


    private float getHexSize() {
        return getFieldController().hexSize;
    }


    private PointYio getFieldPos() {
        return getFieldController().fieldPos;
    }


    private FieldManager getFieldController() {
        return gameController.fieldManager;
    }


    public void setLevelSize(int levelSize) {
        this.levelSize = levelSize;
        getCameraController().init(levelSize);
        updateBounds();
        gameController.yioGdxGame.gameView.createLevelCacheTextures();
    }


    private CameraController getCameraController() {
        return gameController.cameraController;
    }
}
