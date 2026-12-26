package yio.tro.antiyoy.gameplay.game_view;

import com.badlogic.gdx.graphics.Color;
import com.badlogic.gdx.graphics.g2d.BitmapFont;
import com.badlogic.gdx.graphics.g2d.GlyphLayout;
import com.badlogic.gdx.graphics.g2d.SpriteBatch;
import yio.tro.antiyoy.gameplay.*;
import yio.tro.antiyoy.gameplay.rules.GameRules;
import yio.tro.antiyoy.stuff.Fonts;
import yio.tro.antiyoy.stuff.ModLabels;

/** Passive player location indicator. Never intercepts map gestures. */
public final class MapNavigationOverlay {
    private final GameView view;
    private final GlyphLayout layout=new GlyphLayout();
    private Hex home;
    private long nextLookup;
    private float markerX,markerY,markerWidth,markerHeight;
    private boolean homeVisible;
    private int homeFraction=-1;
    public MapNavigationOverlay(GameView view){this.view=view;}

    private boolean visible(){
        return view.coversAllScreen()&&!view.yioGdxGame.gamePaused &&
                LevelSize.isExtended(view.gameController.levelSizeManager.levelSize);
    }
    private void updateHome(){
        GameController gc=view.gameController;
        if(GameRules.replayMode||GameRules.inEditorMode||gc.playersNumber<=0){home=null;homeVisible=false;return;}
        int f=gc.isPlayerTurn()?gc.turn:0;
        long now=System.currentTimeMillis();
        if(f!=homeFraction||now>=nextLookup||home==null||!home.active||home.fraction!=f){
            Province p=gc.fieldManager.getBiggestProvince(f);
            home=p==null?null:p.getCapital();homeFraction=f;nextLookup=now+350;
        }
        homeVisible=home!=null&&home.active&&home.fraction==f;
    }
    public void render(){
        if(!visible())return;
        updateHome();
        SpriteBatch batch=view.batchSolid;
        BitmapFont font=Fonts.microFont;
        Color oldFont=new Color(font.getColor());
        Color oldBatch=new Color(batch.getColor());
        batch.begin();
        font.setColor(Color.WHITE);
        if(homeVisible){
            CameraController cam=view.gameController.cameraController;
            float sx=CameraGeometry.screen(home.pos.x,(float)cam.frame.x,cam.viewZoomLevel);
            float sy=CameraGeometry.screen(home.pos.y,(float)cam.frame.y,cam.viewZoomLevel);
            boolean off=sx<.07f*view.w||sx>.90f*view.w||sy<.10f*view.h||sy>.89f*view.h;
            if(off||cam.viewZoomLevel>2.0f){
                markerWidth=.25f*view.w;markerHeight=.047f*view.h;
                markerX=CameraGeometry.clamp(sx-markerWidth*.5f,.02f*view.w,.98f*view.w-markerWidth);
                markerY=CameraGeometry.clamp(sy+view.h*.018f,.12f*view.h,.88f*view.h-markerHeight);
                batch.setColor(1,1,1,.85f);
                batch.draw(view.texturesManager.blackPixel,markerX,markerY,markerWidth,markerHeight);
                batch.setColor(Color.WHITE);
                float ico=markerHeight*.60f;
                batch.draw(view.texturesManager.getHexTextureByFraction(homeFraction),markerX+markerWidth*.04f,markerY+(markerHeight-ico)*.5f,ico,ico);
                String arrow=off?(sx<.07f*view.w?"< ":sx>.90f*view.w?"> ":sy>.89f*view.h?"^ ":"v "):"";
                drawCenter(batch,font,arrow+ModLabels.get("YOU","ВЫ"),
                        markerX+markerWidth*.48f,markerY+markerHeight*.5f,markerWidth*.50f);
            }
        }
        batch.setColor(oldBatch);font.setColor(oldFont);
        batch.end();
    }
    private void drawCenter(SpriteBatch batch,BitmapFont font,String txt,float cx,float cy,float maxWidth){
        layout.setText(font,txt);
        float oldX=font.getData().scaleX,oldY=font.getData().scaleY;
        if(layout.width>maxWidth){
            float ratio=maxWidth/layout.width;
            font.getData().setScale(oldX*ratio,oldY*ratio);
            layout.setText(font,txt);
        }
        font.draw(batch,layout,cx-layout.width*.5f,cy+layout.height*.5f);
        font.getData().setScale(oldX,oldY);
    }
}
