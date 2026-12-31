package yio.tro.antiyoy.gameplay;

import java.util.*;
import yio.tro.antiyoy.gameplay.rules.GameRules;
import yio.tro.antiyoy.gameplay.rules.RulesetGeneric;
import yio.tro.antiyoy.ai.neural.NeuralPolicy;
import yio.tro.antiyoy.ai.neural.TerritoryGraph;

/**
 * Read-only-to-engine, bounded classic-rule forward model for tactical planning.
 * The copy deliberately omits graphics, replay, global managers and random tree
 * expansion. Newly split provinces get a deterministic projected capital.
 * No method on a simulated position can invoke the real engine.
 */
public final class SearchBoard {
    public static final int MAX_CELLS=2500, MAX_ACTIONS=16000;
    static final int NEUTRAL=GameRules.NEUTRAL_FRACTION, COUNTRIES=GameRules.MAX_FRACTIONS_QUANTITY;
    static final int[] UPKEEP={0,GameRules.TAX_UNIT_GENERIC_1,GameRules.TAX_UNIT_GENERIC_2,GameRules.TAX_UNIT_GENERIC_3,GameRules.TAX_UNIT_GENERIC_4};

    /** Shared immutable map geometry. Indices are coordinate ordered. */
    public static final class Geometry {
        final int[][] edges;
        final int[] ix,iy;
        final boolean[] site,water;
        final int width,height;
        public Geometry(int[][] edges,int[] ix,int[] iy,boolean[] site,boolean[] water,int width,int height){
            int n=edges.length;if(n<1||n>MAX_CELLS||ix.length!=n||iy.length!=n||site.length!=n||water.length!=n)throw new IllegalArgumentException("Invalid search geometry");
            this.edges=new int[n][];
            for(int i=0;i<n;i++){
                if(edges[i].length!=6)throw new IllegalArgumentException("Invalid hex adjacency");
                this.edges[i]=edges[i].clone();
                for(int j:edges[i])if(j < -1 || j>=n||j==i)throw new IllegalArgumentException("Invalid neighbor");
            }
            this.ix=ix.clone();this.iy=iy.clone();this.site=site.clone();this.water=water.clone();this.width=Math.max(1,width);this.height=Math.max(1,height);
        }
    }
    /** Only the root mapping contains live objects. Never placed inside simulated nodes. */
    public static final class Capture {
        public final SearchBoard board;
        private final IdentityHashMap<Hex,Integer> ids;
        Capture(SearchBoard board,IdentityHashMap<Hex,Integer> ids){this.board=board;this.ids=ids;}
        public Move move(NeuralLegalActions.Action a){
            if(a.type==0)return Move.end();
            Integer at=ids.get(a.target),src=ids.get(a.source());
            if(at==null||src==null||a.type<1||a.type>12)return null;
            return new Move(a.type,src,at);
        }
    }
    public static boolean supported(GameController gc){
        int n=gc.fieldManager.activeHexes.size();
        return n>0&&n<=MAX_CELLS&&gc.ruleset instanceof RulesetGeneric&&!GameRules.slayRules
            &&!GameRules.extendedEconomy&&!GameRules.diplomacyEnabled&&!GameRules.fogOfWarEnabled
            &&!GameRules.replayMode&&!GameRules.tutorialMode;
    }
    public static Capture capture(GameController gc){
        if(!supported(gc))return null;
        ArrayList<Hex> tiles=new ArrayList<>(gc.fieldManager.activeHexes);
        tiles.sort(Comparator.comparingInt((Hex h)->h.index1).thenComparingInt(h->h.index2));
        int n=tiles.size();IdentityHashMap<Hex,Integer> ids=new IdentityHashMap<>();
        for(int i=0;i<n;i++)ids.put(tiles.get(i),i);
        int[][] edges=new int[n][6];int[] ix=new int[n],iy=new int[n],owner=new int[n],obj=new int[n],rank=new int[n],province=new int[n];
        long[] money=new long[n];boolean[] site=new boolean[n],water=new boolean[n],ready=new boolean[n];
        Arrays.fill(province,-1);
        for(int i=0;i<n;i++){
            Hex h=tiles.get(i);ix[i]=h.index1;iy[i]=h.index2;site[i]=h.canContainObjects;water[i]=h.isNearWater();
            owner[i]=h.fraction;obj[i]=h.objectInside;rank[i]=h.containsUnit()?h.unit.strength:0;ready[i]=rank[i]>0&&h.unit.isReadyToMove();
            for(int d=0;d<6;d++){Integer j=ids.get(h.getAdjacentHex(d));edges[i][d]=j==null?-1:j;}
        }
        for(Province p:gc.fieldManager.provinces){
            Integer cap=ids.get(p.getCapital());if(cap==null||tiles.get(cap).objectInside!=Obj.TOWN||p.money<0||p.hexList.size()<2)return null;
            money[cap]=p.money;
            for(Hex h:p.hexList){Integer j=ids.get(h);if(j==null||province[j]!=-1||owner[j]!=p.getFraction())return null;province[j]=cap;}
        }
        return new Capture(new SearchBoard(new Geometry(edges,ix,iy,site,water,gc.fieldManager.fWidth,gc.fieldManager.fHeight),
            owner,obj,rank,ready,province,money,gc.turn,GameRules.fractionsQuantity),ids);
    }

