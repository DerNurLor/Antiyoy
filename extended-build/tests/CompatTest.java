import java.nio.file.*;
import java.util.*;
import javax.tools.ToolProvider;
import java.net.URLClassLoader;

public class CompatTest {
    public static void main(String[] args) throws Exception {
        Path dir=Files.createTempDirectory("antiyoy-compat-");
        try {
            Map<String,String> stubs=Map.of(
                "GraphicsYio.java","package yio.tro.antiyoy.stuff; public class GraphicsYio { public static float width=100; }",
                "PointYio.java","package yio.tro.antiyoy.stuff; public class PointYio { public double x,y; public void setBy(PointYio p){x=p.x;y=p.y;} public double distanceTo(PointYio p){return Math.hypot(x-p.x,y-p.y);} }",
                "Gdx.java","package com.badlogic.gdx; public class Gdx { public static Files files=new Files(); public static Audio audio=new Audio(); public static class Files { public com.badlogic.gdx.files.FileHandle internal(String s){return new com.badlogic.gdx.files.FileHandle();} } public static class Audio { public com.badlogic.gdx.audio.Music newMusic(com.badlogic.gdx.files.FileHandle f){return new com.badlogic.gdx.audio.Music();} } }",
                "Music.java","package com.badlogic.gdx.audio; public class Music { public boolean playing,looping; public boolean isPlaying(){return playing;} public void play(){playing=true;} public void stop(){playing=false;} public void setLooping(boolean b){looping=b;} }",
                "FileHandle.java","package com.badlogic.gdx.files; public class FileHandle { public static boolean present; public boolean exists(){return present;} }",
                "SettingsManager.java","package yio.tro.antiyoy; public class SettingsManager { public static boolean musicEnabled; }",
                "YioGdxGame.java","package yio.tro.antiyoy; public class YioGdxGame { public static PlatformType platformType=PlatformType.pc; }",
                "Checks.java","""
                    import yio.tro.antiyoy.*;
                    import yio.tro.antiyoy.stuff.*;
                    import yio.tro.antiyoy.gameplay.*;
                    import com.badlogic.gdx.files.FileHandle;
                    public class Checks {
                        public static void main(String[] a){
                            ClickDetector c=new ClickDetector();
                            PointYio p=new PointYio();
                            c.onTouchDown(p);
                            if(!c.isClicked())throw new AssertionError("fresh click");
                            c.cancel();c.onTouchUp(p);
                            if(c.isClicked())throw new AssertionError("cancelled click");
                            c.onTouchDown(p);
                            if(!c.isClicked())throw new AssertionError("new click after cancel");
                            MusicManager m=MusicManager.getInstance();
                            FileHandle.present=false;m.load();SettingsManager.musicEnabled=true;
                            m.onMusicStatusChanged();m.play();m.stop();
                            if(m.music!=null)throw new AssertionError("missing track");
                            FileHandle.present=true;m.load();m.onMusicStatusChanged();
                            if(!m.music.isPlaying()||!m.music.looping)throw new AssertionError("present track");
                            SettingsManager.musicEnabled=false;m.onMusicStatusChanged();
                            if(m.music.isPlaying())throw new AssertionError("stop");
                            System.out.println("Compatibility: 6 assertions PASS (mock dependencies, real modified classes)");
                        }
                    }
                    """
            );
            List<String> cmd=new ArrayList<>(List.of("-d",dir.toString()));
            for(var item:stubs.entrySet()){
                Path f=dir.resolve(item.getKey());Files.writeString(f,item.getValue());cmd.add(f.toString());
            }
            Path root=Path.of(args[0],"core/src/yio/tro/antiyoy");
            for(String file:List.of("PlatformType.java","MusicManager.java","gameplay/ClickDetector.java"))cmd.add(root.resolve(file).toString());
            if(ToolProvider.getSystemJavaCompiler().run(null,null,null,cmd.toArray(String[]::new))!=0)throw new AssertionError("compatibility compile");
            try(var loader=new URLClassLoader(new java.net.URL[]{dir.toUri().toURL()})){
                loader.loadClass("Checks").getMethod("main",String[].class).invoke(null,(Object)new String[0]);
            }
        }finally{
            try(var files=Files.walk(dir)){
                for(Path f:files.sorted(Comparator.reverseOrder()).toList())Files.deleteIfExists(f);
            }
        }
    }
}
