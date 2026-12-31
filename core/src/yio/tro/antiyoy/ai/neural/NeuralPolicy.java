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
    private static final int DEEP_MAGIC=0x41594e35, MAGIC=0x41594e34, PREVIOUS_MAGIC=0x41594e33, LEGACY_MAGIC=0x41594e32;
    private static final int LEGACY_N=(LEGACY_INPUTS+1)*HIDDEN+(HIDDEN+1)*OUTPUTS;
    public static final int LEGACY_BYTES=16+LEGACY_N*4+8;
    public static final int PREVIOUS_BYTES=16+BASE_N*4+8, MODEL_BYTES=16+N*4+8;
    public static final int MAX_MODEL_BYTES=24+4*new DeepLayout(1536).count;
    public static boolean supportsSize(long size){
        if(size==MODEL_BYTES||size==PREVIOUS_BYTES||size==LEGACY_BYTES)return true;
        for(int w:new int[]{128,256,384,512,768,1024,1536})if(size==24L+4L*new DeepLayout(w).count)return true;
        return false;
    }
    private final DeepLayout deep;
    /** Optional desktop worker-only inference backend. Android keeps local inference. */
    public interface Inference {Output evaluate(float[] x,int mask,float[][] candidates,double temperature);}
    private transient Inference inference;
    public void attachInference(Inference backend){
        if(weights==null&&backend==null)throw new IllegalStateException("Remote actor cannot fall back to local weights");
        inference=backend;
    }
    /** The worker's GPU actor holds the only copy of the validated weights. */
    public boolean hasLocalWeights(){return weights!=null;}
    private void requireLocalWeights(){if(weights==null)throw new IllegalStateException("Remote actor has no local weights");}
    public boolean isDeep(){return deep!=null;}
    public int width(){return deep==null?HIDDEN:deep.width;}
    public String format(){return deep==null?"AYN4":"AYN5";}
    public int parameterCount(){return deep==null?N:deep.count;}
    public static NeuralPolicy randomDeep(long seed,int width){
        DeepLayout d=new DeepLayout(width);float[] w=new float[d.count];Random rnd=new Random(seed);
        for(int k=0;k<d.layers.length;k++){
            Layer layer=d.layers[k];double scale=Math.sqrt(6.0/(layer.in+layer.out));
            if(k==7||k==9||k==14)scale*=.1;
            for(int i=layer.offset;i<layer.bias;i++)w[i]=(float)((rnd.nextDouble()*2-1)*scale);
        }
        return new NeuralPolicy(w,d);
    }
    // AYN5: shared country encoder, masked attention over opponents, residual
    // strategic trunk, distinct actor/critic, contextual attention over legal targets.
    // The model never chooses an illegal action: masks are provided by the engine.
    private static final class Layer {
        final int in,out,offset,bias;
        Layer(int in,int out,int offset){this.in=in;this.out=out;this.offset=offset;this.bias=offset+in*out;}
    }
    private static final class DeepLayout{
        final int width,count;final Layer[] layers;
        DeepLayout(int w){
            if(w!=128&&w!=256&&w!=384&&w!=512&&w!=768&&w!=1024&&w!=1536)throw new IllegalArgumentException("Invalid AYN5 width");
            width=w;int h=w/2,offset=0;
            int[][] dims={{52,64},{64,64},{128,64},{320,w},{w,w},{w,h},{h,h},{h,ACTIONS},{h,h},{h,1},{CANDIDATE_FEATURES,64},{64,64},{h,64},{192,64},{64,1}};
            layers=new Layer[dims.length];
            for(int i=0;i<dims.length;i++){Layer l=new Layer(dims[i][0],dims[i][1],offset);layers[i]=l;offset=l.bias+l.out;}
            count=offset;
        }
    }
    private float[] deepLinear(int index,float[] input,boolean activation,float[] residual){
        Layer l=deep.layers[index];float[] out=new float[l.out];
        for(int j=0;j<l.out;j++){
            float v=weights[l.bias+j];int base=l.offset+j*l.in;
            for(int i=0;i<l.in;i++)v+=weights[base+i]*input[i];
            if(residual!=null)v+=residual[j];
            out[j]=activation?(float)Math.tanh(v):v;
        }
        return out;
    }
    private static float[] join(float[]... vectors){
        int n=0;for(float[] v:vectors)n+=v.length;float[] x=new float[n];int p=0;
        for(float[] v:vectors){System.arraycopy(v,0,x,p,v.length);p+=v.length;}return x;
    }
    // Softmax attention only over actual visible countries / legal candidates;
    // absent countries and padding never influence the result.
    private static float[] attend(float[] query,float[][] keys){
        float[] out=new float[64];if(keys.length==0)return out;
        double[] scores=new double[keys.length];double max=-Double.MAX_VALUE,denom=0;
        for(int i=0;i<keys.length;i++){
            float sum=0;for(int j=0;j<64;j++)sum+=query[j]*keys[i][j];
            scores[i]=sum/8.0;max=Math.max(max,scores[i]);
        }
        for(int i=0;i<keys.length;i++){scores[i]=Math.exp(scores[i]-max);denom+=scores[i];}
        for(int i=0;i<keys.length;i++){float f=(float)(scores[i]/denom);for(int j=0;j<64;j++)out[j]+=f*keys[i][j];}
        return out;
    }
    private static final class CountryCache{
        final float[] input,own,mean,max;final float[][] others;
        CountryCache(float[] input,float[] own,float[] mean,float[] max,float[][] others){this.input=input;this.own=own;this.mean=mean;this.max=max;this.others=others;}
    }
    private transient volatile CountryCache countryCache;
    private CountryCache countryState(float[] x){
        CountryCache cached=countryCache;
        if(cached!=null){
            boolean same=true;for(int i=LEGACY_INPUTS;i<INPUTS;i++)if(cached.input[i-LEGACY_INPUTS]!=x[i]){same=false;break;}
            if(same)return cached;
        }
        float[] own=new float[64],mean=new float[64],max=new float[64];Arrays.fill(max,-Float.MAX_VALUE);
        ArrayList<float[]> other=new ArrayList<>();
        for(int i=0;i<COUNTRY_SLOTS;i++){
            int off=LEGACY_INPUTS+i*COUNTRY_FEATURES;if(x[off]<=0)continue;
            float[] a=deepLinear(0,Arrays.copyOfRange(x,off,off+COUNTRY_FEATURES),true,null);
            float[] b=deepLinear(1,a,true,a);
            if(i==0){own=b;continue;}
            other.add(b);for(int j=0;j<64;j++){mean[j]+=b[j];max[j]=Math.max(max[j],b[j]);}
        }
        if(other.isEmpty())Arrays.fill(max,0);else for(int j=0;j<64;j++)mean[j]/=other.size();
        CountryCache c=new CountryCache(Arrays.copyOfRange(x,LEGACY_INPUTS,INPUTS),own,mean,max,other.toArray(new float[0][]));countryCache=c;return c;
    }
    private float[] deepContext(float[] x){
        if(x.length!=INPUTS)throw new IllegalArgumentException("Invalid observation");
        float[] local=Arrays.copyOf(x,LEGACY_INPUTS);CountryCache c=countryState(x);
        float[] q=deepLinear(2,join(local,c.own),true,null);
        float[] a=deepLinear(3,join(local,c.own,c.mean,c.max,attend(q,c.others)),true,null);
        float[] b=deepLinear(4,a,true,a);return deepLinear(5,b,true,null);
    }
    private static void normalize(Output o,float[] logits,int mask,double temperature){
        double max=-Double.MAX_VALUE,scale=1/Math.max(.15,temperature);
        for(int a=0;a<logits.length;a++)if((mask&(1<<a))!=0){o.probabilities[a]=(float)(logits[a]*scale);max=Math.max(max,o.probabilities[a]);}
        double sum=0;for(int a=0;a<logits.length;a++)if((mask&(1<<a))!=0){o.probabilities[a]=(float)Math.exp(o.probabilities[a]-max);sum+=o.probabilities[a];}
        if(!(sum>0)||!Double.isFinite(sum))throw new IllegalStateException("Nonfinite AYN5 policy");
        for(int a=0;a<logits.length;a++)o.probabilities[a]/=(float)sum;
    }
    private Output deepForward(float[] x,int mask,float[][] candidates,double temperature){
        float[] h=deepContext(x);Output o=new Output();
        o.value=deepLinear(9,deepLinear(8,h,true,null),false,null)[0];
        if(candidates==null){
            normalize(o,deepLinear(7,deepLinear(6,h,true,null),false,null),mask,temperature);return o;
        }
        float[] context=deepLinear(12,h,true,null),logits=new float[candidates.length];
        float[][] tokens=new float[candidates.length][];
        for(int i=0;i<tokens.length;i++){
            if(candidates[i].length!=CANDIDATE_FEATURES)throw new IllegalArgumentException("Invalid candidate observation");
            float[] a=deepLinear(10,candidates[i],true,null);tokens[i]=deepLinear(11,a,true,a);
        }
        for(int i=0;i<tokens.length;i++){
            float[] z=deepLinear(13,join(tokens[i],attend(tokens[i],tokens),context),true,null);
            logits[i]=deepLinear(14,z,false,null)[0];
        }
        normalize(o,logits,mask,temperature);return o;
    }
    private final float[] weights;
    public NeuralPolicy(long seed){
        deep=null;weights=new float[N]; Random rnd=new Random(seed);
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
    private NeuralPolicy(float[] w){this(w,null);}
    private NeuralPolicy(float[] w,DeepLayout d){weights=w;deep=d;}
    public NeuralPolicy copy(){requireLocalWeights();return new NeuralPolicy(weights.clone(),deep);}
    public double distance(NeuralPolicy other){
        requireLocalWeights();other.requireLocalWeights();
        if(weights.length!=other.weights.length||width()!=other.width())throw new IllegalArgumentException("Incompatible checkpoint distance");
        double sum=0;for(int i=0;i<weights.length;i++){double d=weights[i]-other.weights[i];sum+=d*d;}return Math.sqrt(sum);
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
        if(inference!=null)return inference.evaluate(x,mask,null,temperature);
        requireLocalWeights();
        if(deep!=null)return deepForward(x,mask,null,temperature);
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
        if(inference!=null)return inference.evaluate(x,pointerMask(candidates.length),candidates,temperature);
        requireLocalWeights();
        if(deep!=null)return deepForward(x,pointerMask(candidates.length),candidates,temperature);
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
        requireLocalWeights();
        DataOutputStream d=new DataOutputStream(new BufferedOutputStream(dest));
        d.writeInt(deep==null?MAGIC:DEEP_MAGIC);d.writeInt(INPUTS);d.writeInt(width());d.writeInt(ACTIONS);
        java.util.zip.CRC32 crc=new java.util.zip.CRC32();
        byte[] block=new byte[65536];
        for(int i=0;i<weights.length;){
            int n=Math.min(block.length/4,weights.length-i);
            for(int j=0;j<n;j++){
                int pos=j*4,bits=Float.floatToIntBits(weights[i+j]);
                block[pos]=(byte)(bits>>>24);block[pos+1]=(byte)(bits>>>16);
                block[pos+2]=(byte)(bits>>>8);block[pos+3]=(byte)bits;
            }
            d.write(block,0,n*4);crc.update(block,0,n*4);i+=n;
        }
        d.writeLong(crc.getValue());d.flush();
    }
    public static NeuralPolicy read(InputStream src) throws IOException{return readValidated(src,null);}
    /** Parse and validate the identical checkpoint bytes without allocating a
     * second array of weights. The caller must bind the validated SHA to backend.
     * This is only used by desktop external-inference workers, not mobile. */
    public static NeuralPolicy readRemote(InputStream src,Inference backend)throws IOException{
        if(backend==null)throw new IllegalArgumentException("Remote actor requires inference backend");
        return readValidated(src,backend);
    }
    private static NeuralPolicy readValidated(InputStream src,Inference backend)throws IOException{
        DataInputStream d=new DataInputStream(new BufferedInputStream(src));
        int magic=d.readInt(),inputs=d.readInt(),hidden=d.readInt(),actions=d.readInt();
        boolean legacy=magic==LEGACY_MAGIC&&inputs==LEGACY_INPUTS,previous=magic==PREVIOUS_MAGIC&&inputs==INPUTS;
        boolean modern=magic==DEEP_MAGIC&&inputs==INPUTS;
        if(actions!=ACTIONS||(!modern&&((!legacy&&!previous&&(magic!=MAGIC||inputs!=INPUTS))||hidden!=HIDDEN)))throw new IOException("Wrong model format");
        DeepLayout layout=null;
        if(modern){try{layout=new DeepLayout(hidden);}catch(IllegalArgumentException ex){throw new IOException("Wrong AYN5 width",ex);}}
        int count=modern?layout.count:legacy?LEGACY_N:previous?BASE_N:N;
        float[] w=backend==null?new float[count]:null;
        java.util.zip.CRC32 crc=new java.util.zip.CRC32();
        // Validate every payload byte, including legacy checkpoints. Block
        // reads also avoid millions of DataInputStream.readInt() calls.
        byte[] block=new byte[65536];
        for(int i=0;i<count;){
            int n=Math.min(block.length/4,count-i);
            d.readFully(block,0,n*4);crc.update(block,0,n*4);
            for(int j=0;j<n;j++){
                int pos=4*j,bits=((block[pos]&255)<<24)|((block[pos+1]&255)<<16)|((block[pos+2]&255)<<8)|(block[pos+3]&255);
                float value=Float.intBitsToFloat(bits);
                if(Float.isNaN(value)||Float.isInfinite(value))throw new IOException("Nonfinite weight");
                if(w!=null)w[i+j]=value;
            }
            i+=n;
        }
        if(d.readLong()!=crc.getValue()||d.read()!=-1)throw new IOException("Model checksum mismatch");
        if(backend!=null){NeuralPolicy remote=new NeuralPolicy(null,layout);remote.attachInference(backend);return remote;}
        if(modern)return new NeuralPolicy(w,layout);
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
        public float[] x; public final int mask,action;
        public float[][] candidates;
        public long rolloutOffset=-1; public boolean rolloutSpatial;
        public void releaseObservation(long offset){rolloutOffset=offset;rolloutSpatial=candidates!=null;x=null;candidates=null;}
        public int turn,group,teacherAction=-1;
        public final float oldProbability,value; public float reward,advantage,target;
        public Step(float[] x,int mask,int action,Output p){this(x,mask,action,p,null);}
        public Step(float[] x,int mask,int action,Output p,float[][] candidates){this(x,mask,action,p,candidates,true);}
        // Only Session's synchronous streaming recorder may borrow the
        // observation arrays. All in-memory training steps remain defensive.
        Step(float[] x,int mask,int action,Output p,float[][] candidates,boolean copyObservation){
            if((mask&(1<<action))==0)throw new IllegalArgumentException("Illegal action");
            this.x=copyObservation?x.clone():x;this.mask=mask;this.action=action;oldProbability=p.probabilities[action];value=p.value;
            if(candidates==null||!copyObservation)this.candidates=candidates;
            else{this.candidates=new float[candidates.length][];for(int i=0;i<candidates.length;i++)this.candidates[i]=candidates[i].clone();}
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
        public Trainer(NeuralPolicy model,long seed){model.requireLocalWeights();p=model;rng=new Random(seed);}
        public void train(List<Step> batch,boolean teacher,int epochs){
            if(p.isDeep())throw new IllegalStateException("AYN5 training requires PyTorch");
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
