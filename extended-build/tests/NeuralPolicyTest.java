import yio.tro.antiyoy.ai.neural.NeuralPolicy;
import java.io.*;
import java.util.*;
public class NeuralPolicyTest{
    static void check(boolean b){if(!b)throw new AssertionError();}
    public static void main(String[] args)throws Exception{
        NeuralPolicy n=new NeuralPolicy(10),old=n.copy();
        float[] x=new float[NeuralPolicy.INPUTS];x[0]=1;x[10]=.9f;
        int mask=(1<<0)|(1<<5);
        NeuralPolicy.Output o=n.forward(x,mask,1);
        check(Math.abs(o.probabilities[0]+o.probabilities[5]-1)<1e-5);
        for(int i=0;i<NeuralPolicy.ACTIONS;i++)if(i!=0&&i!=5)check(o.probabilities[i]==0);
        Random r=new Random(1);ArrayList<NeuralPolicy.Step> batch=new ArrayList<>();
        for(int i=0;i<600;i++){
            int action=NeuralPolicy.sample(o,mask,r);check(action==0||action==5);
            NeuralPolicy.Step s=new NeuralPolicy.Step(x,mask,action,o);
            s.advantage=action==5?1:-1;s.target=s.advantage;batch.add(s);
        }
        NeuralPolicy.Trainer tr=new NeuralPolicy.Trainer(n,3);
        float before=o.probabilities[5];tr.train(batch,false,8);
        check(n.distance(old)>.001);check(n.forward(x,mask,1).probabilities[5]>before);
        ByteArrayOutputStream stream=new ByteArrayOutputStream();n.write(stream);
        byte[] bytes=stream.toByteArray();check(n.distance(NeuralPolicy.read(new ByteArrayInputStream(bytes)))==0);
        bytes[30]^=1;boolean rejected=false;try{NeuralPolicy.read(new ByteArrayInputStream(bytes));}catch(IOException e){rejected=true;}check(rejected);
        // AYN2 bytes: deterministic legacy coefficients, manually evaluated then migrated.
        float[] legacy=new float[5460];legacy[0]=.5f;legacy[4096]=.15f;legacy[4160+5*64]=.7f;legacy[5440+5]=.12f;
        ByteArrayOutputStream oldBytes=new ByteArrayOutputStream();DataOutputStream d=new DataOutputStream(oldBytes);
        d.writeInt(0x41594e32);d.writeInt(64);d.writeInt(64);d.writeInt(19);java.util.zip.CRC32 crc=new java.util.zip.CRC32();
        for(float w:legacy){int bits=Float.floatToIntBits(w);d.writeInt(bits);crc.update(bits>>>24);crc.update(bits>>>16);crc.update(bits>>>8);crc.update(bits);}d.writeLong(crc.getValue());d.flush();
        NeuralPolicy migrated=NeuralPolicy.read(new ByteArrayInputStream(oldBytes.toByteArray()));
        float[] left=new float[NeuralPolicy.INPUTS],right=new float[NeuralPolicy.INPUTS];left[0]=right[0]=1;left[64+5]=-1;right[64+5]=1;
        double expected=1/(1+Math.exp(-(.12+.7*Math.tanh(.65))));
        check(Math.abs(migrated.forward(left,mask,1).probabilities[5]-expected)<1e-6);
        check(migrated.forward(left,mask,1).probabilities[5]==migrated.forward(right,mask,1).probabilities[5]);
        List<NeuralPolicy.Step> intelBatch=new ArrayList<>();
        for(int i=0;i<1000;i++){
            boolean positive=i%2==0;float[] input=positive?right:left;
            NeuralPolicy.Output output=migrated.forward(input,mask,1);
            int action=NeuralPolicy.sample(output,mask,r);NeuralPolicy.Step step=new NeuralPolicy.Step(input,mask,action,output);
            step.advantage=(positive==(action==5))?1:-1;step.target=step.advantage;intelBatch.add(step);
        }
        new NeuralPolicy.Trainer(migrated,20).train(intelBatch,false,12);
        check(migrated.forward(right,mask,1).probabilities[5]>migrated.forward(left,mask,1).probabilities[5]+.002);
        ByteArrayOutputStream upgraded=new ByteArrayOutputStream();migrated.write(upgraded);
        check(upgraded.size()==NeuralPolicy.MODEL_BYTES&&upgraded.toByteArray()[3]=='4');
        check(migrated.distance(NeuralPolicy.read(new ByteArrayInputStream(upgraded.toByteArray())))==0);
        System.out.println("AYN2 warm migration, new intelligence inputs learn, AYN4 round-trip PASS");
        float[][] options=new float[3][NeuralPolicy.CANDIDATE_FEATURES];
        options[0][27]=-.8f;options[1][27]=.8f;options[2][27]=0;
        NeuralPolicy pointer=new NeuralPolicy(8731);int pm=NeuralPolicy.pointerMask(3);
        NeuralPolicy.Output original=pointer.forwardSpatial(x,options,1);
        NeuralPolicy.Output permuted=pointer.forwardSpatial(x,new float[][]{options[2],options[0],options[1]},1);
        check(Math.abs(original.probabilities[1]-permuted.probabilities[2])<1e-6);
        List<NeuralPolicy.Step> spatialBatch=new ArrayList<>();
        for(int i=0;i<1200;i++){
            int action=NeuralPolicy.sample(original,pm,r);
            NeuralPolicy.Step step=new NeuralPolicy.Step(x,pm,action,original,options);
            step.advantage=action==1?1:-1;step.target=step.advantage;spatialBatch.add(step);
        }
        new NeuralPolicy.Trainer(pointer,21).train(spatialBatch,false,12);
        check(pointer.forwardSpatial(x,options,1).probabilities[1]>original.probabilities[1]+.02);
        System.out.println("Learned spatial pointer, score permutation, PPO target choice PASS");
        System.out.println("Neural policy: legal masks, sampled PPO update, parameter change, serialization/integrity PASS");
    }
}
