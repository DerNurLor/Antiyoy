package yio.tro.antiyoy.ai.neural;

import yio.tro.antiyoy.gameplay.*;
import yio.tro.antiyoy.gameplay.diplomacy.*;
import yio.tro.antiyoy.gameplay.rules.GameRules;
import java.util.IdentityHashMap;

/** Reward only a building that was actually threatened by an adjacent opposing unit,
 * had sufficient defense at the end of our turn, and survived until our next turn.
 * No rewards for putting towers on quiet interior tiles or failed/illegal attack clicks.
 */
public final class BuildingDefense {
    private final IdentityHashMap<Hex,Integer>[] guarded;
    @SuppressWarnings("unchecked")
    public BuildingDefense(int n){
        guarded=(IdentityHashMap<Hex,Integer>[])new IdentityHashMap<?,?>[n];
        for(int i=0;i<n;i++)guarded[i]=new IdentityHashMap<>();
    }
    public void survived(int faction,TrainingEvents events){
        if(faction<0||faction>=guarded.length)return;
        for(java.util.Map.Entry<Hex,Integer> item:guarded[faction].entrySet()){
            Hex h=item.getKey();int obj=item.getValue();
            if(h.active&&h.fraction==faction&&(h.objectInside==obj||obj==Obj.TOWER&&h.objectInside==Obj.STRONG_TOWER))
                events.protect(faction,obj);
        }
        guarded[faction].clear();
    }
    public void remember(GameController gc,int faction){
        if(faction<0||faction>=guarded.length)return;
        IdentityHashMap<Hex,Integer> buildings=guarded[faction];buildings.clear();
        DiplomaticEntity me=GameRules.diplomacyEnabled?gc.fieldManager.diplomacyManager.getEntity(faction):null;
        for(Province p:gc.fieldManager.provinces){
            if(p.getFraction()!=faction)continue;
            for(Hex h:p.hexList){
                if(!h.containsBuilding())continue;
                int threat=0;
                for(int d=0;d<6;d++){
                    Hex x=h.getAdjacentHex(d);
                    if(x==null||!x.active||x.fraction==faction||x.fraction==GameRules.NEUTRAL_FRACTION||!x.containsUnit())continue;
                    if(me!=null){
                        DiplomaticEntity other=gc.fieldManager.diplomacyManager.getEntity(x.fraction);
                        if(other!=null&&me.getRelation(other)!=DiplomaticRelation.ENEMY)continue;
                    }
                    threat=Math.max(threat,x.unit.strength);
                }
                if(threat>0&&h.getDefenseNumber()>=threat)buildings.put(h,h.objectInside);
            }
        }
    }
}