    public static final class Move {
        public final int type,src,dst;
        public Move(int type,int src,int dst){this.type=type;this.src=src;this.dst=dst;}
        static Move end(){return new Move(0,-1,-1);}
        @Override public boolean equals(Object o){if(!(o instanceof Move))return false;Move m=(Move)o;return type==m.type&&src==m.src&&dst==m.dst;}
        @Override public int hashCode(){return (type*31+src)*31+dst;}
    }
    final Geometry g;
    final int[] owner,obj,rank,province;
    final boolean[] ready;
    final long[] money;
    final int factions;
    int turn;
    int turnsAdvanced,actionsTaken;
    public SearchBoard(Geometry g,int[] owner,int[] obj,int[] rank,boolean[] ready,int[] province,long[] money,int turn,int factions){
        int n=g.edges.length;
        if(owner.length!=n||obj.length!=n||rank.length!=n||ready.length!=n||province.length!=n||money.length!=n
                ||factions<2||factions>COUNTRIES||turn<0||turn>=factions||turn==NEUTRAL)throw new IllegalArgumentException("Invalid search state");
        this.g=g;this.owner=owner.clone();this.obj=obj.clone();this.rank=rank.clone();this.ready=ready.clone();this.province=province.clone();this.money=money.clone();this.turn=turn;this.factions=factions;
        for(int i=0;i<n;i++)if(owner[i]<0||(owner[i]>=factions&&owner[i]!=NEUTRAL)||obj[i]<0||obj[i]>7||rank[i]<0||rank[i]>4||province[i]<-1||province[i]>=n||money[i]<0)throw new IllegalArgumentException("Invalid search tile");
    }
    private SearchBoard(SearchBoard b){
        g=b.g;owner=b.owner.clone();obj=b.obj.clone();rank=b.rank.clone();ready=b.ready.clone();province=b.province.clone();money=b.money.clone();
        factions=b.factions;turn=b.turn;turnsAdvanced=b.turnsAdvanced;actionsTaken=b.actionsTaken;
    }
    public SearchBoard copy(){return new SearchBoard(this);}
    public int current(){return turn;}
    public int cells(){return owner.length;}
    public int land(int f){int land=0;for(int x:owner)if(x==f)land++;return land;}
    public int ownerAt(int i){return owner[i];}
    public int rankAt(int i){return rank[i];}
    public boolean readyAt(int i){return ready[i];}
    public int objectAt(int i){return obj[i];}
    public long cashAt(int i){return province[i]<0?0:money[province[i]];}
    public int provinceAt(int i){return province[i];}
    private boolean tree(int i){return obj[i]==Obj.PINE||obj[i]==Obj.PALM;}
    private boolean building(int i){return obj[i]==Obj.TOWN||obj[i]==Obj.TOWER||obj[i]==Obj.STRONG_TOWER||obj[i]==Obj.FARM;}
    private boolean tower(int i){return obj[i]==Obj.TOWER||obj[i]==Obj.STRONG_TOWER;}
    private boolean empty(int i){return obj[i]==0&&rank[i]==0;}
    private int fort(int i){return obj[i]==Obj.TOWER?2:obj[i]==Obj.STRONG_TOWER?3:0;}
    private int defenseHere(int i){return Math.max(rank[i],Math.max(fort(i),obj[i]==Obj.TOWN?1:0));}
    int defense(int i){int d=defenseHere(i);for(int j:g.edges[i])if(j>=0&&owner[j]==owner[i])d=Math.max(d,defenseHere(j));return d;}
    private boolean attack(int strength,int i){return strength==4||strength>defense(i);}
    private boolean recruit(int i,int r){return g.site[i]&&!building(i)&&rank[i]+r<=4;}
    private boolean farmSite(int i){for(int j:g.edges[i])if(j>=0&&owner[j]==owner[i]&&(obj[j]==Obj.FARM||obj[j]==Obj.TOWN))return true;return false;}
    private boolean friendly(int i){for(int j:g.edges[i])if(j>=0&&owner[j]==owner[i]&&owner[i]!=NEUTRAL)return true;return false;}
    private int income(int i){return tree(i)?0:obj[i]==Obj.FARM?GameRules.FARM_INCOME+1:1;}
    private int taxes(int i){return rank[i]>0?UPKEEP[rank[i]]:obj[i]==Obj.TOWER?GameRules.TAX_TOWER:obj[i]==Obj.STRONG_TOWER?GameRules.TAX_STRONG_TOWER:0;}
    private int price(int type,Stats stats,int cap){
        switch(type){
            case 5:return GameRules.PRICE_FARM+2*stats.farms[cap];
            case 6:return GameRules.PRICE_TOWER;
            case 7:return GameRules.PRICE_STRONG_TOWER;
            case 8:return GameRules.PRICE_TREE;
            default:return type>=1&&type<=4?GameRules.PRICE_UNIT*type:0;
        }
    }
    private Stats cachedStats;
    private Stats stats(){if(cachedStats==null)cachedStats=new Stats();return cachedStats;}
    final class Stats {
        final int[] lands=new int[cells()],farms=new int[cells()],in=new int[cells()],tax=new int[cells()];
        Stats(){for(int i=0;i<cells();i++){int p=province[i];if(p<0)continue;lands[p]++;if(obj[i]==Obj.FARM)farms[p]++;in[p]+=income(i);tax[p]+=taxes(i);}}
    }
    public static final class Options {
        public final ArrayList<Move>[] byType;
        int count,mask;
        @SuppressWarnings("unchecked") Options(){byType=(ArrayList<Move>[])new ArrayList<?>[NeuralPolicy.ACTIONS];for(int i=0;i<byType.length;i++)byType[i]=new ArrayList<>();}
        void add(Move m){if(++count>MAX_ACTIONS)throw new SearchLimit();byType[m.type].add(m);mask|=1<<m.type;}
        public int mask(){return mask;}
        public int count(){return count;}
    }
    static final class SearchLimit extends RuntimeException {SearchLimit(){super(null,null,false,false);}}

