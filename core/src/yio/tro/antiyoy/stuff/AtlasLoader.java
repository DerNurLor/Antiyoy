package yio.tro.antiyoy.stuff;

import com.badlogic.gdx.Gdx;
import com.badlogic.gdx.files.FileHandle;
import com.badlogic.gdx.graphics.g2d.TextureRegion;

import java.util.ArrayList;


public class AtlasLoader {

    private String srcName, txtFileName;
    private TextureRegion atlasRegion;
    private boolean antialias;
    private ArrayList<String> fileNames;
    private ArrayList<RectangleYio> imageSpecs;


    public AtlasLoader(String srcName, String txtFileName, boolean antialias) {
        this.srcName = srcName;
        this.txtFileName = txtFileName;
        this.antialias = antialias;
        loadEverything();
    }


    private AtlasLoader() {
    }


    private void loadEverything() {
        atlasRegion = GraphicsYio.loadTextureRegion(srcName, antialias);
        FileHandle fileHandle = Gdx.files.internal(txtFileName);
        String atlasStructure = fileHandle.readString();
        fileNames = new ArrayList<>();
        imageSpecs = new ArrayList<>();
        // Asset files may be LF (Git) or CRLF (Windows). Never strip the last
        // character of a coordinate: 160 becomes 16, 32 becomes 3.
        for (String line : atlasStructure.split("\\r?\\n")) {
            int separator = line.indexOf('#');
            if (separator < 0) continue;
            String name = line.substring(0, separator).trim();
            String[] parts = line.substring(separator + 1).trim().split("\\s+");
            if (parts.length != 4) throw new IllegalArgumentException("Invalid atlas entry: " + line);
            int x = Integer.parseInt(parts[0]), y = Integer.parseInt(parts[1]);
            int w = Integer.parseInt(parts[2]), h = Integer.parseInt(parts[3]);
            if (x < 0 || y < 0 || w <= 0 || h <= 0 ||
                    (long)x + w > atlasRegion.getRegionWidth() ||
                    (long)y + h > atlasRegion.getRegionHeight()) {
                throw new IllegalArgumentException("Atlas coordinates outside texture: " + line);
            }
            fileNames.add(name);
            imageSpecs.add(new RectangleYio(x, y, w, h));
        }
    }


    public TextureRegion getTexture(String fileName) {
        int index = fileNames.indexOf(fileName);
        if (index < 0) throw new IllegalArgumentException("Missing atlas sprite: " + fileName + " in " + txtFileName);
        return new TextureRegion(
                atlasRegion,
                (int) imageSpecs.get(index).x,
                (int) imageSpecs.get(index).y,
                (int) imageSpecs.get(index).width,
                (int) imageSpecs.get(index).height
        );
    }


    public void disposeAtlasRegion() {
        atlasRegion.getTexture().dispose();
    }

}
