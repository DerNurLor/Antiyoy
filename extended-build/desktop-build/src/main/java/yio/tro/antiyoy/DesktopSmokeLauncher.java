package yio.tro.antiyoy;

import com.badlogic.gdx.Gdx;
import com.badlogic.gdx.backends.lwjgl3.Lwjgl3Application;
import com.badlogic.gdx.backends.lwjgl3.Lwjgl3ApplicationConfiguration;
import yio.tro.antiyoy.ai.Difficulty;
import yio.tro.antiyoy.ai.master.AiNeural;
import yio.tro.antiyoy.ai.neural.NeuralRuntime;
import yio.tro.antiyoy.gameplay.NeuralSearch;
import yio.tro.antiyoy.gameplay.SearchBoard;
import yio.tro.antiyoy.gameplay.DebugFlags;
import yio.tro.antiyoy.gameplay.LevelSize;
import yio.tro.antiyoy.gameplay.Hex;
import java.util.ArrayDeque;
import java.util.HashSet;
import yio.tro.antiyoy.gameplay.TerrainSettings;
import yio.tro.antiyoy.gameplay.WorldNavigationProbe;
import yio.tro.antiyoy.gameplay.game_view.GraphicsProbe;
import yio.tro.antiyoy.gameplay.loading.LoadingManager;
import yio.tro.antiyoy.gameplay.loading.LoadingParameters;
import yio.tro.antiyoy.gameplay.loading.LoadingType;
import yio.tro.antiyoy.gameplay.rules.GameRules;

public final class DesktopSmokeLauncher {
    public static void main(String[] args) {
        String mode = args.length == 0 ? "league" : args[0];
        if (!mode.equals("league") && !mode.equals("world") && !mode.equals("normal") && !mode.equals("graphics") && !mode.equals("doctrine") && !mode.equals("easy") && !mode.equals("neural-world") && !mode.equals("human-replay") && !mode.equals("mobile-mcts"))
            throw new IllegalArgumentException("Expected league, world, graphics or normal");
        YioGdxGame.platformType = PlatformType.pc;
        Lwjgl3ApplicationConfiguration config = new Lwjgl3ApplicationConfiguration();
        config.setTitle("Antiyoy Extended - engine verification");
        config.setWindowedMode(480, 800);
        config.useVsync(false);
        config.setForegroundFPS(0);
        new Lwjgl3Application(mode.equals("normal") ? new YioGdxGame() : new SmokeGame(mode), config);
    }

    private static final class SmokeGame extends YioGdxGame {
        final String mode;
        final long deadline = System.nanoTime() + 600_000_000_000L;
        boolean started;
        int iterations, turns, tiles;
        int beforeTurn;
        SmokeGame(String mode) { this.mode = mode; }

        private void assertConnectedTerrain() {
            HashSet<Hex> reached = new HashSet<>();
            ArrayDeque<Hex> queue = new ArrayDeque<>();
            Hex first = gameController.fieldManager.activeHexes.get(0);
            reached.add(first);
            queue.add(first);
            while(!queue.isEmpty()) {
                Hex h=queue.removeFirst();
                for(int dir=0;dir<6;dir++) {
                    Hex next=h.getAdjacentHex(dir);
                    if(next!=null&&!next.isNullHex()&&next.active&&reached.add(next))queue.addLast(next);
                }
            }
            if(reached.size()!=tiles)throw new AssertionError("Disconnected generated terrain: "+reached.size()+"/"+tiles);
            System.out.println("ENGINE TERRAIN PASS: "+tiles+" connected cells");
        }

        /** Exercise the exact capture hooks and a real engine finish, in an isolated test directory. */
        private yio.tro.antiyoy.gameplay.NeuralLegalActions.Action humanRecruit(){
            var candidates=yio.tro.antiyoy.gameplay.NeuralLegalActions.enumerate(gameController,0,false,false).byType[1];
            if(candidates.size()<2)throw new AssertionError("Expected multiple real target choices");
            return candidates.stream().filter(a->a.target.fraction==0&&a.target.isFree()).findFirst().orElse(candidates.get(0));
        }