    public Options options(int f){
        Options out=new Options();out.add(Move.end());Stats s=stats();
        // Reusable stamp arrays avoid allocating one visited set per moving unit.
        int n=cells();int[] seen=new int[n],queue=new int[n],depth=new int[n];int stamp=0;
        HashSet<Long> frontier=new HashSet<>();
        for(int i=0;i<n;i++){
            int cap=province[i];if(owner[i]!=f||cap<0)continue;
            if(ready[i]&&rank[i]>0){
                stamp++;queue[0]=i;depth[0]=0;seen[i]=stamp;int tail=1;
                for(int q=0;q<tail;q++){
                    int h=queue[q];if(depth[q]>=GameRules.UNIT_MOVE_LIMIT)continue;
                    for(int j:g.edges[h])if(j>=0&&seen[j]!=stamp){
                        seen[j]=stamp;
                        if(owner[j]==f){
                            if(!building(j)&&rank[i]+rank[j]<=4)out.add(new Move(tree(j)?9:12,i,j));
                            queue[tail]=j;depth[tail++]=depth[q]+1;
                        }else if(attack(rank[i],j))out.add(new Move(owner[j]==NEUTRAL?10:11,i,j));
                    }
                }
            }
            for(int r=1;r<=4;r++)if(money[cap]>=price(r,s,cap)&&recruit(i,r))out.add(new Move(r,cap,i));
            if(g.site[i]&&rank[i]==0&&!tree(i)&&!building(i)){
                if(money[cap]>=price(5,s,cap)&&farmSite(i))out.add(new Move(5,cap,i));
                if(money[cap]>=price(6,s,cap))out.add(new Move(6,cap,i));
                if(money[cap]>=price(7,s,cap))out.add(new Move(7,cap,i));
            }else if(g.site[i]&&obj[i]==Obj.TOWER&&money[cap]>=price(7,s,cap))out.add(new Move(7,cap,i));
            if(g.site[i]&&empty(i)&&money[cap]>=price(8,s,cap))out.add(new Move(8,cap,i));
            for(int j:g.edges[i])if(j>=0&&owner[j]!=f&&frontier.add((long)cap*n+j)){
                for(int r=1;r<=4;r++)if(money[cap]>=price(r,s,cap)&&attack(r,j))out.add(new Move(r,cap,j));
            }
        }
        return out;
    }

