package yio.tro.antiyoy;

import com.badlogic.gdx.Gdx;
import com.badlogic.gdx.Input;
import com.badlogic.gdx.Files;
import com.badlogic.gdx.graphics.Pixmap;
import com.badlogic.gdx.utils.ScreenUtils;
import com.badlogic.gdx.backends.lwjgl3.Lwjgl3Application;
import com.badlogic.gdx.backends.lwjgl3.Lwjgl3ApplicationConfiguration;
import yio.tro.antiyoy.ai.Difficulty;
import yio.tro.antiyoy.ai.master.AiNeural;
import yio.tro.antiyoy.ai.neural.NeuralRuntime;
import yio.tro.antiyoy.ai.neural.NeuralPolicy;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.HexFormat;
import java.nio.charset.StandardCharsets;
import yio.tro.antiyoy.gameplay.*;
import yio.tro.antiyoy.gameplay.loading.*;
import yio.tro.antiyoy.gameplay.rules.GameRules;
import java.awt.image.BufferedImage;
import java.io.*;
import java.nio.ByteBuffer;
import java.nio.file.StandardCopyOption;
import javax.imageio.ImageIO;

/** Real desktop Antiyoy, rendered to a private browser session. No separate game simulation. */
public final class BrowserPlayLauncher {
    public static final int WIDTH=540,HEIGHT=900,PLAY_PROTOCOL=6;
    public static void main(String[] args){
        if(args.length!=5&&args.length!=8)throw new IllegalArgumentException("session, model, map size, opponents, seed");
        if(args.length==8&&Boolean.parseBoolean(args[6]))throw new IllegalArgumentException("Neural diplomacy is not implemented");
        File dir=new File(args[0]),model=new File(args[1]);
        int size=Integer.parseInt(args[2]),bots=Integer.parseInt(args[3]),seed=Integer.parseInt(args[4]);
        if(!dir.isDirectory()||!model.isFile()||bots<1||bots>HumanExperience.MAX_OPPONENTS||!(size==1||size==2||size==4||size==9||size==16))throw new IllegalArgumentException("Invalid match options");
        YioGdxGame.platformType=PlatformType.pc;
        Lwjgl3ApplicationConfiguration cfg=new Lwjgl3ApplicationConfiguration();
        cfg.setTitle("Antiyoy browser match");cfg.setWindowedMode(WIDTH,HEIGHT);cfg.setResizable(false);
        cfg.useVsync(false);cfg.setForegroundFPS(45);
        cfg.setPreferencesConfig(new File(dir,"preferences").getAbsolutePath()+File.separator,Files.FileType.Absolute);
        new Lwjgl3Application(new PlayGame(dir,model,size,bots,seed,args.length==8&&args[5].equals("extended"),args.length==8&&Boolean.parseBoolean(args[6]),args.length==8&&Boolean.parseBoolean(args[7])),cfg);
    }

    static int[] modelSeats(int bots){
        int[] seats=new int[HumanExperience.slotsForOpponents(bots)];
        Arrays.fill(seats,4);seats[0]=0;
        if(seats.length>GameRules.NEUTRAL_FRACTION)seats[GameRules.NEUTRAL_FRACTION]=0;
        return seats;
    }

    private static final class PlayGame extends YioGdxGame {
        final File dir,model;
        final int size,bots,seed;
        final boolean extended,diplomacy,fog;
        final boolean[] pressed=new boolean[8];
        final int[] lastX=new int[8],lastY=new int[8];
        RandomAccessFile input;
        boolean started;
        long nextFrame;
        int eventCount;
        BufferedImage image;
        NeuralPolicy checkedActor;
        NeuralRuntime.Session playSession;
        String modelSha256,modelFormat;
        private void loadExactModel(){
            try{
                if(!NeuralPolicy.supportsSize(model.length()))throw new IOException("Wrong model size");
                byte[] bytes=java.nio.file.Files.readAllBytes(model.toPath());
                modelSha256=HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
                String expected=System.getenv("ANTIYOY_PLAY_MODEL_SHA256");
                if(expected==null||!expected.equals(modelSha256))throw new IOException("Model SHA-256 mismatch");
                checkedActor=NeuralPolicy.read(new ByteArrayInputStream(bytes));
                modelFormat=new String(bytes,0,4,StandardCharsets.US_ASCII);
                // All bot seats use the *same* immutable, explicitly loaded instance.
                // Evaluation seats do not record trajectories, update weights or consult the packaged model.
                int[] seats=modelSeats(bots);
                playSession=new NeuralRuntime.Session(checkedActor,null,seats,seed);
                String search=System.getenv("ANTIYOY_PLAY_SEARCH");
                int budget=search==null?0:Integer.parseInt(search);
                if(budget>0&&(extended||fog||diplomacy))throw new IllegalArgumentException("Search requires classic rules and visible map");
                playSession.enableSearch(budget);
                NeuralRuntime.session=playSession;
                System.out.println("BROWSER MODEL VERIFIED: "+modelFormat+" "+modelSha256);
            }catch(Exception e){throw new IllegalStateException("Selected model cannot be used",e);}
        }
        private int verifyActor(){
            if(NeuralRuntime.session!=playSession||playSession==null||playSession.main!=checkedActor)
                throw new IllegalStateException("Browser neural actor was changed");
            int count=0;
            if(gameController.getAiList().size()!=playSession.seats.length)
                throw new IllegalStateException("Mismatch in browser faction slots");
            for(int f=1;f<playSession.seats.length;f++){
                if(f==GameRules.NEUTRAL_FRACTION)continue;
                if(!(gameController.getAiList().get(f) instanceof AiNeural)||playSession.seats[f]!=4)
                    throw new IllegalStateException("Non-neural bot in browser match");
                count++;
            }
            if(count!=bots)throw new IllegalStateException("Mismatch in browser opponent count");
            return count;
        }

