package yio.tro.antiyoy.ai.master;

import java.util.ArrayDeque;
import java.util.IdentityHashMap;
import yio.tro.antiyoy.ai.*;
import yio.tro.antiyoy.gameplay.*;
import yio.tro.antiyoy.gameplay.diplomacy.*;
import yio.tro.antiyoy.gameplay.rules.GameRules;

/** Bounded multi-source reachability, one snapshot per national turn. Avoid hidden economic data under fog. */
final class OpponentForecast {
    final int own;
    final AiDoctrine doctrine;
    final GameController gc;
    final IdentityHashMap<Hex,Integer> immediate=new IdentityHashMap<>(), future=new IdentityHashMap<>();
    final int[] lands, army, previous, cash, profit;
    boolean observed;
    private final IdentityHashMap<Hex,Double> risks=new IdentityHashMap<>();
    void invalidateRisk(){risks.clear();}
    void release(){immediate.clear();future.clear();risks.clear();}
    OpponentForecast(GameController gc,int own,AiDoctrine doctrine) {
        this.gc=gc;this.own=own;this.doctrine=doctrine;
        int n=GameRules.fractionsQuantity;
        lands=new int[n];army=new int[n];previous=new int[n];cash=new int[n];profit=new int[n];
    }
    void update() {
        System.arraycopy(lands,0,previous,0,lands.length);
        java.util.Arrays.fill(lands,0);java.util.Arrays.fill(army,0);
        java.util.Arrays.fill(cash,0);java.util.Arrays.fill(profit,0);
        immediate.clear();future.clear();
        for(Hex h:gc.fieldManager.activeHexes) {
            if(h.fraction<0||h.fraction>=lands.length||h.fraction==GameRules.NEUTRAL_FRACTION)continue;
            lands[h.fraction]++;
            if(h.containsUnit())army[h.fraction]+=h.unit.strength;
        }
        // Economic capacity is inferred from land, never the rival's private treasury.
        for(int i=0;i<lands.length;i++) if(i!=own) {
            cash[i]=Math.min(40,lands[i]);profit[i]=Math.max(0,lands[i]-army[i]*2);
            if(!observed)previous[i]=lands[i];
        }
        observed=true;
        for(int strength=1;strength<=4;strength++){
            IdentityHashMap<Hex,Integer> visited=new IdentityHashMap<>();
            ArrayDeque<Hex> queue=new ArrayDeque<>();
            for(Hex h:gc.fieldManager.activeHexes) {
                if(h.fraction==own||h.fraction==GameRules.NEUTRAL_FRACTION||!h.containsUnit()||h.unit.strength!=strength)continue;
                if(GameRules.fogOfWarEnabled){
                    boolean visible=false;
                    for(int d=0;d<6;d++){Hex n=h.getAdjacentHex(d);if(n!=null&&n.active&&n.fraction==own){visible=true;break;}}
                    if(!visible)continue;
                }
                visited.put(h,0);queue.add(h);
            }
            while(!queue.isEmpty()){
                Hex h=queue.removeFirst();int depth=visited.get(h);
                if(depth<=Math.min(3,doctrine.radius)) immediate.put(h,Math.max(strength,immediate.getOrDefault(h,0)));
                future.put(h,Math.max(strength,future.getOrDefault(h,0)));
                if(depth>=doctrine.radius)continue;
                for(int d=0;d<6;d++){
                    Hex n=h.getAdjacentHex(d);
                    if(n==null||!n.active||n.fraction!=h.fraction||visited.containsKey(n))continue;
                    visited.put(n,depth+1);queue.addLast(n);
                }
            }
        }
    }
    double tension(int enemy){
        if(!GameRules.diplomacyEnabled)return 1;
        DiplomaticEntity me=gc.fieldManager.diplomacyManager.getEntity(own), other=gc.fieldManager.diplomacyManager.getEntity(enemy);
        if(me==null||other==null)return .4;
        int relation=me.getRelation(other);
        if(relation==DiplomaticRelation.ENEMY)return 1;
        if(relation==DiplomaticRelation.FRIEND)return .10;
        return .25+.24*AiPersonality.forFaction(GameRules.aiSeed,enemy,GameRules.aiStyle).aggression;
    }
    double risk(Hex h){
        Double known=risks.get(h);if(known!=null)return known;
        double worst=0, total=0;
        for(int d=0;d<6;d++){
            Hex n=h.getAdjacentHex(d);
            if(n==null||!n.active||n.fraction==own||n.fraction==GameRules.NEUTRAL_FRACTION||n.fraction<0||n.fraction>=lands.length)continue;
            int f=n.fraction, now=n.containsUnit()?n.unit.strength:0;
            now=Math.max(now,immediate.getOrDefault(n,0));
            int later=future.getOrDefault(n,0);
            int recruit=Math.min(4,Math.max(1,(cash[f]+profit[f])/12));
            double r=doctrine.threat(now,later,recruit,tension(f),Math.min(8,lands[f]-previous[f]));
            worst=Math.max(worst,r);total+=r;
        }
        double result=Math.min(7,worst+.08*total);risks.put(h,result);return result;
    }
    double exposure(Hex h) {return Math.max(0,risk(h)-h.getDefenseNumber());}
    double towerGain(Hex h,int level){
        double gain=coverage(h,level);
        for(int d=0;d<6;d++){Hex n=h.getAdjacentHex(d);if(n!=null&&n.active&&n.fraction==own)gain+=coverage(n,level);}
        return gain;
    }
    private double coverage(Hex h,int level){
        double threat=risk(h);int old=h.aiData.solidDefense;
        if(threat<.4||old>=level)return 0;
        double value=h.objectInside==Obj.TOWN?2.3:h.objectInside==Obj.FARM?1.5:1;
        return value*Math.min(level-old,Math.max(0,threat-old+.65));
    }
}
