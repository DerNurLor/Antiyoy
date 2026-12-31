package yio.tro.antiyoy.gameplay;

import java.util.*;
import java.util.function.Function;
import yio.tro.antiyoy.ai.neural.NeuralPolicy;

/** Bounded policy/value-guided Monte Carlo tree search over isolated projected positions.
 * Root moves are EXACT engine options; deeper positions are deterministic classic projections.
 * This is an opt-in inference mode, not a PPO sampling policy.
 */
public final class NeuralSearch {
    public static final int FAST=16,DEEP=48,MAX_DEPTH=5;
    public static boolean validBudget(int n){return n==0||n==FAST||n==DEEP;}
    public static long turnBudgetNanos(int n){return n==DEEP?1_500_000_000L:500_000_000L;}
    public static int turnProbeLimit(int n){return n==DEEP?4:2;}
    public static final class Result {
        public final NeuralLegalActions.Action action;
        public final int nodes,simulations,opponentNodes,replyNodes,depth;
        public final boolean changed,fallback,error;
        public final int baselineVisits,selectedVisits;
        public final double gain;
        Result(NeuralLegalActions.Action action,int nodes,int simulations,int opponentNodes,int replyNodes,int depth,boolean changed,boolean fallback,boolean error){
            this(action,nodes,simulations,opponentNodes,replyNodes,depth,changed,fallback,error,0,0,0);
        }
        Result(NeuralLegalActions.Action action,int nodes,int simulations,int opponentNodes,int replyNodes,int depth,boolean changed,boolean fallback,boolean error,int baselineVisits,int selectedVisits,double gain){
            this.baselineVisits=baselineVisits;this.selectedVisits=selectedVisits;this.gain=gain;
            this.action=action;this.nodes=nodes;this.simulations=simulations;this.opponentNodes=opponentNodes;this.replyNodes=replyNodes;this.depth=depth;this.changed=changed;this.fallback=fallback;this.error=error;
        }
        /** Both actions must have been examined; never learn from a fallback or a mere prior. */
        public boolean teachable(){return changed&&!fallback&&!error&&baselineVisits>=2&&selectedVisits>=2&&replyNodes>0&&Double.isFinite(gain)&&gain>=.025;}
    }