        private void verifyHumanReplay(int bots,int size){
            try{
                var root=java.nio.file.Files.createTempDirectory("human-replay-smoke-");
                var actor=yio.tro.antiyoy.ai.neural.NeuralPolicy.randomDeep(53,256);
                java.io.File model=root.resolve("model.bin").toFile();
                try(java.io.FileOutputStream out=new java.io.FileOutputStream(model)){actor.write(out);}
                String sha=java.util.HexFormat.of().formatHex(java.security.MessageDigest.getInstance("SHA-256").digest(java.nio.file.Files.readAllBytes(model.toPath())));
                yio.tro.antiyoy.ai.neural.NeuralRuntime.session=new yio.tro.antiyoy.ai.neural.NeuralRuntime.Session(actor,null,BrowserPlayLauncher.modelSeats(bots),53);
                LoadingParameters p=LoadingParameters.getInstance();p.loadingType=LoadingType.skirmish;p.playersNumber=1;p.fractionsQuantity=yio.tro.antiyoy.gameplay.HumanExperience.slotsForOpponents(bots);
                p.levelSize=size;p.colorOffset=0;p.difficulty=Difficulty.NEURAL;p.slayRules=false;p.extendedEconomy=false;p.economyRevision=0;
                p.diplomacy=false;p.fogOfWar=false;p.treesPercentageIndex=2;p.genProvinces=1;p.aiStyle=1;p.campaignLevelIndex=53;
                p.terrainSettings=new TerrainSettings(60,55,18,1,55);
                YioGdxGame.random.setSeed(53);gameController.random.setSeed(53);
                LoadingManager.getInstance().startGame(p);
                gameController.turn=0;
                for(var province:gameController.fieldManager.provinces)if(province.getFraction()==0)province.money=1000;
                yio.tro.antiyoy.gameplay.HumanExperience.start(root.toFile(),gameController,sha,size,bots,53,true);
                var family=root.resolve("human-family.bin");
                var spatial=root.resolve("human-spatial.bin");
                // An unsuccessful undo does not change anything. Undo the first real
                // action, including the first observation of the turn, then repeat it.
                gameController.snapshotManager.clear();
                gameController.undoAction();
                var first=humanRecruit();
                String firstChoice=first.description();
                if(!yio.tro.antiyoy.gameplay.NeuralLegalActions.execute(gameController,0,first))throw new AssertionError("First action failed");
                // The observer must see every real country, including IDs beyond
                // the neutral slot. The neutral fraction is never a country row.
                float[] countries=((yio.tro.antiyoy.ai.master.AiNeural)gameController.getAiList().get(0)).latestNationFeatures();
                int observed=0;
                for(int off=0;off<countries.length;off+=yio.tro.antiyoy.ai.neural.NeuralPolicy.COUNTRY_FEATURES)if(countries[off]>0)observed++;
                if(observed!=bots+1)throw new AssertionError("Wrong number of observed countries: "+observed+" expected "+(bots+1));
                byte[] originalFamily=java.nio.file.Files.readAllBytes(family);
                byte[] originalSpatial=java.nio.file.Files.readAllBytes(spatial);
                gameController.undoAction();
                if(java.nio.file.Files.size(family)!=0||java.nio.file.Files.size(spatial)!=0)throw new AssertionError("Undo left first-action examples");
                gameController.undoAction();
                var repeated=yio.tro.antiyoy.gameplay.NeuralLegalActions.enumerate(gameController,0,false,false).byType[1].stream()
                    .filter(a->a.description().equals(firstChoice)).findFirst().orElseThrow();
                if(!yio.tro.antiyoy.gameplay.NeuralLegalActions.execute(gameController,0,repeated))throw new AssertionError("Repeated action failed");
                if(!java.util.Arrays.equals(originalFamily,java.nio.file.Files.readAllBytes(family))||
                    !java.util.Arrays.equals(originalSpatial,java.nio.file.Files.readAllBytes(spatial)))throw new AssertionError("Observation differs after undo");
                for(int i=1;i<4;i++)if(!yio.tro.antiyoy.gameplay.NeuralLegalActions.execute(gameController,0,humanRecruit()))throw new AssertionError("Capture fixture action failed");
                byte[] keptFamily=java.nio.file.Files.readAllBytes(family);
                byte[] keptSpatial=java.nio.file.Files.readAllBytes(spatial);
                for(int i=0;i<2;i++)if(!yio.tro.antiyoy.gameplay.NeuralLegalActions.execute(gameController,0,humanRecruit()))throw new AssertionError("Discard fixture action failed");
                gameController.undoAction();gameController.undoAction();
                if(!java.util.Arrays.equals(keptFamily,java.nio.file.Files.readAllBytes(family))||
                    !java.util.Arrays.equals(keptSpatial,java.nio.file.Files.readAllBytes(spatial)))throw new AssertionError("Undo did not preserve exact preceding prefix");
                for(int i=0;i<2;i++){
                    var choices=yio.tro.antiyoy.gameplay.NeuralLegalActions.enumerate(gameController,0,false,false).byType[1];
                    if(choices.size()<2||!yio.tro.antiyoy.gameplay.NeuralLegalActions.execute(gameController,0,choices.get(choices.size()-1)))throw new AssertionError("Replacement action failed");
                }
                // Test-only winner fixture; actual confirmation goes through FinishGameManager.
                gameController.fieldManager.provinces.removeIf(province->province.getFraction()!=0);
                gameController.finishGameManager.perform();
                String result=java.nio.file.Files.readString(root.resolve("human-result.json"));
                if(!result.contains("\"outcome\":\"won\"")||!result.contains("\"eligible\":true")||!result.contains("\"actions\":6")||!result.contains("\"turns\":1")||!result.contains("\"undo_count\":3")||!result.contains("\"discarded_actions\":3"))throw new AssertionError(result);
                for(int kind=0;kind<2;kind++){
                    var file=root.resolve(kind==0?"human-family.bin":"human-spatial.bin");
                    var data=java.nio.ByteBuffer.wrap(java.nio.file.Files.readAllBytes(file)).order(java.nio.ByteOrder.LITTLE_ENDIAN);
                    int width=896+2+(kind==0?0:16*60);
                    if(data.remaining()<4*width*4||data.remaining()%(width*4)!=0)throw new AssertionError("Bad capture binary");
                    while(data.remaining()>0){
                        for(int j=0;j<896;j++)if(!Float.isFinite(data.getFloat()))throw new AssertionError("Nonfinite observation");
                        int mask=(int)data.getFloat(),action=(int)data.getFloat();
                        if(mask<=0||action<0||action>=(kind==0?19:16)||(mask&(1<<action))==0)throw new AssertionError("Illegal recorded choice");
                        for(int j=898;j<width;j++)if(!Float.isFinite(data.getFloat()))throw new AssertionError("Nonfinite candidate");
                    }
                }
                // Six final actions remain in the visual journal, not the discarded branch.
                var visual=root.resolve("match-review.bin");
                try(var in=new java.io.DataInputStream(java.nio.file.Files.newInputStream(visual))){
                    if(in.readInt()!=0x41595231)throw new AssertionError("Bad visual replay header");
                    int cells=in.readInt(),slots=in.readInt();if(cells<=0||slots!=p.fractionsQuantity)throw new AssertionError("Bad visual replay geometry");
                    in.skipNBytes(8L*cells);int moves=0,last=-1;while(in.available()>0){
                        int actorId=in.readInt(),kind=in.readInt();in.readInt();in.readInt();in.readInt();int changes=in.readInt();
                        if(actorId==0&&kind>0&&kind<19)moves++;
                        if(changes<0||changes>cells)throw new AssertionError("Bad review delta");
                        in.skipNBytes(17*4L+8L*changes);last=kind;
                    }
                    if(moves!=6||last!=21)throw new AssertionError("Visual replay retained discarded actions: "+moves);
                }
                yio.tro.antiyoy.gameplay.HumanExperience.close();
                yio.tro.antiyoy.ai.neural.NeuralRuntime.session=null;
                for(var file:root.toFile().listFiles())file.delete();root.toFile().delete();
                System.out.println("ENGINE PASS: human-replay, opponents="+bots);
            }catch(Exception e){throw new IllegalStateException("Human replay smoke failed",e);}
        }

