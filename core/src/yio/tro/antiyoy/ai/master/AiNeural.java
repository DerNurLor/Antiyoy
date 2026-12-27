package yio.tro.antiyoy.ai.master;

import java.util.Random;
import yio.tro.antiyoy.ai.Difficulty;
import yio.tro.antiyoy.ai.neural.*;
import yio.tro.antiyoy.gameplay.*;
import yio.tro.antiyoy.gameplay.diplomacy.*;
import yio.tro.antiyoy.gameplay.rules.*;

/** Learned macro policy; original tactical executors and rules remain the legal action layer.
 * Purchases, tactical operations, fiscal regime and borrowing are chosen by the trained actor.
 */
public final class AiNeural extends AiStrategic {
    private final Random rng;
    private final NationObservation intelligence=new NationObservation();
    private float[] nationFeatures;
    private int ownTurns, selected;
    private int nationalLands,nationalProvinces, nationalFarms, nationalArmy, nationalTowers;
    private long nationalCash,nationalProfit;
    private int enemyCount,friendCount,enemyLand;
    public long neuralDecisions,neuralPurchases,neuralOperations,neuralFiscal,neuralBank;
    public AiNeural(GameController gc,int f){
        super(gc,f,Difficulty.NEURAL);rng=new Random(((long)GameRules.aiSeed<<32)^f*0x9E3779B97F4A7C15L);
    }
    public float[] latestNationFeatures(){return nationFeatures==null?null:nationFeatures.clone();}
    private boolean teacher(){return NeuralRuntime.session!=null&&NeuralRuntime.session.teacher(fraction);}
    @Override boolean useLookahead(){return teacher();}
    @Override public void perform(){
        if(fraction==GameRules.NEUTRAL_FRACTION)return;
        refreshNational();
        NeuralRuntime.Session session=NeuralRuntime.session;
        TrainingReward.State before=session!=null&&session.learning(fraction)?measure(gameController,fraction):null;
        if(before!=null)session.observe(fraction,session.reward.potential(before));
        nationFeatures=intelligence.collect(gameController,fraction);
        ownTurns++;selected=0;
        super.perform();
    }
    private void refreshNational(){
        nationalLands=nationalProvinces=nationalFarms=nationalArmy=nationalTowers=enemyCount=friendCount=enemyLand=0;
        nationalCash=nationalProfit=0;
        for(Province p:fieldManager.provinces){
            if(p.getFraction()!=fraction)continue;
            nationalLands+=p.hexList.size();nationalProvinces++;nationalCash+=p.money;nationalProfit+=p.getProfit();
            for(Hex h:p.hexList){
                if(h.containsUnit())nationalArmy+=h.unit.strength;
                if(h.objectInside==Obj.FARM)nationalFarms++;
                if(h.objectInside==Obj.TOWER||h.objectInside==Obj.STRONG_TOWER)nationalTowers++;
            }
        }
        if(GameRules.diplomacyEnabled){
            DiplomaticEntity me=fieldManager.diplomacyManager.getEntity(fraction);
            if(me!=null)for(DiplomaticEntity e:fieldManager.diplomacyManager.entities){
                if(!e.alive||e==me)continue;int r=me.getRelation(e);
                if(r==DiplomaticRelation.ENEMY)enemyCount++;if(r==DiplomaticRelation.FRIEND)friendCount++;
            }
        }
        // Public territory / border information rather than enemy treasury.
        for(int i=0;i<forecast.lands.length;i++)if(i!=fraction)enemyLand=Math.max(enemyLand,forecast.lands[i]);
    }
    private static float norm(double v,double scale){return (float)Math.max(-1,Math.min(1,v/Math.max(1,scale)));}
    private static float log(double v,double scale){return (float)Math.max(-1,Math.min(1,Math.signum(v)*Math.log1p(Math.abs(v))/scale));}
    private float[] observation(int phase,Province p,long[] projected){
        float[] x=new float[NeuralPolicy.INPUTS];x[phase]=1;
        int n=Math.max(1,p==null?nationalLands:p.hexList.size()), total=Math.max(1,fieldManager.activeHexes.size());
        int pa=0,pt=0,pf=0,ready=0,readyStrength=0,units=0,maxUnit=0,near=0,owned=0,empty=0;
        double pressure=0,gap=0;
        if(p!=null)for(Hex h:p.hexList){
            if(h.isEmpty())empty++;
            if(h.containsUnit()){
                units++;pa+=h.unit.strength;maxUnit=Math.max(maxUnit,h.unit.strength);
                if(h.unit.isReadyToMove()){ready++;readyStrength+=h.unit.strength;}
            }
            if(h.objectInside==Obj.FARM)pf++;
            if(h.objectInside==Obj.TOWER)pt+=2;
            if(h.objectInside==Obj.STRONG_TOWER)pt+=3;
            if(h.aiData.firstLine)near++;
            double r=forecast.risk(h);pressure+=r;gap+=Math.max(0,r-h.getDefenseNumber());
            if(h.aiData.firstLine&&r>.05)owned++;
        }else{pa=nationalArmy;pt=nationalTowers*2;pf=nationalFarms;}
        long cash=p==null?nationalCash:p.money,net=p==null?nationalProfit:p.getProfit();
        x[4]=log(n,9);x[5]=log((double)cash/n,4);x[6]=norm((double)net/n,4);
        x[7]=norm(p==null?(double)nationalProfit/n:(double)p.getIncome()/n,5);
        x[8]=norm(pf,n);x[9]=norm(pt,2*n);x[10]=norm(pa,n*2);x[11]=norm(ready,n);
        x[12]=p==null?0:norm(adjacentNeutralLandsQuantity,n);
        x[13]=norm(near,n);x[14]=norm(pressure,4*n);x[15]=norm(gap,3*n);
        x[16]=p==null?0:norm(maxThreat,6);
        x[17]=p==null?0:norm(p.getCurrentFarmPrice(),Math.max(12,cash+1));
        x[18]=p==null?0:norm(towerScore,10);x[19]=p==null?0:norm(fortScore,12);
        x[20]=norm(nationalLands,total);x[21]=norm(nationalLands-enemyLand,Math.max(5,nationalLands+enemyLand));
        x[22]=log(nationalCash,10);x[23]=norm(nationalProfit,Math.max(10,nationalLands*3));
        x[24]=norm(GameRules.countryLedger.debt(fraction),Math.max(20,4*nationalLands));
        x[25]=norm(GameRules.countryLedger.food(fraction),Math.max(5,2*nationalLands));
        x[26]=norm(GameRules.countryLedger.materials(fraction),Math.max(5,2*nationalLands));
        x[27]=norm(enemyCount,5);x[28]=norm(friendCount,5);
        x[29]=GameRules.usesNationalEconomy()?1:0;x[30]=GameRules.fogOfWarEnabled?1:0;
        if(projected!=null)for(int i=0;i<3;i++)x[31+i]=norm(projected[i],Math.max(5,nationalLands*3));
        x[34]=log(ownTurns,6);x[35]=(float)(personality.aggression-1);x[36]=(float)(personality.defense-1);
        x[37]=(float)(personality.economy-1);x[38]=(float)(personality.expansion-1);x[39]=(float)(personality.caution-1);
        x[40]=(float)(personality.diplomacy-1);x[41]=(float)(personality.opportunism-1);
        x[42]=norm(units,n);x[43]=norm(maxUnit,4);x[44]=norm(readyStrength,n*2);
        x[45]=norm(owned,n);x[46]=norm(nationalProvinces,10);x[47]=norm(selected,24);
        // Candidate features approximate tactical opportunity and resource cost; the model
        // (not the expert scores) decides the action, trained on observed outcomes.
        if(phase==0)for(int i=0;i<7;i++)x[48+i]=log(candidateEstimates[i],3.5);
        if(phase==1)for(int i=0;i<4;i++)x[55+i]=actions[i].valid?log(actions[i].thirst,3.5):-1;
        x[59]=norm((double)cash/n,10);x[60]=norm(FiscalPolicy.get(GameRules.fiscalPolicyCode,fraction),2);
        x[61]=norm(army,Math.max(1,n*2));x[62]=norm(empty,n);x[63]=norm(GameRules.countryLedger.interest(fraction),Math.max(1,n));
        if(nationFeatures!=null)System.arraycopy(nationFeatures,0,x,NeuralPolicy.LEGACY_INPUTS,nationFeatures.length);
        return x;
    }
    private int choose(int phase,Province p,int mask,int target,long[] projected){
        float[] obs=observation(phase,p,projected);
        selected++;neuralDecisions++;
        NeuralRuntime.Session s=NeuralRuntime.session;
        if(s!=null)return s.decide(fraction,obs,mask,target);
        NeuralPolicy model=NeuralRuntime.packaged();
        if(model==null)return target>=0&&(mask&(1<<target))!=0?target:Integer.numberOfTrailingZeros(mask);
        return NeuralPolicy.greedy(model.forward(obs,mask,.7),mask);
    }
    @Override PossibleSpending getBestPossibleSpending(){
        int mask=1, target=0;
        PossibleSpending baseline=super.getBestPossibleSpending();
        for(PossibleSpending s:possibleSpendings){
            if(!s.valid)continue;
            if(s.psType.ordinal()<4){
                if(!currentProvince.canBuildUnit(s.psType.ordinal()+1))continue;
                if(unitSite==null&&!currentProvince.containsTrees()&&adjacentNeutralLandsQuantity==0)continue;
            }
            mask|=1<<(NeuralPolicy.BUY_FIRST+s.psType.ordinal());
        }
        if(baseline!=null&&baseline.thirst>=1&&(mask&(1<<(baseline.psType.ordinal()+1)))!=0)target=baseline.psType.ordinal()+1;
        if(NeuralRuntime.session!=null){
            TrainingReward r=NeuralRuntime.session.reward;
            double best=1;
            for(PossibleSpending s:possibleSpendings){
                int a=1+s.psType.ordinal();if((mask&(1<<a))==0)continue;
                double v=s.thirst;
                if(s.psType==PsType.farm){
                    double needed=Math.max(0,currentProvince.hexList.size()*r.farmTarget-farms);
                    v=(v+Math.min(3,needed)*.8)*(.65+.45*r.farms);
                }else if(s.psType==PsType.tower1||s.psType==PsType.tower2)v*=.65+.45*r.defense;
                else v*=.85+.22*r.military;
                if(v>best){best=v;target=a;}
            }
        }
        int choice=choose(0,currentProvince,mask,target,null);
        if(choice==0)return null;
        neuralPurchases++;
        PossibleSpending s=possibleSpendings[choice-1];s.thirst=Math.max(1,s.thirst);return s;
    }
    @Override MasterAction getBestAction(){
        int mask=1<<NeuralPolicy.MOVE_HOLD, target=NeuralPolicy.MOVE_HOLD;
        MasterAction baseline=super.getBestAction();
        for(MasterAction a:actions){
            // Tactical feasibility from the actual attack/defense manager; no score influences model logits.
            if(a.valid&&a.thirst>.001)mask|=1<<(NeuralPolicy.MOVE_FIRST+a.maType.ordinal());
        }
        if(baseline!=null&&baseline.thirst>=1&&(mask&(1<<(NeuralPolicy.MOVE_FIRST+baseline.maType.ordinal())))!=0)target=NeuralPolicy.MOVE_FIRST+baseline.maType.ordinal();
        if(NeuralRuntime.session!=null){
            TrainingReward r=NeuralRuntime.session.reward;double best=1;
            for(MasterAction a:actions){
                int id=NeuralPolicy.MOVE_FIRST+a.maType.ordinal();if((mask&(1<<id))==0)continue;
                double v=a.thirst;
                switch(a.maType){
                    case attack:v*=.65+.35*r.combat;break;
                    case defend:v*=.65+.35*r.defense;break;
                    case peacefully_expand:v*=.55+.18*r.territory;break;
                    case cut_tree:v*=.7+.25*r.economy;break;
                }
                if(v>best){best=v;target=id;}
            }
        }
        int choice=choose(1,currentProvince,mask,target,null);
        if(choice==NeuralPolicy.MOVE_HOLD)return null;
        neuralOperations++;MasterAction a=actions[choice-NeuralPolicy.MOVE_FIRST];a.thirst=Math.max(1,a.thirst);return a;
    }
    @Override void chooseFiscalPolicy(){
        if(nationalLands<=0)return;
        long[] projected=new long[3];
        for(Province p:fieldManager.provinces){
            if(p.getFraction()!=fraction)continue;
            ResourceEconomy.Budget budget=p.getRawResourceBudget(FiscalPolicy.BALANCED,true);
            for(int i=0;i<3;i++){
                ResourceEconomy.Budget b=budget.withFiscalPolicy(p.hexList.size(),i);
                if(GameRules.usesNationalEconomy())b=b.withMarket(p.getStockSettlement(b,i).market);
                projected[i]+=b.net();
            }
        }
        int target=FiscalPolicy.get(GameRules.fiscalPolicyCode,fraction);
        for(int i=0;i<3;i++)if(projected[i]>projected[target])target=i;
        if(teacher()){
            super.chooseFiscalPolicy();
            target=FiscalPolicy.get(GameRules.fiscalPolicyCode,fraction);
        }
        int action=choose(2,null,(7<<NeuralPolicy.TAX_FIRST),NeuralPolicy.TAX_FIRST+target,projected);
        neuralFiscal++;if(!teacher())gameController.changeFiscalPolicy(fraction,action-NeuralPolicy.TAX_FIRST,false);
    }
    @Override void manageBankLoan(){
        if(nationalLands<=0)return;
        Province biggest=null,richest=null;
        for(Province p:fieldManager.provinces)if(p.getFraction()==fraction){
            if(biggest==null||p.hexList.size()>biggest.hexList.size())biggest=p;
            if(richest==null||p.money>richest.money)richest=p;
        }
        CountryLedger l=GameRules.countryLedger;int debt=l.debt(fraction),chunk=l.chunk(nationalLands);
        int mask=1<<NeuralPolicy.BANK_FIRST,target=NeuralPolicy.BANK_FIRST;
        // Real credit limit, and reserve enough for next turn; no virtual or free resources.
        if(biggest!=null&&l.creditRoom(fraction,nationalLands)>0&&nationalProfit>=Math.max(2,chunk/12))mask|=1<<(NeuralPolicy.BANK_FIRST+1);
        if(debt>0&&richest!=null&&richest.money>=Math.min(chunk,debt))mask|=1<<(NeuralPolicy.BANK_FIRST+2);
        if(debt>0&&richest!=null&&richest.money>=chunk*2&&nationalProfit>0)target=NeuralPolicy.BANK_FIRST+2;
        else if(debt==0&&biggest!=null&&biggest.money<10&&nationalProfit>=Math.max(4,chunk/10)&&biggest.hexList.size()>=5)target=NeuralPolicy.BANK_FIRST+1;
        if((mask&(1<<target))==0)target=NeuralPolicy.BANK_FIRST;
        int choice=choose(3,null,mask,target,null);neuralBank++;
        if(choice==NeuralPolicy.BANK_FIRST+1)gameController.changeBankLoan(biggest,true,false);
        if(choice==NeuralPolicy.BANK_FIRST+2)gameController.changeBankLoan(richest,false,false);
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
