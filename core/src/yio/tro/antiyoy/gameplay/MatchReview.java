package yio.tro.antiyoy.gameplay;

import java.io.*;
import java.util.*;
import yio.tro.antiyoy.gameplay.rules.GameRules;

/** A bounded visual journal, independent of the imitation-learning corpus.
 * Captures real committed positions, including automatic changes and other players.
 * Never evaluates or modifies the playing policy. Undo truncates the actual branch.
 */
public final class MatchReview {
    public static final String FILE="match-review.bin";
    static final int MAGIC=0x41595231, INITIAL=-1, SYSTEM=20, FINAL=21;
    static final int MAX_CELLS=50000, MAX_FRAMES=60000, N=17;
    static final long MAX_BYTES=32L*1024*1024;
    private static MatchReview active;
    private final GameController gc;
    private final File tmp,destination;
    private final int[] ix,iy,previous,next,scores=new int[N],newScores=new int[N],land=new int[N];
    private final long[] cash=new long[N];
    private final int slots;
    private RandomAccessFile out;
    private int frames,round=1,lastActor=-1,lastDelta;
    private boolean done,failed;

    private MatchReview(File dir,GameController gc)throws IOException {
        this.gc=gc;tmp=new File(dir,"match-review.tmp");destination=new File(dir,FILE);
        slots=GameRules.fractionsQuantity;
        ArrayList<Hex> tiles=new ArrayList<>(gc.fieldManager.activeHexes);
        tiles.sort(Comparator.comparingInt((Hex h)->h.index1).thenComparingInt(h->h.index2));
        int n=tiles.size();if(n<1||n>MAX_CELLS||slots<2||slots>N)throw new IOException("Review map size");
        ix=new int[n];iy=new int[n];previous=new int[n];next=new int[n];Arrays.fill(previous,-1);
        for(int i=0;i<n;i++){ix[i]=tiles.get(i).index1;iy[i]=tiles.get(i).index2;}
        try{
            out=new RandomAccessFile(tmp,"rw");out.setLength(0);
            out.writeInt(MAGIC);out.writeInt(n);out.writeInt(slots);
            for(int i=0;i<n;i++){out.writeInt(ix[i]);out.writeInt(iy[i]);}
            write(-1,INITIAL,-1,-1,false);
        }catch(IOException|RuntimeException e){fail();throw e;}
    }
    public static void start(File dir,GameController gc){
        if(active!=null&&!active.done)active.fail();active=null;
        try{active=new MatchReview(dir,gc);}catch(IOException|RuntimeException e){System.err.println("Match review unavailable: "+e);}
    }
    private static MatchReview get(GameController gc){MatchReview r=active;return r!=null&&r.gc==gc&&!r.done&&!r.failed?r:null;}
    public static void action(GameController gc,int actor,int kind,Hex source,Hex target){
        MatchReview r=get(gc);if(r==null)return;
        try{r.write(actor,kind,r.index(source),r.index(target),false);}catch(IOException|RuntimeException e){r.fail();}
    }
    public static void turnEnded(GameController gc,int actor){
        MatchReview r=get(gc);if(r==null)return;
        if(gc.turn==0)r.round++;
        try{r.write(actor,NeuralLegalActions.END,-1,-1,false);}catch(IOException|RuntimeException e){r.fail();}
    }
    public static void finish(GameController gc){
        MatchReview r=get(gc);if(r==null)return;
        try{
            r.write(-1,FINAL,-1,-1,false);r.out.getFD().sync();r.out.close();r.out=null;
            if(!r.tmp.renameTo(r.destination))throw new IOException("Review commit failed");r.done=true;
        }catch(IOException|RuntimeException e){r.fail();}
    }
    public static final class Checkpoint {
        private final MatchReview owner;private final long offset;private final int frames,round,actor,delta,stateHash,scoreHash;
        private Checkpoint(MatchReview r)throws IOException{owner=r;offset=r.out.getFilePointer();frames=r.frames;round=r.round;actor=r.lastActor;delta=r.lastDelta;stateHash=Arrays.hashCode(r.previous);scoreHash=Arrays.hashCode(r.scores);}
    }
    public static Checkpoint checkpoint(GameController gc){
        MatchReview r=get(gc);if(r==null)return null;
        try{r.write(-1,SYSTEM,-1,-1,true);return new Checkpoint(r);}catch(IOException|RuntimeException e){r.fail();return null;}
    }
    public static void restore(GameController gc,Checkpoint c){
        MatchReview r=get(gc);if(r==null)return;
        try{
            if(c==null||c.owner!=r||c.frames>r.frames||c.offset>r.out.length())throw new IOException("Untracked review undo");
            r.out.setLength(c.offset);r.out.seek(c.offset);r.frames=c.frames;r.round=c.round;r.lastActor=c.actor;r.lastDelta=c.delta;
            // The engine has already recreated the same snapshot. No discarded branch survives.
            r.readPosition(r.previous,r.scores);
            if(Arrays.hashCode(r.previous)!=c.stateHash||Arrays.hashCode(r.scores)!=c.scoreHash)throw new IOException("Restored review position differs from checkpoint");
        }catch(IOException|RuntimeException e){r.fail();}
    }
    private int index(Hex h){
        if(h==null)return -1;int lo=0,hi=ix.length-1;
        while(lo<=hi){int m=(lo+hi)>>>1;int cmp=Integer.compare(ix[m],h.index1);if(cmp==0)cmp=Integer.compare(iy[m],h.index2);if(cmp==0)return m;if(cmp<0)lo=m+1;else hi=m-1;}
        return -1;
    }
    private void readPosition(int[] state,int[] values)throws IOException{
        if(gc.fieldManager.activeHexes.size()!=ix.length||GameRules.fractionsQuantity!=slots)throw new IOException("Review geometry changed");
        Arrays.fill(values,0);Arrays.fill(land,0);Arrays.fill(cash,0);
        for(int i=0;i<ix.length;i++){
            Hex h=gc.fieldManager.getHex(ix[i],iy[i]);
            if(h==null||!h.active)throw new IOException("Review tile disappeared");
            int f=h.fraction,o=h.objectInside,u=h.unit==null?0:h.unit.strength;
            if(f<0||f>=N||(f>=slots&&f!=GameRules.NEUTRAL_FRACTION)||o<0||o>7||u<0||u>4)throw new IOException("Review tile state");
            state[i]=f|(o<<5)|(u<<8);
            if(f==GameRules.NEUTRAL_FRACTION)continue;
            land[f]++;values[f]+=10+(u==1?6:u==2?12:u==3?24:u==4?40:0)+(o==Obj.FARM?8:o==Obj.TOWER?5:o==Obj.STRONG_TOWER?10:o==Obj.TOWN?3:0);
        }
        for(Province p:gc.fieldManager.provinces){int f=p.getFraction();if(f>=0&&f<N&&f!=GameRules.NEUTRAL_FRACTION)cash[f]+=p.money;}
        for(int f=0;f<N;f++){
            long balance=cash[f];if(GameRules.usesNationalEconomy())balance-=GameRules.countryLedger.debt(f);
            values[f]+=(int)Math.min(land[f]*5L,Math.max(0L,balance)/4);
        }
    }
    private static int share(int[] s,int f){
        if(f<0||f>=N)return 0;int rival=0;for(int j=0;j<N;j++)if(j!=f&&j!=GameRules.NEUTRAL_FRACTION)rival=Math.max(rival,s[j]);
        long total=(long)s[f]+rival;return total==0?5000:(int)((10000L*s[f]+total/2)/total);
    }
    private void write(int actor,int kind,int src,int dst,boolean onlyChanges)throws IOException{
        readPosition(next,newScores);
        int changes=0;for(int i=0;i<next.length;i++)if(next[i]!=previous[i])changes++;
        if(onlyChanges&&changes==0&&Arrays.equals(scores,newScores))return;
        if(frames>=MAX_FRAMES||out.getFilePointer()+24L+4L*N+8L*changes>MAX_BYTES)throw new IOException("Review archive limit");
        if(actor>=0&&kind!=NeuralLegalActions.END){lastActor=actor;lastDelta=share(newScores,actor)-share(scores,actor);}
        else if(kind==NeuralLegalActions.END||kind==SYSTEM){lastActor=-1;lastDelta=0;}
        // One contiguous write per action, no per-cell system calls.
        ByteArrayOutputStream bytes=new ByteArrayOutputStream(24+4*N+8*changes);
        DataOutputStream b=new DataOutputStream(bytes);
        b.writeInt(actor);b.writeInt(kind);b.writeInt(src);b.writeInt(dst);b.writeInt(round);b.writeInt(changes);
        for(int v:newScores)b.writeInt(v);
        for(int i=0;i<next.length;i++)if(next[i]!=previous[i]){b.writeInt(i);b.writeInt(next[i]);}
        out.write(bytes.toByteArray());System.arraycopy(next,0,previous,0,next.length);System.arraycopy(newScores,0,scores,0,N);frames++;
    }
    private void fail(){failed=true;done=true;try{if(out!=null)out.close();}catch(IOException ignored){}out=null;tmp.delete();}
    public static String status(GameController gc){
        MatchReview r=active;if(r==null||r.gc!=gc||r.failed||GameRules.fogOfWarEnabled)return "";
        return ",\"review_round\":"+r.round+",\"review_share\":"+share(r.scores,0)+",\"review_actor\":"+r.lastActor+",\"review_delta\":"+r.lastDelta;
    }
}
