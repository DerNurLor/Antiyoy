import java.io.*;
import java.util.*;
import yio.tro.antiyoy.ai.neural.NeuralPolicy;
import yio.tro.antiyoy.ai.neural.TerritoryGraph;

/** Pure Java both-head oracle; same executable also loads PyTorch-exported weights. */
public class DeepPolicyTest {
    static void check(boolean ok){if(!ok)throw new AssertionError();}
    static float[] observation(){
        float[] x=new float[896];for(int i=0;i<64;i++)x[i]=(i%17-8)/9f;
        for(int country:new int[]{0,1,3,7}){
            int off=64+country*52;x[off]=1;
            for(int i=1;i<52;i++)x[off+i]=(country*3+i%13-6)/17f;
        }
        // Padding can contain arbitrary values; present=0 masks it.
        x[64+2*52+5]=.75f;return x;
    }
    static float[][] candidates(){
        float[][] c=new float[3][60];
        for(int a=0;a<3;a++)for(int j=0;j<60;j++)c[a][j]=(a*7+j%11-6)/13f;
        return c;
    }
    public static void main(String[] args)throws Exception{
        if(args[0].equals("convert")){
            NeuralPolicy p;try(InputStream input=new FileInputStream(args[1])){p=NeuralPolicy.read(input);}
            try(OutputStream output=new FileOutputStream(args[2])){p.write(output);}return;
        }
        int width=Integer.parseInt(args[0]);NeuralPolicy p;
        if(args.length>2){try(InputStream s=new FileInputStream(args[2])){p=NeuralPolicy.read(s);}}
        else p=NeuralPolicy.randomDeep(81278123,width);
        check(p.format().equals("AYN5")&&p.width()==width&&NeuralPolicy.supportsSize(24L+4L*p.parameterCount()));
        try(OutputStream s=new FileOutputStream(args[1])){p.write(s);}
        try(InputStream s=new FileInputStream(args[1])){check(NeuralPolicy.read(s).distance(p)==0);}
        float[] x=observation();float[][] c=candidates();
        NeuralPolicy.Output o=p.forward(x,37,1),q=p.forwardSpatial(x,c,1);
        check(o.probabilities[1]==0&&q.probabilities[3]==0);
        // Permute opponents (including empty slots), not the observer.
        float[] swap=x.clone();System.arraycopy(x,64+52,swap,64+7*52,52);System.arraycopy(x,64+7*52,swap,64+52,52);
        NeuralPolicy.Output perm=p.forward(swap,37,1);
        for(int i=0;i<19;i++)check(Math.abs(perm.probabilities[i]-o.probabilities[i])<2e-6);
        NeuralPolicy.Output ptr=p.forwardSpatial(x,new float[][]{c[2],c[0],c[1]},1);
        check(Math.abs(ptr.probabilities[0]-q.probabilities[2])<2e-6);
        // No visible opponents is a valid observation.
        float[] alone=x.clone();Arrays.fill(alone,116,896,0);check(Float.isFinite(p.forward(alone,37,1).value));
        TerritoryGraph.Result g=TerritoryGraph.analyze(new int[][]{{1},{0,2,3},{1},{1,4},{3}},new boolean[]{true,false,false,false,false});
        check(g.components==1&&g.largest==5&&g.cut[1]&&g.cut[3]&&!g.cut[0]&&!g.cut[4]&&g.distance[4]==3);
        System.out.printf(Locale.ROOT,"%.9f %.9f %.9f %.9f %.9f %.9f %.9f %.9f%n",
            o.value,o.probabilities[0],o.probabilities[2],o.probabilities[5],q.value,q.probabilities[0],q.probabilities[1],q.probabilities[2]);
    }
}
