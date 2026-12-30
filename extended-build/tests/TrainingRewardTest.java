import yio.tro.antiyoy.ai.neural.TrainingReward;
public class TrainingRewardTest {
    static void check(boolean v){if(!v)throw new AssertionError();}
    static TrainingReward.State country(){
        TrainingReward.State s=new TrainingReward.State(100);s.land=30;s.provinces=1;s.profit=10;s.cash=35;s.borderWeight=20;s.enemyLand=40;s.enemyArmy=10;return s;
    }
    public static void main(String[] args){
        TrainingReward r=TrainingReward.balanced();
        TrainingReward.State a=country(),b=country();
        b.farms=5;check(r.potential(b)>r.potential(a));double developed=r.potential(b);b.farms=15;check(r.potential(b)-developed<.2);
        b=country();b.fortifiedWeight=15;b.protectedWeight=15;check(r.potential(b)>r.potential(a));
        b=country();b.profit=-30;b.cash=0;b.insolvent=1;b.army=20;check(r.potential(b)<r.potential(a));
        b=country();b.enemyArmy=5;b.enemyLand=35;check(r.combatReward(a,b)>0);
        b=country();b.land=20;a.army=5;b.army=1;check(r.combatReward(a,b)<0);
        check(r.terminal(a,true,2)>r.terminal(a,false,2));
        TrainingReward.State good=country(),redundant=country(),exposed=country();
        good.towers=3;good.usefulFortCoverage=12;good.fortifiedWeight=12;good.protectedWeight=12;good.farms=5;
        redundant.towers=9;redundant.usefulFortCoverage=12;redundant.fortifiedWeight=12;redundant.protectedWeight=12;redundant.farms=5;
        exposed.towers=3;exposed.usefulFortCoverage=12;exposed.fortifiedWeight=12;exposed.protectedWeight=12;exposed.farms=5;exposed.exposedFarmWeight=4;
        check(r.potential(good)>r.potential(redundant));
        check(r.potential(good)>r.potential(exposed));
        check(TrainingReward.quality(good)==TrainingReward.quality(redundant));
        check(TrainingReward.quality(good)==TrainingReward.quality(exposed));
        TrainingReward.State stable=country(),risky=country();
        stable.army=risky.army=12;
        risky.liquidityRiskLand=15;risky.riskyArmy=8;
        check(r.potential(stable)>r.potential(risky));
        check(stable.economic()==risky.economic()&&stable.armyReady()==risky.armyReady());
        check(TrainingReward.quality(stable)==TrainingReward.quality(risky));
        stable.priorityBorderWeight=risky.priorityBorderWeight=30;
        stable.priorityFortCoverage=20;risky.exposedAssetWeight=10;
        check(stable.strategicPlacement()>risky.strategicPlacement());
        check(TrainingReward.quality(stable)==TrainingReward.quality(risky));
        TrainingReward.State threatened=country(),protectedState=country();
        threatened.criticalThreatWeight=protectedState.criticalThreatWeight=3;
        protectedState.criticalProtectedWeight=3;
        check(r.potential(protectedState)>r.potential(threatened));
        check(r.potential(protectedState)==r.potential(country()));
        check(TrainingReward.quality(protectedState)==TrainingReward.quality(threatened));
        TrainingReward auto=new TrainingReward(.6,0,0,0,0,0,4,.18);
        check(auto.potential(good)==auto.potential(exposed));
        check(auto.combatReward(good,exposed)==0);
        check(auto.autonomousTerminal(good,true,true,2)==4);
        check(auto.autonomousTerminal(good,false,true,2)==-4);
        check(auto.autonomousTerminal(good,true,false,2)==auto.autonomousTerminal(good,false,false,2));
        good.land=0;check(auto.autonomousTerminal(good,false,false,2)==-4);
        System.out.println("TRAINING REWARD TEST PASS");
    }
}
