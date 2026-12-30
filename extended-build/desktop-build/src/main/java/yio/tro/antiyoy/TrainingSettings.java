package yio.tro.antiyoy;

import com.badlogic.gdx.utils.JsonReader;
import com.badlogic.gdx.utils.JsonValue;
import yio.tro.antiyoy.ai.neural.TrainingReward;
import yio.tro.antiyoy.ai.neural.TrainingEvents;
import java.util.Arrays;

final class TrainingSettings {
    final String name,rules,opponents;
    final boolean diplomacy,fog;
    final int[] maps,factions;
    final TrainingReward reward;
    final double[] eventWeights;
    TrainingSettings(boolean large){
        String raw=System.getenv("NEURAL_TRAIN_PROFILE");
        JsonValue p=new JsonReader().parse(raw==null?"{}":raw);
        name=p.getString("name","balanced");rules=p.getString("rules","classic");opponents=p.getString("opponents","mixed");
        if(!Arrays.asList("balanced","economy","defense","war","custom","autonomous").contains(name)||
           !Arrays.asList("classic","extended","mixed").contains(rules)||
           !Arrays.asList("mixed","self-play","grandmaster","autonomous").contains(opponents))throw new IllegalArgumentException("Invalid training setting");
        diplomacy=p.getBoolean("diplomacy",false);fog=p.getBoolean("fog",false);
        if(diplomacy)throw new IllegalArgumentException("Fully learned policy currently supports games without diplomacy");
        maps=p.has("maps")?p.get("maps").asIntArray():large?new int[]{1,2,4,9,16}:new int[]{1,2,4};
        factions=p.has("factions")?p.get("factions").asIntArray():new int[]{2,4,6};
        if(maps.length==0||factions.length==0)throw new IllegalArgumentException("Empty map or faction selection");
        for(int m:maps)if(!Arrays.asList(1,2,4,9,16,36,64).contains(m))throw new IllegalArgumentException("Invalid map");
        for(int f:factions)if(f<2||f>6)throw new IllegalArgumentException("Invalid faction count");
        JsonValue events=p.get("events");eventWeights=TrainingEvents.defaults();
        if(events!=null)for(TrainingEvents.Kind k:TrainingEvents.KINDS)eventWeights[k.ordinal()]=events.getDouble(k.key(),eventWeights[k.ordinal()]);
        JsonValue r=p.get("reward");
        reward=r==null?TrainingReward.balanced():new TrainingReward(r.getDouble("territory"),r.getDouble("farms"),r.getDouble("economy"),
            r.getDouble("defense"),r.getDouble("military"),r.getDouble("combat"),r.getDouble("victory"),r.getDouble("farm_target"));
        if(opponents.equals("autonomous")){
            if(!name.equals("autonomous")||p.getInt("teacher_games",0)!=0||p.getBoolean("auto_experiments",false)
                ||reward.territory!=.6||reward.victory!=4||reward.farmTarget!=.18||reward.farms!=0
                ||reward.economy!=0||reward.defense!=0||reward.military!=0||reward.combat!=0)
                throw new IllegalArgumentException("Invalid autonomous rewards");
            for(double w:eventWeights)if(w!=0)throw new IllegalArgumentException("Autonomous event rewards must be zero");
        }else if(name.equals("autonomous"))throw new IllegalArgumentException("Invalid autonomous opponents");
    }
}
