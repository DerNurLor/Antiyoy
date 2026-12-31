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
    private float[] nationFeatures,graphFeatures;
    private static final int[] GRAPH_FIELDS={2,3,15,16,18,19,21,27,28,31,32,33,45};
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
        if(graphFeatures!=null)for(int i=0;i<GRAPH_FIELDS.length;i++)x[GRAPH_FIELDS[i]]=graphFeatures[i];
        if(nationFeatures!=null)System.arraycopy(nationFeatures,0,x,NeuralPolicy.LEGACY_INPUTS,nationFeatures.length);
        return x;
    }
    /** Full own-territory graph, real connectivity and hostile frontier.
     * Computed once per national turn. Never reveals hidden remote enemies.
     * These fields are populated only for AYN5 so older weights see their original inputs.
     */
    private float[] graphObservation(){
        ArrayList<Hex> own=new ArrayList<>();IdentityHashMap<Hex,Integer> ids=new IdentityHashMap<>();
        for(Hex h:fieldManager.activeHexes)if(h.fraction==fraction){ids.put(h,own.size());own.add(h);}
        int n=own.size();float[] x=new float[GRAPH_FIELDS.length];if(n==0)return x;
        int[][] edges=new int[n][6];boolean[] frontier=new boolean[n],exposed=new boolean[n];
        int borders=0,weak=0,threatSum=0,farms=0,weakFarms=0,capitals=0,weakCapitals=0,forts=0,weakForts=0,pressure=0,ready=0,readyFront=0;
        for(int i=0;i<n;i++){
            Hex h=own.get(i);Arrays.fill(edges[i],-1);int threat=0;
            if(h.containsUnit()&&h.unit.isReadyToMove())ready+=h.unit.strength;
            for(int d=0;d<6;d++){
                Hex other=h.getAdjacentHex(d);if(other==null||!other.active)continue;
                Integer j=ids.get(other);if(j!=null){edges[i][d]=j;continue;}
                if(other.fraction==GameRules.NEUTRAL_FRACTION||other.fraction<0)continue;
                // Neural training uses ordinary rules without diplomacy; in extended
                // mode share the same visible border information, not hidden treasury.
                threat=Math.max(threat,other.containsUnit()?other.unit.strength:1);
                if(other.containsUnit()&&other.unit.isReadyToMove())pressure+=other.unit.strength;
            }
            if(threat>0){
                frontier[i]=true;borders++;threatSum+=threat;
                exposed[i]=h.getDefenseNumber()<Math.max(2,threat);
                if(exposed[i])weak++;
                if(h.containsUnit()&&h.unit.isReadyToMove())readyFront+=h.unit.strength;
            }
            if(h.objectInside==Obj.FARM){farms++;if(exposed[i])weakFarms++;}
            if(h.objectInside==Obj.TOWN){capitals++;if(exposed[i])weakCapitals++;}
            if(h.objectInside==Obj.TOWER||h.objectInside==Obj.STRONG_TOWER){forts++;if(exposed[i])weakForts++;}
        }
        TerritoryGraph.Result g=TerritoryGraph.analyze(edges,frontier);
        int cuts=0,weakCuts=0,near=0,deep=0;
        for(int i=0;i<n;i++){
            if(g.cut[i]){cuts++;if(exposed[i])weakCuts++;}
            if(g.distance[i]>=0&&g.distance[i]<=2)near++;
            if(g.distance[i]<0||g.distance[i]>2)deep++;
        }
        x[0]=norm(borders,n);x[1]=norm(weak,borders);x[2]=norm(threatSum,4*Math.max(1,borders));
        x[3]=norm(weakFarms,farms);x[4]=norm(weakCapitals,capitals);x[5]=norm(weakForts,forts);
        x[6]=norm(cuts,n);x[7]=norm(weakCuts,cuts);x[8]=norm(near,n);x[9]=norm(deep,n);
        x[10]=norm(g.largest,n);x[11]=norm(pressure,24*Math.max(1,borders));x[12]=norm(readyFront,ready);
        return x;
    }
    private static int compareHex(Hex a,Hex b){
        if(a==b)return 0;if(a==null)return -1;if(b==null)return 1;
        int r=Integer.compare(a.index1,b.index1);return r==0?Integer.compare(a.index2,b.index2):r;
    }
    /** Each group is contiguous in coordinate order. The learned pointer picks a group,
     * then narrows it until a concrete action remains. Every legal candidate is reachable. */
    private NeuralLegalActions.Action target(ArrayList<NeuralLegalActions.Action> legal,float[] x,NeuralRuntime.Session session,NeuralPolicy model){
        return target(legal,x,session,model,null,null);
    }
    private NeuralLegalActions.Action target(ArrayList<NeuralLegalActions.Action> legal,float[] x,NeuralRuntime.Session session,NeuralPolicy model,NeuralLegalActions.Action desired,List<HumanExperience.Decision> demo){
        if(legal.size()==1)return legal.get(0);
        legal.sort((a,b)->{int r=compareHex(a.source(),b.source());return r==0?compareHex(a.target,b.target):r;});
        float[][] features=new float[legal.size()][];
        for(int i=0;i<legal.size();i++)features[i]=legal.get(i).features(gameController,fraction);
        int desiredIndex=desired==null?-1:legal.indexOf(desired);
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
            int choice;
            if(demo!=null){
                choice=0;while(choice+1<count&&desiredIndex>=start+(int)((long)length*(choice+1)/count))choice++;
                demo.add(new HumanExperience.Decision(obs,NeuralPolicy.pointerMask(count),choice,group));
            }else{
            choice=session==null?NeuralPolicy.greedy(model.forwardSpatial(obs,group,.7),NeuralPolicy.pointerMask(count)):session.decideSpatial(fraction,obs,group);
            neuralSpatialDecisions++;}
            int a=start+(int)((long)length*choice/count),b=start+(int)((long)length*(choice+1)/count);
            start=a;end=b;
        }
        return legal.get(start);
    }
    /** Same observations, mask and pointer hierarchy as the policy. Never invokes inference. */
    /** The observation cache and its temporal deltas are part of a demonstration's history. */
    public static final class DemonstrationState {
        private final int ownTurns,selected;
        private final float[] nationFeatures,graphFeatures;
        private final NationObservation.Checkpoint intelligence;
        private DemonstrationState(AiNeural actor){
            ownTurns=actor.ownTurns;selected=actor.selected;
            nationFeatures=actor.nationFeatures==null?null:actor.nationFeatures.clone();
            graphFeatures=actor.graphFeatures==null?null:actor.graphFeatures.clone();
            intelligence=actor.intelligence.checkpoint();
        }
    }
    public DemonstrationState snapshotDemonstration(){return new DemonstrationState(this);}
    public void restoreDemonstration(DemonstrationState state){
        ownTurns=state.ownTurns;selected=state.selected;
        nationFeatures=state.nationFeatures==null?null:state.nationFeatures.clone();
        graphFeatures=state.graphFeatures==null?null:state.graphFeatures.clone();
        intelligence.restore(state.intelligence);
    }
    public void beginDemonstrationTurn(){
        ownTurns++;selected=0;nationFeatures=intelligence.collect(gameController,fraction);
        NeuralPolicy actor=NeuralRuntime.session==null?NeuralRuntime.packaged():NeuralRuntime.session.actor(fraction);
        graphFeatures=actor!=null&&actor.isDeep()?graphObservation():null;
    }
    public List<HumanExperience.Decision> demonstrate(int type,Province p,Unit unit,Hex hex){
        NeuralLegalActions.Options legal=NeuralLegalActions.enumerate(gameController,fraction,false,false);
        NeuralLegalActions.Action chosen=null;
        if(type<0||type>=legal.byType.length)return null;
        for(NeuralLegalActions.Action a:legal.byType[type]){
            if((p==null||a.stats!=null&&a.stats.province==p)&&a.unit==unit&&a.target==hex){chosen=a;break;}
        }
        if(chosen==null)return null;
        float[] x=observation(legal);List<HumanExperience.Decision> rows=new ArrayList<>();
        if(Integer.bitCount(legal.mask)>1)rows.add(new HumanExperience.Decision(x,legal.mask,type,null));
        if(type!=NeuralLegalActions.END)target(legal.byType[type],x,null,null,chosen,rows);
        return rows;
    }
    public void demonstrationCommitted(){selected++;if(selected%8==0){nationFeatures=intelligence.collect(gameController,fraction);NeuralPolicy actor=NeuralRuntime.session==null?NeuralRuntime.packaged():NeuralRuntime.session.actor(fraction);if(actor!=null&&actor.isDeep())graphFeatures=graphObservation();}}

    @Override public void perform(){
        if(fraction==GameRules.NEUTRAL_FRACTION)return;
        NeuralRuntime.Session session=NeuralRuntime.session;NeuralPolicy model=session==null?NeuralRuntime.packaged():null;
        if(session==null&&model==null)return;
        if(session!=null&&session.learning(fraction))session.observe(fraction,session.reward.potential(measure(gameController,fraction)));
        ownTurns++;selected=0;nationFeatures=intelligence.collect(gameController,fraction);
        NeuralPolicy acting=session==null?model:session.actor(fraction);
        graphFeatures=acting.isDeep()?graphObservation():null;
        boolean fiscalUsed=false,loanUsed=false;
        NeuralLegalActions.Options o=NeuralLegalActions.enumerate(gameController,fraction,false,false);
        // Watchdog only: does not choose a replacement action or run strategic AI.
        int limit=(int)Math.min(4096,Math.max(64,4L*o.land+2*Math.max(0,o.cash)/10+32));
        int searchBudget=session==null?NeuralRuntime.localSearchBudget():session.searchAllowed(fraction)?session.searchBudget():0;
        boolean searchEnabled=searchBudget>0&&SearchBoard.supported(gameController);
        long searchDeadline=searchEnabled?System.nanoTime()+NeuralSearch.turnBudgetNanos(searchBudget):0;
        int searchProbes=0;
        while(selected<limit){
            float[] x=observation(o);
            if(session!=null)session.beginAction(fraction);
            int type=session==null?NeuralPolicy.greedy(model.forward(x,o.mask,.7),o.mask):session.decide(fraction,x,o.mask,-1);
            selected++;neuralDecisions++;
            NeuralLegalActions.Action action=type==NeuralLegalActions.END?o.byType[type].get(0):target(o.byType[type],x,session,model);
            List<HumanExperience.Decision> searchRows=null;
            // Search sees an immutable copy and can only return one of these exact
            // live legal actions. Training seats never enter this path.
            if(searchEnabled&&Integer.bitCount(o.mask)>1&&searchProbes<NeuralSearch.turnProbeLimit(searchBudget)
                    &&System.nanoTime()-searchDeadline<0){
                long begin=System.nanoTime();searchProbes++;
                NeuralSearch.Result result=NeuralSearch.choose(gameController,o,x,acting,action,searchBudget,searchDeadline);
                if(session!=null)session.searchResult(result,System.nanoTime()-begin);
                else NeuralRuntime.localSearchResult(result);
                action=result.action;type=action.type;
                if(session!=null&&session.collectingSearch(fraction)&&result.teachable()){
                    searchRows=new ArrayList<>();
                    searchRows.add(new HumanExperience.Decision(x,o.mask,type,null));
                    if(type!=NeuralLegalActions.END)target(o.byType[type],x,null,null,action,searchRows);
                }
            }
            if(type==NeuralLegalActions.END){if(searchRows!=null)session.addSearchExamples(fraction,searchRows);neuralEndedTurns++;lastNeuralAction="end";if(session!=null)session.endDecisions++;return;}
            lastNeuralAction=action.description();
            if(!NeuralLegalActions.execute(gameController,fraction,action)){
                neuralInvalid++;if(session!=null){session.invalidActions++;throw new AssertionError("Invalid learned action "+lastNeuralAction);}return;
            }
            if(searchRows!=null)session.addSearchExamples(fraction,searchRows);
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
            if(selected%8==0){nationFeatures=intelligence.collect(gameController,fraction);if(acting.isDeep())graphFeatures=graphObservation();}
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
            // Country-wide cash can hide a province which will lose all of its units
            // next turn. Evaluate the local 4-turn runway, weighted by land and army.
            if(profit<0){
                double risk=Math.max(0,Math.min(1,1-p.money/(-4.0*profit)));
                s.liquidityRiskLand+=risk*p.hexList.size();
                if(risk>0)for(Hex owned:p.hexList)if(owned.containsUnit())s.riskyArmy+=risk*owned.unit.strength;
            }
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
            boolean hostile=false;int threat=2,actualThreat=1,fort=fortStrength(h),natural=naturalDefense(h);
            double assetPriority=h.objectInside==Obj.TOWN?2:h.objectInside==Obj.FARM?1:0;
            for(int d=0;d<6;d++){
                Hex n=h.getAdjacentHex(d);if(n==null||!n.active)continue;
                if(n.fraction==f){
                    fort=Math.max(fort,fortStrength(n));natural=Math.max(natural,naturalDefense(n));
                    // Chokepoints shielding a capital/farm are more valuable than
                    // redundant towers on quiet tiles, even if both add equal area.
                    if(n.objectInside==Obj.TOWN)assetPriority=Math.max(assetPriority,1.5);
                    if(n.objectInside==Obj.FARM)assetPriority=Math.max(assetPriority,.5);
                    continue;
                }
                if(n.fraction==GameRules.NEUTRAL_FRACTION||n.fraction<0)continue;
                hostile=true;if(n.containsUnit()){threat=Math.max(threat,Math.min(3,n.unit.strength));actualThreat=Math.max(actualThreat,n.unit.strength);}
            }
            if(hostile){
                s.borderWeight+=threat;
                s.fortifiedWeight+=Math.min(fort,threat);
                int defense=Math.max(fort,natural);
                s.protectedWeight+=Math.min(defense,threat);
                s.usefulFortCoverage+=Math.max(0,Math.min(fort,threat)-Math.min(natural,threat));
                if(h.objectInside==Obj.FARM&&defense<threat)s.exposedFarmWeight+=1;
                double priority=1+assetPriority;
                s.priorityBorderWeight+=priority*threat;
                s.priorityFortCoverage+=priority*Math.max(0,Math.min(fort,threat)-Math.min(natural,threat));
                if(defense<threat)s.exposedAssetWeight+=assetPriority*(threat-defense);
                // Rank 3 can overrun ordinary towers; rank 4 can overrun a fortress.
                // Give credit for adequate local defense, not for towers regardless of placement.
                if(actualThreat>=3){
                    s.criticalThreatWeight+=priority;
                    if(defense>=actualThreat)s.criticalProtectedWeight+=priority;
                }
            }
        }
        return s;
    }
    private static int naturalDefense(Hex h){return Math.max(h.objectInside==Obj.TOWN?1:0,h.containsUnit()?h.unit.strength:0);}
    private static int fortStrength(Hex h){return h.objectInside==Obj.STRONG_TOWER?3:h.objectInside==Obj.TOWER?2:0;}
    public static double score(GameController gc,int f){
        return NeuralRuntime.session==null?TrainingReward.balanced().potential(measure(gc,f)):
            NeuralRuntime.session.reward.potential(measure(gc,f));
    }
}
