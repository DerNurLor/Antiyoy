package yio.tro.antiyoy;

import com.badlogic.gdx.Gdx;
import com.badlogic.gdx.backends.lwjgl3.Lwjgl3Application;
import com.badlogic.gdx.backends.lwjgl3.Lwjgl3ApplicationConfiguration;
import yio.tro.antiyoy.ai.*;
import yio.tro.antiyoy.ai.master.*;
import yio.tro.antiyoy.ai.neural.*;
import yio.tro.antiyoy.gameplay.*;
import yio.tro.antiyoy.gameplay.loading.*;
import yio.tro.antiyoy.gameplay.rules.GameRules;

import java.io.*;
import java.util.*;

/** Fast self-play using the *actual* Antiyoy GameController, not a surrogate simulation.
 * 48 PPO warm-up games -> 192 sampled PPO games, 4 validation checkpoints, independent held-out test.
 */
public final class NeuralTrainingLauncher {
    public static void main(String[] args) {
        if(args.length<1)throw new IllegalArgumentException("Need output directory");
        File out=new File(args[0]);if(!out.isDirectory()&&!out.mkdirs())throw new IllegalArgumentException("Cannot create output");
        int teacher=args.length>1?Integer.parseInt(args[1]):48;
        int train=args.length>2?Integer.parseInt(args[2]):192;
        if(teacher<0||train<8||teacher%4!=0||train%4!=0)throw new IllegalArgumentException("Training games must be multiples of four");
        YioGdxGame.platformType=PlatformType.pc;
        Lwjgl3ApplicationConfiguration cfg=new Lwjgl3ApplicationConfiguration();
        cfg.setTitle("Antiyoy self-play");cfg.setWindowedMode(480,800);cfg.useVsync(false);cfg.setForegroundFPS(0);
        int seed=args.length>5?Integer.parseInt(args[5]):0;
        // Only the canonical publisher (or a legacy seed-zero run needing
        // exact parameter distance) actually needs startup weight arrays.
        boolean metadataOnly=seed!=0&&"1".equals(System.getenv("NEURAL_ROLLOUT_WORKER"))
                &&"0".equals(System.getenv("NEURAL_WORKER_WRITE_CHECKPOINTS"));
        NeuralPolicy start=readOptional(args,3,metadataOnly);
        NeuralPolicy reference=readOptional(args,4,metadataOnly);
        int validation=args.length>6?Integer.parseInt(args[6]):24;
        int test=args.length>7?Integer.parseInt(args[7]):24;
        int minutes=args.length>8?Integer.parseInt(args[8]):20;
        int roundLimit=args.length>9?Integer.parseInt(args[9]):0;
        boolean large=args.length>10&&"1".equals(args[10]);
        if(seed<0||seed>99000000||validation<8||validation%2!=0||test<8||test%2!=0||minutes<0||minutes>1440||roundLimit<0||roundLimit>600)
            throw new IllegalArgumentException("Invalid seed/evaluation/deadline/round settings");
        new Lwjgl3Application(new TrainingGame(out,teacher,train,start,reference,seed,validation,test,minutes,roundLimit,large),cfg);
    }
    private static NeuralPolicy readOptional(String[] args,int i,boolean metadataOnly){
        if(args.length<=i||args[i].isEmpty())return null;
        try(InputStream in=new FileInputStream(args[i])){
            return metadataOnly?NeuralPolicy.readRemote(in,(x,mask,c,t)->{throw new IllegalStateException("Startup metadata is not an actor");}):NeuralPolicy.read(in);
        }
        catch(IOException e){throw new IllegalArgumentException("Invalid model checkpoint: "+args[i],e);}
    }


    private static String eventJson(long[] values){
        StringBuilder b=new StringBuilder("{");
        for(TrainingEvents.Kind k:TrainingEvents.KINDS){if(k.ordinal()>0)b.append(',');b.append('"').append(k.key()).append("\":").append(values[k.ordinal()]);}
        return b.append('}').toString();
    }