    /** Package-visible test seam: real inference and deterministic test policies use the same search. */
    interface Policy {
        NeuralPolicy.Output family(float[] x,int mask);
        NeuralPolicy.Output spatial(float[] x,float[][] candidates);
        default boolean deep(){return true;}
    }
    static final class ModelPolicy implements Policy {
        final NeuralPolicy model;
        ModelPolicy(NeuralPolicy model){this.model=model;}
        public NeuralPolicy.Output family(float[] x,int mask){return model.forward(x,mask,.7);}
        public NeuralPolicy.Output spatial(float[] x,float[][] candidates){return model.forwardSpatial(x,candidates,.7);}
        public boolean deep(){return model.isDeep();}
    }
    static final class Choice {
        final SearchBoard.Move move;final double prior;
        final NeuralLegalActions.Action real;
        Choice(SearchBoard.Move move,double prior,NeuralLegalActions.Action real){this.move=move;this.prior=prior;this.real=real;}
    }
    static final class Node {
        final SearchBoard board;final Choice choice;
        final int parentActor;
        Node[] children;
        int visits;double sum,value;boolean evaluated;
        Node(SearchBoard b,Choice c,int parentActor){board=b;choice=c;this.parentActor=parentActor;}
        double mean(){return visits==0?0:sum/visits;}
    }
    static final class Tree {
        final Policy policy;final int rootFaction,maxNodes;final long deadline;
        final float[] rootObservation;
        int nodes,simulations,opponentNodes,replyNodes,depth,baselineVisits,selectedVisits; double gain;
        Tree(Policy policy,int rootFaction,int maxNodes,long deadline,float[] rootObservation){
            this.policy=policy;this.rootFaction=rootFaction;this.maxNodes=maxNodes;this.deadline=deadline;this.rootObservation=rootObservation;
        }
        void check(){if(System.nanoTime()-deadline>=0||Thread.currentThread().isInterrupted())throw new SearchBoard.SearchLimit();}
        NeuralPolicy.Output infer(float[] x,int mask){check();NeuralPolicy.Output o=policy.family(x,mask);check();if(!Float.isFinite(o.value))throw new SearchBoard.SearchLimit();return o;}
        NeuralPolicy.Output pointer(float[] x,float[][] group){check();NeuralPolicy.Output o=policy.spatial(x,group);check();return o;}
        private double probability(float p){if(!Float.isFinite(p)||p<0)throw new SearchBoard.SearchLimit();return p;}
        /** Policy's hierarchical pointer, with best and second best first group.
         * Coordinates are sorted exactly as in the actual pointer; only a bounded
         * set is explored. No material-score ranking of actions.
         */
        <A> ArrayList<Choice> rank(List<A> actions,int mask,float[] x,int branchLimit,
                                  Function<A,SearchBoard.Move> move,Function<A,float[]> features,
                                  Function<A,NeuralLegalActions.Action> real){
            if(actions.size()>SearchBoard.MAX_ACTIONS)throw new SearchBoard.SearchLimit();
            NeuralPolicy.Output families=infer(x,mask);
            ArrayList<ArrayList<A>> byType=new ArrayList<>();
            for(int i=0;i<NeuralPolicy.ACTIONS;i++)byType.add(new ArrayList<>());
            for(A a:actions){SearchBoard.Move m=move.apply(a);if(m!=null)byType.get(m.type).add(a);}
            ArrayList<Integer> types=new ArrayList<>();
            for(int type=1;type<byType.size();type++)if(!byType.get(type).isEmpty())types.add(type);
            types.sort(Comparator.comparingDouble((Integer t)->-probability(families.probabilities[t])).thenComparingInt(t->t));
            ArrayList<Choice> choices=new ArrayList<>();
            if(!byType.get(0).isEmpty()){
                A a=byType.get(0).get(0);choices.add(new Choice(move.apply(a),Math.max(1e-8,probability(families.probabilities[0])),real.apply(a)));
            }
            int familiesConsidered=Math.min(3,types.size());
            for(int t=0;t<familiesConsidered;t++){
                check();int type=types.get(t);ArrayList<A> family=byType.get(type);
                family.sort(Comparator.comparingInt((A a)->move.apply(a).src).thenComparingInt(a->move.apply(a).dst));
                double p=probability(families.probabilities[type]);
                if(family.size()==1){A a=family.get(0);choices.add(new Choice(move.apply(a),Math.max(1e-8,p),real.apply(a)));continue;}
                float[][] rows=new float[family.size()][];for(int i=0;i<rows.length;i++){if((i&63)==0)check();rows[i]=features.apply(family.get(i));}
                float[] obs=x.clone();obs[0]=0;obs[1]=1;
                // The first branch is the ordinary greedy path. The alternate branch
                // competes using a different learned coordinate group, not randomness.
                float[][] initial=groups(rows,0,rows.length);
                NeuralPolicy.Output out=pointer(obs,initial);
                int[] best=bestTwo(out,initial.length);
                int count=Math.min(t==0?2:1,branchLimit);
                int firstChoice=choices.size();double retained=0;
                for(int b=0;b<count;b++){
                    int group=best[b];if(group<0)continue;
                    int from=rows.length*group/initial.length,to=rows.length*(group+1)/initial.length;
                    double prior=p*probability(out.probabilities[group]);
                    while(to-from>1){
                        float[][] gs=groups(rows,from,to);NeuralPolicy.Output scores=pointer(obs,gs);
                        int idx=bestTwo(scores,gs.length)[0],len=to-from,offset=from;
                        prior*=probability(scores.probabilities[idx]);from=offset+len*idx/gs.length;to=offset+len*(idx+1)/gs.length;
                    }
                    A a=family.get(from);double prob=Math.max(1e-8,prior);retained+=prob;choices.add(new Choice(move.apply(a),prob,real.apply(a)));
                }
                // Condition the pointer prior on retained candidates. Otherwise
                // a large family would lose all of its mass to END when pruned.
                for(int i=firstChoice;i<choices.size();i++){Choice c=choices.get(i);choices.set(i,new Choice(c.move,Math.max(1e-8,p*c.prior/retained),c.real));}
            }
            return choices;
        }
        private int[] bestTwo(NeuralPolicy.Output out,int n){
            int a=-1,b=-1;
            for(int i=0;i<n;i++){
                double p=probability(out.probabilities[i]);
                if(a<0||p>out.probabilities[a]){b=a;a=i;}
                else if(b<0||p>out.probabilities[b])b=i;
            }
            return new int[]{a,b};
        }
        private float[][] groups(float[][] features,int start,int end){
            int length=end-start,count=Math.min(NeuralPolicy.POINTER_WIDTH,length);
            float[][] group=new float[count][NeuralPolicy.CANDIDATE_FEATURES];
            for(int g=0;g<count;g++){
                int a=start+length*g/count,b=start+length*(g+1)/count;
                float minX=1,minY=1,maxX=-1,maxY=-1;
                for(int i=a;i<b;i++){
                    if((i&127)==0)check();float[] v=features[i];
                    for(int j=0;j<56;j++)group[g][j]+=v[j]/(b-a);
                    minX=Math.min(minX,v[27]);minY=Math.min(minY,v[28]);maxX=Math.max(maxX,v[27]);maxY=Math.max(maxY,v[28]);
                }
                group[g][56]=SearchBoard.log(b-a-1,10);group[g][57]=maxX-minX;group[g][58]=maxY-minY;group[g][59]=b-a>1?1:0;
            }
            return group;
        }
        // First visit needs only the value. Generate policy priors and child
        // targets on a second visit; this lets a time-limited run compare many
        // exact root actions before investing in expensive pointer inference.
        private void evaluate(Node node,int depth){
            check();SearchBoard b=node.board;
            int winner=b.winner();
            if(!b.alive(rootFaction)||winner>=0){node.value=winner==rootFaction?1:-1;node.children=new Node[0];}
            else{
                SearchBoard.Options own=b.options(rootFaction);
                float[] x=b.observation(rootFaction,own,rootObservation,rootFaction,policy.deep());
                node.value=.85*Math.tanh(infer(x,own.mask()).value/4.0)+.15*b.territoryMargin(rootFaction);
                if(depth>=MAX_DEPTH)node.children=new Node[0];
            }
            node.evaluated=true;
        }
        private void expand(Node node){
            check();SearchBoard b=node.board;
            SearchBoard.Options options=b.options(b.current());
            float[] x=b.observation(b.current(),options,rootObservation,rootFaction,policy.deep());
            ArrayList<SearchBoard.Move> moves=new ArrayList<>();for(ArrayList<SearchBoard.Move> row:options.byType)moves.addAll(row);
            ArrayList<Choice> choices=rank(moves,options.mask(),x,1,m->m,b::features,m->null);
            node.children=children(b,choices);
        }
        Node[] children(SearchBoard b,List<Choice> choices){
            // Lazy board copying on first visit. Here only the bounded actions are kept.
            Node[] children=new Node[choices.size()];
            for(int i=0;i<children.length;i++)children[i]=new Node(null,choices.get(i),b.current());
            return children;
        }
        private Node choose(Node node){
            double totalPrior=0;for(Node child:node.children)totalPrior+=child.choice.prior;
            boolean ourTurn=node.board.current()==rootFaction;
            Node best=null;double bestScore=-Double.MAX_VALUE;
            for(Node child:node.children){
                // First-play urgency uses the parent's learned estimate, not zero
                // (zero is unjustified when a position is already winning/losing).
                double q=child.visits==0?node.value:child.mean();
                double p=child.choice.prior/Math.max(1e-12,totalPrior);
                double score=(ourTurn?q:-q)+1.4*p*Math.sqrt(Math.max(1,node.visits))/(1+child.visits);
                if(best==null||score>bestScore){best=child;bestScore=score;}
            }
            return best;
        }
        private int index(Node parent,Node child){for(int i=0;i<parent.children.length;i++)if(parent.children[i]==child)return i;throw new IllegalStateException("Missing child");}
        private double visit(Node node,int at){
            check();
            double q;
            if(!node.evaluated){
                evaluate(node,at);nodes++;if(node.board.current()!=rootFaction)opponentNodes++;if(node.parentActor>=0&&node.parentActor!=rootFaction)replyNodes++;depth=Math.max(depth,at);q=node.value;
            }else if(at>=MAX_DEPTH||node.children!=null&&node.children.length==0)q=node.value;
            else{
                if(node.children==null)expand(node);
                if(node.children.length==0){node.visits++;node.sum+=node.value;return node.value;}
                Node edge=choose(node);
                if(edge.board==null){
                    SearchBoard child=node.board.child(edge.choice.move);
                    int idx=index(node,edge);
                    if(child==null){
                        Node[] smaller=new Node[node.children.length-1];System.arraycopy(node.children,0,smaller,0,idx);System.arraycopy(node.children,idx+1,smaller,idx,node.children.length-idx-1);node.children=smaller;
                        q=node.value;node.visits++;node.sum+=q;return q;
                    }
                    edge=new Node(child,edge.choice,edge.parentActor);node.children[idx]=edge;
                }
                q=visit(edge,at+1);
            }
            node.visits++;node.sum+=q;return q;
        }
        Node run(SearchBoard board,List<Choice> roots,double baseValue,SearchBoard.Move baseline){
            Node root=new Node(board,null,-1);root.value=baseValue;root.evaluated=true;root.children=children(board,roots);
            // Give each root alternative at least one completed simulation when
            // the budget allows. Otherwise a strong prior alone could starve search.
            for(int i=0;i<root.children.length&&simulations<maxNodes&&nodes<maxNodes;i++){
                try{
                    check();Node edge=root.children[i];SearchBoard child=board.child(edge.choice.move);
                    if(child==null)continue;
                    edge=new Node(child,edge.choice,edge.parentActor);root.children[i]=edge;
                    double q=visit(edge,1);root.visits++;root.sum+=q;simulations++;
                }catch(SearchBoard.SearchLimit limit){break;}
            }
            while(simulations<maxNodes&&nodes<maxNodes&&root.children.length>0){
                try{visit(root,0);simulations++;}catch(SearchBoard.SearchLimit limit){break;}
            }
            Node base=null,best=null;int visited=0;
            for(Node edge:root.children){
                if(edge.choice.move.equals(baseline))base=edge;
                if(edge.visits>0){visited++;if(best==null||edge.visits>best.visits||edge.visits==best.visits&&edge.mean()>best.mean())best=edge;}
            }
            if(visited<2||base==null||base.visits==0||best==null)return null;
            // A one-probe alternative is not enough to displace the ordinary action.
            if(best!=base&&(best.visits<2||best.mean()<base.mean()-.05))return base;
            baselineVisits=base.visits;selectedVisits=best.visits;gain=best.mean()-base.mean();
            return best;
        }
    }

