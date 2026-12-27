package yio.tro.antiyoy.gameplay;

import java.util.*;
import yio.tro.antiyoy.ai.neural.NeuralPolicy;
import yio.tro.antiyoy.gameplay.rules.*;

/** Legal options, not a strategy: no evaluation, desired targets or automatic tactics. */
public final class NeuralLegalActions {
    public static final int END=0, FARM=5, TOWER=6, FORT=7, TREE=8, CUT=9, NEUTRAL=10, ATTACK=11, MOVE=12, TAX=13, BORROW=17, REPAY=18;
    public static final class Stats {
        public final Province province;
        public final Hex capital;
        public final int land,cash,profit,income,farmPrice;
        Stats(Province p){province=p;capital=p.getCapital();land=p.hexList.size();cash=p.money;profit=p.getProfit();income=p.getIncome();farmPrice=p.getCurrentFarmPrice();}
    }
    public static final class Action {
        public final int type;
        public final Stats stats;
        public final Unit unit;
        public final Hex target;
        Action(int type,Stats stats,Unit unit,Hex target){this.type=type;this.stats=stats;this.unit=unit;this.target=target;}
        public Hex source(){return unit!=null?unit.currentHex:stats==null?null:stats.capital;}
        public String description(){return type+":"+(source()==null?"-":source().index1+","+source().index2)+"->"+(target==null?"-":target.index1+","+target.index2);}
        public float[] features(GameController gc,int f){
            float[] x=new float[NeuralPolicy.CANDIDATE_FEATURES];x[type]=1;
            Hex s=source(),h=target;
            double width=Math.max(1,gc.fieldManager.fWidth),height=Math.max(1,gc.fieldManager.fHeight);
            if(h!=null){
                x[19+Math.max(0,Math.min(7,h.objectInside))]=1;
                x[27]=norm(h.index1,width);x[28]=norm(h.index2,height);
                x[29]=h.fraction==f?1:h.fraction==GameRules.NEUTRAL_FRACTION?0:-1;
                x[30]=norm(h.getDefenseNumber(),4);x[31]=h.containsUnit()?norm(h.unit.strength,4):0;x[32]=h.containsUnit()&&h.unit.isReadyToMove()?1:0;
                for(int d=0;d<6;d++){
                    Hex n=h.getAdjacentHex(d);if(n==null||!n.active)continue;
                    if(n.fraction==f){x[42]+=1f/6;if(n.containsUnit())x[46]=Math.max(x[46],norm(n.unit.strength,4));if(n.containsTower())x[47]=Math.max(x[47],n.objectInside==Obj.STRONG_TOWER?1:2f/3);if(n.objectInside==Obj.FARM)x[48]+=1f/6;if(n.objectInside==Obj.TOWN)x[49]+=1f/6;}
                    else if(n.fraction==GameRules.NEUTRAL_FRACTION)x[43]+=1f/6;
                    else{x[44]+=1f/6;if(n.containsUnit())x[45]=Math.max(x[45],norm(n.unit.strength,4));}
                    if(n.containsTree())x[52]+=1f/6;
                }
                x[54]=norm(h.fraction,16);
                if(stats!=null){Hex cap=stats.capital;if(cap!=null)x[50]=norm(Math.abs(h.index1-cap.index1)+Math.abs(h.index2-cap.index2),width+height);}
            }
            if(s!=null){x[33]=norm(s.index1,width);x[34]=norm(s.index2,height);x[51]=norm(s.getDefenseNumber(),4);if(h!=null)x[37]=norm(Math.abs(s.index1-h.index1)+Math.abs(s.index2-h.index2),width+height);}
            if(unit!=null){x[35]=norm(unit.strength,4);x[36]=unit.isReadyToMove()?1:0;}
            if(stats!=null){
                x[38]=log(stats.cash,10);x[39]=norm((double)stats.profit/Math.max(1,stats.land),4);x[40]=log(stats.land,10);
                int price=type>=1&&type<=4?GameRules.PRICE_UNIT*type:type==FARM?stats.farmPrice:type==TOWER?GameRules.PRICE_TOWER:type==FORT?GameRules.PRICE_STRONG_TOWER:type==TREE?GameRules.PRICE_TREE:0;
                x[41]=norm(price,Math.max(1,stats.cash));x[53]=norm((double)stats.income/Math.max(1,stats.land),5);x[55]=norm(stats.farmPrice,Math.max(1,stats.cash));
            }
            return x;
        }
    }
    public static float norm(double v,double scale){return (float)Math.max(-1,Math.min(1,v/Math.max(1,scale)));}
    public static float log(double v,double scale){return norm(Math.signum(v)*Math.log1p(Math.abs(v)),scale);}
    public static final class Options {
        public final ArrayList<Action>[] byType;
        public final ArrayList<Stats> provinces=new ArrayList<>();
        public int mask,land,farms,towers,army,units,ready,empty,border,enemy,neutral,readyStrength,maxUnit;
        public long cash,profit,income;
        @SuppressWarnings("unchecked") Options(){byType=(ArrayList<Action>[])new ArrayList<?>[NeuralPolicy.ACTIONS];for(int i=0;i<byType.length;i++)byType[i]=new ArrayList<>();}
        void add(int type,Stats p,Unit u,Hex h){mask|=1<<type;byType[type].add(new Action(type,p,u,h));}
    }
    private static boolean buildSite(Hex h){return h.canContainObjects&&!h.containsUnit()&&!h.containsTree()&&!h.containsBuilding();}
    private static boolean recruitSite(GameController gc,Hex h,int rank){return h.canContainObjects&&!h.containsBuilding()&&(!h.containsUnit()||gc.canMergeUnits(rank,h.unit.strength));}
    private static ArrayList<Hex> moves(GameController gc,Unit u){
        ArrayList<Hex> out=new ArrayList<>(),queue=new ArrayList<>();ArrayList<Integer> depths=new ArrayList<>();
        Set<Hex> visited=Collections.newSetFromMap(new IdentityHashMap<Hex,Boolean>());
        Hex start=u.currentHex;int f=u.getFraction();queue.add(start);depths.add(0);visited.add(start);
        for(int i=0;i<queue.size();i++){
            Hex h=queue.get(i);int depth=depths.get(i);if(depth>=GameRules.UNIT_MOVE_LIMIT)continue;
            for(int d=0;d<6;d++){
                Hex n=h.getAdjacentHex(d);if(n==null||!n.active||!visited.add(n))continue;
                if(n.fraction==f){if(u.canMoveToFriendlyHex(n))out.add(n);queue.add(n);depths.add(depth+1);}
                else if(gc.canUnitAttackHex(u.strength,f,n))out.add(n);
            }
        }
        return out;
    }
    public static Options enumerate(GameController gc,int f,boolean fiscalUsed,boolean loanUsed){
        Options o=new Options();o.add(END,null,null,null);
        for(Province p:gc.fieldManager.provinces){
            if(p.getFraction()!=f)continue;
            Stats s=new Stats(p);o.provinces.add(s);o.land+=s.land;o.cash+=s.cash;o.profit+=s.profit;o.income+=s.income;
            boolean[] ranks=new boolean[5];for(int rank=1;rank<=4;rank++)ranks[rank]=p.canBuildUnit(rank);
            Set<Hex> frontier=Collections.newSetFromMap(new IdentityHashMap<Hex,Boolean>());
            for(Hex h:p.hexList){
                if(h.isFree())o.empty++;
                if(h.objectInside==Obj.FARM)o.farms++;
                if(h.containsTower())o.towers++;
                if(h.containsUnit()){
                    Unit u=h.unit;o.units++;o.army+=u.strength;o.maxUnit=Math.max(o.maxUnit,u.strength);
                    if(u.isReadyToMove()){o.ready++;o.readyStrength+=u.strength;
                        for(Hex n:moves(gc,u))o.add(n.fraction==f?(n.containsTree()?CUT:MOVE):n.fraction==GameRules.NEUTRAL_FRACTION?NEUTRAL:ATTACK,s,u,n);
                    }
                }
                for(int rank=1;rank<=4;rank++)if(ranks[rank]&&recruitSite(gc,h,rank))o.add(rank,s,null,h);
                if(buildSite(h)){
                    if(s.cash>=s.farmPrice&&MoveZoneDetection.canBuildFarmOnHex(h))o.add(FARM,s,null,h);
                    if(p.hasMoneyForTower())o.add(TOWER,s,null,h);
                    if(p.hasMoneyForStrongTower())o.add(FORT,s,null,h);
                }else if(h.canContainObjects&&h.objectInside==Obj.TOWER&&p.hasMoneyForStrongTower())o.add(FORT,s,null,h);
                if(h.canContainObjects&&h.isFree()&&p.hasMoneyForTree())o.add(TREE,s,null,h);
                boolean border=false;for(int d=0;d<6;d++){Hex n=h.getAdjacentHex(d);if(n!=null&&n.active&&n.fraction!=f){frontier.add(n);border=true;}}
                if(border)o.border++;
            }
            for(Hex h:frontier){
                if(h.fraction==GameRules.NEUTRAL_FRACTION)o.neutral++;else o.enemy++;
                for(int rank=1;rank<=4;rank++)if(ranks[rank]&&gc.canUnitAttackHex(rank,f,h))o.add(rank,s,null,h);
            }
        }
        if(!fiscalUsed&&GameRules.usesResourceEconomy()&&!o.provinces.isEmpty()){
            int current=FiscalPolicy.get(GameRules.fiscalPolicyCode,f);
            for(int i=0;i<3;i++)if(i!=current)o.add(TAX+i,null,null,null);
        }
        if(!loanUsed&&GameRules.usesNationalEconomy()){
            CountryLedger ledger=GameRules.countryLedger;
            for(Stats s:o.provinces){
                if(ledger.creditRoom(f,o.land)>0&&s.cash<Integer.MAX_VALUE)o.add(BORROW,s,null,null);
                if(ledger.debt(f)>0&&s.cash>0)o.add(REPAY,s,null,null);
            }
        }
        return o;
    }
    /** The options were computed from the current state immediately before execution. */
    public static boolean execute(GameController gc,int f,Action a){
        Province p=a.stats==null?null:a.stats.province;Hex h=a.target;
        if(!gc.isCurrentTurn(f))return false;
        if(a.type==END)return true;
        if(a.type>=TAX&&a.type<TAX+3)return gc.changeFiscalPolicy(f,a.type-TAX,false);
        if(p==null||p.getFraction()!=f||!gc.fieldManager.provinces.contains(p))return false;
        if(a.type==BORROW||a.type==REPAY)return gc.changeBankLoan(p,a.type==BORROW,false);
        if(h==null||!h.active)return false;
        if(a.type>=1&&a.type<=4){
            if(!p.canBuildUnit(a.type))return false;
            if(h.fraction==f){if(!p.hexList.contains(h)||!recruitSite(gc,h,a.type))return false;}
            else{
                boolean adjacent=false;for(int d=0;d<6;d++){Hex n=h.getAdjacentHex(d);if(n!=null&&n.active&&n.fraction==f&&p.hexList.contains(n)){adjacent=true;break;}}
                if(!adjacent||!gc.canUnitAttackHex(a.type,f,h))return false;
            }
            return gc.fieldManager.buildUnit(p,h,a.type);
        }
        if(a.unit!=null){
            Unit u=a.unit;Hex old=u.currentHex;
            if(!u.isReadyToMove()||u.getFraction()!=f||old.unit!=u||!moves(gc,u).contains(h))return false;
            gc.moveUnit(u,h,p);return old.unit!=u&&h.containsUnit()&&h.fraction==f;
        }
        if(h.fraction!=f||!p.hexList.contains(h))return false;
        switch(a.type){
            case FARM:return buildSite(h)&&gc.fieldManager.buildFarm(p,h);
            case TOWER:return buildSite(h)&&gc.fieldManager.buildTower(p,h);
            case FORT:return (buildSite(h)||h.objectInside==Obj.TOWER)&&gc.fieldManager.buildStrongTower(p,h);
            case TREE:return h.isFree()&&h.canContainObjects&&gc.fieldManager.buildTree(p,h);
            default:return false;
        }
    }
}