    /** Apply a move drawn from this state's legal projection (root moves from the exact live engine).
     * Returns a new independent state; unsupported/inconsistent moves fail closed.
     */
    public SearchBoard child(Move m){
        SearchBoard b=copy();
        return b.apply(m)?b:null;
    }
    private boolean apply(Move m){
        if(m.type==0){nextTurn();actionsTaken++;cachedStats=null;return true;}
        if(m.src<0||m.dst<0||m.src>=cells()||m.dst>=cells()||owner[m.src]!=turn||province[m.src]<0)return false;
        int src=m.src,dst=m.dst,cap=province[src],type=m.type;
        boolean hostile=owner[dst]!=turn;
        if(type>=1&&type<=8){
            if(src!=cap)return false;
            Stats s=stats();int price=price(type,s,cap);
            if(money[cap]<price)return false;
            if(type<=4){
                if(hostile){
                    boolean adjacent=false;for(int j:g.edges[dst])if(j>=0&&province[j]==cap){adjacent=true;break;}
                    if(!adjacent||!attack(type,dst))return false;
                }else if(province[dst]!=cap||!recruit(dst,type))return false;
                money[cap]-=price;
                if(hostile){
                    captureTile(dst);rank[dst]=type;ready[dst]=false;
                }else{
                    boolean wasTree=tree(dst);boolean wasObject=obj[dst]!=0;
                    if(wasTree)money[cap]+=GameRules.TREE_CUT_REWARD;
                    ready[dst]=rank[dst]>0?ready[dst]:!wasObject&&friendly(dst);
                    rank[dst]+=type;obj[dst]=0;
                }
            }else{
                if(hostile||province[dst]!=cap||!g.site[dst]||rank[dst]!=0)return false;
                boolean site=!tree(dst)&&!building(dst);
                if(type==5&&(!site||!farmSite(dst))||type==6&&!site||type==7&&!site&&obj[dst]!=Obj.TOWER||type==8&&!empty(dst))return false;
                money[cap]-=price;
                obj[dst]=type==5?Obj.FARM:type==6?Obj.TOWER:type==7?Obj.STRONG_TOWER:g.water[dst]?Obj.PALM:Obj.PINE;
            }
        }else if(type>=9&&type<=12){
            if(rank[src]<=0||!ready[src]||dst==src||!reachable(src,dst))return false;
            int r=rank[src];boolean wasReady=ready[src];
            if(hostile){
                if(type!=(owner[dst]==NEUTRAL?10:11)||!attack(r,dst))return false;
                rank[src]=0;ready[src]=false;captureTile(dst);rank[dst]=r;ready[dst]=false;
            }else{
                if(type!=(tree(dst)?9:12)||building(dst)||rank[dst]+r>4)return false;
                if(tree(dst)&&province[dst]>=0)money[province[dst]]+=GameRules.TREE_CUT_REWARD;
                boolean merged=rank[dst]>0&&ready[dst]&&wasReady;
                rank[dst]+=r;obj[dst]=0;ready[dst]=merged;rank[src]=0;ready[src]=false;
            }
        }else return false;
        actionsTaken++;cachedStats=null;return true;
    }
    private boolean reachable(int src,int target){
        int[] queue=new int[cells()],depth=new int[cells()];boolean[] seen=new boolean[cells()];
        queue[0]=src;seen[src]=true;int end=1;
        for(int q=0;q<end;q++){
            if(depth[q]>=GameRules.UNIT_MOVE_LIMIT)continue;
            for(int j:g.edges[queue[q]])if(j>=0&&!seen[j]){
                if(j==target)return true;
                seen[j]=true;if(owner[j]!=turn)continue;
                queue[end]=j;depth[end++]=depth[q]+1;
            }
        }
        return false;
    }
    private void captureTile(int dst){
        int old=owner[dst],oldCap=province[dst];owner[dst]=turn;obj[dst]=rank[dst]=0;ready[dst]=false;
        // Rebuild only affected nations. Money belonging to an old province follows
        // its largest remaining connected component, never duplicated on a split.
        rebuild(old,oldCap,dst);province[dst]=-1;rebuild(turn,-1,dst);
    }
    private void rebuild(int f,int removedCap,int capture){
        if(f<0||f==NEUTRAL){if(owner[capture]==NEUTRAL)province[capture]=-1;return;}
        int n=cells();int[] old=province.clone();long[] funds=money.clone();int[] component=new int[n];Arrays.fill(component,-1);
        ArrayList<int[]> parts=new ArrayList<>();int[] queue=new int[n];
        for(int i=0;i<n;i++)if(owner[i]==f&&component[i]<0){
            int id=parts.size();int end=1;queue[0]=i;component[i]=id;
            for(int at=0;at<end;at++)for(int j:g.edges[queue[at]])if(j>=0&&owner[j]==f&&component[j]<0){component[j]=id;queue[end++]=j;}
            parts.add(Arrays.copyOf(queue,end));
        }
        int[] oldBest=new int[n],oldBestSize=new int[n];Arrays.fill(oldBest,-1);
        for(int p=0;p<parts.size();p++){
            int[] part=parts.get(p);if(part.length<2)continue;
            for(int i:part){
                int k=old[i];if(i==capture||k<0)continue;
                if(part.length>oldBestSize[k]){oldBest[k]=p;oldBestSize[k]=part.length;}
            }
        }
        long[] balances=new long[parts.size()];
        for(int k=0;k<n;k++)if(oldBest[k]>=0){balances[oldBest[k]]+=funds[k];money[k]=0;}
        if(removedCap>=0)money[removedCap]=0;
        for(int p=0;p<parts.size();p++){
            int[] part=parts.get(p);
            if(part.length<2){
                int i=part[0];province[i]=-1;money[i]=0;
                if(building(i))obj[i]=obj[i]==Obj.TOWN?(g.water[i]?Obj.PALM:Obj.PINE):0;
                continue;
            }
            int cap=-1;
            for(int i:part)if(obj[i]==Obj.TOWN&&(cap<0||i<cap))cap=i;
            if(cap<0){
                for(int i:part)if(g.site[i]&&empty(i)){cap=i;break;}
                if(cap<0)for(int i:part)if(g.site[i]&&!tower(i)){cap=i;break;}
                if(cap<0)for(int i:part)if(g.site[i]){cap=i;break;}
                if(cap<0)cap=part[0];
            }
            for(int i:part){if(obj[i]==Obj.TOWN&&i!=cap)obj[i]=0;province[i]=cap;money[i]=0;}
            obj[cap]=Obj.TOWN;rank[cap]=0;ready[cap]=false;money[cap]=balances[p];
        }
    }
    private void nextTurn(){
        Arrays.fill(ready,false);
        for(int i=0;i<factions;i++){
            turn=(turn+1)%factions;if(turn==NEUTRAL)continue;
            if(alive(turn))break;
        }
        turnsAdvanced++;
        for(int i=0;i<cells();i++)if(owner[i]==turn){
            ready[i]=rank[i]>0&&friendly(i);
            if(obj[i]==Obj.GRAVE)obj[i]=g.water[i]?Obj.PALM:Obj.PINE;
        }
        Stats s=new Stats();
        for(int cap=0;cap<cells();cap++)if(s.lands[cap]>0&&owner[cap]==turn){
            money[cap]+=s.in[cap]-s.tax[cap];
            // Negative balance kills the province's troops at turn start.
            if(money[cap]<0){money[cap]=0;for(int i=0;i<cells();i++)if(province[i]==cap&&rank[i]>0)starve(i);}
        }
        for(int i=0;i<cells();i++)if(owner[i]==turn&&rank[i]>0&&!friendly(i))starve(i);
    }
    private void starve(int i){rank[i]=0;ready[i]=false;obj[i]=Obj.GRAVE;}
    public boolean alive(int f){for(int i=0;i<cells();i++)if(owner[i]==f&&province[i]>=0)return true;return false;}
    /** Terminal criterion matches training: only one nation with a province. */
    public int winner(){int winner=-1;for(int f=0;f<factions;f++)if(f!=NEUTRAL&&alive(f)){if(winner>=0)return -1;winner=f;}return winner;}
    public double territoryMargin(int f){
        if(!alive(f))return -1;int strongest=0;
        for(int x=0;x<factions;x++)if(x!=f&&x!=NEUTRAL)strongest=Math.max(strongest,land(x));
        return (land(f)-strongest)/(double)cells();
    }

