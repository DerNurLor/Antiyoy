package yio.tro.antiyoy.ai.neural;

import java.io.*;
import java.util.*;

/** Shared Android/desktop actor-critic network. Masked categorical policy, one tanh hidden layer.
 * No generated decisions or rules in the neural output. All weights learned in desktop self-play.
 */
public final class NeuralPolicy {
    public static final int LEGACY_INPUTS=64, COUNTRY_FEATURES=52, COUNTRY_SLOTS=16, INPUTS=LEGACY_INPUTS+COUNTRY_FEATURES*COUNTRY_SLOTS, HIDDEN=64, ACTIONS=19, OUTPUTS=ACTIONS+1;
    public static final int BUY_HOLD=0, BUY_FIRST=1, MOVE_HOLD=8, MOVE_FIRST=9, TAX_FIRST=13, BANK_FIRST=16;
    public static final int CANDIDATE_FEATURES=60, POINTER_WIDTH=16, SPATIAL_HIDDEN=24;
    static final int W1=0, B1=INPUTS*HIDDEN, W2=B1+HIDDEN, B2=W2+HIDDEN*OUTPUTS, BASE_N=B2+OUTPUTS;
    static final int S1=BASE_N, SD=HIDDEN+CANDIDATE_FEATURES, SB=S1+SPATIAL_HIDDEN*SD, S2=SB+SPATIAL_HIDDEN, N=S2+SPATIAL_HIDDEN;
    private static final int MAGIC=0x41594e34, PREVIOUS_MAGIC=0x41594e33, LEGACY_MAGIC=0x41594e32;
    private static final int LEGACY_N=(LEGACY_INPUTS+1)*HIDDEN+(HIDDEN+1)*OUTPUTS;
    public static final int LEGACY_BYTES=16+LEGACY_N*4+8;
    public static final int PREVIOUS_BYTES=16+BASE_N*4+8, MODEL_BYTES=16+N*4+8;
    public static boolean supportsSize(long size){return size==MODEL_BYTES||size==PREVIOUS_BYTES||size==LEGACY_BYTES;}
    private final float[] weights;
    public NeuralPolicy(long seed){
        weights=new float[N]; Random rnd=new Random(seed);
        double a=Math.sqrt(6.0/(INPUTS+HIDDEN)),b=Math.sqrt(6.0/(HIDDEN+OUTPUTS));
        for(int i=W1;i<B1;i++)weights[i]=(float)((rnd.nextDouble()*2-1)*a);
        for(int i=W2;i<B2;i++)weights[i]=(float)((rnd.nextDouble()*2-1)*b*.25);
        initializePointer(weights,rnd);
    }
    private static void initializePointer(float[] w,Random random){
        double scale=Math.sqrt(6.0/(SD+SPATIAL_HIDDEN));
        for(int i=S1;i<SB;i++)w[i]=(float)((random.nextDouble()*2-1)*scale);
        for(int i=S2;i<N;i++)w[i]=(float)((random.nextDouble()*2-1)*.12);
    }
    private NeuralPolicy(float[] w){weights=w;}
    public NeuralPolicy copy(){return new NeuralPolicy(weights.clone());}
    public double distance(NeuralPolicy other){
        double sum=0;for(int i=0;i<N;i++){double d=weights[i]-other.weights[i];sum+=d*d;}return Math.sqrt(sum);
    }
    public static final class Output {
        public final float[] hidden=new float[HIDDEN], probabilities=new float[ACTIONS];
        public float value;
        float[][] spatial;
    }
    private Output encode(float[] x){
        if(x.length!=INPUTS)throw new IllegalArgumentException("Invalid neural observation");
        Output out=new Output();int used=activeInputs(x);
        for(int j=0;j<HIDDEN;j++){
            float s=weights[B1+j];int base=W1+j*INPUTS;
            for(int i=0;i<used;i++)s+=weights[base+i]*x[i];
            out.hidden[j]=(float)Math.tanh(s);
        }
        float value=weights[B2+ACTIONS];int base=W2+ACTIONS*HIDDEN;
        for(int j=0;j<HIDDEN;j++)value+=weights[base+j]*out.hidden[j];
        out.value=value;return out;
    }
    public Output forward(float[] x,int mask,double temperature){
        if(mask==0)throw new IllegalArgumentException("Empty action mask");
        Output out=encode(x);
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
    /** Shared learned scorer over every member of a dynamic candidate set. Slot order is
     * irrelevant: the same parameters score every target, unit or coordinate group. */
    public Output forwardSpatial(float[] x,float[][] candidates,double temperature){
        if(candidates.length<1||candidates.length>POINTER_WIDTH)throw new IllegalArgumentException("Invalid pointer width");
        Output out=encode(x);out.spatial=new float[candidates.length][SPATIAL_HIDDEN];
        float[] context=new float[SPATIAL_HIDDEN];
        for(int j=0;j<SPATIAL_HIDDEN;j++){
            int base=S1+j*SD;float v=weights[SB+j];
            for(int i=0;i<HIDDEN;i++)v+=weights[base+i]*out.hidden[i];context[j]=v;
        }
        double max=-Double.MAX_VALUE, inverse=1/Math.max(.15,temperature);
        for(int a=0;a<candidates.length;a++){
            if(candidates[a].length!=CANDIDATE_FEATURES)throw new IllegalArgumentException("Invalid candidate observation");
            float z=0;
            for(int j=0;j<SPATIAL_HIDDEN;j++){
                float h=context[j];int base=S1+j*SD+HIDDEN;
                for(int i=0;i<CANDIDATE_FEATURES;i++)h+=weights[base+i]*candidates[a][i];
                h=(float)Math.tanh(h);out.spatial[a][j]=h;z+=weights[S2+j]*h;
            }
            out.probabilities[a]=(float)(z*inverse);max=Math.max(max,out.probabilities[a]);
        }
        double sum=0;
        for(int a=0;a<candidates.length;a++){out.probabilities[a]=(float)Math.exp(out.probabilities[a]-max);sum+=out.probabilities[a];}
        for(int a=0;a<candidates.length;a++)out.probabilities[a]/=(float)sum;
        return out;
    }
    public static int pointerMask(int count){if(count<1||count>POINTER_WIDTH)throw new IllegalArgumentException("Invalid pointer width");return (1<<count)-1;}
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
        boolean legacy=magic==LEGACY_MAGIC&&inputs==LEGACY_INPUTS,previous=magic==PREVIOUS_MAGIC&&inputs==INPUTS;
        if((!legacy&&!previous&&(magic!=MAGIC||inputs!=INPUTS))||hidden!=HIDDEN||actions!=ACTIONS)throw new IOException("Wrong model format");
        float[] w=new float[legacy?LEGACY_N:previous?BASE_N:N];java.util.zip.CRC32 crc=new java.util.zip.CRC32();
        for(int i=0;i<w.length;i++){int bits=d.readInt();crc.update(bits>>>24);crc.update(bits>>>16);crc.update(bits>>>8);crc.update(bits);w[i]=Float.intBitsToFloat(bits);if(Float.isNaN(w[i])||Float.isInfinite(w[i]))throw new IOException("Nonfinite weight");}
        if(d.readLong()!=crc.getValue()||d.read()!=-1)throw new IOException("Model checksum mismatch");
        if(!legacy&&!previous)return new NeuralPolicy(w);
        // Warm start: copy the first 64 fields of every hidden neuron and all biases/heads.
        // New opponent-statistics weights are exactly zero, retaining old predictions before training.
        float[] migrated=new float[N];
        if(previous)System.arraycopy(w,0,migrated,0,BASE_N);
        else{
            for(int j=0;j<HIDDEN;j++)System.arraycopy(w,j*LEGACY_INPUTS,migrated,j*INPUTS,LEGACY_INPUTS);
            System.arraycopy(w,LEGACY_INPUTS*HIDDEN,migrated,B1,LEGACY_N-LEGACY_INPUTS*HIDDEN);
        }
        initializePointer(migrated,new Random(76429381L));
        return new NeuralPolicy(migrated);
    }