        PlayGame(File dir,File model,int size,int bots,int seed,boolean extended,boolean diplomacy,boolean fog){this.extended=extended;this.diplomacy=diplomacy;this.fog=fog;this.dir=dir;this.model=model;this.size=size;this.bots=bots;this.seed=seed;}
        @Override public void render(){
            if(new File(dir,"stop").isFile()||System.currentTimeMillis()-new File(dir,"lease").lastModified()>25000){Gdx.app.exit();return;}
            if(started)readInput();
            super.render();
            if(!started&&loadedResources&&gameController!=null&&gameView!=null){
                SettingsManager.autosave=false;SettingsManager.soundEnabled=false;SettingsManager.musicEnabled=false;SettingsManager.replaysEnabled=false;
                MusicManager.getInstance().stop();DebugFlags.testMode=false;
                loadExactModel();
                LoadingParameters p=LoadingParameters.getInstance();p.loadingType=LoadingType.skirmish;p.playersNumber=1;p.fractionsQuantity=HumanExperience.slotsForOpponents(bots);
                p.levelSize=size;p.colorOffset=0;p.difficulty=Difficulty.NEURAL;p.slayRules=false;p.extendedEconomy=extended;p.economyRevision=extended?3:0;
                p.aiStyle=1;p.campaignLevelIndex=seed;p.diplomacy=diplomacy&&bots>1;p.fogOfWar=fog;p.treesPercentageIndex=2;p.genProvinces=1;
                p.terrainSettings=new TerrainSettings(60,55,18,1,55);
                YioGdxGame.random.setSeed(seed);gameController.random.setSeed(seed);
                LoadingManager.getInstance().startGame(p);
                verifyActor();
                HumanExperience.start(dir,gameController,modelSha256,size,bots,seed,!extended&&!diplomacy&&!fog);
                started=true;
                try{input=new RandomAccessFile(new File(dir,"input.log"),"r");}
                catch(IOException e){throw new RuntimeException(e);}
                System.out.println("BROWSER PLAY START: human vs "+bots+" neural AI");
            }
            if(started&&System.nanoTime()>=nextFrame){verifyActor();nextFrame=System.nanoTime()+125_000_000L;writeFrame();}
        }
        private void readInput(){
            if(input==null)return;
            try{
                for(int n=0;n<128;n++){
                    long offset=input.getFilePointer();String line=input.readLine();if(line==null)break;
                    // Defer a partially written last record until its newline is present.
                    long end=input.getFilePointer();if(end==input.length()){input.seek(end-1);int last=input.read();if(last!='\n'){input.seek(offset);break;}}
                    String[] a=line.split(" ");if(a.length!=4)continue;
                    int type=Integer.parseInt(a[0]),pointer=Integer.parseInt(a[1]),x=Integer.parseInt(a[2]),y=Integer.parseInt(a[3]);
                    if(type==4){scrolled(0,x>0?1:-1);eventCount++;continue;}
                    if(type==5){keyDown(Input.Keys.ESCAPE);keyUp(Input.Keys.ESCAPE);eventCount++;continue;}
                    if(type==6){keyDown(Input.Keys.SPACE);keyUp(Input.Keys.SPACE);eventCount++;continue;}
                    if(pointer<0||pointer>=pressed.length)continue;
                    x=Math.max(0,Math.min(WIDTH-1,x));y=Math.max(0,Math.min(HEIGHT-1,y));lastX[pointer]=x;lastY[pointer]=y;
                    if(type==0&&!pressed[pointer]){pressed[pointer]=true;touchDown(x,y,pointer,Input.Buttons.LEFT);eventCount++;}
                    else if(type==1&&pressed[pointer]){touchDragged(x,y,pointer);eventCount++;}
                    else if(type==2&&pressed[pointer]){pressed[pointer]=false;touchUp(x,y,pointer,Input.Buttons.LEFT);eventCount++;}
                    else if(type==3){for(int i=0;i<pressed.length;i++)if(pressed[i]){pressed[i]=false;touchCancelled(lastX[i],lastY[i],i,Input.Buttons.LEFT);}eventCount++;}
                }
            }catch(Exception e){System.err.println("Browser input ignored: "+e.getMessage());}
        }
        private void writeFrame(){
            Pixmap p=null;
            try{
                int w=Gdx.graphics.getBackBufferWidth(),h=Gdx.graphics.getBackBufferHeight();
                p=ScreenUtils.getFrameBufferPixmap(0,0,w,h);
                if(image==null||image.getWidth()!=w||image.getHeight()!=h)image=new BufferedImage(w,h,BufferedImage.TYPE_INT_RGB);
                int[] rgb=((java.awt.image.DataBufferInt)image.getRaster().getDataBuffer()).getData();
                ByteBuffer b=p.getPixels();b.position(0);
                for(int y=h-1;y>=0;y--)for(int x=0;x<w;x++){
                    int r=b.get()&255,g=b.get()&255,bl=b.get()&255;b.get();rgb[y*w+x]=r<<16|g<<8|bl;
                }
                File tmp=new File(dir,"frame.tmp"),dst=new File(dir,"frame.jpg");
                if(!ImageIO.write(image,"jpg",tmp))throw new IOException("Missing JPEG encoder");
                java.nio.file.Files.move(tmp.toPath(),dst.toPath(),StandardCopyOption.REPLACE_EXISTING);
                long decisions=0;
                for(int f=1;f<playSession.seats.length;f++)if(f!=GameRules.NEUTRAL_FRACTION)decisions+=((AiNeural)gameController.getAiList().get(f)).neuralDecisions;
                File meta=new File(dir,"game.json.tmp");
                java.nio.file.Files.writeString(meta.toPath(),"{\"human\":1,\"bots\":"+bots+",\"seed\":"+seed+",\"tiles\":"+gameController.fieldManager.activeHexes.size()+",\"turn\":"+gameController.turn+",\"events\":"+eventCount+",\"ai_decisions\":"+decisions+
                    ",\"play_protocol\":"+PLAY_PROTOCOL+",\"model_verified\":true,\"loaded_model_sha256\":\""+modelSha256+"\",\"source_format\":\""+modelFormat+"\",\"policy_format\":\""+checkedActor.format()+"\",\"neural_bots\":"+bots+
                    ",\"policy_decisions\":"+playSession.decisions+",\"spatial_decisions\":"+playSession.spatialDecisions+",\"executed_actions\":"+playSession.executedActions+",\"end_turns\":"+playSession.endDecisions+",\"invalid_actions\":"+playSession.invalidActions+
                    ",\"search_budget\":"+playSession.searchBudget()+",\"search_eligible\":"+SearchBoard.supported(gameController)+",\"search_calls\":"+playSession.searchCalls+
                    ",\"search_nodes\":"+playSession.searchNodes+",\"search_simulations\":"+playSession.searchSimulations+",\"search_opponent_nodes\":"+playSession.searchOpponentNodes+",\"search_reply_nodes\":"+playSession.searchReplyNodes+
                    ",\"search_changed\":"+playSession.searchChanged+",\"search_fallbacks\":"+playSession.searchFallbacks+",\"search_errors\":"+playSession.searchErrors+",\"search_nanos\":"+playSession.searchNanos+",\"search_max_depth\":"+playSession.searchMaxDepth+
                    HumanExperience.status()+MatchReview.status(gameController)+",\"timestamp_ms\":"+System.currentTimeMillis()+"}");
                java.nio.file.Files.move(meta.toPath(),new File(dir,"game.json").toPath(),StandardCopyOption.REPLACE_EXISTING);
            }catch(Exception e){System.err.println("Browser frame skipped: "+e.getMessage());}
            finally{if(p!=null)p.dispose();}
        }
        @Override public void dispose(){HumanExperience.close();try{if(input!=null)input.close();}catch(IOException ignored){}if(NeuralRuntime.session==playSession)NeuralRuntime.session=null;super.dispose();}
    }
}