    /** Approximate same neural input schema; historical turn-deltas intentionally zero.
     * Live root observations and candidate features are always supplied by the actual engine.
     */
    static float norm(double v,double s){return NeuralLegalActions.norm(v,s);}
    static float log(double v,double s){return NeuralLegalActions.log(v,s);}
    static final class Nation {
        final int f;int land,provinces,largest,farms,towers,forts,capitals,trees,graves,empty,ready,army,readyStrength,unitCount,maxRank,border,anyBorder,shared,neutralBorder,protectedBorder,fortifiedBorder,exposed,insolvent,neutralCells,enemyCells,firstCap=-1;
        final int[] units=new int[4];long cash,in,tax,unitTax,towerTax,richest,lowest=Long.MAX_VALUE,price;
        Nation(int f){this.f=f;}
    }
    private Nation[] nations(int observer,Stats s){
        Nation[] ns=new Nation[COUNTRIES];for(int f=0;f<COUNTRIES;f++)ns[f]=new Nation(f);
        for(int i=0;i<cells();i++){
            int f=owner[i];if(f==NEUTRAL)continue;Nation v=ns[f];v.land++;
            if(obj[i]==Obj.FARM)v.farms++;else if(obj[i]==Obj.TOWER)v.towers++;else if(obj[i]==Obj.STRONG_TOWER)v.forts++;else if(obj[i]==Obj.TOWN)v.capitals++;else if(tree(i))v.trees++;else if(obj[i]==Obj.GRAVE)v.graves++;
            if(empty(i))v.empty++;
            if(rank[i]>0){v.unitCount++;v.army+=rank[i];v.maxRank=Math.max(v.maxRank,rank[i]);v.units[rank[i]-1]++;if(ready[i]){v.ready++;v.readyStrength+=rank[i];}}
            boolean border=false,shared=false,neutral=false;int threat=0,fort=fort(i);
            for(int j:g.edges[i])if(j>=0){
                if(owner[j]==f){fort=Math.max(fort,fort(j));continue;}
                if(owner[j]==NEUTRAL){neutral=true;continue;}
                border=true;if(owner[j]==observer||f==observer)shared=true;threat=Math.max(threat,Math.max(1,rank[j]));
            }
            if(neutral)v.neutralBorder++;if(neutral||border)v.anyBorder++;if(shared)v.shared++;
            if(border){v.border++;int d=defense(i);if(d>=Math.max(2,threat))v.protectedBorder++;if(fort>=Math.max(2,threat))v.fortifiedBorder++;if(building(i)&&d<threat)v.exposed++;}
            if(province[i]>=0){if(rank[i]>0)v.unitTax+=taxes(i);else if(tower(i))v.towerTax+=taxes(i);}
        }
        HashSet<Long> frontier=new HashSet<>();
        for(int i=0;i<cells();i++)if(province[i]>=0){
            Nation v=ns[owner[i]];int cap=province[i];
            if(i==cap){v.provinces++;v.largest=Math.max(v.largest,s.lands[cap]);v.cash+=money[cap];v.in+=s.in[cap];v.tax+=s.tax[cap];v.price+=price(5,s,cap);v.richest=Math.max(v.richest,money[cap]);int profit=s.in[cap]-s.tax[cap];v.lowest=Math.min(v.lowest,profit);if(money[cap]+profit<0)v.insolvent++;if(v.firstCap<0)v.firstCap=cap;}
            if(owner[i]==observer)for(int j:g.edges[i])if(j>=0&&owner[j]!=observer&&frontier.add((long)cap*cells()+j)){if(owner[j]==NEUTRAL)v.neutralCells++;else v.enemyCells++;}
        }
        return ns;
    }
    public float[] observation(int f,Options options,float[] root,int rootFaction,boolean deep){
        Stats s=stats();Nation[] ns=nations(f,s);Nation v=ns[f];double n=Math.max(1,v.land);
        float[] x=new float[NeuralPolicy.INPUTS];x[0]=1;x[1]=v.ready>0?1:0;x[4]=log(n,9);x[5]=log(v.cash/n,4);x[6]=norm((v.in-v.tax)/n,4);x[7]=norm(v.in/n,5);
        x[8]=norm(v.farms,n);x[9]=norm(v.towers+v.forts,n);x[10]=norm(v.army,2*n);x[11]=norm(v.ready,n);x[12]=norm(v.neutralCells,n);x[13]=norm(v.anyBorder,n);x[14]=norm(v.enemyCells,n);
        x[17]=v.firstCap<0?0:norm(price(5,s,v.firstCap),Math.max(12,v.cash+1));x[20]=norm(v.land,cells());x[22]=log(v.cash,10);x[23]=norm(v.in-v.tax,Math.max(10,n*3));
        if(root!=null){x[34]=root[34];if(f==rootFaction)System.arraycopy(root,35,x,35,7);}
        x[42]=norm(v.unitCount,n);x[43]=norm(v.maxRank,4);x[44]=norm(v.readyStrength,2*n);x[46]=norm(v.provinces,10);x[47]=log(actionsTaken,8);
        for(int i=0;i<7;i++)x[48+i]=log(options.byType[i+1].size(),9);
        for(int i=0;i<4;i++)x[55+i]=log(options.byType[i+9].size(),9);
        x[59]=norm(v.cash/n,10);x[61]=norm(v.army,2*n);x[62]=norm(v.empty,n);
        if(deep)graph(f,x);
        ArrayList<Nation> order=new ArrayList<>();for(Nation a:ns)if(a.f!=NEUTRAL&&(a.land>0||a.f==f))order.add(a);
        order.sort(Comparator.comparingInt((Nation a)->a.f==f?0:1).thenComparingInt(a->-a.shared).thenComparingInt(a->-a.land).thenComparingInt(a->a.f));
        for(int slot=0;slot<order.size()&&slot<NeuralPolicy.COUNTRY_SLOTS;slot++){
            Nation a=order.get(slot);int o=NeuralPolicy.LEGACY_INPUTS+slot*NeuralPolicy.COUNTRY_FEATURES;double z=Math.max(1,a.land);
            x[o]=x[o+1]=1;x[o+2]=norm(a.land,cells());x[o+3]=log(a.provinces,5);x[o+4]=norm(a.largest,z);
            x[o+5]=log(a.cash,14);x[o+6]=log(a.cash/z,7);x[o+7]=log(a.in/z,4);x[o+8]=log(a.tax/z,5);x[o+9]=log((a.in-a.tax)/z,5);x[o+10]=log(a.unitTax/z,5);x[o+11]=log(a.towerTax/z,4);
            x[o+21]=norm(a.farms,z);x[o+22]=norm(a.towers,z);x[o+23]=norm(a.forts,z);x[o+24]=norm(a.capitals,z);x[o+25]=norm(a.trees,z);x[o+26]=norm(a.graves,z);x[o+27]=norm(a.empty,z);
            for(int j=0;j<4;j++)x[o+28+j]=norm(a.units[j],z);
            x[o+32]=norm(a.ready,z);x[o+33]=norm(a.army,4*z);x[o+34]=norm(a.protectedBorder,a.border);x[o+35]=norm(a.fortifiedBorder,a.border);x[o+36]=norm(a.border,z);x[o+37]=norm(a.shared,z);x[o+38]=norm(a.neutralBorder,z);x[o+39]=a.f==f?0:-1;
            x[o+40]=norm(a.insolvent,a.provinces);x[o+41]=log(a.richest,12);x[o+42]=a.lowest==Long.MAX_VALUE?0:log(a.lowest,10);x[o+43]=log(a.price/(double)Math.max(1,a.provinces),8);x[o+51]=norm(a.exposed,z);
        }
        return x;
    }
    private void graph(int f,float[] x){
        int n=land(f);if(n==0)return;
        int[] ids=new int[cells()],rev=new int[n];Arrays.fill(ids,-1);
        int at=0;for(int i=0;i<cells();i++)if(owner[i]==f){ids[i]=at;rev[at++]=i;}
        int[][] edges=new int[n][6];boolean[] frontier=new boolean[n],weak=new boolean[n];
        int borders=0,weakBorder=0,threatSum=0,farms=0,weakFarms=0,capitals=0,weakCapitals=0,forts=0,weakForts=0,pressure=0,readyTotal=0,readyFront=0;
        for(int k=0;k<n;k++){
            int i=rev[k],threat=0;if(ready[i])readyTotal+=rank[i];
            Arrays.fill(edges[k],-1);
            for(int d=0;d<6;d++){int j=g.edges[i][d];if(j<0)continue;if(ids[j]>=0){edges[k][d]=ids[j];continue;}if(owner[j]==NEUTRAL)continue;threat=Math.max(threat,Math.max(1,rank[j]));if(ready[j])pressure+=rank[j];}
            if(threat>0){frontier[k]=true;borders++;threatSum+=threat;weak[k]=defense(i)<Math.max(2,threat);if(weak[k])weakBorder++;if(ready[i])readyFront+=rank[i];}
            if(obj[i]==Obj.FARM){farms++;if(weak[k])weakFarms++;}if(obj[i]==Obj.TOWN){capitals++;if(weak[k])weakCapitals++;}if(tower(i)){forts++;if(weak[k])weakForts++;}
        }
        TerritoryGraph.Result r=TerritoryGraph.analyze(edges,frontier);int cuts=0,weakCuts=0,near=0,deep=0;
        for(int i=0;i<n;i++){if(r.cut[i]){cuts++;if(weak[i])weakCuts++;}if(r.distance[i]>=0&&r.distance[i]<=2)near++;else deep++;}
        x[2]=norm(borders,n);x[3]=norm(weakBorder,borders);x[15]=norm(threatSum,4*Math.max(1,borders));x[16]=norm(weakFarms,farms);x[18]=norm(weakCapitals,capitals);x[19]=norm(weakForts,forts);x[21]=norm(cuts,n);x[27]=norm(weakCuts,cuts);x[28]=norm(near,n);x[31]=norm(deep,n);x[32]=norm(r.largest,n);x[33]=norm(pressure,24*Math.max(1,borders));x[45]=norm(readyFront,readyTotal);
    }
    public float[] features(Move m){
        float[] x=new float[NeuralPolicy.CANDIDATE_FEATURES];x[m.type]=1;if(m.type==0)return x;
        int i=m.dst,src=m.src,f=owner[src],cap=province[src];Stats s=stats();
        x[19+obj[i]]=1;x[27]=norm(g.ix[i],g.width);x[28]=norm(g.iy[i],g.height);x[29]=owner[i]==f?1:owner[i]==NEUTRAL?0:-1;x[30]=norm(defense(i),4);x[31]=norm(rank[i],4);x[32]=ready[i]?1:0;
        x[33]=norm(g.ix[src],g.width);x[34]=norm(g.iy[src],g.height);x[37]=norm(Math.abs(g.ix[src]-g.ix[i])+Math.abs(g.iy[src]-g.iy[i]),g.width+g.height);x[51]=norm(defense(src),4);
        if(m.type>=9){x[35]=norm(rank[src],4);x[36]=ready[src]?1:0;}
        for(int j:g.edges[i])if(j>=0){
            if(owner[j]==f){x[42]+=1f/6;x[46]=Math.max(x[46],norm(rank[j],4));if(tower(j))x[47]=Math.max(x[47],obj[j]==Obj.STRONG_TOWER?1:2f/3);if(obj[j]==Obj.FARM)x[48]+=1f/6;if(obj[j]==Obj.TOWN)x[49]+=1f/6;}
            else if(owner[j]==NEUTRAL)x[43]+=1f/6;else{x[44]+=1f/6;x[45]=Math.max(x[45],norm(rank[j],4));}
            if(tree(j))x[52]+=1f/6;
        }
        x[54]=norm(owner[i],16);if(cap>=0){x[38]=log(money[cap],10);x[39]=norm((s.in[cap]-s.tax[cap])/(double)Math.max(1,s.lands[cap]),4);x[40]=log(s.lands[cap],10);x[41]=norm(price(m.type,s,cap),Math.max(1,money[cap]));x[50]=norm(Math.abs(g.ix[i]-g.ix[cap])+Math.abs(g.iy[i]-g.iy[cap]),g.width+g.height);x[53]=norm(s.in[cap]/(double)Math.max(1,s.lands[cap]),5);x[55]=norm(price(5,s,cap),Math.max(1,money[cap]));}
        return x;
    }
}
