import java.io.*;
import java.util.Arrays;
import java.util.zip.CRC32;
import java.nio.file.*;
import java.nio.ByteBuffer;
import yio.tro.antiyoy.ai.neural.NeuralPolicy;

/** Runs with a heap smaller than the Ultra checkpoint itself. */
public class RemotePolicyTest {
    static void check(boolean ok){if(!ok)throw new AssertionError();}
    interface Checked {void call() throws Exception;}
    static void rejects(Checked task)throws Exception{
        try{task.call();}catch(IOException|IllegalStateException|IllegalArgumentException ex){return;}
        throw new AssertionError("Invalid remote operation accepted");
    }
    public static void main(String[] args)throws Exception{
        int width=Integer.parseInt(args[1]);
        float[] x=new float[NeuralPolicy.INPUTS];float[][] c=new float[2][NeuralPolicy.CANDIDATE_FEATURES];
        int[] calls={0};
        NeuralPolicy.Inference server=(obs,mask,targets,temp)->{
            check(obs==x&&temp==.7&&((targets==null&&mask==5)||(targets==c&&mask==3)));
            calls[0]++;NeuralPolicy.Output o=new NeuralPolicy.Output();
            o.probabilities[0]=.25f;o.probabilities[targets==null?2:1]=.75f;o.value=.125f;return o;
        };
        NeuralPolicy p;
        try(InputStream in=Files.newInputStream(Path.of(args[0]))){p=NeuralPolicy.readRemote(in,server);}
        check(!p.hasLocalWeights()&&p.width()==width&&p.isDeep()==(width!=64));
        check(p.parameterCount()>0);
        check(p.forward(x,5,.7).probabilities[2]==.75f);
        check(p.forwardSpatial(x,c,.7).value==.125f&&calls[0]==2);
        rejects(()->p.attachInference(null));rejects(()->p.copy());
        rejects(()->p.write(new ByteArrayOutputStream()));rejects(()->p.distance(p));
        rejects(()->new NeuralPolicy.Trainer(p,42));
        if(width==64){
            byte[] data=Files.readAllBytes(Path.of(args[0]));
            byte[] corrupt=data.clone();corrupt[16]^=1;
            rejects(()->NeuralPolicy.readRemote(new ByteArrayInputStream(corrupt),server));
            byte[] nonfinite=data.clone();
            ByteBuffer.wrap(nonfinite).putInt(16,0x7f800000);
            CRC32 crc=new CRC32();crc.update(nonfinite,16,nonfinite.length-24);
            ByteBuffer.wrap(nonfinite).putLong(nonfinite.length-8,crc.getValue());
            rejects(()->NeuralPolicy.readRemote(new ByteArrayInputStream(nonfinite),server));
            rejects(()->NeuralPolicy.readRemote(new ByteArrayInputStream(Arrays.copyOf(data,data.length-1)),server));
            rejects(()->NeuralPolicy.readRemote(new ByteArrayInputStream(Arrays.copyOf(data,data.length+1)),server));
            rejects(()->NeuralPolicy.readRemote(new ByteArrayInputStream(data),null));
        }
        System.out.println("REMOTE AYN"+(p.isDeep()?5:4)+" "+width+" validated without local payload, heap "+Runtime.getRuntime().maxMemory()+" PASS");
    }
}
