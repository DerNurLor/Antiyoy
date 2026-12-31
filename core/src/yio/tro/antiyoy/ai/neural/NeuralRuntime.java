package yio.tro.antiyoy.ai.neural;

import com.badlogic.gdx.Gdx;
import yio.tro.antiyoy.ai.Difficulty;
import yio.tro.antiyoy.ai.master.AiNeural;
import yio.tro.antiyoy.gameplay.GameController;
import yio.tro.antiyoy.gameplay.NeuralSearch;
import yio.tro.antiyoy.gameplay.SearchBoard;
import yio.tro.antiyoy.gameplay.rules.GameRules;
import yio.tro.antiyoy.stuff.ModLabels;
import java.io.*;
import java.util.*;

/** Verified packaged or privately imported weights. Desktop training installs an explicit session. */
public final class NeuralRuntime {
    private static NeuralPolicy packaged;
    private static boolean tried;
    public static final int SOURCE_UNAVAILABLE=0,SOURCE_PACKAGED=1,SOURCE_IMPORTED=2;
    private static int source=SOURCE_UNAVAILABLE;
    private static File importedFile;
    private static Runnable importAction,resetAction,connectAction;
    private static volatile boolean refreshRequested;
    private static String importedHash;
    private static java.util.function.Consumer<yio.tro.antiyoy.gameplay.GameController> phoneStart;
    public static void configureConnection(Runnable open,java.util.function.Consumer<yio.tro.antiyoy.gameplay.GameController> start){
        connectAction=open;phoneStart=start;
    }
    public static boolean canConnect(){return connectAction!=null;}
    public static void requestConnect(){if(connectAction!=null)connectAction.run();}
    public static void requestRefresh(){refreshRequested=true;}

    public static final String LOCAL_SEARCH_PREF="neural_search_budget";
    private static java.util.function.IntSupplier localSearchPreference;
    private static java.util.function.Consumer<String> localSearchNotice;
    private static int localRequestedBudget,localActiveBudget;
    private static long localCalls,localChanged,localFallbacks,localErrors,localSimulations;
    private static String localStatus="none";

    /** Installed by Android only. Does not create a training session or recorder. */
    public static void configureLocalSearch(java.util.function.IntSupplier preference,java.util.function.Consumer<String> notice){
        localSearchPreference=preference;localSearchNotice=notice;
        localRequestedBudget=localActiveBudget=0;
        localCalls=localChanged=localFallbacks=localErrors=localSimulations=0;localStatus="none";
    }
    public static boolean canLocalSearch(){return localSearchPreference!=null;}
    public static int normalizedSearchBudget(int budget){return NeuralSearch.validBudget(budget)?budget:0;}
    public static int selectedLocalSearchBudget(){
        if(localSearchPreference==null)return 0;
        try{return normalizedSearchBudget(localSearchPreference.getAsInt());}
        catch(RuntimeException invalid){return 0;}
    }
    /** Cached until loading a new/restored game. Desktop sessions always take precedence. */
    public static int localSearchBudget(){return session==null?localActiveBudget:0;}
    private static void beginLocalSearch(){
        localRequestedBudget=session==null?selectedLocalSearchBudget():0;
        localActiveBudget=0;localCalls=localChanged=localFallbacks=localErrors=localSimulations=0;
        localStatus=localRequestedBudget==0?"off":"pending";
    }
    public static void localMatchCreated(GameController gc){
        if(!canLocalSearch()||session!=null||localRequestedBudget==0)return;
        if(GameRules.replayMode||GameRules.tutorialMode||GameRules.difficulty!=Difficulty.NEURAL){
            localStatus="non_neural";return;
        }
        boolean neural=false;
        for(yio.tro.antiyoy.ai.AbstractAi ai:gc.getAiList())if(ai instanceof AiNeural){neural=true;break;}
        if(!neural){localStatus="no_model";notifyLocalSearch(ModLabels.get("MCTS unavailable: neural model missing","MCTS: нейросеть недоступна"));return;}
        if(!SearchBoard.supported(gc)){
            localStatus="unsupported";
            notifyLocalSearch(ModLabels.get("MCTS unavailable: rules or map size. Normal AI instead.","MCTS недоступен: правила или размер. Обычная нейросеть."));
            return;
        }
        localActiveBudget=localRequestedBudget;localStatus="active";
        notifyLocalSearch("MCTS "+localActiveBudget+" · "+ModLabels.get("enabled","включён"));
    }
    private static void notifyLocalSearch(String text){if(localSearchNotice!=null)localSearchNotice.accept(text);}
    public static void localSearchResult(NeuralSearch.Result result){
        if(localSearchBudget()==0)return;
        localCalls++;localSimulations+=result.simulations;
        if(result.changed)localChanged++;if(result.fallback)localFallbacks++;if(result.error)localErrors++;
    }
    public static final class LocalSearchSummary{
        public final int requested,active;
        public final long calls,changed,fallbacks,errors,simulations;
        public final String status;
        private LocalSearchSummary(){
            requested=localRequestedBudget;active=localActiveBudget;calls=localCalls;changed=localChanged;
            fallbacks=localFallbacks;errors=localErrors;simulations=localSimulations;status=localStatus;
        }
    }
    public static LocalSearchSummary localSearchSummary(){return new LocalSearchSummary();}

