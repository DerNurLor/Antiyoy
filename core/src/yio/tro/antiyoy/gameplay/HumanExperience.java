package yio.tro.antiyoy.gameplay;

import java.io.*;
import java.nio.*;
import java.util.List;
import yio.tro.antiyoy.ai.master.AiNeural;
import yio.tro.antiyoy.ai.neural.NeuralPolicy;
import yio.tro.antiyoy.gameplay.rules.GameRules;

/** Browser and connected Android, outcome-labelled demonstrations. Never changes the rules or acting policy.
 * A row is committed AFTER its real engine action succeeds. No PPO probabilities or invented returns.
 * An atomic result manifest is the commit marker; undone branches are truncated before publication.
 */
public final class HumanExperience {
    private static HumanExperience active;
    private static Runnable onCommitted;
    public static void configureCommitListener(Runnable listener){onCommitted=listener;}
    private static final long MAX_BYTES=96L*1024*1024;
    // One observer country + up to fifteen opponents; neutral faction ID 7
    // is an engine slot, never a country or an opponent.
    public static final int MAX_OPPONENTS=Math.min(NeuralPolicy.COUNTRY_SLOTS-1,GameRules.MAX_FRACTIONS_QUANTITY-2);
    public static int slotsForOpponents(int opponents){
        if(opponents<1||opponents>MAX_OPPONENTS)throw new IllegalArgumentException("Invalid opponent count");
        int countries=opponents+1;
        return countries>=GameRules.NEUTRAL_FRACTION?countries+1:countries;
    }
    public static int opponentsForSlots(int slots){
        if(slots<2||slots>GameRules.MAX_FRACTIONS_QUANTITY)throw new IllegalArgumentException("Invalid faction slots");
        return slots-1-(slots>GameRules.NEUTRAL_FRACTION?1:0);
    }

    public static final class Decision {
        final float[] x; final int mask,action; final float[][] candidates;
        public Decision(float[] x,int mask,int action,float[][] candidates){
            this.x=x;this.mask=mask;this.action=action;this.candidates=candidates;
        }
        public boolean spatial(){return candidates!=null;}
        /** Same exact legal-label wire format, also used by isolated self-search data. */
        public byte[] encode()throws IOException{
            int inputs=NeuralPolicy.INPUTS,width=NeuralPolicy.POINTER_WIDTH,features=NeuralPolicy.CANDIDATE_FEATURES;
            if(x.length!=inputs||action<0||action>=(spatial()?width:NeuralPolicy.ACTIONS)||(mask&(1<<action))==0)throw new IOException("Invalid legal action");
            ByteBuffer b=ByteBuffer.allocate(4*(inputs+2+(spatial()?width*features:0))).order(ByteOrder.LITTLE_ENDIAN);
            for(float v:x)b.putFloat(v);
            b.putFloat(mask);b.putFloat(action);
            if(spatial())for(int i=0;i<width;i++)for(int j=0;j<features;j++)b.putFloat(i<candidates.length?candidates[i][j]:0);
            return b.array();
        }
    }
    public static final class Pending {
        final HumanExperience owner;final List<Decision> decisions;final int type;
        Pending(HumanExperience owner,List<Decision> decisions,int type){this.owner=owner;this.decisions=decisions;this.type=type;}
    }
    private final GameController gc;
    private final File dir;
    private final String hash;
    private final int size,bots,seed;
    private final boolean compatible;
    private final AiNeural observer;
    private FileOutputStream familyFile,spatialFile;
    private int familyRows,spatialRows,actions,skipped,turns;
    private long bytes;
    private long undoCount,discardedActions;
    private boolean newTurn=true,done;
    private String invalid="",outcome="playing";

