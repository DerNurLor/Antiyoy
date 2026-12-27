package yio.tro.antiyoy.ai.neural;

import java.io.*;
import java.util.*;

/** Shared Android/desktop actor-critic network. Masked categorical policy, one tanh hidden layer.
 * No generated decisions or rules in the neural output. All weights learned in desktop self-play.
 */
public final class NeuralPolicy {
    public static final int LEGACY_INPUTS=64, COUNTRY_FEATURES=52, COUNTRY_SLOTS=16, INPUTS=LEGACY_INPUTS+COUNTRY_FEATURES*COUNTRY_SLOTS, HIDDEN=64, ACTIONS=19, OUTPUTS=ACTIONS+1;
    public static final int BUY_HOLD=0, BUY_FIRST=1, MOVE_HOLD=8, MOVE_FIRST=9, TAX_FIRST=13, BANK_FIRST=16;
    static final int W1=0, B1=INPUTS*HIDDEN, W2=B1+HIDDEN, B2=W2+HIDDEN*OUTPUTS, N=B2+OUTPUTS;
    private static final int MAGIC=0x41594e33, LEGACY_MAGIC=0x41594e32;
    private static final int LEGACY_N=(LEGACY_INPUTS+1)*HIDDEN+(HIDDEN+1)*OUTPUTS;
    public static final int LEGACY_BYTES=16+LEGACY_N*4+8;
    public static final int MODEL_BYTES=16+N*4+8;
    public static boolean supportsSize(long size){return size==MODEL_BYTES||size==LEGACY_BYTES;}
    private final float[] weights;
    public NeuralPolicy(long seed){
        weights=new float[N]; Random rnd=new Random(seed);
        double a=Math.sqrt(6.0/(INPUTS+HIDDEN)),b=Math.sqrt(6.0/(HIDDEN+OUTPUTS));
        for(int i=W1;i<B1;i++)weights[i]=(float)((rnd.nextDouble()*2-1)*a);
        for(int i=W2;i<B2;i++)weights[i]=(float)((rnd.nextDouble()*2-1)*b*.25);
    }
    private NeuralPolicy(float[] w){weights=w;}
    public NeuralPolicy copy(){return new NeuralPolicy(weights.clone());}
    public double distance(NeuralPolicy other){
        double sum=0;for(int i=0;i<N;i++){double d=weights[i]-other.weights[i];sum+=d*d;}return Math.sqrt(sum);
    }
    public static final class Output {
        public final float[] hidden=new float[HIDDEN], probabilities=new float[ACTIONS];
        public float value;
    }
    public Output forward(float[] x,int mask,double temperature){
        if(x.length!=INPUTS||mask==0)throw new IllegalArgumentException("Invalid neural observation");
        Output out=new Output();int used=activeInputs(x);
        for(int j=0;j<HIDDEN;j++){
            float s=weights[B1+j];int base=W1+j*INPUTS;
            for(int i=0;i<used;i++)s+=weights[base+i]*x[i];
            out.hidden[j]=(float)Math.tanh(s);
        }
        double max=-Double.MAX_VALUE, scale=1/Math.max(.15,temperature);
        for(int a=0;a<OUTPUTS;a++){
            float z=weights[B2+a];int base=W2+a*HIDDEN;
            for(int j=0;j<HIDDEN;j++)z+=weights[base+j]*out.hidden[j];
            if(a==ACTIONS){out.value=z;continue;}
            if((mask&(1<<a))==0){out.probabilities[a]=Float.NEGATIVE_INFINITY;continue;}
            out.probabilities[a]=(float)(z*scale);max=Math.max(max,out.probabilities[a]);
        }
        double sum=0;
        for(int a=0;a<ACTIONS;a++){
            out.probabilities[a]=(mask&(1<<a))==0?0:(float)Math.exp(out.probabilities[a]-max);
            sum+=out.probabilities[a];
        }
        for(int a=0;a<ACTIONS;a++)out.probabilities[a]/=(float)sum;
        return out;
    }
    private static int activeInputs(float[] x){int n=INPUTS;while(n>LEGACY_INPUTS&&x[n-1]==0)n--;return n;}
    public static int sample(Output p,int mask,Random rnd){
        double r=rnd.nextDouble();int last=-1;
        for(int a=0;a<ACTIONS;a++)if((mask&(1<<a))!=0){
            last=a;r-=p.probabilities[a];if(r<=0)return a;
        }
        if(last<0)throw new IllegalArgumentException("Empty action mask");return last;
    }
    public static int greedy(Output p,int mask){
        int best=-1;for(int a=0;a<ACTIONS;a++)if((mask&(1<<a))!=0&&(best<0||p.probabilities[a]>p.probabilities[best]))best=a;
        return best;
    }
    public void write(OutputStream dest) throws IOException {
        DataOutputStream d=new DataOutputStream(new BufferedOutputStream(dest));
        d.writeInt(MAGIC);d.writeInt(INPUTS);d.writeInt(HIDDEN);d.writeInt(ACTIONS);
        java.util.zip.CRC32 crc=new java.util.zip.CRC32();
        for(float w:weights){int bits=Float.floatToIntBits(w);d.writeInt(bits);crc.update(bits>>>24);crc.update(bits>>>16);crc.update(bits>>>8);crc.update(bits);}
        d.writeLong(crc.getValue());d.flush();
    }
    public static NeuralPolicy read(InputStream src) throws IOException{
        DataInputStream d=new DataInputStream(new BufferedInputStream(src));
        int magic=d.readInt(),inputs=d.readInt(),hidden=d.readInt(),actions=d.readInt();
        boolean legacy=magic==LEGACY_MAGIC&&inputs==LEGACY_INPUTS;
        if((!legacy&&(magic!=MAGIC||inputs!=INPUTS))||hidden!=HIDDEN||actions!=ACTIONS)throw new IOException("Wrong model format");
        float[] w=new float[legacy?LEGACY_N:N];java.util.zip.CRC32 crc=new java.util.zip.CRC32();
        for(int i=0;i<w.length;i++){int bits=d.readInt();crc.update(bits>>>24);crc.update(bits>>>16);crc.update(bits>>>8);crc.update(bits);w[i]=Float.intBitsToFloat(bits);if(Float.isNaN(w[i])||Float.isInfinite(w[i]))throw new IOException("Nonfinite weight");}
        if(d.readLong()!=crc.getValue()||d.read()!=-1)throw new IOException("Model checksum mismatch");
        if(!legacy)return new NeuralPolicy(w);
        // Warm start: copy the first 64 fields of every hidden neuron and all biases/heads.
        // New opponent-statistics weights are exactly zero, retaining old predictions before training.
        float[] migrated=new float[N];
        for(int j=0;j<HIDDEN;j++)System.arraycopy(w,j*LEGACY_INPUTS,migrated,j*INPUTS,LEGACY_INPUTS);
        System.arraycopy(w,LEGACY_INPUTS*HIDDEN,migrated,B1,LEGACY_N-LEGACY_INPUTS*HIDDEN);
        return new NeuralPolicy(migrated);
    }