    public static synchronized String importedHash(){return importedHash;}
    // Called at the beginning of a NEW match, never in the middle of a match.
    public static synchronized void beginMatch(){
        if(refreshRequested){refreshRequested=false;tried=false;packaged=null;source=SOURCE_UNAVAILABLE;importedHash=null;}
        if(canLocalSearch())beginLocalSearch();
    }
    public static void phoneMatchStarted(yio.tro.antiyoy.gameplay.GameController gc){if(phoneStart!=null)phoneStart.accept(gc);}
    public static String sha256(byte[] b)throws java.security.NoSuchAlgorithmException{
        byte[] digest=java.security.MessageDigest.getInstance("SHA-256").digest(b);
        StringBuilder s=new StringBuilder();for(byte v:digest)s.append(String.format(java.util.Locale.ROOT,"%02x",v&255));return s.toString();
    }
    public static synchronized void configureImport(File file,Runnable open,Runnable reset){
        importedFile=file;importAction=open;resetAction=reset;packaged=null;tried=false;source=SOURCE_UNAVAILABLE;importedHash=null;
    }
    public static boolean canImport(){return importAction!=null;}
    public static void requestImport(){if(importAction!=null)importAction.run();}
    public static void requestReset(){if(resetAction!=null)resetAction.run();}
    public static synchronized int checkpointSource(){packaged();return source;}
    public static final String ASSET="ai/neural-policy.bin";
    public static Session session;
    private NeuralRuntime(){}
    public static synchronized NeuralPolicy packaged(){
        if(!tried){
            tried=true;
            if(importedFile!=null&&importedFile.isFile()){
                try(InputStream s=new FileInputStream(importedFile)){
                    if(!NeuralPolicy.supportsSize(importedFile.length()))throw new IOException("Wrong model size");
                    ByteArrayOutputStream data=new ByteArrayOutputStream((int)importedFile.length());
                    byte[] buffer=new byte[65536];int n;while((n=s.read(buffer))!=-1){if(data.size()+n>NeuralPolicy.MAX_MODEL_BYTES)throw new IOException("Wrong model size");data.write(buffer,0,n);}
                    byte[] raw=data.toByteArray();packaged=NeuralPolicy.read(new ByteArrayInputStream(raw));importedHash=sha256(raw);source=SOURCE_IMPORTED;return packaged;
                }catch(Exception e){System.err.println("Custom neural checkpoint rejected: "+e.getMessage());}
            }
            try(InputStream s=Gdx.files.internal(ASSET).read()){packaged=NeuralPolicy.read(s);source=SOURCE_PACKAGED;}
            catch(Exception e){System.err.println("Neural checkpoint is unavailable: "+e.getMessage());}
        }
        return packaged;
    }
    public static boolean available(){return session!=null||packaged()!=null;}
    /** A match's frozen actors; trainable sampled decisions kept separate from teacher/frozen opponents. */
    public static final class Session{
        public final NeuralPolicy main,frozen;
        public final TrainingReward reward;
        public final TrainingEvents events;
        public final BuildingDefense buildingDefense;
        public final int[] seats; // 0 baseline, 1 learner, 2 previous checkpoint, 3 teacher, 4 validation, 5 frozen validation
        private final ArrayList<NeuralPolicy.Step>[] paths;
        private final double[] prior;
        private final boolean[] started;
        private final int[] boundary,turnNumber,actionGroup;
        public interface Recorder {void record(NeuralPolicy.Step step);}
        private Recorder recorder;
        /** Callback must synchronously serialize and release the borrowed arrays
         * before returning. No mutable observation may escape to a PPO path. */
        public void setStreamingRecorder(Recorder recorder){
            if(recorder==null||this.recorder!=null)throw new IllegalArgumentException("Invalid streaming recorder");
            for(ArrayList<NeuralPolicy.Step> path:paths)if(!path.isEmpty())throw new IllegalStateException("Recorder must be installed before decisions");
            this.recorder=recorder;
        }
        private void record(int f,NeuralPolicy.Step step){
            if(recorder!=null){
                recorder.record(step);
                if(step.x!=null||step.candidates!=null||step.rolloutOffset<0)throw new IllegalStateException("Streaming recorder failed to release observation");
            }
            paths[f].add(step);
        }
        public final Random rnd;
        public long decisions,spatialDecisions,forcedDecisions,executedActions,invalidActions,endDecisions,safetyStops;
        private int searchBudget;
        private boolean searchTeacher;
        private final List<yio.tro.antiyoy.gameplay.HumanExperience.Decision> searchExamples=new ArrayList<>();
        public void enableSearchTeacher(int budget){
            for(int seat:seats)if(seat!=4&&seat!=5)throw new IllegalArgumentException("Search teacher requires immutable duel seats");
            enableSearch(budget);searchTeacher=true;
        }
        public boolean collectingSearch(int f){return searchTeacher&&seats[f]==4&&searchExamples.size()<128;}
        public void addSearchExamples(int f,List<yio.tro.antiyoy.gameplay.HumanExperience.Decision> rows){
            if(collectingSearch(f)&&rows.size()+searchExamples.size()<=128)searchExamples.addAll(rows);
        }
        public List<yio.tro.antiyoy.gameplay.HumanExperience.Decision> searchExamples(){return Collections.unmodifiableList(searchExamples);}