    private HumanExperience(File dir,GameController gc,String hash,int size,int bots,int seed,boolean compatible){
        this.dir=dir;this.gc=gc;this.hash=hash;this.size=size;this.bots=bots;this.seed=seed;this.compatible=compatible&&bots>=1&&bots<=MAX_OPPONENTS;
        observer=gc.getAiList().get(0) instanceof AiNeural?(AiNeural)gc.getAiList().get(0):null;
        if(!this.compatible||observer==null){invalid="unsupported_rules";return;}
        try{
            familyFile=new FileOutputStream(new File(dir,"human-family.bin"));
            spatialFile=new FileOutputStream(new File(dir,"human-spatial.bin"));
        }catch(IOException e){invalid="recording_error";closeStreams();}
    }
    public static void start(File dir,GameController gc,String hash,int size,int bots,int seed,boolean compatible){
        close();active=new HumanExperience(dir,gc,hash,size,bots,seed,compatible);
        MatchReview.start(dir,gc);
    }
    private static HumanExperience forGame(GameController gc){
        HumanExperience h=active;
        return h!=null&&h.gc==gc&&!h.done?h:null;
    }
    /** One checkpoint per actual engine undo snapshot, including grouped moves. */
    public static final class Checkpoint {
        private final HumanExperience owner;
        private final int familyRows,spatialRows,actions,skipped,turns;
        private final long bytes;
        private final boolean newTurn;
        private final AiNeural.DemonstrationState observer;
        private Checkpoint(HumanExperience h){
            owner=h;familyRows=h.familyRows;spatialRows=h.spatialRows;
            actions=h.actions;skipped=h.skipped;turns=h.turns;bytes=h.bytes;newTurn=h.newTurn;
            observer=h.observer.snapshotDemonstration();
        }
    }
    public static Checkpoint checkpoint(GameController gc){
        HumanExperience h=forGame(gc);
        if(h==null||gc.turn!=0||!gc.isPlayerTurn()||!h.invalid.isEmpty())return null;
        return new Checkpoint(h);
    }
    private static long rowBytes(boolean spatial){
        return 4L*(NeuralPolicy.INPUTS+2+(spatial?NeuralPolicy.POINTER_WIDTH*NeuralPolicy.CANDIDATE_FEATURES:0));
    }
    private static void rewind(FileOutputStream file,long expected,long target)throws IOException{
        java.nio.channels.FileChannel channel=file.getChannel();
        if(target<0||target>expected||channel.size()!=expected||channel.position()!=expected)
            throw new IOException("Human replay offset mismatch");
        channel.truncate(target);
        channel.position(target);
    }
    public static void restore(GameController gc,Checkpoint checkpoint){
        HumanExperience h=forGame(gc);
        if(h==null||gc.turn!=0||!gc.isPlayerTurn()||!h.invalid.isEmpty())return;
        if(checkpoint==null||checkpoint.owner!=h||checkpoint.actions>h.actions||
                checkpoint.familyRows>h.familyRows||checkpoint.spatialRows>h.spatialRows||
                checkpoint.bytes!=checkpoint.familyRows*rowBytes(false)+checkpoint.spatialRows*rowBytes(true)){
            h.invalid="undo_untracked";h.closeStreams();return;
        }
        try{
            rewind(h.familyFile,h.familyRows*rowBytes(false),checkpoint.familyRows*rowBytes(false));
            rewind(h.spatialFile,h.spatialRows*rowBytes(true),checkpoint.spatialRows*rowBytes(true));
            h.observer.restoreDemonstration(checkpoint.observer);
            h.undoCount++;h.discardedActions+=h.actions-checkpoint.actions;
            h.familyRows=checkpoint.familyRows;h.spatialRows=checkpoint.spatialRows;h.actions=checkpoint.actions;
            h.skipped=checkpoint.skipped;h.turns=checkpoint.turns;h.bytes=checkpoint.bytes;h.newTurn=checkpoint.newTurn;
        }catch(IOException|RuntimeException e){h.invalid="recording_error";h.closeStreams();}
    }
    public static Pending before(GameController gc,int type,Province province,Unit unit,Hex target){
        HumanExperience h=forGame(gc);
        if(h==null||gc.turn!=0||!gc.isPlayerTurn()||GameRules.replayMode||GameRules.inEditorMode)return null;
        if(!h.invalid.isEmpty())return new Pending(h,null,type);
        try{
            if(h.newTurn){h.observer.beginDemonstrationTurn();h.newTurn=false;h.turns++;}
            return new Pending(h,h.observer.demonstrate(type,province,unit,target),type);
        }catch(RuntimeException e){h.invalid="observation_error";return new Pending(h,null,type);}
    }
    public static void commit(Pending pending){
        if(pending==null||pending.owner!=active||pending.owner.done)return;
        HumanExperience h=pending.owner;h.actions++;
        if(pending.type==NeuralLegalActions.END)h.newTurn=true;
        if(!h.invalid.isEmpty())return;
        if(pending.decisions==null){h.skipped++;h.observer.demonstrationCommitted();return;}
        try{
            for(Decision d:pending.decisions)h.write(d);
            h.observer.demonstrationCommitted();
        }catch(IOException|RuntimeException e){h.invalid="recording_error";h.closeStreams();}
    }
    private void write(Decision d)throws IOException{
        int inputs=NeuralPolicy.INPUTS,width=NeuralPolicy.POINTER_WIDTH,features=NeuralPolicy.CANDIDATE_FEATURES;
        boolean spatial=d.candidates!=null;
        int length=(inputs+2+(spatial?width*features:0))*4;
        if(bytes+length>MAX_BYTES)throw new IOException("Human replay limit");
        if(d.x.length!=inputs||d.action<0||d.action>= (spatial?width:NeuralPolicy.ACTIONS)||(d.mask&(1<<d.action))==0)throw new IOException("Invalid legal action");
        ByteBuffer b=ByteBuffer.allocate(length).order(ByteOrder.LITTLE_ENDIAN);
        for(float x:d.x)b.putFloat(x);
        b.putFloat(d.mask);b.putFloat(d.action);
        if(spatial){
            for(int i=0;i<width;i++)for(int j=0;j<features;j++)b.putFloat(i<d.candidates.length?d.candidates[i][j]:0);
        }
        (spatial?spatialFile:familyFile).write(b.array());
        bytes+=length;if(spatial)spatialRows++;else familyRows++;
    }
    public static void invalidate(GameController gc,String reason){
        HumanExperience h=forGame(gc);if(h!=null){h.invalid=reason;if(reason.equals("reset"))h.finish("abandoned",-1);}
    }
    public static void finished(GameController gc,int winner){
        HumanExperience h=forGame(gc);if(h!=null)h.finish(winner==0?"won":"lost",winner);
    }
    private void closeStreams(){
        for(FileOutputStream s:new FileOutputStream[]{familyFile,spatialFile})if(s!=null){
            try{s.getFD().sync();}catch(IOException e){invalid="recording_error";}
            try{s.close();}catch(IOException e){invalid="recording_error";}
        }
        familyFile=spatialFile=null;
    }
    private boolean eligible(){return outcome.equals("won")&&compatible&&invalid.isEmpty()&&skipped*20<=actions&&familyRows>=4&&spatialRows>=4;}
    private void finish(String result,int winner){
        if(done)return;done=true;outcome=result;MatchReview.finish(gc);closeStreams();
        File tmp=new File(dir,"human-result.tmp");
        try(FileOutputStream out=new FileOutputStream(tmp)){
            String json="{\"schema\":1,\"outcome\":\""+outcome+"\",\"winner\":"+winner+",\"model_sha256\":\""+hash+"\",\"size\":"+size+",\"bots\":"+bots+",\"seed\":"+seed+",\"compatible\":"+compatible+",\"eligible\":"+eligible()+",\"invalid\":\""+invalid+"\",\"actions\":"+actions+",\"turns\":"+turns+",\"skipped\":"+skipped+",\"family_rows\":"+familyRows+",\"spatial_rows\":"+spatialRows+",\"recording_revision\":3,\"undo_count\":"+undoCount+",\"discarded_actions\":"+discardedActions+",\"timestamp_ms\":"+System.currentTimeMillis()+"}";
            out.write(json.getBytes("UTF-8"));out.getFD().sync();
        }catch(IOException e){System.err.println("Human result not saved: "+e);return;}
        if(!tmp.renameTo(new File(dir,"human-result.json")))System.err.println("Human result not committed");
        else if(onCommitted!=null)onCommitted.run();
    }
    public static void close(){if(active!=null){active.finish("abandoned",-1);active=null;}}
    public static String status(){
        HumanExperience h=active;
        return h==null?"":",\"human_result\":\""+h.outcome+"\",\"human_actions\":"+h.actions+",\"human_examples\":"+(h.familyRows+h.spatialRows)+",\"human_skipped\":"+h.skipped+",\"human_undo_count\":"+h.undoCount+",\"human_discarded_actions\":"+h.discardedActions+",\"human_eligible\":"+h.eligible();
    }
}
