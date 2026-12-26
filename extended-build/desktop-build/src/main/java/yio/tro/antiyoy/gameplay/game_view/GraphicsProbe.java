package yio.tro.antiyoy.gameplay.game_view;

import com.badlogic.gdx.Gdx;
import com.badlogic.gdx.graphics.GL20;
import com.badlogic.gdx.graphics.Pixmap;
import com.badlogic.gdx.graphics.PixmapIO;
import com.badlogic.gdx.graphics.OrthographicCamera;
import com.badlogic.gdx.graphics.g2d.SpriteBatch;
import com.badlogic.gdx.graphics.g2d.TextureRegion;
import com.badlogic.gdx.graphics.glutils.FrameBuffer;
import yio.tro.antiyoy.Storage3xTexture;
import yio.tro.antiyoy.gameplay.*;

public final class GraphicsProbe {
    private static void check(boolean b,String description) {
        if(!b)throw new AssertionError(description);
    }
    private static void checkSprite(SpriteBatch batch, FrameBuffer fb, TextureRegion r, String name,int w,int h) {
        check(r.getRegionWidth()==w && r.getRegionHeight()==h,
                name+" atlas bounds "+r.getRegionWidth()+"x"+r.getRegionHeight()+" not "+w+"x"+h);
        fb.begin();
        Gdx.gl.glClearColor(0,0,0,0);
        Gdx.gl.glClear(GL20.GL_COLOR_BUFFER_BIT);
        batch.begin();batch.draw(r,0,0,128,128);batch.end();
        Pixmap pix=Pixmap.createFromFrameBuffer(0,0,128,128);
        int pixels=0, minY=128, maxY=-1;
        for(int y=0;y<128;y++)for(int x=0;x<128;x++) {
            int rgba=pix.getPixel(x,y);
            if((rgba&255)>32){pixels++;minY=Math.min(minY,y);maxY=Math.max(maxY,y);}
        }
        pix.dispose();fb.end();
        check(pixels>250 && maxY-minY>40,name+" is invisible/truncated: pixels="+pixels+", height="+(maxY-minY));
        System.out.println("SPRITE PASS: "+name+" "+w+"x"+h+", visible pixels="+pixels);
    }
    public static void run(GameView view) {
        GameTexturesManager tm=view.texturesManager;
        FrameBuffer fb=new FrameBuffer(Pixmap.Format.RGBA8888,128,128,false);
        SpriteBatch batch=new SpriteBatch();
        OrthographicCamera cam=new OrthographicCamera();
        cam.setToOrtho(false,128,128);
        batch.setProjectionMatrix(cam.combined);
        Storage3xTexture[] textures={tm.manTextures[0],tm.manTextures[1],tm.manTextures[2],tm.manTextures[3],
            tm.castleTexture,tm.farmTexture[0],tm.farmTexture[1],tm.farmTexture[2],tm.towerTexture,
            tm.strongTowerTexture,tm.houseTexture,tm.pineTexture,tm.palmTexture,tm.graveTexture};
        String[] names={"unit 1","unit 2","unit 3","unit 4","castle","farm 1","farm 2","farm 3","tower",
            "strong tower","house","pine","palm","grave"};
        for(int i=0;i<textures.length;i++){
            int normal=i<4?160:i<12?128:120;
            for(int q=0;q<3;q++){
                int dim=normal/(1<<(2-q));
                checkSprite(batch,fb,textures[i].getTexture(q),names[i]+" quality "+q,dim,dim);
            }
        }
        batch.dispose();fb.dispose();

        GameController gc=view.gameController;
        check(view.rList.renderSolidObjects.drawsLive(),"World sprites are not rendered live");
        Hex capital=gc.fieldManager.getBiggestProvince(0).getCapital();
        int n=0;
        for(Hex h:gc.fieldManager.activeHexes){
            if(h==capital||h.fraction!=0||Math.hypot(h.pos.x-capital.pos.x,h.pos.y-capital.pos.y)>6*view.hexViewSize)continue;
            if(h.containsUnit())continue;
            if(h.containsObject())gc.fieldManager.cleanOutHex(h);
            if(n==0)gc.addUnit(h,1);
            else if(n==1)gc.addSolidObject(h,Obj.TOWER);
            else if(n==2)gc.addSolidObject(h,Obj.PINE);
            else if(n==3){gc.addSolidObject(h,Obj.FARM);break;}
            n++;
        }
        check(n>=3,"Not enough tiles for visual test");
        check(gc.getUnitList().size()>0,"Visual test has no unit");
        view.appearFactor.setValues(1,0);
        view.yioGdxGame.gamePaused=false;
        gc.cameraController.fitEntireMap();
        view.updateCurrentZoomQuality();
        screenshot(view,"antiyoy-render-overview.png");
        gc.cameraController.focusOwnProvince(0);
        for(int j=0;j<90;j++)gc.move();
        view.updateCurrentZoomQuality();
        screenshot(view,"antiyoy-render-close.png");
        check(Gdx.gl.glGetError()==GL20.GL_NO_ERROR,"GL error in real map rendering");
        System.out.println("ENGINE PASS: graphics, 42 sprite variants and 2 actual world frames");
    }
    private static void screenshot(GameView view,String name){
        Gdx.gl.glClearColor(0,0,0,1);
        Gdx.gl.glClear(GL20.GL_COLOR_BUFFER_BIT);
        view.render();
        Pixmap pix=Pixmap.createFromFrameBuffer(0,0,Gdx.graphics.getWidth(),Gdx.graphics.getHeight());
        PixmapIO.writePNG(Gdx.files.local(name),pix);
        pix.dispose();
    }
}