    /** Immutable observation, sampled action and old policy likelihood. Returns are assigned after real turns. */
    public static final class Step {
        public final float[] x; public final int mask,action;
        public int turn,teacherAction=-1;
        public final float oldProbability,value; public float reward,advantage,target;
        public Step(float[] x,int mask,int action,Output p){
            if((mask&(1<<action))==0)throw new IllegalArgumentException("Illegal action");
            this.x=x.clone();this.mask=mask;this.action=action;oldProbability=p.probabilities[action];value=p.value;
        }
    }
    public static void finishTrajectory(List<Step> path){
        // National-turn GAE: the whole set of decisions before the next economic/military
        // outcome gets the same return target. Avoid bias toward the last action in long turns.
        float gae=0,next=0;
        for(int end=path.size();end>0;){
            int start=end-1;int turn=path.get(start).turn;
            while(start>0&&path.get(start-1).turn==turn)start--;
            float reward=0;for(int i=start;i<end;i++)reward+=path.get(i).reward;
            float baseline=path.get(start).value;
            float delta=reward+.975f*next-baseline;
            gae=delta+.975f*.94f*gae;float target=baseline+gae;next=baseline;
            for(int i=start;i<end;i++){Step s=path.get(i);s.target=target;s.advantage=target-s.value;}
            end=start;
        }
    }
    /** Mini-batch Adam with clipped PPO likelihood ratios, learned critic, and entropy regularization.
     * Teacher phase is cross-entropy imitation of the engine AI; PPO phase updates sampled self-play episodes.
     */
    public static final class Trainer{
        private final NeuralPolicy p;private final float[] m=new float[N],v=new float[N],g=new float[N],dh=new float[HIDDEN];
        private final Random rng;private int updates;
        public long samples,policySteps,teacherSteps;
        public double lastLoss;
        public Trainer(NeuralPolicy model,long seed){p=model;rng=new Random(seed);}
        public void train(List<Step> batch,boolean teacher,int epochs){
            if(batch.isEmpty())return;
            double mean=0,var=0;
            for(Step s:batch){mean+=s.advantage;var+=(double)s.advantage*s.advantage;}
            mean/=batch.size();double sd=Math.sqrt(Math.max(1e-5,var/batch.size()-mean*mean));
            ArrayList<Step> shuffled=new ArrayList<>(batch);double loss=0;long seen=0;
            for(int epoch=0;epoch<epochs;epoch++){
                Collections.shuffle(shuffled,rng);
                for(int start=0;start<shuffled.size();start+=128){
                    Arrays.fill(g,0);int end=Math.min(start+128,shuffled.size());
                    for(int i=start;i<end;i++){
                        Step s=shuffled.get(i);Output o=p.forward(s.x,s.mask,1);int used=activeInputs(s.x);
                        double prob=Math.max(1e-8,o.probabilities[s.action]), ratio=prob/Math.max(1e-8,s.oldProbability);
                        double adv=Math.max(-4,Math.min(4,(s.advantage-mean)/sd));
                        double coef=teacher?1:((adv>=0&&ratio>1.2)||(adv<0&&ratio<.8)?0:adv*ratio);
                        double entropy=0;
                        for(float a:o.probabilities)if(a>0)entropy-=a*Math.log(a);
                        loss+=teacher?-Math.log(prob):-Math.min(ratio*adv,Math.max(.8,Math.min(1.2,ratio))*adv);
                        seen++;Arrays.fill(dh,0);
                        for(int a=0;a<OUTPUTS;a++){
                            double d;
                            if(a==ACTIONS)d=.35*Math.max(-4,Math.min(4,s.target-o.value));
                            else {
                                float pa=o.probabilities[a];if(pa<=0)continue;
                                d=coef*((a==s.action?1:0)-pa)-.006*pa*(Math.log(pa)+entropy);
                                // A small expert-anchor on visited states prevents catastrophic forgetting.
                                // The sampled action and real match return still drive the PPO gradient.
                                if(!teacher&&s.teacherAction>=0&&(s.mask&(1<<s.teacherAction))!=0)
                                    d+=.16*((a==s.teacherAction?1:0)-pa);
                            }
                            d=Math.max(-5,Math.min(5,d));
                            g[B2+a]+=(float)d;
                            int base=W2+a*HIDDEN;
                            for(int j=0;j<HIDDEN;j++){g[base+j]+=(float)(d*o.hidden[j]);dh[j]+=(float)(d*p.weights[base+j]);}
                        }
                        for(int j=0;j<HIDDEN;j++){
                            float d=dh[j]*(1-o.hidden[j]*o.hidden[j]);g[B1+j]+=d;int base=W1+j*INPUTS;
                            for(int k=0;k<used;k++)g[base+k]+=d*s.x[k];
                        }
                    }
                    updates++;
                    double lr=teacher?.0012:.00030, rate=lr*Math.sqrt(1-Math.pow(.999,updates))/(1-Math.pow(.9,updates));
                    for(int i=0;i<N;i++){
                        float grad=g[i]/(end-start);grad=Math.max(-2,Math.min(2,grad));
                        m[i]=.9f*m[i]+.1f*grad;v[i]=.999f*v[i]+.001f*grad*grad;
                        p.weights[i]+=(float)(rate*m[i]/(Math.sqrt(v[i])+1e-8));
                    }
                }
            }
            samples+=batch.size();if(teacher)teacherSteps+=batch.size();else policySteps+=batch.size();
            lastLoss=loss/Math.max(1,seen);
        }
    }
}