        /** Exercise the handset path: imported local model, no desktop Session. */
        private void verifyMobileSearch(){
            java.io.File file=null;
            try{
                file=java.io.File.createTempFile("antiyoy-mobile-search-", ".bin");
                try(java.io.FileOutputStream out=new java.io.FileOutputStream(file)){
                    new yio.tro.antiyoy.ai.neural.NeuralPolicy(53).write(out);
                }
                NeuralRuntime.session=null;
                NeuralRuntime.configureImport(file,null,null);
                int[] pref={NeuralSearch.DEEP};
                java.util.List<String> notices=new java.util.ArrayList<>();
                NeuralRuntime.configureLocalSearch(()->pref[0],notices::add);
                LoadingParameters p=LoadingParameters.getInstance();p.loadingType=LoadingType.skirmish;
                p.playersNumber=0;p.fractionsQuantity=2;p.levelSize=LevelSize.SMALL;p.colorOffset=0;p.difficulty=Difficulty.NEURAL;
                p.slayRules=false;p.extendedEconomy=false;p.economyRevision=0;p.diplomacy=false;p.fogOfWar=false;
                p.treesPercentageIndex=2;p.genProvinces=1;p.aiStyle=1;p.campaignLevelIndex=53;
                p.terrainSettings=new TerrainSettings(60,55,18,1,55);
                YioGdxGame.random.setSeed(53);gameController.random.setSeed(53);
                LoadingManager.getInstance().startGame(p);
                if(NeuralRuntime.session!=null||NeuralRuntime.checkpointSource()!=NeuralRuntime.SOURCE_IMPORTED||
                    !SearchBoard.supported(gameController)||NeuralRuntime.localSearchBudget()!=48||notices.isEmpty())
                    throw new AssertionError("Handset search not active");
                pref[0]=0;
                if(NeuralRuntime.localSearchBudget()!=48)throw new AssertionError("Preference changed during game");
                gameController.turn=0;
                for(var province:gameController.fieldManager.provinces)if(province.getFraction()==0)province.money=100;
                AiNeural ai=(AiNeural)gameController.getAiList().get(0);
                ai.perform();
                NeuralRuntime.LocalSearchSummary stats=NeuralRuntime.localSearchSummary();
                if(stats.calls<1||stats.simulations<1||stats.calls>NeuralSearch.turnProbeLimit(48)
                    ||stats.simulations>stats.calls*48||stats.errors!=0||ai.neuralInvalid!=0)
                    throw new AssertionError("Handset MCTS did not run legal bounded search, calls="+stats.calls+", simulations="+stats.simulations+", errors="+stats.errors);
                LoadingManager.getInstance().startGame(p);
                if(NeuralRuntime.localSearchBudget()!=0||NeuralRuntime.localSearchSummary().calls!=0)
                    throw new AssertionError("Disabled setting was not applied at new game");
                pref[0]=NeuralSearch.FAST;p.fogOfWar=true;
                LoadingManager.getInstance().startGame(p);
                if(NeuralRuntime.localSearchBudget()!=0||!NeuralRuntime.localSearchSummary().status.equals("unsupported"))
                    throw new AssertionError("Unsupported rule set did not fall back");
                pref[0]=999;p.fogOfWar=false;
                LoadingManager.getInstance().startGame(p);
                if(NeuralRuntime.localSearchBudget()!=0)throw new AssertionError("Invalid stored search preference");
                System.out.println("ENGINE PASS: mobile-mcts calls="+stats.calls+", sims="+stats.simulations+", changed="+stats.changed);
            }catch(java.io.IOException e){throw new RuntimeException(e);}
            finally{NeuralRuntime.configureLocalSearch(null,null);NeuralRuntime.configureImport(null,null,null);if(file!=null)file.delete();}
        }

