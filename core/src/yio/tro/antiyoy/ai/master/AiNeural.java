package yio.tro.antiyoy.ai.master;

import java.util.*;
import yio.tro.antiyoy.ai.Difficulty;
import yio.tro.antiyoy.ai.neural.*;
import yio.tro.antiyoy.gameplay.*;
import yio.tro.antiyoy.gameplay.rules.*;

/** Fully learned action and coordinate selection. Engine supplies only legal options and execution.
 * Strategic superclass is retained for existing game statistics and compatibility, never executed.
 */
public final class AiNeural extends AiStrategic {
    private final NationObservation intelligence=new NationObservation();
    private float[] nationFeatures;
    private int ownTurns, selected;
    public long neuralDecisions,neuralPurchases,neuralOperations,neuralFiscal,neuralBank;
    public long neuralSpatialDecisions,neuralExecuted,neuralInvalid,neuralEndedTurns,neuralSafetyStops;
    public String lastNeuralAction="";
    public AiNeural(GameController gc,int f){super(gc,f,Difficulty.NEURAL);}
    public float[] latestNationFeatures(){return nationFeatures==null?null:nationFeatures.clone();}
    private static float norm(double v,double scale){return NeuralLegalActions.norm(v,scale);}
    private static float log(double v,double scale){return NeuralLegalActions.log(v,scale);}
    private float[] observation(NeuralLegalActions.Options o){
        float[] x=new float[NeuralPolicy.INPUTS];x[0]=1;x[1]=o.ready>0?1:0;
        int n=Math.max(1,o.land), total=Math.max(1,fieldManager.activeHexes.size());
        x[4]=log(n,9);x[5]=log((double)o.cash/n,4);x[6]=norm((double)o.profit/n,4);x[7]=norm((double)o.income/n,5);
        x[8]=norm(o.farms,n);x[9]=norm(o.towers,n);x[10]=norm(o.army,2*n);x[11]=norm(o.ready,n);
        x[12]=norm(o.neutral,n);x[13]=norm(o.border,n);x[14]=norm(o.enemy,n);
        x[17]=o.provinces.isEmpty()?0:norm(o.provinces.get(0).farmPrice,Math.max(12,o.cash+1));
        x[20]=norm(o.land,total);x[22]=log(o.cash,10);x[23]=norm(o.profit,Math.max(10,n*3));
        x[24]=norm(GameRules.countryLedger.debt(fraction),Math.max(20,4*n));
        x[25]=norm(GameRules.countryLedger.food(fraction),Math.max(5,2*n));
        x[26]=norm(GameRules.countryLedger.materials(fraction),Math.max(5,2*n));
        x[29]=GameRules.usesNationalEconomy()?1:0;x[30]=GameRules.fogOfWarEnabled?1:0;
        x[34]=log(ownTurns,6);x[35]=(float)(personality.aggression-1);x[36]=(float)(personality.defense-1);
        x[37]=(float)(personality.economy-1);x[38]=(float)(personality.expansion-1);x[39]=(float)(personality.caution-1);
        x[40]=(float)(personality.diplomacy-1);x[41]=(float)(personality.opportunism-1);
        x[42]=norm(o.units,n);x[43]=norm(o.maxUnit,4);x[44]=norm(o.readyStrength,2*n);
        x[46]=norm(o.provinces.size(),10);x[47]=log(selected,8);
        for(int i=0;i<7;i++)x[48+i]=log(o.byType[i+1].size(),9);
        for(int i=0;i<4;i++)x[55+i]=log(o.byType[i+9].size(),9);
        x[59]=norm((double)o.cash/n,10);x[60]=norm(FiscalPolicy.get(GameRules.fiscalPolicyCode,fraction),2);
        x[61]=norm(o.army,2*n);x[62]=norm(o.empty,n);x[63]=norm(GameRules.countryLedger.interest(fraction),n);
        if(nationFeatures!=null)System.arraycopy(nationFeatures,0,x,NeuralPolicy.LEGACY_INPUTS,nationFeatures.length);
        return x;
    }
    private static int compareHex(Hex a,Hex b){
        if(a==b)return 0;if(a==null)return -1;if(b==null)return 1;
        int r=Integer.compare(a.index1,b.index1);return r==0?Integer.compare(a.index2,b.index2):r;
    }
    /** Each group is contiguous in coordinate order. The learned pointer picks a group,
     * then narrows it until a concrete action remains. Every legal candidate is reachable. */
    private NeuralLegalActions.Action target(ArrayList<NeuralLegalActions.Action> legal,float[] x,NeuralRuntime.Session session,NeuralPolicy model){
        if(legal.size()==1)return legal.get(0);
        legal.sort((a,b)->{int r=compareHex(a.source(),b.source());return r==0?compareHex(a.target,b.target):r;});
        float[][] features=new float[legal.size()][];
        for(int i=0;i<legal.size();i++)features[i]=legal.get(i).features(gameController,fraction);
        int start=0,end=legal.size();float[] obs=x.clone();obs[0]=0;obs[1]=1;
        while(end-start>1){
            int count=Math.min(NeuralPolicy.POINTER_WIDTH,end-start),length=end-start;
            float[][] group=new float[count][NeuralPolicy.CANDIDATE_FEATURES];
            for(int g=0;g<count;g++){
                int a=start+(int)((long)length*g/count),b=start+(int)((long)length*(g+1)/count);
                float minX=1,minY=1,maxX=-1,maxY=-1;
                for(int i=a;i<b;i++){
                    float[] v=features[i];for(int j=0;j<56;j++)group[g][j]+=v[j]/(b-a);
                    minX=Math.min(minX,v[27]);maxX=Math.max(maxX,v[27]);minY=Math.min(minY,v[28]);maxY=Math.max(maxY,v[28]);
                }
                group[g][56]=log(b-a-1,10);group[g][57]=maxX-minX;group[g][58]=maxY-minY;group[g][59]=b-a>1?1:0;
            }
            int choice=session==null?NeuralPolicy.greedy(model.forwardSpatial(obs,group,.7),NeuralPolicy.pointerMask(count)):session.decideSpatial(fraction,obs,group);
            neuralSpatialDecisions++;
            int a=start+(int)((long)length*choice/count),b=start+(int)((long)length*(choice+1)/count);
            start=a;end=b;
        }
        return legal.get(start);
    }
    @Override public void perform(){
        if(fraction==GameRules.NEUTRAL_FRACTION)return;
        NeuralRuntime.Session session=NeuralRuntime.session;NeuralPolicy model=session==null?NeuralRuntime.packaged():null;
        if(session==null&&model==null)return;
        if(session!=null&&session.learning(fraction))session.observe(fraction,session.reward.potential(measure(gameController,fraction)));
        ownTurns++;selected=0;nationFeatures=intelligence.collect(gameController,fraction);
        boolean fiscalUsed=false,loanUsed=false;
        NeuralLegalActions.Options o=NeuralLegalActions.enumerate(gameController,fraction,false,false);
        // Watchdog only: does not choose a replacement action or run strategic AI.
        int limit=(int)Math.min(4096,Math.max(64,4L*o.land+2*Math.max(0,o.cash)/10+32));
        while(selected<limit){
            float[] x=observation(o);
            if(session!=null)session.beginAction(fraction);
            int type=session==null?NeuralPolicy.greedy(model.forward(x,o.mask,.7),o.mask):session.decide(fraction,x,o.mask,-1);
            selected++;neuralDecisions++;
            if(type==NeuralLegalActions.END){neuralEndedTurns++;lastNeuralAction="end";if(session!=null)session.endDecisions++;return;}
            NeuralLegalActions.Action action=target(o.byType[type],x,session,model);
            lastNeuralAction=action.description();
            if(!NeuralLegalActions.execute(gameController,fraction,action)){
                neuralInvalid++;if(session!=null){session.invalidActions++;throw new AssertionError("Invalid learned action "+lastNeuralAction);}return;
            }
            neuralExecuted++;
            if(type>=1&&type<=4){recruitsBuilt++;neuralPurchases++;}
            else if(type==5){farmsBuilt++;neuralPurchases++;}
            else if(type==6){towersBuilt++;neuralPurchases++;}
            else if(type==7){fortsBuilt++;neuralPurchases++;}
            else if(type==8)neuralPurchases++;
            else if(type>=9&&type<=12)neuralOperations++;
            else if(type>=13&&type<=15){neuralFiscal++;fiscalUsed=true;}
            else if(type==17||type==18){neuralBank++;loanUsed=true;}
            if(session!=null)session.actionComplete(fraction);
            o=NeuralLegalActions.enumerate(gameController,fraction,fiscalUsed,loanUsed);
        }
        neuralSafetyStops++;if(session!=null)session.safetyStops++;
    }
    /** Actual state: useful frontier fortifications, finance, farmland and combat losses. */
    public static TrainingReward.State measure(GameController gc,int f){
        TrainingReward.State s=new TrainingReward.State(gc.fieldManager.activeHexes.size());
        for(Province p:gc.fieldManager.provinces)if(p.getFraction()==f){
            s.provinces++;s.cash+=p.money;int profit=p.getProfit();s.profit+=profit;
            if((long)p.money+profit<0)s.insolvent++;
        }
        if(GameRules.usesNationalEconomy())s.debt=GameRules.countryLedger.debt(f);
        for(Hex h:gc.fieldManager.activeHexes){
            if(h.fraction!=f){
                if(h.fraction!=GameRules.NEUTRAL_FRACTION&&h.fraction>=0){
                    s.enemyLand++;if(h.containsUnit())s.enemyArmy+=h.unit.strength;
                }
                continue;
            }
            s.land++;
            if(h.containsUnit())s.army+=h.unit.strength;
            if(h.objectInside==Obj.FARM)s.farms++;
            if(h.objectInside==Obj.TOWER||h.objectInside==Obj.STRONG_TOWER)s.towers++;
            boolean hostile=false;int threat=2,fort=fortStrength(h);
            for(int d=0;d<6;d++){
                Hex n=h.getAdjacentHex(d);if(n==null||!n.active)continue;
                if(n.fraction==f){fort=Math.max(fort,fortStrength(n));continue;}
                if(n.fraction==GameRules.NEUTRAL_FRACTION||n.fraction<0)continue;
                hostile=true;if(n.containsUnit())threat=Math.max(threat,Math.min(3,n.unit.strength));
            }
            if(hostile){
                s.borderWeight+=threat;
                s.fortifiedWeight+=Math.min(fort,threat);
                s.protectedWeight+=Math.min(h.getDefenseNumber(),threat);
            }
        }
        return s;
    }
    private static int fortStrength(Hex h){return h.objectInside==Obj.STRONG_TOWER?3:h.objectInside==Obj.TOWER?2:0;}
    public static double score(GameController gc,int f){
        return NeuralRuntime.session==null?TrainingReward.balanced().potential(measure(gc,f)):
            NeuralRuntime.session.reward.potential(measure(gc,f));
    }
}