    /** Immutable observation, sampled action and old policy likelihood. Returns are assigned after real turns. */
    public static final class Step {
        public final float[] x; public final int mask,action;
        public final float[][] candidates;
        public int turn,group,teacherAction=-1;
        public final float oldProbability,value; public float reward,advantage,target;
        public Step(float[] x,int mask,int action,Output p){this(x,mask,action,p,null);}
        public Step(float[] x,int mask,int action,Output p,float[][] candidates){
            if((mask&(1<<action))==0)throw new IllegalArgumentException("Illegal action");
            this.x=x.clone();this.mask=mask;this.action=action;oldProbability=p.probabilities[action];value=p.value;
            if(candidates==null)this.candidates=null;else{this.candidates=new float[candidates.length][];for(int i=0;i<candidates.length;i++)this.candidates[i]=candidates[i].clone();}
        }
    }
    public static void finishTrajectory(List<Step> path){
        // National-turn GAE: the whole set of decisions before the next economic/military
        // outcome gets the same return target. Avoid bias toward the last action in long turns.
        float gae=0,next=0;
        for(int end=path.size();end>0;){
            int start=end-1;int turn=path.get(start).turn, group=path.get(start).group;
            while(start>0&&path.get(start-1).turn==turn&&path.get(start-1).group==group)start--;
            float reward=0;for(int i=start;i<end;i++)reward+=path.get(i).reward;
            float baseline=path.get(start).value;
            float gamma=end<path.size()&&path.get(end).turn==turn?.999f:.975f;
            float lambda=end<path.size()&&path.get(end).turn==turn?.995f:.94f;
            float delta=reward+gamma*next-baseline;
            gae=delta+gamma*lambda*gae;float target=baseline+gae;next=baseline;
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
                        Step s=shuffled.get(i);Output o=s.candidates==null?p.forward(s.x,s.mask,1):p.forwardSpatial(s.x,s.candidates,1);int used=activeInputs(s.x);
                        double prob=Math.max(1e-8,o.probabilities[s.action]), ratio=prob/Math.max(1e-8,s.oldProbability);
                        double adv=Math.max(-4,Math.min(4,(s.advantage-mean)/sd));
                        double coef=teacher?1:((adv>=0&&ratio>1.2)||(adv<0&&ratio<.8)?0:adv*ratio);
                        double entropy=0;
                        for(float a:o.probabilities)if(a>0)entropy-=a*Math.log(a);
                        loss+=teacher?-Math.log(prob):-Math.min(ratio*adv,Math.max(.8,Math.min(1.2,ratio))*adv);
                        seen++;Arrays.fill(dh,0);
                        // Critic is shared by family and coordinate decisions.
                        double valueGrad=.35*Math.max(-4,Math.min(4,s.target-o.value));
                        g[B2+ACTIONS]+=(float)valueGrad;
                        int valueBase=W2+ACTIONS*HIDDEN;
                        for(int j=0;j<HIDDEN;j++){g[valueBase+j]+=(float)(valueGrad*o.hidden[j]);dh[j]+=(float)(valueGrad*p.weights[valueBase+j]);}
                        if(s.candidates==null){
                            for(int a=0;a<ACTIONS;a++){
                                float pa=o.probabilities[a];if(pa<=0)continue;
                                double d=coef*((a==s.action?1:0)-pa)-.006*pa*(Math.log(pa)+entropy);
                                if(!teacher&&s.teacherAction>=0&&(s.mask&(1<<s.teacherAction))!=0)
                                    d+=.16*((a==s.teacherAction?1:0)-pa);
                                d=Math.max(-5,Math.min(5,d));g[B2+a]+=(float)d;
                                int base=W2+a*HIDDEN;
                                for(int j=0;j<HIDDEN;j++){g[base+j]+=(float)(d*o.hidden[j]);dh[j]+=(float)(d*p.weights[base+j]);}
                            }
                        }else{
                            for(int a=0;a<s.candidates.length;a++){
                                float pa=o.probabilities[a];if(pa<=0)continue;
                                double d=coef*((a==s.action?1:0)-pa)-.006*pa*(Math.log(pa)+entropy);
                                d=Math.max(-5,Math.min(5,d));
                                for(int j=0;j<SPATIAL_HIDDEN;j++){
                                    float h=o.spatial[a][j];g[S2+j]+=(float)(d*h);
                                    float z=(float)(d*p.weights[S2+j]*(1-h*h));g[SB+j]+=z;int base=S1+j*SD;
                                    for(int k=0;k<HIDDEN;k++){g[base+k]+=z*o.hidden[k];dh[k]+=z*p.weights[base+k];}
                                    for(int k=0;k<CANDIDATE_FEATURES;k++)g[base+HIDDEN+k]+=z*s.candidates[a][k];
                                }
                            }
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