    private static final class Metrics{
        int matches,wins,baselineWins,ties,modelSeats,baselineSeats,modelSurvivors,baselineSurvivors,actualWins,actualGames,rounds;
        double modelShare,baselineShare,modelProfit,baseProfit,modelQuality,baseQuality,modelPlacement,basePlacement;
        double[] modelStats=new double[4],baseStats=new double[4];
        double[] modelSurvivorStats=new double[6],baseSurvivorStats=new double[6];
        long modelFarms,baseFarms,modelTowers,baseTowers,modelRounds,baseRounds;
        long decisions;
        final long[] modelEvents=new long[TrainingEvents.KINDS.length],baseEvents=new long[TrainingEvents.KINDS.length];
        void add(GameController gc,int[] seats,int winner,int round,boolean actual,long choices){
            int n=seats.length;
            matches++;rounds+=round;decisions+=choices;
            if(winner<0)ties++;else if(seats[winner]==4)wins++;else baselineWins++;
            if(actual){actualGames++;if(winner>=0&&seats[winner]==4)actualWins++;}
            for(int f=0;f<n;f++){
                TrainingReward.State s=AiNeural.measure(gc,f);
                boolean m=seats[f]==4;
                if(m)modelPlacement+=s.placement();else basePlacement+=s.placement();
                for(TrainingEvents.Kind k:TrainingEvents.KINDS)(m?modelEvents:baseEvents)[k.ordinal()]+=NeuralRuntime.session.events.count(f,k);
                if(m){modelSeats++;modelShare+=s.share();modelProfit+=s.profit;modelQuality+=TrainingReward.quality(s);if(s.land>0)modelSurvivors++;}
                else{baselineSeats++;baselineShare+=s.share();baseProfit+=s.profit;baseQuality+=TrainingReward.quality(s);if(s.land>0)baselineSurvivors++;}
                double[] stats=m?modelStats:baseStats;
                stats[0]+=s.farmDensity();stats[1]+=s.fortified();stats[2]+=s.economic();stats[3]+=s.armyReady();
                if(s.land>0){
                    double[] alive=m?modelSurvivorStats:baseSurvivorStats;
                    alive[0]+=s.farmDensity();alive[1]+=s.fortified();alive[2]+=s.economic();alive[3]+=s.armyReady();alive[4]+=TrainingReward.quality(s);alive[5]+=s.profit;
                }
                int farms=0,towers=0;
                if(gc.getAiList().get(f) instanceof AiStrategic){
                    AiStrategic ai=(AiStrategic)gc.getAiList().get(f);farms=ai.farmsBuilt;towers=ai.towersBuilt+ai.fortsBuilt;
                }
                if(m){modelFarms+=farms;modelTowers+=towers;modelRounds+=Math.max(1,round);}
                else{baseFarms+=farms;baseTowers+=towers;baseRounds+=Math.max(1,round);}
            }
        }
        double meanModel(){return modelShare/Math.max(1,modelSeats);}
        double meanBase(){return baselineShare/Math.max(1,baselineSeats);}
        double objective(){return (double)wins/Math.max(1,matches)+meanModel()-meanBase()+.65*(modelQuality/Math.max(1,modelSeats)-baseQuality/Math.max(1,baselineSeats));}
        // Exact additive statistics for parallel workers. Round only after combining all matches.
        String rawJson(){
            return "{\"matches\":"+matches+",\"wins\":"+wins+",\"baselineWins\":"+baselineWins+
                ",\"ties\":"+ties+",\"modelSeats\":"+modelSeats+",\"baselineSeats\":"+baselineSeats+
                ",\"modelSurvivors\":"+modelSurvivors+",\"baselineSurvivors\":"+baselineSurvivors+
                ",\"actualWins\":"+actualWins+",\"actualGames\":"+actualGames+",\"rounds\":"+rounds+
                ",\"modelShare\":"+modelShare+",\"baselineShare\":"+baselineShare+
                ",\"modelProfit\":"+modelProfit+",\"baseProfit\":"+baseProfit+
                ",\"modelQuality\":"+modelQuality+",\"baseQuality\":"+baseQuality+",\"modelPlacement\":"+modelPlacement+",\"basePlacement\":"+basePlacement+
                ",\"modelStats\":"+Arrays.toString(modelStats)+",\"baseStats\":"+Arrays.toString(baseStats)+
                ",\"modelSurvivorStats\":"+Arrays.toString(modelSurvivorStats)+",\"baseSurvivorStats\":"+Arrays.toString(baseSurvivorStats)+
                ",\"modelFarms\":"+modelFarms+",\"baseFarms\":"+baseFarms+",\"modelTowers\":"+modelTowers+
                ",\"baseTowers\":"+baseTowers+",\"modelRounds\":"+modelRounds+",\"baseRounds\":"+baseRounds+
                ",\"decisions\":"+decisions+",\"modelEvents\":"+eventJson(modelEvents)+",\"baselineEvents\":"+eventJson(baseEvents)+"}";
        }
        String json(){
            StringBuilder b=new StringBuilder(String.format(Locale.ROOT,"{\"matches\":%d,\"wins_by_territory\":%d,\"opponent_wins\":%d,\"ties\":%d,\"actual_wins\":%d,\"actual_finishes\":%d,\"model_seats\":%d,\"baseline_seats\":%d,\"model_mean_territory\":%.6f,\"baseline_mean_territory\":%.6f,\"model_mean_profit\":%.4f,\"baseline_mean_profit\":%.4f,\"model_survivors\":%d,\"rounds\":%d,\"decisions\":%d",
                matches,wins,baselineWins,ties,actualWins,actualGames,modelSeats,baselineSeats,meanModel(),meanBase(),modelProfit/Math.max(1,modelSeats),baseProfit/Math.max(1,baselineSeats),modelSurvivors,rounds,decisions));
            String[] keys={"farm_density","fortified_border","economy","army_ready"};
            for(int i=0;i<keys.length;i++)b.append(String.format(Locale.ROOT,",\"model_mean_%s\":%.6f,\"baseline_mean_%s\":%.6f",keys[i],modelStats[i]/Math.max(1,modelSeats),keys[i],baseStats[i]/Math.max(1,baselineSeats)));
            b.append(String.format(Locale.ROOT,",\"model_mean_quality\":%.6f,\"baseline_mean_quality\":%.6f,\"model_farms_built_per_100_rounds\":%.4f,\"baseline_farms_built_per_100_rounds\":%.4f,\"model_towers_built_per_100_rounds\":%.4f,\"baseline_towers_built_per_100_rounds\":%.4f}",
                modelQuality/Math.max(1,modelSeats),baseQuality/Math.max(1,baselineSeats),100.0*modelFarms/Math.max(1,modelRounds),100.0*baseFarms/Math.max(1,baseRounds),100.0*modelTowers/Math.max(1,modelRounds),100.0*baseTowers/Math.max(1,baseRounds)));
            b.setLength(b.length()-1);
            b.append(",\"baseline_survivors\":").append(baselineSurvivors);
            String[] aliveKeys={"farm_density","fortified_border","economy","army_ready","quality","profit"};
            for(int i=0;i<aliveKeys.length;i++){
                b.append(",\"model_survivor_mean_").append(aliveKeys[i]).append("\":").append(modelSurvivors==0?"null":String.format(Locale.ROOT,"%.6f",modelSurvivorStats[i]/modelSurvivors));
                b.append(",\"baseline_survivor_mean_").append(aliveKeys[i]).append("\":").append(baselineSurvivors==0?"null":String.format(Locale.ROOT,"%.6f",baseSurvivorStats[i]/baselineSurvivors));
            }
            b.append(",\"model_events\":").append(eventJson(modelEvents)).append(",\"baseline_events\":").append(eventJson(baseEvents)).append('}');
            return b.toString();
        }
    }

