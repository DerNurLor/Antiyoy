package yio.tro.antiyoy.ai.neural;

/** Dimensionless targets for a whole country, shared by training and evaluation.
 * Rewards are potential differences, not payment for clicking a build button.
 */
public final class TrainingReward {
    public final double territory,farms,economy,defense,military,combat,victory,farmTarget;
    public TrainingReward(double territory,double farms,double economy,double defense,double military,double combat,double victory,double farmTarget){
        this.territory=weight(territory);this.farms=weight(farms);this.economy=weight(economy);
        this.defense=weight(defense);this.military=weight(military);this.combat=weight(combat);this.victory=weight(victory);
        if(!Double.isFinite(farmTarget)||farmTarget<.05||farmTarget>.5)throw new IllegalArgumentException("Invalid farm target");
        this.farmTarget=farmTarget;
    }
    private static double weight(double x){if(!Double.isFinite(x)||x<0||x>10)throw new IllegalArgumentException("Invalid reward coefficient");return x;}
    public static TrainingReward balanced(){return new TrainingReward(2.4,1.6,1.5,1.7,.8,1.7,3,.18);}
    public static final class State {
        public int land,total,farms,towers,army,provinces,insolvent,enemyLand,enemyArmy;
        public long cash,profit,debt;
        public double borderWeight,fortifiedWeight,protectedWeight;
        public double usefulFortCoverage,exposedFarmWeight;
        // Training-only measurements. Historical quality/economy/defense metrics are unchanged.
        public double liquidityRiskLand,riskyArmy,priorityBorderWeight,priorityFortCoverage,exposedAssetWeight,criticalThreatWeight,criticalProtectedWeight;
        public State(int total){this.total=Math.max(1,total);}
        public double share(){return (double)land/total;}
        public double farmDensity(){return land<=0?0:(double)farms/land;}
        public double fortified(){return borderWeight==0?0:fortifiedWeight/borderWeight;}
        public double protection(){return borderWeight==0?0:protectedWeight/borderWeight;}
        public double insolvency(){return provinces==0?1:(double)insolvent/provinces;}
        public double scale(){return Math.min(1,land/12.0);}
        public double development(double target){return land==0?0:scale()*Math.min(1,farms/Math.max(1,land*target));}
        public double economic(){
            if(land==0)return 0;
            return scale()*(.72*Math.tanh((double)profit/Math.max(4,land*.75))+
                   .28*Math.tanh((double)(cash-debt)/Math.max(15,land*5.0))-.85*insolvency());
        }
        public double defenses(){return scale()*(.70*fortified()+.30*protection());}
        /** Marginal useful tower coverage, saturated per threatened hex; quiet/redundant
         * towers dilute the reward. A defended farm is not penalized merely for being near a border. */
        public double placement(){
            if(land<=0)return 0;
            double coverage=borderWeight>0?Math.min(1,usefulFortCoverage/borderWeight):0;
            double efficiency=towers>0?Math.min(1,usefulFortCoverage/(towers*4.0)):0;
            double exposed=farms>0?Math.min(1,exposedFarmWeight/farms):0;
            return scale()*(.65*coverage+.35*efficiency-.5*exposed);
        }
        public double localLiquidityRisk(){return land<=0?0:scale()*Math.min(1,liquidityRiskLand/land);}
        public double riskyArmyShare(){return army<=0?0:Math.min(1,riskyArmy/army);}
        public double strategicPlacement(){
            if(land<=0||priorityBorderWeight<=0)return 0;
            return scale()*(Math.min(1,priorityFortCoverage/priorityBorderWeight)
                -.45*Math.min(1,exposedAssetWeight/priorityBorderWeight));
        }
        public double criticalProtection(){
            // Removing the threat must never reduce the reward. A fully protected
            // border and a border without high-ranked threats have equal value here.
            return criticalThreatWeight<=0?0:-scale()*(1-Math.min(1,criticalProtectedWeight/criticalThreatWeight));
        }
        public double armyReady(){
            if(land<=0)return 0;
            double solvency=1-insolvency(),income=profit>=0?1:Math.max(0,Math.min(1,(cash+profit*3.0)/Math.max(10,land*2.0)));
            return scale()*solvency*income*Math.tanh(army/Math.max(3,land*.30));
        }
    }
    public double potential(State s){
        if(s.land<=0)return -1;
        return territory*s.share()+farms*s.development(farmTarget)
            +economy*(s.economic()-.90*s.localLiquidityRisk())
            +defense*(s.defenses()+.60*s.placement()+.40*s.strategicPlacement()+.20*s.criticalProtection())
            +military*s.armyReady()*(1-.85*s.riskyArmyShare());
    }
    /** Gains caused by our nation's actual turn, not losses suffered in wars between third parties. */
    public double combatReward(State before,State after){
        if(before.land<=0)return 0;
        double captured=Math.max(0,before.enemyLand-after.enemyLand), destroyed=Math.max(0,before.enemyArmy-after.enemyArmy);
        double ownLoss=Math.max(0,before.army-after.army), lostLand=Math.max(0,before.land-after.land);
        return combat*(.24*Math.tanh(captured/3.0)+.20*Math.tanh(destroyed/3.0)-.16*Math.tanh(ownLoss/3.0)-.18*Math.tanh(lostLand/3.0));
    }
    public double terminal(State s,boolean won,int factions){
        return s.land<=0?-victory:(won?victory:-.35*victory)+.5*(s.share()-1.0/Math.max(1,factions));
    }
    /** A round cap is not a victory. Only real wins and eliminations get terminal rewards. */
    public double autonomousTerminal(State s,boolean won,boolean realFinish,int factions){
        if(s.land<=0)return -victory;
        if(realFinish)return won?victory:-victory;
        return .6*(s.share()-1.0/Math.max(1,factions));
    }
    /** Independent development measure for the champion gate, deliberately not the training reward. */
    public static double quality(State s){
        return s.land<=0?0:.40*s.development(.18)+.30*(s.economic()+s.scale())/2+.30*s.defenses();
    }
}
