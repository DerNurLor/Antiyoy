package yio.tro.antiyoy.gameplay;

import java.util.*;
import yio.tro.antiyoy.ai.neural.NeuralPolicy;
import yio.tro.antiyoy.ai.neural.NeuralRuntime;
import yio.tro.antiyoy.gameplay.rules.GameRules;

/** No graphics, global engine writes, real clocks except deliberate deadline test. */
public final class SearchPlannerTest {
    static void check(boolean yes,String message){if(!yes)throw new AssertionError(message);}
    static SearchBoard.Geometry line(int n,int... extra){
        int[][] edges=new int[n][6];int[] x=new int[n],y=new int[n];boolean[] site=new boolean[n],water=new boolean[n];
        Arrays.fill(site,true);
        for(int i=0;i<n;i++){Arrays.fill(edges[i],-1);x[i]=i;if(i>0)edges[i][0]=i-1;if(i+1<n)edges[i][3]=i+1;}
        for(int i=0;i<extra.length;i+=2){int a=extra[i],b=extra[i+1];edges[a][1]=b;edges[b][4]=a;}
        return new SearchBoard.Geometry(edges,x,y,site,water,n,1);
    }
    static SearchBoard board(int enemyRank,long enemyCash){
        return new SearchBoard(line(7),new int[]{0,0,0,7,1,1,1},new int[]{Obj.TOWN,0,0,0,Obj.TOWN,0,0},
            new int[]{0,1,0,0,0,enemyRank,0},new boolean[]{false,true,false,false,false,false,false},
            new int[]{0,0,0,-1,4,4,4},new long[]{30,0,0,0,enemyCash,0,0},0,2);
    }
    static SearchBoard.Move m(int t,int a,int b){return new SearchBoard.Move(t,a,b);}
    static SearchBoard apply(SearchBoard b,int t,int a,int c){
        SearchBoard.Move move=m(t,a,c);
        check(b.options(b.current()).byType[t].contains(move),"Expected legal move: "+t+" "+a+" "+c);
        SearchBoard child=b.child(move);check(child!=null,"Legal projection failed");return child;
    }
    static void rules(){
        SearchBoard root=board(2,15);
        SearchBoard captured=apply(root,10,1,3);
        check(root.ownerAt(3)==GameRules.NEUTRAL_FRACTION&&root.rankAt(1)==1&&root.readyAt(1),"Root mutated");
        check(captured.ownerAt(3)==0&&captured.rankAt(3)==1&&!captured.readyAt(3)&&captured.rankAt(1)==0,"Neutral movement");
        check(captured.cashAt(3)==30&&captured.provinceAt(3)==captured.provinceAt(0),"Capture province/cash");
        check(captured.child(m(11,3,4))==null,"Spent movement accepted");
        SearchBoard reply=apply(captured,0,-1,-1);
        check(reply.current()==1&&reply.readyAt(5)&&reply.cashAt(4)==12,"Opponent economics/readiness");
        SearchBoard recaptured=apply(reply,11,5,3);
        check(recaptured.ownerAt(3)==1&&recaptured.rankAt(3)==2&&captured.ownerAt(3)==0,"Opponent reply/copy independence");
        check(root.child(m(11,1,4))==null,"Illegal attack through neutral");
        SearchBoard recruit=apply(root,1,0,2);
        check(recruit.readyAt(2)&&recruit.rankAt(2)==1&&recruit.cashAt(0)==20,"Recruit price/readiness");
        SearchBoard merged=apply(recruit,12,1,2);
        check(merged.rankAt(2)==2&&merged.readyAt(2)&&merged.rankAt(1)==0,"Two ready units merge");
        check(merged.child(m(4,0,2))==null,"Over-rank recruit accepted");
        SearchBoard tower=apply(root,6,0,2);
        check(tower.objectAt(2)==Obj.TOWER&&tower.cashAt(0)==15,"Tower price");
        check(root.child(m(5,0,2))==null,"Unsupported farm site");
        SearchBoard starving=apply(board(4,0),0,-1,-1);
        check(starving.rankAt(5)==0&&starving.objectAt(5)==Obj.GRAVE&&starving.cashAt(4)==0,"Bankruptcy");
        for(int t=0;t<root.options(0).byType.length;t++)for(SearchBoard.Move move:root.options(0).byType[t])
            check(root.child(move)!=null,"Enumerated action rejected by same projection "+t);
        System.out.println("SEARCH PROJECTION: ECONOMY, MOVES, LEGALITY, REPLIES AND ISOLATION PASS");
    }
    static void splits(){
        SearchBoard split=new SearchBoard(line(7,1,4),new int[]{0,0,1,1,1,1,1},
            new int[]{Obj.TOWN,0,Obj.TOWN,0,0,0,0},new int[]{0,4,0,0,0,0,0},
            new boolean[]{false,true,false,false,false,false,false},new int[]{0,0,2,2,2,2,2},
            new long[]{10,0,37,0,0,0,0},0,2);
        SearchBoard cut=apply(split,11,1,4);
        check(cut.provinceAt(2)==cut.provinceAt(3)&&cut.provinceAt(5)==cut.provinceAt(6)&&cut.provinceAt(2)!=cut.provinceAt(5),"Split components");
        check(cut.cashAt(2)+cut.cashAt(5)==37&&cut.cashAt(4)==10,"Split money conserved");
        check(cut.objectAt(cut.provinceAt(5))==Obj.TOWN&&split.ownerAt(4)==1,"New capital or root isolation");
        SearchBoard merge=new SearchBoard(line(7),new int[]{0,0,7,0,0,1,1},
            new int[]{Obj.TOWN,0,0,Obj.TOWN,0,Obj.TOWN,0},new int[]{0,1,0,0,0,0,0},
            new boolean[]{false,true,false,false,false,false,false},new int[]{0,0,-1,3,3,5,5},
            new long[]{12,0,0,18,0,0,0},0,2);
        SearchBoard joined=apply(merge,10,1,2);
        check(joined.provinceAt(0)==joined.provinceAt(4)&&joined.cashAt(2)==30,"Province merge cash");
        int capitals=0;for(int i=0;i<5;i++)if(joined.objectAt(i)==Obj.TOWN)capitals++;
        check(capitals==1,"Duplicate capital after merge");
        System.out.println("SEARCH PROJECTION: SPLIT/MERGE, CASH CONSERVATION, TERMINAL OWNERSHIP PASS");
    }
    static NeuralSearch.Policy fixture=new NeuralSearch.Policy(){
        public NeuralPolicy.Output family(float[] x,int mask){
            NeuralPolicy.Output o=new NeuralPolicy.Output();double total=0;
            for(int i=0;i<NeuralPolicy.ACTIONS;i++)if((mask&(1<<i))!=0){o.probabilities[i]=i==0||i==10||i==11?2:1;total+=o.probabilities[i];}
            for(int i=0;i<NeuralPolicy.ACTIONS;i++)o.probabilities[i]/=(float)total;
            o.value=8*(x[20]-.45f);return o;
        }
        public NeuralPolicy.Output spatial(float[] x,float[][] candidates){
            NeuralPolicy.Output o=new NeuralPolicy.Output();for(int i=0;i<candidates.length;i++)o.probabilities[i]=1f/candidates.length;return o;
        }
    };
    static void tree(){
        SearchBoard root=board(2,15);SearchBoard.Move baseline=SearchBoard.Move.end(),capture=m(10,1,3);
        List<NeuralSearch.Choice> roots=Arrays.asList(new NeuralSearch.Choice(baseline,.5,null),new NeuralSearch.Choice(capture,.5,null));
        float[] x=root.observation(0,root.options(0),null,0,true);
        NeuralSearch.Tree t=new NeuralSearch.Tree(fixture,0,48,System.nanoTime()+10_000_000_000L,x);
        NeuralSearch.Node result=t.run(root,roots,0,baseline);
        check(result!=null&&result.visits>=1,"Search failed to compare root moves");
        check(t.nodes>2&&t.nodes<=48&&t.simulations<=48&&t.opponentNodes>0&&t.replyNodes>0&&t.depth>=2&&t.depth<=NeuralSearch.MAX_DEPTH,"Node/depth/opponent bounds");
        check(root.ownerAt(3)==7&&root.cashAt(0)==30&&root.readyAt(1),"MCTS mutated root");
        NeuralSearch.Tree repeat=new NeuralSearch.Tree(fixture,0,48,System.nanoTime()+10_000_000_000L,x);
        NeuralSearch.Node again=repeat.run(root,roots,0,baseline);
        check(again.choice.move.equals(result.choice.move)&&repeat.nodes==t.nodes&&repeat.opponentNodes==t.opponentNodes,"Non-deterministic fixed-budget search");
        NeuralSearch.Tree expired=new NeuralSearch.Tree(fixture,0,48,System.nanoTime()-1,x);
        check(expired.run(root,roots,0,baseline)==null&&expired.nodes==0,"Deadline failed closed");
        ArrayList<SearchBoard.Move> moves=new ArrayList<>();SearchBoard.Options opt=root.options(0);for(ArrayList<SearchBoard.Move> group:opt.byType)moves.addAll(group);
        ArrayList<NeuralSearch.Choice> shortList=t.rank(moves,opt.mask(),x,2,a->a,root::features,a->null);
        check(shortList.size()<=5&&shortList.stream().anyMatch(a->a.move.type==0),"Bounded neural shortlist/END");
        // Correct schema for both model families. Graph-reserved inputs must remain zero for AYN4.
        float[] legacy=root.observation(0,opt,null,0,false);
        for(int i:new int[]{2,3,15,16,18,19,21,27,28,31,32,33,45})check(legacy[i]==0,"Graph leakage to AYN4");
        for(float v:x)check(Float.isFinite(v)&&v>=-1&&v<=1,"Invalid observation");
        NeuralRuntime.Session train=new NeuralRuntime.Session(new NeuralPolicy(11),null,new int[]{1,1},123);
        try{train.enableSearch(16);throw new AssertionError("Off-policy PPO search allowed");}catch(IllegalArgumentException expected){}
        NeuralRuntime.Session eval=new NeuralRuntime.Session(new NeuralPolicy(11),null,new int[]{0,4},123);
        eval.enableSearch(48);check(eval.searchAllowed(1)&&!eval.searchAllowed(0),"Evaluation-only search");
        System.out.println("POLICY-GUIDED MCTS: REAL TREE, OPPONENT REPLIES, BUDGET, DETERMINISM, PPO ISOLATION PASS");
    }
    static void models(){
        SearchBoard root=board(1,20);SearchBoard.Move baseline=SearchBoard.Move.end(),capture=m(10,1,3);
        List<NeuralSearch.Choice> roots=Arrays.asList(new NeuralSearch.Choice(baseline,.5,null),new NeuralSearch.Choice(capture,.5,null));
        for(NeuralPolicy model:new NeuralPolicy[]{new NeuralPolicy(43),NeuralPolicy.randomDeep(43,128)}){
            NeuralPolicy snapshot=model.copy();
            float[] x=root.observation(0,root.options(0),null,0,model.isDeep());
            NeuralSearch.Tree t=new NeuralSearch.Tree(new NeuralSearch.ModelPolicy(model),0,16,System.nanoTime()+10_000_000_000L,x);
            NeuralSearch.Node result=t.run(root,roots,0,baseline);
            check(result!=null&&t.nodes>=2&&t.opponentNodes>0&&Double.isFinite(result.mean()),"Real model search "+model.format());
            check(model.distance(snapshot)==0,"Search mutated model weights");
        }
        System.out.println("AYN4 / AYN5 REAL INFERENCE SEARCH, IMMUTABLE MODEL WEIGHTS PASS");
    }
    static void distillation(){
        check(new NeuralSearch.Result(null,16,16,2,1,4,true,false,false,2,3,.04).teachable(),"Verified root improvement");
        check(!new NeuralSearch.Result(null,16,16,2,1,4,true,false,false,1,3,.04).teachable(),"Baseline not revisited");
        check(!new NeuralSearch.Result(null,16,16,2,1,4,true,false,false,2,3,-.03).teachable(),"Inferior move");
        check(!new NeuralSearch.Result(null,16,16,2,0,4,true,false,false,2,3,.04).teachable(),"No opponent response");
        check(!new NeuralSearch.Result(null,16,16,2,1,4,true,true,false,2,3,.04).teachable(),"Fallback label");
        NeuralRuntime.Session train=new NeuralRuntime.Session(null,null,new int[]{1,2},1);
        try{train.enableSearchTeacher(48);throw new AssertionError("MCTS teacher mixed with PPO");}catch(IllegalArgumentException expected){}
        NeuralRuntime.Session eval=new NeuralRuntime.Session(null,null,new int[]{4,5},1);
        eval.enableSearchTeacher(48);
        check(eval.searchAllowed(0)&&!eval.searchAllowed(1),"Only teacher uses MCTS");
        check(!eval.learning(0)&&!eval.learning(1),"Teacher never records PPO");
        System.out.println("MCTS DISTILL: confident root improvement and isolated immutable teacher seat PASS");
    }
    static void mobilePreference(){
        check(!NeuralRuntime.canLocalSearch()&&NeuralRuntime.localSearchBudget()==0,"Desktop default off");
        int[] selected={48};
        NeuralRuntime.configureLocalSearch(()->selected[0],null);
        check(NeuralRuntime.canLocalSearch()&&NeuralRuntime.selectedLocalSearchBudget()==48,"Mobile setting available");
        NeuralRuntime.beginMatch();
        check(NeuralRuntime.localSearchSummary().requested==48&&NeuralRuntime.localSearchBudget()==0,"Budget frozen, awaiting real rules eligibility");
        selected[0]=16;
        check(NeuralRuntime.localSearchSummary().requested==48,"Changing preference cannot change loaded match");
        NeuralRuntime.beginMatch();
        check(NeuralRuntime.localSearchSummary().requested==16,"New game adopts selected mode");
        selected[0]=999;
        NeuralRuntime.beginMatch();check(NeuralRuntime.localSearchSummary().requested==0,"Invalid saved preference falls back off");
        selected[0]=48;NeuralRuntime.session=new NeuralRuntime.Session(null,null,new int[]{1,2},1);
        NeuralRuntime.beginMatch();check(NeuralRuntime.localSearchBudget()==0&&NeuralRuntime.localSearchSummary().requested==0,"PPO unaffected by handset settings");
        NeuralRuntime.session=null;NeuralRuntime.configureLocalSearch(null,null);
        System.out.println("MOBILE MCTS: opt-in / frozen setting / invalid preference / PPO isolation PASS");
    }
    private static void forcedDecisions(){
        NeuralPolicy actor=new NeuralPolicy(11);
        actor.attachInference((x,mask,c,t)->{throw new AssertionError("Forced choice requested inference");});
        int[] seats={1,2,3,4,5};
        NeuralRuntime.Session session=new NeuralRuntime.Session(actor,actor,seats,42);
        Random expected=new Random(42);
        float[] x=new float[NeuralPolicy.INPUTS];
        for(int f=0;f<seats.length;f++){
            int action=session.decide(f,x,1<<3,f==2?3:-1);
            if(action!=3)throw new AssertionError("Forced family");
            if(f<2)expected.nextDouble();
            if(session.decideSpatial(f,x,new float[][]{new float[NeuralPolicy.CANDIDATE_FEATURES]})!=0)
                throw new AssertionError("Forced target");
            if(f<3)expected.nextDouble();
        }
        if(session.rnd.nextLong()!=expected.nextLong())throw new AssertionError("Sample RNG changed");
        if(session.decisions!=10||session.spatialDecisions!=5||session.forcedDecisions!=10)
            throw new AssertionError("Forced decision telemetry");
        if(!session.finish(new double[5],new double[5]).isEmpty())
            throw new AssertionError("Fake PPO samples from forced choices");
    }
    private static void streamingRecorder(){
        NeuralPolicy actor=new NeuralPolicy(11);
        actor.attachInference((x,mask,c,t)->{
            NeuralPolicy.Output o=new NeuralPolicy.Output();
            for(int a=0;a<NeuralPolicy.ACTIONS;a++)if((mask&(1<<a))!=0)o.probabilities[a]=1f/Integer.bitCount(mask);
            o.value=.25f;return o;
        });
        NeuralRuntime.Session normal=new NeuralRuntime.Session(actor,actor,new int[]{1,1},77);
        NeuralRuntime.Session streamed=new NeuralRuntime.Session(actor,actor,new int[]{1,1},77);
        float[] x=new float[NeuralPolicy.INPUTS];x[5]=.25f;
        float[][] candidates=new float[3][NeuralPolicy.CANDIDATE_FEATURES];candidates[1][12]=.75f;
        int[] writes={0};
        streamed.setStreamingRecorder(step->{
            if(step.x!=x||step.candidates!=null&&step.candidates!=candidates)throw new AssertionError("Unexpected observation clone");
            if(step.x[5]!=.25f||step.candidates!=null&&step.candidates[1][12]!=.75f)throw new AssertionError("Streaming input changed");
            step.releaseObservation(writes[0]++);
        });
        for(NeuralRuntime.Session session:new NeuralRuntime.Session[]{normal,streamed}){
            for(int f=0;f<2;f++)for(int i=0;i<5;i++){
                session.beginAction(f);session.decide(f,x,7,-1);session.decideSpatial(f,x,candidates);session.actionComplete(f);
            }
        }
        List<NeuralPolicy.Step> a=normal.finish(new double[2],new double[]{1,-1});
        List<NeuralPolicy.Step> b=streamed.finish(new double[2],new double[]{1,-1});
        if(a.size()!=20||b.size()!=20||writes[0]!=20)throw new AssertionError("Streaming samples lost");
        for(int i=0;i<a.size();i++){
            NeuralPolicy.Step l=a.get(i),r=b.get(i);
            if(l.x==x||l.candidates!=null&&l.candidates==candidates||r.x!=null||r.candidates!=null)
                throw new AssertionError("Step ownership broken");
            if(l.action!=r.action||l.mask!=r.mask||l.oldProbability!=r.oldProbability||l.value!=r.value
                ||l.advantage!=r.advantage||l.target!=r.target||l.reward!=r.reward||l.turn!=r.turn||l.group!=r.group)
                throw new AssertionError("Streamed PPO target changed");
        }
        if(normal.rnd.nextLong()!=streamed.rnd.nextLong())throw new AssertionError("Streamed RNG changed");
        NeuralRuntime.Session invalid=new NeuralRuntime.Session(actor,actor,new int[]{1,1},77);
        invalid.setStreamingRecorder(step->{});
        try{invalid.decide(0,x,7,-1);throw new AssertionError("Unreleased observation accepted");}
        catch(IllegalStateException expected){}
        System.out.println("STREAMED OBSERVATIONS: NO CLONES, EXACT PPO TARGETS, RNG AND FAIL-CLOSED RECORDER PASS");
    }
    public static void main(String[] args){rules();splits();tree();models();distillation();mobilePreference();forcedDecisions();streamingRecorder();}
}