        public long searchCalls,searchNodes,searchSimulations,searchOpponentNodes,searchReplyNodes,searchChanged,searchFallbacks,searchErrors,searchNanos;
        public int searchMaxDepth;
        /** Only immutable evaluation seats may use search. PPO samples must remain on-policy. */
        public void enableSearch(int budget){
            if(!yio.tro.antiyoy.gameplay.NeuralSearch.validBudget(budget))throw new IllegalArgumentException("Invalid MCTS budget");
            if(budget>0)for(int seat:seats)if(seat!=0&&seat!=4&&seat!=5)throw new IllegalArgumentException("MCTS is evaluation-only");
            searchBudget=budget;
        }
        public int searchBudget(){return searchBudget;}
        public boolean searchAllowed(int f){return searchBudget>0&&(seats[f]==4||!searchTeacher&&seats[f]==5);}
        public void searchResult(yio.tro.antiyoy.gameplay.NeuralSearch.Result r,long nanos){
            searchCalls++;searchNodes+=r.nodes;searchSimulations+=r.simulations;searchOpponentNodes+=r.opponentNodes;searchReplyNodes+=r.replyNodes;searchMaxDepth=Math.max(searchMaxDepth,r.depth);
            if(r.changed)searchChanged++;if(r.fallback)searchFallbacks++;if(r.error)searchErrors++;searchNanos+=Math.max(0,nanos);
        }
        @SuppressWarnings("unchecked")
        public Session(NeuralPolicy main,NeuralPolicy frozen,int[] seats,long seed){this(main,frozen,seats,seed,TrainingReward.balanced(),TrainingEvents.defaults());}
        @SuppressWarnings("unchecked")
        public Session(NeuralPolicy main,NeuralPolicy frozen,int[] seats,long seed,TrainingReward reward){this(main,frozen,seats,seed,reward,TrainingEvents.defaults());}
        @SuppressWarnings("unchecked")
        public Session(NeuralPolicy main,NeuralPolicy frozen,int[] seats,long seed,TrainingReward reward,double[] eventWeights){
            this.events=new TrainingEvents(seats.length,eventWeights);this.buildingDefense=new BuildingDefense(seats.length);this.reward=reward;this.main=main;this.frozen=frozen;this.seats=seats.clone();rnd=new Random(seed);
            paths=(ArrayList<NeuralPolicy.Step>[])new ArrayList<?>[seats.length];prior=new double[seats.length];
            started=new boolean[seats.length];boundary=new int[seats.length];turnNumber=new int[seats.length];actionGroup=new int[seats.length];
            for(int i=0;i<seats.length;i++)paths[i]=new ArrayList<>();
        }
        public NeuralPolicy actor(int f){return seats[f]==2||seats[f]==5?frozen:main;}
        public boolean teacher(int f){return seats[f]==3;}
        private boolean records(int f){return f>=0&&f<seats.length&&(seats[f]==1||seats[f]==3);}
        public boolean learning(int f){return records(f);}
        public void addTurnReward(int f,double value){
            if(!records(f))return;
            ArrayList<NeuralPolicy.Step> path=paths[f];
            if(path.size()>boundary[f])path.get(path.size()-1).reward+=(float)Math.max(-3,Math.min(3,value));
        }
        public void observe(int f,double score){
            if(!records(f))return;
            ArrayList<NeuralPolicy.Step> path=paths[f];
            if(started[f]&&path.size()>boundary[f])path.get(path.size()-1).reward+=(float)(Math.max(-3,Math.min(3,score-prior[f]))+events.drain(f));
            else if(started[f]&&!path.isEmpty())path.get(path.size()-1).reward+=(float)events.drain(f);

            prior[f]=score;started[f]=true;boundary[f]=path.size();turnNumber[f]++;
        }
        public int decide(int f,float[] x,int mask,int teacherAction){
            if((seats[f]==2||seats[f]==5)&&frozen==null)throw new IllegalStateException("Missing frozen model");
            NeuralPolicy p=seats[f]==2||seats[f]==5?frozen:main;
            boolean evaluation=seats[f]==4||seats[f]==5;
            if(p==null)throw new IllegalStateException("Missing actor");
            boolean taught=teacher(f)&&teacherAction>=0&&(mask&(1<<teacherAction))!=0;
            // A forced choice never enters the PPO trajectory. Preserve the RNG
            // consumption of a sampled decision, even though no actor is needed.
            if(Integer.bitCount(mask)==1&&mask>0&&mask<(1<<NeuralPolicy.ACTIONS)){
                if(!evaluation&&!taught)rnd.nextDouble();
                forcedDecisions++;decisions++;return Integer.numberOfTrailingZeros(mask);
            }
            double temperature=evaluation?.7:1;
            NeuralPolicy.Output o=p.forward(x,mask,temperature);
            int action=taught?teacherAction:evaluation?NeuralPolicy.greedy(o,mask):NeuralPolicy.sample(o,mask,rnd);
            if(records(f)&&Integer.bitCount(mask)>1){
                NeuralPolicy.Step step=new NeuralPolicy.Step(x,mask,action,o,null,recorder==null);
                step.turn=turnNumber[f];step.group=actionGroup[f];step.teacherAction=teacherAction;
                record(f,step);
            }
            decisions++;return action;
        }
        public void beginAction(int f){actionGroup[f]++;}
        public int decideSpatial(int f,float[] x,float[][] candidates){
            NeuralPolicy p=seats[f]==2||seats[f]==5?frozen:main;
            if(p==null)throw new IllegalStateException("Missing actor");
            boolean evaluation=seats[f]==4||seats[f]==5;
            int mask=NeuralPolicy.pointerMask(candidates.length);
            if(candidates.length==1){
                if(!evaluation)rnd.nextDouble();
                forcedDecisions++;spatialDecisions++;decisions++;return 0;
            }
            NeuralPolicy.Output o=p.forwardSpatial(x,candidates,evaluation?.7:1);
            int action=evaluation?NeuralPolicy.greedy(o,mask):NeuralPolicy.sample(o,mask,rnd);
            if(records(f)&&candidates.length>1){
                NeuralPolicy.Step step=new NeuralPolicy.Step(x,mask,action,o,candidates,recorder==null);
                step.turn=turnNumber[f];step.group=actionGroup[f];record(f,step);
            }
            spatialDecisions++;decisions++;return action;
        }
        public void actionComplete(int f){
            executedActions++;
            if(!records(f))return;
            ArrayList<NeuralPolicy.Step> path=paths[f];
            if(!path.isEmpty()&&path.get(path.size()-1).group==actionGroup[f])path.get(path.size()-1).reward+=(float)events.drain(f);
        }
        public List<NeuralPolicy.Step> finish(double[] finalScore,double[] terminal){
            ArrayList<NeuralPolicy.Step> all=new ArrayList<>();
            for(int f=0;f<seats.length;f++){
                if(!records(f)||paths[f].isEmpty())continue;
                ArrayList<NeuralPolicy.Step> path=paths[f];
                // The final pending transition receives the real match outcome, including eliminated nations.
                float reward=(float)(terminal[f]+events.drain(f));
                if(started[f])reward+=(float)Math.max(-3,Math.min(3,finalScore[f]-prior[f]));
                path.get(path.size()-1).reward+=reward;
                NeuralPolicy.finishTrajectory(path);all.addAll(path);
            }return all;
        }
    }
}
