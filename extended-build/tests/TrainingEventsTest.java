import yio.tro.antiyoy.ai.neural.TrainingEvents;
import static yio.tro.antiyoy.ai.neural.TrainingEvents.Kind.*;
public class TrainingEventsTest {
    static void check(boolean b){if(!b)throw new AssertionError();}
    public static void main(String[] args){
        TrainingEvents e=new TrainingEvents(3,TrainingEvents.defaults());
        e.capture(1,0,false,6,3);check(e.count(0,ENEMY_CAPTURE)==0);
        e.start();e.capture(1,0,false,6,3);
        check(e.count(0,ENEMY_CAPTURE)==1&&e.count(1,TERRITORY_LOSS)==1);
        check(e.count(0,ENEMY_FARM)==1&&e.count(1,FARM_LOSS)==1);
        check(e.count(0,ENEMY_UNIT)==3&&e.count(1,UNIT_LOSS)==3);
        check(e.raw(0)>0&&e.raw(1)<0);
        e.capture(7,0,true,1,0);check(e.count(0,NEUTRAL_CAPTURE)==1&&e.count(0,TREE_CLEAR)==1);
        e.capture(0,0,false,3,4);check(e.count(0,CAPITAL_LOSS)==0&&e.count(0,UNIT_LOSS)==0);
        e.add(0,FORT_UPGRADE,1);e.protect(0,7);check(e.count(0,FORT_PROTECT)==1&&e.count(0,TOWER_LOSS)==0);
        double expected=3*Math.tanh(e.raw(0)/3);check(Math.abs(e.drain(0)-expected)<1e-10);
        check(e.drain(0)==0&&e.drain(1)<0);check(e.count(1,FARM_LOSS)==1);
        double[] weights=TrainingEvents.defaults();weights[FARM_LOSS.ordinal()]=0;
        TrainingEvents custom=new TrainingEvents(2,weights);custom.start();custom.loseBuilding(0,6);check(custom.count(0,FARM_LOSS)==1&&custom.drain(0)==0);
        System.out.println("ACTUAL EVENT REWARD TEST PASS");
    }
}
