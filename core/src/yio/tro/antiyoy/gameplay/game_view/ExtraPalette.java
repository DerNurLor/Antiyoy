package yio.tro.antiyoy.gameplay.game_view;

import com.badlogic.gdx.graphics.Pixmap;
import com.badlogic.gdx.graphics.Texture;
import com.badlogic.gdx.graphics.g2d.TextureRegion;

/** New independent colors, with the original 0-10 palette untouched. */
public final class ExtraPalette {
    private static final int[] RGB={0xF09A45,0x9271D8,0x23AC96,0xEC8DAB,0xA97B50,0x587CB8};
    public static final int FIRST=11, COUNT=RGB.length;
    private ExtraPalette(){}
    public static int rgb(int color){return RGB[Math.max(0,Math.min(COUNT-1,color-FIRST))];}
    public static TextureRegion pixel(int color){
        Pixmap p=new Pixmap(4,4,Pixmap.Format.RGBA8888);
        p.setColor((rgb(color)<<8)|255);p.fill();
        TextureRegion result=new TextureRegion(new Texture(p));p.dispose();return result;
    }
    public static TextureRegion hex(int color){
        int n=96;Pixmap p=new Pixmap(n,n,Pixmap.Format.RGBA8888);
        p.setBlending(Pixmap.Blending.None);
        int rgb=rgb(color);
        for(int y=0;y<n;y++)for(int x=0;x<n;x++){
            double dx=Math.abs((x+.5-n*.5)/(n*.49)),dy=Math.abs((y+.5-n*.5)/(n*.49));
            double edge=Math.max(dx+dy/Math.sqrt(3),dy/(Math.sqrt(3)*.5));
            int alpha=(int)Math.max(0,Math.min(255,(1-edge)*n*170));
            if(alpha==0)continue;
            double shade=.90+.11*(1-(double)y/n);
            int red=(int)Math.min(255,((rgb>>16)&255)*shade),green=(int)Math.min(255,((rgb>>8)&255)*shade),blue=(int)Math.min(255,(rgb&255)*shade);
            p.drawPixel(x,y,(red<<24)|(green<<16)|(blue<<8)|alpha);
        }
        Texture t=new Texture(p);p.dispose();
        t.setFilter(Texture.TextureFilter.Linear,Texture.TextureFilter.Linear);
        return new TextureRegion(t);
    }
    public static void dispose(TextureRegion[] regions){
        if(regions==null)return;
        for(TextureRegion r:regions)if(r!=null)r.getTexture().dispose();
    }
}
