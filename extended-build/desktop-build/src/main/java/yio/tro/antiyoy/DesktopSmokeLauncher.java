package yio.tro.antiyoy;

import com.badlogic.gdx.Gdx;
import com.badlogic.gdx.backends.lwjgl3.Lwjgl3Application;
import com.badlogic.gdx.backends.lwjgl3.Lwjgl3ApplicationConfiguration;
import yio.tro.antiyoy.ai.Difficulty;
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
        if (!mode.equals("league") && !mode.equals("world") && !mode.equals("normal") && !mode.equals("graphics") && !mode.equals("doctrine") && !mode.equals("easy") && !mode.equals("neural-world"))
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
