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
        System.out.println("Neural policy: legal masks, sampled PPO update, parameter change, serialization/integrity PASS");
    }
}