        @Override public void render() {
            if (System.nanoTime() > deadline) throw new IllegalStateException("Engine test deadline exceeded");
            if (!started) {
                super.render();
                if (!loadedResources || gameController == null || gameView == null) return;
                DebugFlags.testMode = !mode.equals("graphics");
                SettingsManager.autosave = false;
                SettingsManager.soundEnabled = false;
                SettingsManager.musicEnabled = false;
                SettingsManager.replaysEnabled = false;
                MusicManager.getInstance().stop();
                if(mode.equals("neural-world")){
                    try{
                        java.io.File f=java.io.File.createTempFile("antiyoy-import", ".bin");
                        java.nio.file.Files.write(f.toPath(),Gdx.files.internal(yio.tro.antiyoy.ai.neural.NeuralRuntime.ASSET).readBytes());
                        yio.tro.antiyoy.ai.neural.NeuralRuntime.configureImport(f,null,null);
                        if(yio.tro.antiyoy.ai.neural.NeuralRuntime.checkpointSource()!=2)throw new AssertionError("Imported model not selected");
                        java.nio.file.Files.write(f.toPath(),new byte[]{1,2,3});
                        yio.tro.antiyoy.ai.neural.NeuralRuntime.configureImport(f,null,null);
                        if(yio.tro.antiyoy.ai.neural.NeuralRuntime.checkpointSource()!=1)throw new AssertionError("Packaged fallback not selected");
                        f.delete();yio.tro.antiyoy.ai.neural.NeuralRuntime.configureImport(null,null,null);
                        System.out.println("ENGINE PASS: imported checkpoint and corrupted checkpoint fallback");
                    }catch(java.io.IOException e){throw new RuntimeException(e);}
                }
                if(mode.equals("mobile-mcts")){verifyMobileSearch();Gdx.app.exit();return;}
                if(mode.equals("human-replay")){
                    for(int bots=1;bots<=15;bots++){
                        int[] seats=BrowserPlayLauncher.modelSeats(bots);int opponents=0;
                        for(int f=1;f<seats.length;f++){
                            if(f==GameRules.NEUTRAL_FRACTION){if(seats[f]!=0)throw new AssertionError("Neutral is not a bot");}
                            else{if(seats[f]!=4)throw new AssertionError("Missing neural bot");opponents++;}
                        }
                        if(opponents!=bots)throw new AssertionError("Wrong browser seat count");
                    }
                    verifyHumanReplay(1,LevelSize.SMALL);
                    verifyHumanReplay(9,LevelSize.HUGE);
                    verifyHumanReplay(15,LevelSize.HUGE);
                    Gdx.app.exit();return;
                }
                LoadingParameters p = LoadingParameters.getInstance();
                p.loadingType = LoadingType.skirmish;
                p.levelSize = (mode.equals("league")||mode.equals("doctrine")||mode.equals("easy")) ? LevelSize.SMALL : LevelSize.WORLD;
                p.playersNumber = mode.equals("graphics") ? 1 : 0;
                p.fractionsQuantity = (mode.equals("league")||mode.equals("doctrine")||mode.equals("easy")) ? 6 : 17;
                p.terrainSettings = new TerrainSettings(60,70,30,2,70);
                p.difficulty = mode.equals("league") ? Difficulty.LEAGUE : mode.equals("easy") ? Difficulty.EASY : mode.equals("doctrine") ? Difficulty.GRANDMASTER : mode.equals("neural-world") ? Difficulty.NEURAL : Difficulty.STRATEGIST;
                p.colorOffset = 0;
                p.slayRules = false;
                p.extendedEconomy = true;
                p.economyRevision = 3;
                p.campaignLevelIndex = 20261226;
                p.diplomacy = !mode.equals("doctrine")&&!mode.equals("easy")&&!mode.equals("neural-world");
                p.aiStyle=0;
                if(mode.equals("doctrine")||mode.equals("easy")){YioGdxGame.random.setSeed(p.campaignLevelIndex);gameController.random.setSeed(p.campaignLevelIndex);}
                if(mode.equals("graphics")){p.treesPercentageIndex=3;p.genProvinces=1;}
                LoadingManager.getInstance().startGame(p);
                if (!GameRules.usesNationalEconomy()) throw new AssertionError("Wrong economy revision");
                tiles = gameController.fieldManager.activeHexes.size();
                if (tiles <= 0) throw new AssertionError("Empty generated map");
                assertConnectedTerrain();
                if(mode.equals("graphics")) { GraphicsProbe.run(gameView); Gdx.app.exit(); return; }
                if(mode.equals("world"))WorldNavigationProbe.run(gameController);
                beforeTurn = gameController.turn;
                started = true;
                System.out.println("ENGINE START: " + mode + ", tiles=" + tiles);
                return;
            }
            // Drive the real game directly so exceptions are not swallowed by its renderer.
            for (int i=0; i<16; i++) {
                gameController.move();
                iterations++;
                if (gameController.turn != beforeTurn) {
                    turns++;
                    beforeTurn = gameController.turn;
                }
                if (gameController.fieldManager.activeHexes.isEmpty()) throw new AssertionError("Map disappeared");
                if (iterations % 500 == 0)
                    System.out.println("ENGINE PROGRESS: loops=" + iterations + ", turns=" + turns);
                if (mode.equals("league") && gameController.isLeagueFinished()) {
                    if (!Gdx.files.local("antiyoy-league-v031.csv").exists()) throw new AssertionError("No League CSV");
                    System.out.println("ENGINE PASS: league, turns=" + turns);
                    Gdx.app.exit();
                    return;
                }
                if ((mode.equals("doctrine")||mode.equals("easy")) && turns>=72) {
                    int farms=0,towers=0,forts=0,recruits=0,forecast=0,plans=0;
                    for(yio.tro.antiyoy.ai.AbstractAi a:gameController.getAiList()){
                        if(!(a instanceof yio.tro.antiyoy.ai.master.AiStrategic))throw new AssertionError("Wrong AI factory");
                        yio.tro.antiyoy.ai.master.AiStrategic ai=(yio.tro.antiyoy.ai.master.AiStrategic)a;
                        farms+=ai.farmsBuilt;towers+=ai.towersBuilt;forts+=ai.fortsBuilt;
                        recruits+=ai.recruitsBuilt;forecast+=ai.forecasts;plans+=ai.plans;
                    }
                    if(forecast<1||farms<1||recruits<1)throw new AssertionError("AI did not develop");
                    if(mode.equals("doctrine")&&plans<1)throw new AssertionError("No strategic planning");
                    if(mode.equals("easy")&&plans!=0)throw new AssertionError("Easy should not run beam planning");
                    System.out.println("ENGINE PASS: "+mode+" farms="+farms+" towers="+towers+" forts="+forts+" recruits="+recruits+" forecasts="+forecast+" plans="+plans);
                    Gdx.app.exit();return;
                }
                if (mode.equals("neural-world")&&turns>=32){
                    long choices=0;
                    for(yio.tro.antiyoy.ai.AbstractAi a:gameController.getAiList()){
                        if(!(a instanceof yio.tro.antiyoy.ai.master.AiNeural))throw new AssertionError("Trained checkpoint not loaded on WORLD");
                        choices+=((yio.tro.antiyoy.ai.master.AiNeural)a).neuralDecisions;
                        if(((yio.tro.antiyoy.ai.master.AiNeural)a).neuralInvalid!=0)throw new AssertionError("Invalid neural action");
                    }
                    if(choices<1)throw new AssertionError("No neural inference");
                    System.out.println("ENGINE PASS: neural-world, tiles="+tiles+", turns="+turns+", decisions="+choices);
                    Gdx.app.exit();return;
                }
                if (mode.equals("world") && turns >= 32) {
                    System.out.println("ENGINE PASS: world, tiles=" + tiles + ", turns=" + turns);
                    Gdx.app.exit();
                    return;
                }
                if (iterations >= 30_000) throw new AssertionError("Turn progression timed out");
            }
        }
    }
}