    public static Result choose(GameController gc,NeuralLegalActions.Options legal,float[] observation,
                                NeuralPolicy model,NeuralLegalActions.Action baseline,int budget,long deadline){
        Tree tree=null;
        if(!validBudget(budget)||budget==0||baseline==null||!SearchBoard.supported(gc))
            return new Result(baseline,0,0,0,0,0,false,true,false);
        try{
            SearchBoard.Capture copy=SearchBoard.capture(gc);if(copy==null)return new Result(baseline,0,0,0,0,0,false,true,false);
            SearchBoard.Move base=copy.move(baseline);
            if(base==null)return new Result(baseline,0,0,0,0,0,false,true,false);
            tree=new Tree(new ModelPolicy(model),gc.turn,budget,deadline,observation);
            ArrayList<NeuralLegalActions.Action> real=new ArrayList<>();
            for(ArrayList<NeuralLegalActions.Action> group:legal.byType){if(real.size()+group.size()>SearchBoard.MAX_ACTIONS)throw new SearchBoard.SearchLimit();real.addAll(group);}
            ArrayList<Choice> choices=tree.rank(real,legal.mask,observation,2,copy::move,a->a.features(gc,gc.turn),a->a);
            if(choices.stream().noneMatch(c->c.move.equals(base))){
                // Keep the exact ordinary engine action reachable even if the bounded
                // search shortlist did not contain its coordinate.
                choices.add(new Choice(base,.01,baseline));
            }
            choices.sort(Comparator.comparingInt(c->c.move.equals(base)?0:1));
            if(choices.size()<2)return finish(baseline,tree,false,true);
            double value=.85*Math.tanh(tree.infer(observation,legal.mask).value/4.0)+.15*copy.board.territoryMargin(gc.turn);
            Node result=tree.run(copy.board,choices,value,base);
            if(result==null||result.choice.real==null)return finish(baseline,tree,false,true);
            return finish(result.choice.real,tree,!result.choice.move.equals(base),false);
        }catch(SearchBoard.SearchLimit limit){return finish(baseline,tree,false,true);}
        catch(RuntimeException failure){
            // Preserve a legal ordinary decision on an isolated-search error;
            // don't disguise an implementation error as an exhausted time budget.
            if(!reportedFailure){reportedFailure=true;System.err.println("MCTS projection failed: "+failure.getClass().getSimpleName()+": "+failure.getMessage());}
            return finish(baseline,tree,false,true,true);
        }
    }
    private static volatile boolean reportedFailure;
    private static Result finish(NeuralLegalActions.Action action,Tree t,boolean changed,boolean fallback){return finish(action,t,changed,fallback,false);}
    private static Result finish(NeuralLegalActions.Action action,Tree t,boolean changed,boolean fallback,boolean error){
        return new Result(action,t==null?0:t.nodes,t==null?0:t.simulations,t==null?0:t.opponentNodes,t==null?0:t.replyNodes,t==null?0:t.depth,changed,fallback,error,t==null?0:t.baselineVisits,t==null?0:t.selectedVisits,t==null?0:t.gain);
    }
}
