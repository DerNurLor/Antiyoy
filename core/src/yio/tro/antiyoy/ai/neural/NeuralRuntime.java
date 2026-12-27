package yio.tro.antiyoy.ai.neural;

import com.badlogic.gdx.Gdx;
import java.io.InputStream;
import java.util.*;

/** Android only reads the packaged model; the desktop training harness explicitly installs a session. */
public final class NeuralRuntime {
    private static NeuralPolicy packaged;
    private static boolean tried;
    public static final String ASSET="ai/neural-policy.bin";
    public static Session session;
    private NeuralRuntime(){}
    public static NeuralPolicy packaged(){
        if(!tried){
            tried=true;
            try(InputStream s=Gdx.files.internal(ASSET).read()){packaged=NeuralPolicy.read(s);}
            catch(Exception e){System.err.println("Neural checkpoint is unavailable: "+e.getMessage());}
        }
        return packaged;
    }
    public static boolean available(){return session!=null||packaged()!=null;}
    /** A match's frozen actors; trainable sampled decisions kept separate from teacher/frozen opponents. */
    public static final class Session{
        public final NeuralPolicy main,frozen;
        public final int[] seats; // 0 baseline, 1 learner, 2 previous checkpoint, 3 teacher, 4 validation
        private final ArrayList<NeuralPolicy.Step>[] paths;
        private final double[] prior;
        private final boolean[] started;
        private final int[] boundary,turnNumber;
        public final Random rnd;
        public long decisions;
        @SuppressWarnings("unchecked")
        public Session(NeuralPolicy main,NeuralPolicy frozen,int[] seats,long seed){
            this.main=main;this.frozen=frozen;this.seats=seats.clone();rnd=new Random(seed);
            paths=(ArrayList<NeuralPolicy.Step>[])new ArrayList<?>[seats.length];prior=new double[seats.length];
            started=new boolean[seats.length];boundary=new int[seats.length];turnNumber=new int[seats.length];
            for(int i=0;i<seats.length;i++)paths[i]=new ArrayList<>();
        }
        public boolean teacher(int f){return seats[f]==3;}
        private boolean records(int f){return seats[f]==1||seats[f]==3;}
        public void observe(int f,double score){
            if(!records(f))return;
            ArrayList<NeuralPolicy.Step> path=paths[f];
            if(started[f]&&path.size()>boundary[f])path.get(path.size()-1).reward+=(float)Math.max(-3,Math.min(3,score-prior[f]));
            prior[f]=score;started[f]=true;boundary[f]=path.size();turnNumber[f]++;
        }
        public int decide(int f,float[] x,int mask,int teacherAction){
            NeuralPolicy p=seats[f]==2&&frozen!=null?frozen:main;
            double temperature=seats[f]==4?.7:1;
            NeuralPolicy.Output o=p.forward(x,mask,temperature);
            int action=teacher(f)&&teacherAction>=0&&(mask&(1<<teacherAction))!=0?teacherAction:seats[f]==4?NeuralPolicy.greedy(o,mask):NeuralPolicy.sample(o,mask,rnd);
            if(records(f)&&Integer.bitCount(mask)>1){
                NeuralPolicy.Step step=new NeuralPolicy.Step(x,mask,action,o);
                step.turn=turnNumber[f];step.teacherAction=teacherAction;
                paths[f].add(step);
            }
            decisions++;return action;
        }
        public List<NeuralPolicy.Step> finish(double[] finalScore,double[] terminal){
            ArrayList<NeuralPolicy.Step> all=new ArrayList<>();
            for(int f=0;f<seats.length;f++){
                if(!records(f)||paths[f].isEmpty())continue;
                ArrayList<NeuralPolicy.Step> path=paths[f];
                // The final pending transition receives the real match outcome, including eliminated nations.
                float reward=(float)terminal[f];
                if(started[f])reward+=(float)Math.max(-3,Math.min(3,finalScore[f]-prior[f]));
                path.get(path.size()-1).reward+=reward;
                NeuralPolicy.finishTrajectory(path);all.addAll(path);
            }return all;
        }
    }
}
