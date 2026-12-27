package yio.tro.antiyoy.ai.neural;

import java.util.Locale;

/** Real engine events. Positive coefficients are points per actual event; losses have a negative sign.
 * Unit events are counted in strength points, not number of purchases/merges.
 */
public final class TrainingEvents {
    public enum Kind {
        NEUTRAL_CAPTURE(.035), ENEMY_CAPTURE(.10), TERRITORY_LOSS(-.14),
        FARM_BUILD(.10), TOWER_BUILD(.12), FORT_BUILD(.19), FORT_UPGRADE(.10),
        FARM_LOSS(-.24), TOWER_LOSS(-.28), FORT_LOSS(-.42), CAPITAL_LOSS(-.55),
        ENEMY_FARM(.12), ENEMY_TOWER(.14), ENEMY_FORT(.22), ENEMY_CAPITAL(.30),
        RECRUIT(.015), UNIT_LOSS(-.07), ENEMY_UNIT(.12), STARVATION(-.11), BANKRUPTCY(-.35),
        TREE_CLEAR(.025), FARM_PROTECT(.06), TOWER_PROTECT(.07), FORT_PROTECT(.09), CAPITAL_PROTECT(.08),
        PROVINCE_MERGE(.09), PROVINCE_SPLIT(-.13), TRANSFER_IN(.025), TRANSFER_OUT(-.035);
        public final double signedDefault;
        Kind(double signedDefault){this.signedDefault=signedDefault;}
        public String key(){return name().toLowerCase(Locale.ROOT);}
    }
    public static final Kind[] KINDS=Kind.values();
    public static double[] defaults(){
        double[] a=new double[KINDS.length];for(Kind k:KINDS)a[k.ordinal()]=Math.abs(k.signedDefault);return a;
    }
    private final long[][] counts,pending;
    private final double[] weights;
    private final double[] applied;
    private boolean enabled;
    public TrainingEvents(int factions,double[] weights){
        if(weights.length!=KINDS.length)throw new IllegalArgumentException("Invalid event weight dimensions");
        this.weights=weights.clone();
        for(double w:weights)if(!Double.isFinite(w)||w<0||w>10)throw new IllegalArgumentException("Invalid event weight");
        counts=new long[factions][KINDS.length];pending=new long[factions][KINDS.length];applied=new double[factions];
    }
    public void start(){enabled=true;}
    public boolean active(){return enabled;}
    public void pause(){enabled=false;}
    private boolean valid(int f){return enabled&&f>=0&&f<counts.length;}
    public void add(int f,Kind k,int amount){
        if(!valid(f)||amount<=0)return;counts[f][k.ordinal()]+=amount;pending[f][k.ordinal()]+=amount;
    }
    public void capture(int old,int now,boolean neutral,int object,int strength){
        if(!enabled||old==now||!valid(now))return;
        add(now,neutral?Kind.NEUTRAL_CAPTURE:Kind.ENEMY_CAPTURE,1);
        if(!neutral&&valid(old)){
            add(old,Kind.TERRITORY_LOSS,1);loseBuilding(old,object);destroyBuilding(now,object);
            add(old,Kind.UNIT_LOSS,strength);add(now,Kind.ENEMY_UNIT,strength);
        }
        if(object==1||object==2)add(now,Kind.TREE_CLEAR,1);
    }
    // Obj uses TOWN=3, TOWER=4, FARM=6, STRONG_TOWER=7; these IDs are the ruleset's stable format.
    public void loseBuilding(int f,int object){
        if(object==3)add(f,Kind.CAPITAL_LOSS,1);
        if(object==4)add(f,Kind.TOWER_LOSS,1);
        if(object==6)add(f,Kind.FARM_LOSS,1);
        if(object==7)add(f,Kind.FORT_LOSS,1);
    }
    public void destroyBuilding(int f,int object){
        if(object==3)add(f,Kind.ENEMY_CAPITAL,1);
        if(object==4)add(f,Kind.ENEMY_TOWER,1);
        if(object==6)add(f,Kind.ENEMY_FARM,1);
        if(object==7)add(f,Kind.ENEMY_FORT,1);
    }
    public void protect(int f,int object){
        if(object==3)add(f,Kind.CAPITAL_PROTECT,1);
        if(object==4)add(f,Kind.TOWER_PROTECT,1);
        if(object==6)add(f,Kind.FARM_PROTECT,1);
        if(object==7)add(f,Kind.FORT_PROTECT,1);
    }
    public double raw(int f){
        if(f<0||f>=counts.length)return 0;double sum=0;
        for(Kind k:KINDS)sum+=Math.copySign(weights[k.ordinal()],k.signedDefault)*counts[f][k.ordinal()];return sum;
    }
    /** Once per country transition, preserve both gains and losses; smooth saturation prevents
     * giant maps or reward spam from overwhelming the critic. */
    public double drain(int f){
        if(!valid(f))return 0;double sum=0;
        for(Kind k:KINDS){int i=k.ordinal();sum+=Math.copySign(weights[i],k.signedDefault)*pending[f][i];pending[f][i]=0;}
        double result=3*Math.tanh(sum/3);applied[f]+=result;return result;
    }
    public long count(int f,Kind k){return f>=0&&f<counts.length?counts[f][k.ordinal()]:0;}
    public double applied(int f){return f>=0&&f<applied.length?applied[f]:0;}
    public String json(int f){
        StringBuilder b=new StringBuilder("{");
        for(Kind k:KINDS){if(k.ordinal()>0)b.append(',');b.append('"').append(k.key()).append("\":").append(count(f,k));}
        return b.append(",\"raw_points\":").append(raw(f)).append(",\"applied_points\":").append(applied(f)).append('}').toString();
    }
}