    private static final class TrainingGame extends YioGdxGame{
        // A persistent worker owns exactly one real engine, isolated in its own JVM.
        final boolean workerMode="1".equals(System.getenv("NEURAL_ROLLOUT_WORKER"));
        String jobId,jobActorId,jobFrozenId;
        int jobPolicyVersion,matchOpponentDifficulty=-1;
        String matchCurriculum="standard";
        boolean[] livingScratch;
        NeuralPolicy jobActor,jobFrozen;
        private WorkerInference inference;
        private final LinkedHashMap<String,NeuralPolicy> workerActors=new LinkedHashMap<>(16,.75f,true);
        private long workerActorBytes;
        private NeuralPolicy readCachedActor(String path,String expected)throws Exception{
            if(!expected.matches("[a-f0-9]{64}"))throw new IOException("Invalid checkpoint identity");
            NeuralPolicy cached=workerActors.get(expected);if(cached!=null)return cached;
            // The SHA and CRC are verified in the same streaming pass. A
            // batched worker stores architecture and a bound backend only.
            java.security.MessageDigest hash=java.security.MessageDigest.getInstance("SHA-256");
            NeuralPolicy p;
            try(InputStream in=new java.security.DigestInputStream(new FileInputStream(path),hash)){
                p=inference==null?NeuralPolicy.read(in):NeuralPolicy.readRemote(in,inference.forModel(expected));
            }
            if(!java.util.HexFormat.of().formatHex(hash.digest()).equals(expected))throw new IOException("Inference weights changed");
            long bytes=localActorBytes(p),limit=Math.max(16L<<20,Math.min(96L<<20,Runtime.getRuntime().maxMemory()/8));
            while(!workerActors.isEmpty()&&(workerActors.size()>=8||workerActorBytes+bytes>limit)){
                Iterator<Map.Entry<String,NeuralPolicy>> it=workerActors.entrySet().iterator();
                Map.Entry<String,NeuralPolicy> old=it.next();workerActorBytes-=localActorBytes(old.getValue());it.remove();
            }
            workerActors.put(expected,p);workerActorBytes+=bytes;return p;
        }
        private static long localActorBytes(NeuralPolicy actor){return actor.hasLocalWeights()?4L*actor.parameterCount():0;}
        /** Persistent local Unix socket; no model decisions are invented by the Java controller. */
        private static final class WorkerInference implements AutoCloseable{
            final java.nio.channels.SocketChannel socket;
            final DataInputStream in;final DataOutputStream out;
            final java.nio.ByteBuffer frame=java.nio.ByteBuffer.allocate(44+4*(NeuralPolicy.INPUTS+NeuralPolicy.POINTER_WIDTH*NeuralPolicy.CANDIDATE_FEATURES));
            WorkerInference(String path)throws IOException{
                socket=java.nio.channels.SocketChannel.open(java.net.StandardProtocolFamily.UNIX);
                socket.connect(java.net.UnixDomainSocketAddress.of(path));
                in=new DataInputStream(new BufferedInputStream(java.nio.channels.Channels.newInputStream(socket)));
                out=new DataOutputStream(new BufferedOutputStream(java.nio.channels.Channels.newOutputStream(socket)));
            }
            NeuralPolicy.Inference forModel(String sha){
                byte[] key=java.util.HexFormat.of().parseHex(sha);
                if(key.length!=32)throw new IllegalArgumentException("Invalid inference checkpoint hash");
                return (x,mask,candidates,temperature)->{
                    try{
                        int count=candidates==null?0:candidates.length;
                        frame.clear();frame.put(key).putInt(mask).putInt(count).putFloat((float)temperature);
                        for(float v:x)frame.putFloat(v);
                        if(candidates!=null)for(float[] row:candidates)for(float v:row)frame.putFloat(v);
                        out.write(frame.array(),0,frame.position());out.flush();
                        if(in.readInt()!=0)throw new IOException("Batched inference rejected request");
                        NeuralPolicy.Output result=new NeuralPolicy.Output();result.value=in.readFloat();float sum=0;
                        for(int i=0;i<NeuralPolicy.ACTIONS;i++){float p=in.readFloat();if(!Float.isFinite(p)||p<0||((mask&(1<<i))==0&&p!=0))throw new IOException("Invalid policy likelihood");result.probabilities[i]=p;sum+=p;}
                        if(!Float.isFinite(result.value)||Math.abs(sum-1)>1e-4)throw new IOException("Invalid policy value");
                        return result;
                    }catch(IOException e){throw new IllegalStateException("PyTorch batched inference disconnected",e);}
                };
            }
            public void close()throws IOException{socket.close();}
        }
        final File out;final int teacherGames,trainGames,trainingSeedOffset,seedOverride,validationGames,testGames,roundLimit;
        final int benchmarkGames,benchmarkRounds;final String benchmarkId;
        final ArrayList<NeuralPolicy> archivedPolicies=new ArrayList<>();
        final ArrayList<String> archivedHashes=new ArrayList<>(),archiveResults=new ArrayList<>();
        int archiveAt;
        final boolean largeMaps;final TrainingSettings settings;NeuralPolicy reference;
        NeuralPolicy initial,model;
        final NeuralPolicy.Trainer trainer;
        NeuralPolicy frozen,selectedModel,imitation;
        final ArrayList<NeuralPolicy.Step> batch=new ArrayList<>();
        final ArrayList<String> validations=new ArrayList<>();
        long deadline;
        final File pauseRequest,pauseAck;
        String pausedToken;
        long pausedAt,nextPauseCheck;
        boolean runtimePublished;
        final File watchHeartbeat;
        long nextWatchNanos, nextProgressNanos;
        int lastWatchStage=-1;
        int liveSeed, liveSize;
        double best=-Double.MAX_VALUE,selectedDistance;
        int completedTeacher,completedTrain,validationAt,selectedAt,stage,index,checkpointEvery;
        int rounds,turns,startTurn,loops,cap;
        boolean ready,match;
        Metrics metrics,heldout,randomResult,imitationResult,duelResult,fixedCandidate,fixedReference;
        int[] seats;long totalChoices,trainingTurns,teacherTurns,totalSpatial,totalExecuted,totalInvalid,totalEnds,totalStops;
        final long[] trainingEvents=new long[TrainingEvents.KINDS.length];
        TrainingGame(File out,int teacher,int train,NeuralPolicy start,NeuralPolicy champion,int seed,int validation,int test,int minutes,int maxRounds,boolean large){
            String heartbeat=System.getenv("NEURAL_WATCH_FILE");
            pauseRequest=envFile("NEURAL_PAUSE_REQUEST");pauseAck=envFile("NEURAL_PAUSE_ACK");
            watchHeartbeat=heartbeat==null||heartbeat.isEmpty()?null:new File(heartbeat);
            benchmarkGames=Integer.parseInt(System.getenv().getOrDefault("NEURAL_BENCHMARK_GAMES","48"));
            benchmarkRounds=Integer.parseInt(System.getenv().getOrDefault("NEURAL_BENCHMARK_ROUNDS","120"));
            if(benchmarkGames<8||benchmarkGames>256||benchmarkGames%2!=0||benchmarkRounds<1||benchmarkRounds>600)throw new IllegalArgumentException("Invalid fixed benchmark");
            benchmarkId="classic-v1-p"+benchmarkGames+"-r"+benchmarkRounds;
            String archived=System.getenv("NEURAL_BENCHMARK_ARCHIVE");
            if(archived!=null)try{
                com.badlogic.gdx.utils.JsonValue list=new com.badlogic.gdx.utils.JsonReader().parse(archived);
                if(!list.isArray()||list.size>3)throw new IOException("Wrong archive set");
                for(com.badlogic.gdx.utils.JsonValue item:list){
                    String sha=item.getString("sha256");
                    byte[] data=java.nio.file.Files.readAllBytes(new File(item.getString("path")).toPath());
                    String actual=java.util.HexFormat.of().formatHex(java.security.MessageDigest.getInstance("SHA-256").digest(data));
                    if(!actual.equals(sha)||!sha.matches("[a-f0-9]{64}"))throw new IOException("Historical checkpoint changed");
                    archivedHashes.add(sha);archivedPolicies.add(NeuralPolicy.read(new ByteArrayInputStream(data)));
                }
            }catch(Exception e){throw new IllegalArgumentException("Invalid historical benchmark",e);}
            this.out=out;teacherGames=teacher;trainGames=train;checkpointEvery=Math.max(8,train/4/4*4);
            initial=start!=null&&!start.hasLocalWeights()?null:start!=null&&start.isDeep()?NeuralPolicy.randomDeep(81278123,start.width()):new NeuralPolicy(81278123);
            if(!workerMode&&start!=null&&start.isDeep())throw new IllegalArgumentException("AYN5 training requires PyTorch");
            if(workerMode){
                // Only startup snapshots need local parameters. Workers never
                // update them; real actors are bound to each immutable job.
                model=start==null?initial:start;
                reference=champion!=null?champion:start;
                trainer=null;
            }else{
                model=start==null?initial.copy():start.copy();frozen=model.copy();trainer=new NeuralPolicy.Trainer(model,719323L+seed);
                reference=champion!=null?champion.copy():start==null?null:start.copy();
            }
            seedOverride=seed;validationGames=validation;testGames=test;roundLimit=maxRounds;largeMaps=large;settings=new TrainingSettings(large);
            deadline=minutes==0?Long.MAX_VALUE:System.nanoTime()+minutes*60_000_000_000L;
            trainingSeedOffset=seed!=0?seed:(start==null?0:1_000_000+(int)(start.distance(initial)*123456)%1_000_000);
            if(teacher==0){if(!workerMode)imitation=model.copy();stage=1;}
        }
        private void writeCheckpoint(NeuralPolicy policy,String name){
            File dest=new File(out,name),tmp=new File(out,name+".tmp");
            try{
                try(FileOutputStream s=new FileOutputStream(tmp)){policy.write(s);s.getFD().sync();}
                try(InputStream s=new FileInputStream(tmp)){if(NeuralPolicy.read(s).distance(policy)!=0)throw new IOException("Checkpoint mismatch");}
                try{java.nio.file.Files.move(tmp.toPath(),dest.toPath(),java.nio.file.StandardCopyOption.ATOMIC_MOVE,java.nio.file.StandardCopyOption.REPLACE_EXISTING);}
                catch(java.nio.file.AtomicMoveNotSupportedException e){java.nio.file.Files.move(tmp.toPath(),dest.toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING);}
            }catch(IOException e){throw new RuntimeException("Cannot save training checkpoint",e);}
        }
        private void progress(){
            writeCheckpoint(model,"progress-policy.bin");
            String data=String.format(Locale.ROOT,"{\"teacher_games\":%d,\"ppo_games\":%d,\"teacher_samples\":%d,\"ppo_samples\":%d,\"seed\":%d}",completedTeacher,completedTrain,trainer.teacherSteps,trainer.policySteps,seedOverride);
            try{
                java.nio.file.Path tmp=new File(out,"progress.json.tmp").toPath(),dst=new File(out,"progress.json").toPath();
                java.nio.file.Files.write(tmp,data.getBytes(java.nio.charset.StandardCharsets.UTF_8));
                java.nio.file.Files.move(tmp,dst,java.nio.file.StandardCopyOption.REPLACE_EXISTING);
            }catch(IOException e){throw new RuntimeException(e);}
        }
        private static File envFile(String name){
            String path=System.getenv(name);return path==null||path.isEmpty()?null:new File(path);
        }
        private void publishRuntime(){
            if(runtimePublished)return;runtimePublished=true;
            File dir=envFile("NEURAL_PLAY_RUNTIME");if(dir==null)return;
            try{
                java.nio.file.Files.createDirectories(dir.toPath());
                java.nio.file.Files.writeString(dir.toPath().resolve("classpath.txt"),System.getProperty("java.class.path"));
                java.nio.file.Files.writeString(dir.toPath().resolve("java.txt"),System.getProperty("java.home")+File.separator+"bin"+File.separator+"java");
                java.nio.file.Files.writeString(dir.toPath().resolve("protocol.txt"),Integer.toString(BrowserPlayLauncher.PLAY_PROTOCOL));
            }catch(IOException e){System.err.println("Browser runtime metadata unavailable: "+e);}
        }
        private boolean pauseForBrowser(){
            if(workerMode||pauseRequest==null||pauseAck==null)return false;
            long now=System.nanoTime();
            if(pausedToken==null&&now<nextPauseCheck)return false;
            nextPauseCheck=now+100_000_000L;
            String token=null;
            try{
                long age=System.currentTimeMillis()-pauseRequest.lastModified();
                if(pauseRequest.isFile()&&age>=-1000&&age<15000){
                    String t=java.nio.file.Files.readString(pauseRequest.toPath()).trim();
                    if(t.matches("[a-f0-9]{32}"))token=t;
                }
            }catch(IOException ignored){}
            if(token!=null){
                if(!token.equals(pausedToken)){
                    try{
                        writeCheckpoint(model,"paused-policy.bin");
                        java.nio.file.Path tmp=new File(pauseAck.getPath()+".tmp").toPath();
                        java.nio.file.Files.writeString(tmp,"{\"token\":\""+token+"\",\"run\":\""+out.getName()+"\",\"phase\":\"engine\",\"ppo_games\":"+completedTrain+"}");
                        java.nio.file.Files.move(tmp,pauseAck.toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING);
                        if(pausedToken==null)pausedAt=now;
                        pausedToken=token;
                        System.out.println("NEURAL PAUSED FOR BROWSER");
                    }catch(Exception e){System.err.println("Cannot acknowledge browser pause: "+e.getMessage());return false;}
                }
                try{Thread.sleep(80);}catch(InterruptedException e){Thread.currentThread().interrupt();}
                return true;
            }
            if(pausedToken!=null){
                if(deadline!=Long.MAX_VALUE)deadline+=now-pausedAt;
                pausedToken=null;System.out.println("NEURAL RESUMED FROM BROWSER");
            }
            return false;
        }
        @Override public void render(){
            publishRuntime();
            if(pauseForBrowser())return;
            if(System.nanoTime()>deadline)throw new IllegalStateException("Training deadline exceeded");
            if(!ready){
                super.render();if(!loadedResources||gameController==null||gameView==null)return;
                DebugFlags.testMode=true;SettingsManager.autosave=false;SettingsManager.soundEnabled=false;
                SettingsManager.musicEnabled=false;SettingsManager.replaysEnabled=false;MusicManager.getInstance().stop();
                ready=true;System.out.println("NEURAL TRAIN START teacher="+teacherGames+" PPO="+trainGames);
                if(workerMode){
                    // Only the coordinator's first worker publishes the shared canonical snapshots.
                    // Each other worker still loads and verifies its own in-memory policies.
                    if(!"0".equals(System.getenv("NEURAL_WORKER_WRITE_CHECKPOINTS"))){
                        writeCheckpoint(model,"start-ayn4.bin");
                        writeCheckpoint(reference==null?model:reference,"reference-ayn4.bin");
                        writeCheckpoint(initial,"initial-ayn4.bin");
                    }
                    String readyInfo="{\"protocol\":2,\"model_format\":\""+model.format()+"\",\"width\":"+model.width()+"}";
                    // Do not retain startup/optimizer weights in each JVM after
                    // publishing the canonical files. Local jobs load their
                    // actual actors; remote jobs never retain weight arrays.
                    initial=model=reference=frozen=imitation=null;
                    writeText("ready.json",readyInfo);
                }
                return;
            }
            if(workerMode&&!match){
                if(new File(out,"stop").isFile()){Gdx.app.exit();return;}
                if(!receiveJob()){try{Thread.sleep(12);}catch(InterruptedException e){Thread.currentThread().interrupt();}return;}
                publishWorkerProgress("loading",true);
            }
            if(stage==10&&!workerMode){finish();Gdx.app.exit();return;}
            if(!match){createMatch();publishWorkerProgress("playing",true);publishLive();return;}
            publishLive();
            // Batch thousands of real game turns quickly without rendering game graphics.
            for(int i=0;i<64;i++){
                int old=gameController.turn;gameController.move();loops++;
                if(gameController.turn!=old){
                    turns++;if(gameController.turn<old)rounds++;
                }
                if(loops>Math.max(30000,cap*seats.length*400))throw new AssertionError("Training match stalled");
                if(gameController.fieldManager.activeHexes.isEmpty())throw new AssertionError("Missing training world");
                // Publish progress during the batch, not only after 64 potentially expensive moves.
                publishWorkerProgress("playing",false);
                publishLive();
                if(gameController.turn!=old||loops%16==0){
                    int alive=0;
                    boolean[] living=livingScratch;Arrays.fill(living,false);
                    for(Province p:gameController.fieldManager.provinces)if(p.getFraction()<seats.length&&p.getFraction()>=0)living[p.getFraction()]=true;
                    for(boolean b:living)if(b)alive++;
                    if(alive<=1||rounds>=cap){publishWorkerProgress("saving",true);publishLive();completeMatch(alive<=1);return;}
                }
            }
        }
        private void createMatch(){
            LoadingParameters p=LoadingParameters.getInstance();p.loadingType=LoadingType.skirmish;p.playersNumber=0;
            int k=stage==0?completedTeacher:stage==1?completedTrain:index;
            boolean evaluating=stage>=2, fixed=stage>=7;
            int seed;
            if(seedOverride==0)seed=evaluating?(stage==2?663100:stage==6?1902300:1302300)+k/2*7919:(stage==0?100300:200700)+k*7919+trainingSeedOffset;
            else seed=(int)((evaluating?(stage==2?500000000L:stage==6?1500000000L:1000000000L):100000000L)+trainingSeedOffset+(long)(evaluating?k/2:k)*7919L);
            if(fixed)seed=stage==10?1700000000+trainingSeedOffset+k/2*7919:1800000000+k/2*7919;
            if(stage>=11)seed= (stage==11?1400000000:1600000000)+trainingSeedOffset+k/2*7919;
            if(seed<0)seed=Math.floorMod(seed,1000000000)+100000000;
            int configIndex=evaluating?k/2:k;
            int size=fixed?(new int[]{1,2,4})[configIndex%3]:settings.maps[configIndex%settings.maps.length];
            if(stage>=11)size=configIndex%2==0?1:2;
            int n=stage>=10?2:fixed?(new int[]{2,4,6})[(configIndex/3+configIndex)%3]:stage==6?2:settings.factions[(configIndex/settings.maps.length+configIndex)%settings.factions.length];
            // Dedicated opening scenarios only during mixed PPO. Never alter the held-out
            // or historical seed/seat schedule, or override the user-selected map set.
            boolean autonomous=stage==1&&settings.opponents.equals("autonomous");
            int autonomousRole=(k+k/4)%4; // rotate roles across map/faction schedules
            boolean mixedRollout=stage==1&&settings.opponents.equals("mixed");
            boolean rush=mixedRollout&&(k%16==0||k%16==7||k%16==15);
            boolean fortifiedRush=rush&&k%16==7;
            boolean neuralPressure=mixedRollout&&k%8==1;
            matchCurriculum=autonomous?(autonomousRole==0?"autonomous_self":"autonomous_duel"):fortifiedRush?"fortified_rush":rush?"opening_rush":neuralPressure?"neural_pressure":"standard";
            if(rush||neuralPressure){
                // Leave one rush variant on its normally scheduled map.
                if(k%16!=7)for(int map:settings.maps)size=Math.min(size,map);
                for(int factions:settings.factions)n=Math.min(n,factions);
            }
            p.levelSize=size;p.fractionsQuantity=n;p.difficulty=Difficulty.NEURAL;p.colorOffset=0;p.slayRules=false;
            p.aiStyle=configIndex%3==0?1:0;p.extendedEconomy=!fixed&&(settings.rules.equals("extended")||settings.rules.equals("mixed")&&configIndex%4!=1);p.economyRevision=p.extendedEconomy?3:0;
            p.campaignLevelIndex=seed;p.diplomacy=!fixed&&settings.diplomacy&&n>2;p.fogOfWar=!fixed&&settings.fog;
            // Preserve classic-v1/Elo test maps; training and ordinary duels use connected land.
            p.terrainSettings=new TerrainSettings(60+(seed%11),40+(seed%40),15+seed%22,seed%3,40+seed%50,!fixed);
            p.treesPercentageIndex=configIndex%4;p.genProvinces=1;
            seats=new int[n];livingScratch=new boolean[n];
            if(stage==0){for(int f=0;f<n;f++)seats[f]=(f+k)%2==0?1:0;}
            else if(stage==1){
                for(int f=0;f<n;f++){
                    // Some games train against baseline, some against frozen previous policy, others pure self-play.
                    if(autonomous)seats[f]=autonomousRole==0||(f+k/4+k%4)%2==0?1:2;
                    else if(rush||settings.opponents.equals("grandmaster"))seats[f]=(f+k)%2==0?1:0;
                    else if(settings.opponents.equals("self-play"))seats[f]=k%2==0||f%2==0?1:2;
                    else if(k%4==0)seats[f]=(f+k/4)%2==0?1:0;
                    else if(k%4==1)seats[f]=(f+k/4)%2==0?1:2;
                    else if(k%4==2)seats[f]=1;
                    else seats[f]=(f+k/4)%3==0?0:1;
                }
            }else for(int f=0;f<n;f++)seats[f]=(f+k)%2==0?4:(stage==6||stage>=10)?5:0;
            NeuralPolicy actor=workerMode?jobActor:stage==9?archivedPolicies.get(archiveAt):stage==3||stage==6||stage==7?selectedModel:stage==4?initial:stage==5||stage==8?(reference!=null?reference:imitation):model;
            if(workerMode)actor=jobActor;
            NeuralRuntime.session=new NeuralRuntime.Session(actor,workerMode?jobFrozen:stage==6?reference:frozen,seats,seed^0x6A50^(k%2),settings.reward,settings.eventWeights);
            if(stage==11)NeuralRuntime.session.enableSearchTeacher(NeuralSearch.DEEP);
            if(workerMode&&stage<2){
                try{spool=new RolloutWriter();NeuralRuntime.session.setStreamingRecorder(spool::append);}
                catch(IOException e){throw new RuntimeException("Cannot create streaming rollout",e);}
            }
            YioGdxGame.random.setSeed(seed);gameController.random.setSeed(seed);
            LoadingManager.getInstance().startGame(p);
            // Only learning opponents are diversified. Validation, held-out and
            // historical benchmarks remain exactly Grandmaster.
            int baseline=Difficulty.GRANDMASTER;
            if(stage<2&&settings.opponents.equals("mixed")){
                int[] levels={Difficulty.NORMAL,Difficulty.HARD,Difficulty.MASTER,Difficulty.GRANDMASTER,Difficulty.ADAPTIVE,Difficulty.GRANDMASTER};
                baseline=levels[(k/4+(k%4==3?1:0))%levels.length];
            }
            matchOpponentDifficulty=-1;
            for(int f=0;f<n;f++){
                if(seats[f]==0){
                    gameController.getAiList().set(f,rush?new AiTrainingRush(gameController,f,k%16!=0,fortifiedRush):new AiStrategic(gameController,f,baseline));
                    matchOpponentDifficulty=rush?Difficulty.GRANDMASTER:baseline;
                }
                else if(!(gameController.getAiList().get(f) instanceof AiNeural))throw new AssertionError("Neural factory not active");
            }
            NeuralRuntime.session.events.start();
            liveSeed=seed;liveSize=size;
            rounds=turns=loops=0;startTurn=gameController.turn;cap=stage==11?24:stage==12?32:fixed?benchmarkRounds:roundLimit>0?roundLimit:size==LevelSize.BIG?38:48;match=true;
        }
        // A lightweight progress signal is independent of browser observation.
        // The coordinator never mistakes an old screenshot for a stalled engine.
        private void publishWorkerProgress(String phase,boolean force){
            if(!workerMode||jobId==null)return;
            long now=System.nanoTime();
            if(!force&&now<nextProgressNanos)return;
            nextProgressNanos=now+2_000_000_000L;
            writeText("worker-progress.json","{\"job_id\":\""+jobId+"\",\"phase\":\""+phase+
                "\",\"loops\":"+loops+",\"round\":"+rounds+",\"turns\":"+turns+
                ",\"actor_weight_bytes\":"+workerActorBytes+",\"remote_inference\":"+(inference!=null)+",\"timestamp_ms\":"+System.currentTimeMillis()+"}");
        }
        // The observer never advances the game or changes model/random state.
        // On-demand snapshots are rate-limited and atomically replaced, not archived every frame.
        private void publishLive(){
            if(watchHeartbeat==null||!match||NeuralRuntime.session==null)return;
            long now=System.nanoTime();
            if(now<nextWatchNanos&&stage==lastWatchStage)return;
            nextWatchNanos=now+750_000_000L;lastWatchStage=stage;
            long wall=System.currentTimeMillis(),stamp=watchHeartbeat.lastModified();
            if(stamp==0||wall-stamp>7000||stamp-wall>1000)return;
            try{
                int n=seats.length,k=stage==0?completedTeacher:stage==1?completedTrain:index;
                int length=workerMode?jobMatchTotal:stage==0?teacherGames:stage==1?trainGames:stage==2?validationGames:stage>=7?benchmarkGames:testGames;
                StringBuilder b=new StringBuilder(32768);
                b.append("{\"format\":1,\"timestamp_ms\":").append(wall)
                    .append(",\"job_id\":").append(workerMode&&jobId!=null?"\""+jobId+"\"":"null")
                    .append(",\"stage\":").append(stage).append(",\"match_index\":").append(k+1)
                    .append(",\"match_total\":").append(length).append(",\"seed\":").append(liveSeed)
                    .append(",\"diplomacy\":").append(GameRules.diplomacyEnabled).append(",\"extended_economy\":").append(GameRules.usesNationalEconomy())
                    .append(",\"map_size\":").append(liveSize).append(",\"round\":").append(rounds)
                    .append(",\"round_limit\":").append(cap).append(",\"turn\":").append(gameController.turn)
                    .append(",\"ppo_games\":").append(completedTrain).append(",\"ppo_total\":").append(trainGames)
                    .append(",\"ppo_samples\":").append(trainer==null?0:trainer.policySteps).append(",\"decisions\":").append(totalChoices+NeuralRuntime.session.decisions)
                    .append(",\"spatial_decisions\":").append(totalSpatial+NeuralRuntime.session.spatialDecisions)
                    .append(",\"executed_actions\":").append(totalExecuted+NeuralRuntime.session.executedActions)
                    .append(",\"invalid_actions\":").append(totalInvalid+NeuralRuntime.session.invalidActions)
                    .append(",\"neural_end_turns\":").append(totalEnds+NeuralRuntime.session.endDecisions)
                    .append(",\"safety_stops\":").append(totalStops+NeuralRuntime.session.safetyStops)
                    .append(",\"loss\":");
                if(trainer!=null&&trainer.samples>0&&Double.isFinite(trainer.lastLoss))b.append(trainer.lastLoss);else b.append("null");
                long[] cash=new long[n],profit=new long[n];
                int[] lands=new int[n],units=new int[n],farms=new int[n],towers=new int[n],trees=new int[n];
                b.append(",\"cells\":[");
                boolean first=true;
                for(Hex h:gameController.fieldManager.activeHexes){
                    int f=h.fraction,u=h.unit==null?0:h.unit.strength,o=h.objectInside;
                    if(!first)b.append(',');first=false;
                    b.append('[').append(h.index1).append(',').append(h.index2).append(',').append(f).append(',').append(o).append(',').append(u).append(']');
                    if(f<0||f>=n)continue;
                    lands[f]++;if(u>0)units[f]++;
                    if(o==Obj.FARM)farms[f]++;
                    if(o==Obj.TOWER||o==Obj.STRONG_TOWER)towers[f]++;
                    if(o==Obj.PINE||o==Obj.PALM)trees[f]++;
                }
                for(Province p:gameController.fieldManager.provinces){
                    int f=p.getFraction();if(f<0||f>=n)continue;
                    cash[f]+=p.money;profit[f]+=p.getProfit();
                }
                b.append("],\"nations\":[");
                for(int f=0;f<n;f++){
                    if(f>0)b.append(',');
                    b.append("{\"id\":").append(f).append(",\"role\":").append(seats[f]).append(",\"land\":").append(lands[f])
                        .append(",\"units\":").append(units[f]).append(",\"farms\":").append(farms[f])
                        .append(",\"towers\":").append(towers[f]).append(",\"trees\":").append(trees[f])
                        .append(",\"cash\":").append(cash[f]).append(",\"profit\":").append(profit[f]).append(",\"events\":").append(NeuralRuntime.session.events.json(f)).append('}');
                }
                b.append("]");
                boolean hasIntel=false;
                for(int f=0;f<n;f++){
                    if(!(gameController.getAiList().get(f) instanceof AiNeural))continue;
                    float[] features=((AiNeural)gameController.getAiList().get(f)).latestNationFeatures();if(features==null)continue;
                    b.append(",\"intelligence\":{\"observer\":").append(f).append(",\"inputs\":").append(NeuralPolicy.INPUTS).append(",\"fields\":[");
                    for(int i=0;i<NationObservation.NAMES.length;i++){if(i>0)b.append(',');b.append('"').append(NationObservation.NAMES[i]).append('"');}
                    b.append("],\"values\":[");for(int i=0;i<features.length;i++){if(i>0)b.append(',');b.append(features[i]);}b.append("]}");hasIntel=true;break;
                }
                if(!hasIntel)nextWatchNanos=now;
                b.append('}');
                java.nio.file.Path tmp=new File(out,"live.json.tmp").toPath(),dst=new File(out,"live.json").toPath();
                java.nio.file.Files.write(tmp,b.toString().getBytes(java.nio.charset.StandardCharsets.UTF_8));
                try{java.nio.file.Files.move(tmp,dst,java.nio.file.StandardCopyOption.ATOMIC_MOVE,java.nio.file.StandardCopyOption.REPLACE_EXISTING);}
                catch(java.nio.file.AtomicMoveNotSupportedException e){java.nio.file.Files.move(tmp,dst,java.nio.file.StandardCopyOption.REPLACE_EXISTING);}
            }catch(Exception e){
                // Monitoring must not terminate training, including during a transient disk error.
                System.err.println("NEURAL MONITOR skipped snapshot: "+e.getMessage());
                nextWatchNanos=System.nanoTime()+5_000_000_000L;
            }
        }
        private void completeMatch(boolean realFinish){
            int n=seats.length;int[] lands=new int[n];int total=0,max=-1,winner=-1;
            for(Province p:gameController.fieldManager.provinces)if(p.getFraction()>=0&&p.getFraction()<n)lands[p.getFraction()]+=p.hexList.size();
            for(int f=0;f<n;f++){total+=lands[f];if(lands[f]>max){max=lands[f];winner=f;}else if(lands[f]==max)winner=-1;}
            if(max<=0)winner=-1;
            double[] score=new double[n],terminal=new double[n];
            int learners=0,survivors=0,rushSeats=0,openingTowers=0;
            double landShare=0,farmDensity=0,fortifiedBorder=0;
            for(int f=0;f<n;f++){
                TrainingReward.State state=AiNeural.measure(gameController,f);
                score[f]=settings.reward.potential(state);
                terminal[f]=stage==1&&settings.opponents.equals("autonomous")?settings.reward.autonomousTerminal(state,winner==f,realFinish,n):settings.reward.terminal(state,winner==f,n);
                if(workerMode&&stage==1){
                    if(NeuralRuntime.session.learning(f)){
                        learners++;if(state.land>0)survivors++;
                        landShare+=state.share();farmDensity+=state.farmDensity();fortifiedBorder+=state.fortified();
                    }else if(gameController.getAiList().get(f) instanceof AiTrainingRush){
                        AiTrainingRush ai=(AiTrainingRush)gameController.getAiList().get(f);
                        rushSeats++;openingTowers+=ai.getOpeningTowers();
                    }
                }
            }
            long choices=NeuralRuntime.session.decisions;totalChoices+=choices;
            totalSpatial+=NeuralRuntime.session.spatialDecisions;totalExecuted+=NeuralRuntime.session.executedActions;
            totalInvalid+=NeuralRuntime.session.invalidActions;totalEnds+=NeuralRuntime.session.endDecisions;totalStops+=NeuralRuntime.session.safetyStops;
            if(workerMode){
                boolean contested=learners>0&&learners<n;
                boolean learnerWon=contested&&winner>=0&&NeuralRuntime.session.learning(winner);
                String outcome=stage==1?String.format(Locale.ROOT,
                    "{\"learner_seats\":%d,\"survivors\":%d,\"contested_games\":%d,\"territory_wins\":%d,\"actual_finishes\":%d,\"actual_wins\":%d,\"land_sum\":%.8f,\"farm_sum\":%.8f,\"defense_sum\":%.8f,\"rush_seats\":%d,\"opening_towers\":%d}",
                    learners,survivors,contested?1:0,learnerWon?1:0,contested&&realFinish?1:0,learnerWon&&realFinish?1:0,
                    landShare,farmDensity,fortifiedBorder,rushSeats,openingTowers):"null";
                workerResult(score,terminal,winner,realFinish,choices,outcome);
                NeuralRuntime.session=null;match=false;return;
            }
            if(stage<2){
                batch.addAll(NeuralRuntime.session.finish(score,terminal));
                for(int f=0;f<n;f++)if(NeuralRuntime.session.learning(f))for(TrainingEvents.Kind k:TrainingEvents.KINDS)trainingEvents[k.ordinal()]+=NeuralRuntime.session.events.count(f,k);
                if(stage==0){completedTeacher++;teacherTurns+=turns;}
                else{completedTrain++;trainingTurns+=turns;}
                int count=stage==0?completedTeacher:completedTrain;
                if(count%4==0){
                    trainer.train(batch,false,2);batch.clear();progress();
                    System.out.printf(Locale.ROOT,"NEURAL %s game=%d samples=%d loss=%.6f distance=%.6f%n",stage==0?"WARMUP":"PPO",count,trainer.samples,trainer.lastLoss,model.distance(initial));
                    if(stage==1&&completedTrain%8==0)frozen=model.copy();
                }
                if(stage==0&&completedTeacher==teacherGames){
                    imitation=model.copy();frozen=model.copy();stage=1;
                }else if(stage==1&&(completedTrain%checkpointEvery==0||completedTrain==trainGames)){
                    stage=2;index=0;validationAt=completedTrain;metrics=new Metrics();
                }
            }else{
                metrics.add(gameController,seats,winner,rounds,realFinish,choices);
                index++;
                int need=stage==2?validationGames:stage>=7?benchmarkGames:testGames;
                if(index>=need){
                    if(stage==2){
                        validations.add("{\"ppo_games\":"+validationAt+",\"metrics\":"+metrics.json()+"}");
                        System.out.println("NEURAL VALIDATION "+validationAt+" "+metrics.json());
                        writeText("validation.json","{\"rows\":["+String.join(",",validations)+"]}");
                        if(metrics.objective()>best){
                            best=metrics.objective();selectedModel=model.copy();selectedAt=validationAt;selectedDistance=selectedModel.distance(imitation);writeCheckpoint(selectedModel,"best-validation-policy.bin");
                        }
                        if(completedTrain==trainGames){stage=3;index=0;metrics=new Metrics();}
                        else stage=1;
                    }else if(stage==3){
                        heldout=metrics;System.out.println("NEURAL HELDOUT TRAINED "+metrics.json());stage=4;index=0;metrics=new Metrics();
                    }else if(stage==4){
                        randomResult=metrics;System.out.println("NEURAL HELDOUT RANDOM "+metrics.json());stage=5;index=0;metrics=new Metrics();
                    }else{
                        if(stage==5){
                            imitationResult=metrics;System.out.println("NEURAL HELDOUT REFERENCE "+metrics.json());
                            if(reference!=null){stage=6;index=0;metrics=new Metrics();}else{stage=7;index=0;metrics=new Metrics();}
                        }else if(stage==6){duelResult=metrics;System.out.println("NEURAL HEAD TO HEAD "+metrics.json());stage=7;index=0;metrics=new Metrics();}
                        else if(stage==7){fixedCandidate=metrics;System.out.println("NEURAL FIXED CANDIDATE "+metrics.json());stage=8;index=0;metrics=new Metrics();}
                        else if(stage==8){fixedReference=metrics;System.out.println("NEURAL FIXED REFERENCE "+metrics.json());stage=archivedPolicies.isEmpty()?10:9;index=0;metrics=new Metrics();}
                        else{archiveResults.add("{\"sha256\":\""+archivedHashes.get(archiveAt)+"\",\"metrics\":"+metrics.json()+"}");
                            archiveAt++;if(archiveAt>=archivedPolicies.size())stage=10;else{index=0;metrics=new Metrics();}}
                    }
                }
            }
            NeuralRuntime.session=null;match=false;
        }
        private void writeText(String name,String value){
            try{
                java.nio.file.Path tmp=new File(out,name+".tmp").toPath();
                java.nio.file.Files.writeString(tmp,value);
                java.nio.file.Files.move(tmp,new File(out,name).toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING);
            }catch(IOException e){throw new RuntimeException(e);}
        }
        private int jobMatchTotal;
        private boolean receiveJob(){
            File request=new File(out,"request.json");
            if(!request.isFile())return false;
            try{
                com.badlogic.gdx.utils.JsonValue job=new com.badlogic.gdx.utils.JsonReader().parse(java.nio.file.Files.readString(request.toPath()));
                String id=job.getString("id");
                if(!id.matches("[0-9]+"))throw new IOException("Invalid job id");
                if(id.equals(jobId))return false;
                int phase=job.getInt("stage"),k=job.getInt("index");
                if(phase<0||phase>12||k<0)throw new IOException("Invalid worker task");
                String actorId=job.getString("actor_id"),frozenId=job.getString("frozen_id");
                String server=System.getenv("NEURAL_INFERENCE_SOCKET");
                if(server!=null&&!server.isEmpty()&&inference==null)inference=new WorkerInference(server);
                jobActor=readCachedActor(job.getString("actor"),actorId);
                jobFrozen=readCachedActor(job.getString("frozen"),frozenId);
                nextWatchNanos=0;jobId=id;jobActorId=actorId;jobFrozenId=frozenId;jobPolicyVersion=job.getInt("policy_version",0);stage=phase;index=k;jobMatchTotal=job.getInt("match_total",benchmarkGames);
                completedTeacher=stage==0?k:teacherGames;
                completedTrain=stage==1?k:job.getInt("ppo_games",0);
                return true;
            }catch(Exception e){throw new IllegalArgumentException("Invalid parallel rollout task",e);}
        }
        // Fixed-width little-endian records, grouped by decision head. Only spatial records
        // carry padded candidate rows. The coordinator memory-maps samples and reads minibatches.
        private RolloutWriter spool;
        /** Stream the largest arrays directly to disk. Keep only scalar reward/GAE
         * metadata in Java heap. Result is published only after values are patched. */
        private final class RolloutWriter {
            final File familyPath=new File(out,jobId+"-family.bin"),spatialPath=new File(out,jobId+"-spatial.bin");
            final OutputStream family,spatial;
            final java.nio.ByteBuffer row=java.nio.ByteBuffer.allocate(4*(NeuralPolicy.INPUTS+6+NeuralPolicy.POINTER_WIDTH*NeuralPolicy.CANDIDATE_FEATURES)).order(java.nio.ByteOrder.LITTLE_ENDIAN);
            final java.nio.FloatBuffer floatRow=row.asFloatBuffer();
            final float[] zeroCandidate=new float[NeuralPolicy.CANDIDATE_FEATURES];
            long familyOffset,spatialOffset;
            RolloutWriter()throws IOException{
                family=new BufferedOutputStream(new FileOutputStream(familyPath),65536);
                try{spatial=new BufferedOutputStream(new FileOutputStream(spatialPath),65536);}
                catch(IOException e){family.close();throw e;}
            }
            void append(NeuralPolicy.Step step){
                boolean isSpatial=step.candidates!=null;
                if(step.x.length!=NeuralPolicy.INPUTS||isSpatial&&step.candidates.length>NeuralPolicy.POINTER_WIDTH)
                    throw new IllegalArgumentException("Invalid streaming observation shape");
                floatRow.clear();floatRow.put(step.x);
                floatRow.put(step.mask).put(step.action).put(step.oldProbability).put(0).put(0).put(step.teacherAction);
                if(isSpatial)for(int a=0;a<NeuralPolicy.POINTER_WIDTH;a++){
                    float[] candidate=a<step.candidates.length?step.candidates[a]:zeroCandidate;
                    if(candidate.length!=NeuralPolicy.CANDIDATE_FEATURES)throw new IllegalArgumentException("Invalid streaming candidate shape");
                    floatRow.put(candidate);
                }
                int n=4*floatRow.position();long offset=isSpatial?spatialOffset:familyOffset;
                try{(isSpatial?spatial:family).write(row.array(),0,n);}
                catch(IOException e){throw new RuntimeException("Cannot stream rollout",e);}
                if(isSpatial)spatialOffset+=n;else familyOffset+=n;
                step.releaseObservation(offset);
            }
            void finish(List<NeuralPolicy.Step> steps)throws IOException{
                try{family.close();}finally{spatial.close();}
                java.nio.ByteBuffer pair=java.nio.ByteBuffer.allocateDirect(8).order(java.nio.ByteOrder.LITTLE_ENDIAN);
                try(java.nio.channels.FileChannel f=java.nio.channels.FileChannel.open(familyPath.toPath(),java.nio.file.StandardOpenOption.WRITE);
                    java.nio.channels.FileChannel s=java.nio.channels.FileChannel.open(spatialPath.toPath(),java.nio.file.StandardOpenOption.WRITE)){
                    for(NeuralPolicy.Step step:steps){
                        if(step.rolloutOffset<0)throw new IOException("Unrecorded step");
                        java.nio.channels.FileChannel dest=step.rolloutSpatial?s:f;
                        long offset=step.rolloutOffset+4L*(NeuralPolicy.INPUTS+3);
                        pair.clear();pair.putFloat(step.advantage).putFloat(step.target);pair.flip();
                        while(pair.hasRemaining()){
                            int n=dest.write(pair,offset);
                            if(n<=0)throw new IOException("Cannot patch rollout targets");
                            offset+=n;
                        }
                    }
                    f.force(true);s.force(true);
                }
            }
        }
        private void workerResult(double[] score,double[] terminal,int winner,boolean realFinish,long choices,String outcome){
            long[] events=new long[TrainingEvents.KINDS.length];int samples=0;String raw="null";
            NeuralRuntime.Session ses=NeuralRuntime.session;
            String search="null";
            try{
                if(stage==11){
                    int teacher=seats[0]==4?0:1,opponent=1-teacher;
                    double margin=AiNeural.measure(gameController,teacher).share()-AiNeural.measure(gameController,opponent).share();
                    boolean qualified=winner==teacher&&(realFinish||margin>=.10)&&ses.searchErrors==0&&ses.safetyStops==0;
                    int[] counts=new int[2];
                    try(OutputStream family=new BufferedOutputStream(new FileOutputStream(new File(out,jobId+"-search-family.bin")));
                        OutputStream spatial=new BufferedOutputStream(new FileOutputStream(new File(out,jobId+"-search-spatial.bin")))){
                        if(qualified)for(HumanExperience.Decision row:ses.searchExamples()){
                            (row.spatial()?spatial:family).write(row.encode());counts[row.spatial()?1:0]++;
                        }
                    }
                    search=String.format(Locale.ROOT,"{\"qualified\":%b,\"actual_win\":%b,\"margin\":%.8f,\"calls\":%d,\"changed\":%d,\"errors\":%d,\"family\":%d,\"spatial\":%d}",qualified,winner==teacher&&realFinish,margin,ses.searchCalls,ses.searchChanged,ses.searchErrors,counts[0],counts[1]);
                }
                if(stage<2){
                    List<NeuralPolicy.Step> steps=ses.finish(score,terminal);
                    samples=steps.size();if(spool==null)throw new IOException("Missing rollout writer");spool.finish(steps);spool=null;
                    for(int f=0;f<seats.length;f++)if(ses.learning(f))for(TrainingEvents.Kind k:TrainingEvents.KINDS)events[k.ordinal()]+=ses.events.count(f,k);
                }else{Metrics one=new Metrics();one.add(gameController,seats,winner,rounds,realFinish,choices);raw=one.rawJson();}
                writeText("result.json","{\"id\":\""+jobId+"\",\"actor_id\":\""+jobActorId+"\",\"frozen_id\":\""+jobFrozenId+"\",\"policy_version\":"+jobPolicyVersion+
                    ",\"map_size\":"+liveSize+",\"factions\":"+seats.length+",\"opponent_difficulty\":"+matchOpponentDifficulty+",\"curriculum\":\""+matchCurriculum+"\",\"stage\":"+stage+",\"samples\":"+samples+
                    ",\"turns\":"+turns+",\"decisions\":"+choices+",\"spatial_decisions\":"+ses.spatialDecisions+",\"forced_decisions\":"+ses.forcedDecisions+
                    ",\"remote_inference\":"+(inference!=null)+",\"actor_weight_bytes\":"+workerActorBytes+
                    ",\"executed_actions\":"+ses.executedActions+",\"invalid_actions\":"+ses.invalidActions+
                    ",\"neural_end_turns\":"+ses.endDecisions+",\"safety_stops\":"+ses.safetyStops+
                    ",\"events\":"+eventJson(events)+",\"rollout_outcome\":"+outcome+",\"metrics\":"+raw+",\"search_teacher\":"+search+"}");
            }catch(IOException e){throw new RuntimeException("Cannot export real rollout",e);}
        }
        private void finish(){
            if(selectedModel==null||heldout==null||randomResult==null||imitationResult==null||fixedCandidate==null||fixedReference==null||trainer.policySteps<100||selectedDistance<=1e-5||totalSpatial==0||totalExecuted==0||totalInvalid!=0)throw new AssertionError("No learned PPO checkpoint");
            try{
                writeCheckpoint(selectedModel,"neural-policy.bin");
                String summary=String.format(Locale.ROOT,"{\"format\":6,\"model_format\":4,\"inputs\":%d,\"training_events\":%s,\"profile_name\":\"%s\",\"rules\":\"%s\",\"diplomacy\":%b,\"fog\":%b,\"seed\":81278123,\"teacher_games\":%d,\"ppo_games\":%d,\"teacher_turns\":%d,\"ppo_turns\":%d,\"teacher_samples\":%d,\"ppo_samples\":%d,\"all_decisions\":%d,\"spatial_decisions\":%d,\"executed_actions\":%d,\"invalid_actions\":%d,\"neural_end_turns\":%d,\"safety_stops\":%d,\"selected_after_ppo_games\":%d,\"selected_distance_from_imitation\":%.8f,\"validation\":[%s],\"heldout_trained\":%s,\"heldout_random\":%s,\"heldout_imitation\":%s,\"heldout_reference\":%s,\"head_to_head\":%s,\"benchmark_id\":\"%s\",\"fixed_candidate\":%s,\"fixed_reference\":%s,\"fixed_archive\":[%s],\"seed_override\":%d,\"round_limit\":%d,\"large_maps\":%b}",
                    NeuralPolicy.INPUTS,eventJson(trainingEvents),settings.name,settings.rules,settings.diplomacy,settings.fog,completedTeacher,completedTrain,teacherTurns,trainingTurns,trainer.teacherSteps,trainer.policySteps,totalChoices,totalSpatial,totalExecuted,totalInvalid,totalEnds,totalStops,selectedAt,selectedDistance,String.join(",",validations),heldout.json(),randomResult.json(),imitationResult.json(),imitationResult.json(),duelResult==null?"null":duelResult.json(),benchmarkId,fixedCandidate.json(),fixedReference.json(),String.join(",",archiveResults),seedOverride,roundLimit,largeMaps);
                File reportTmp=new File(out,"neural-training-report.json.tmp");
                try(FileOutputStream s=new FileOutputStream(reportTmp)){s.write(summary.getBytes(java.nio.charset.StandardCharsets.UTF_8));s.getFD().sync();}
                java.nio.file.Files.move(reportTmp.toPath(),new File(out,"neural-training-report.json").toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING);
                System.out.println("NEURAL TRAIN PASS "+summary);
                ready=false;NeuralRuntime.session=null;
            }catch(IOException e){throw new RuntimeException(e);}
        }
    }
}
