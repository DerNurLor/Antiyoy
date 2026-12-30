package yio.tro.antiyoy.ai.neural;

import yio.tro.antiyoy.gameplay.*;
import yio.tro.antiyoy.gameplay.diplomacy.*;
import yio.tro.antiyoy.gameplay.rules.*;
import java.util.ArrayList;
import java.util.Comparator;

/** Equal-size public-state vector for each country: self first, then bordering opponents,
 * then other countries by size. At most 16 actual countries (neutral faction ID 7 is excluded).
 * Snapshot once per national turn; the original observation still supplies live local tactical features.
 */
public final class NationObservation {
    public static final int FEATURES=NeuralPolicy.COUNTRY_FEATURES, SLOTS=NeuralPolicy.COUNTRY_SLOTS;
    public static final String[] NAMES={
        "present","finance_known","land_share","provinces","largest_province","cash","cash_per_land","gross_income","expenses","net_income",
        "unit_upkeep","tower_upkeep","commerce","administration","debt","interest","food","materials","missed_interest","fiscal_policy","credit_room",
        "farms","towers","forts","capitals","trees","graves","empty_land","rank1","rank2","rank3","rank4","ready_units","army_strength",
        "protected_border","fortified_border","border_density","shared_border","neutral_border","relation","insolvent_provinces","richest_province",
        "lowest_profit","farm_price","land_change","profit_change","army_change","farm_change","tower_change","friends","enemies","exposed_buildings"
    };
    private final Stats[] previous=new Stats[GameRules.MAX_FRACTIONS_QUANTITY];
    /** collect() publishes new Stats objects; previously published objects are never mutated. */
    public static final class Checkpoint {
        private final Stats[] previous;
        private Checkpoint(Stats[] previous){this.previous=previous.clone();}
    }
    public Checkpoint checkpoint(){return new Checkpoint(previous);}
    public void restore(Checkpoint checkpoint){
        System.arraycopy(checkpoint.previous,0,previous,0,previous.length);
    }
    private static final class Stats {
        int f,land,provinces,largest,farms,towers,forts,capitals,trees,graves,empty,ready,army,border,shared,neutralBorder,protectedBorder,fortifiedBorder,exposed,insolvent,friends,enemies,relation;
        final int[] units=new int[4];
        long cash,income,taxes,profit,unitTax,towerTax,trade,administration,richest,minProfit=Long.MAX_VALUE,price;
        boolean finance;
        Stats(int f){this.f=f;}
    }
    private static boolean country(int f){return f>=0&&f<GameRules.MAX_FRACTIONS_QUANTITY&&f!=GameRules.NEUTRAL_FRACTION;}
    private static boolean visible(Hex h,int observer){
        if(!h.active)return false;
        if(!GameRules.fogOfWarEnabled||h.fraction==observer)return true;
        // Conservative fog view: the observer's territory and its immediate surroundings,
        // never the opposing treasury or hidden province counts.
        for(int d=0;d<6;d++){Hex n=h.getAdjacentHex(d);if(n!=null&&n.active&&n.fraction==observer)return true;}
        return false;
    }
    private static boolean hostile(GameController gc,int a,int b){
        if(a==b||!country(b))return false;
        if(!GameRules.diplomacyEnabled)return true;
        DiplomaticEntity me=gc.fieldManager.diplomacyManager.getEntity(a),other=gc.fieldManager.diplomacyManager.getEntity(b);
        return me==null||other==null||me.getRelation(other)==DiplomaticRelation.ENEMY;
    }
    private static int fort(Hex h){return h.objectInside==Obj.STRONG_TOWER?3:h.objectInside==Obj.TOWER?2:0;}
    private static float norm(double v,double scale){return (float)Math.max(-1,Math.min(1,v/Math.max(1,scale)));}
    private static float log(double v,double scale){return (float)Math.max(-1,Math.min(1,Math.signum(v)*Math.log1p(Math.abs(v))/scale));}
    public float[] collect(GameController gc,int observer){
        Stats[] data=new Stats[GameRules.MAX_FRACTIONS_QUANTITY];
        for(int f=0;f<data.length;f++)if(country(f)){data[f]=new Stats(f);data[f].finance=!GameRules.fogOfWarEnabled||f==observer;}
        int total=0,visibleLand=0;
        for(Hex h:gc.fieldManager.activeHexes){
            total++;
            if(!visible(h,observer))continue;visibleLand++;
            if(!country(h.fraction))continue;
            Stats s=data[h.fraction];s.land++;
            switch(h.objectInside){
                case Obj.FARM:s.farms++;break;
                case Obj.TOWER:s.towers++;break;
                case Obj.STRONG_TOWER:s.forts++;break;
                case Obj.TOWN:s.capitals++;break;
                case Obj.PINE:case Obj.PALM:s.trees++;break;
                case Obj.GRAVE:s.graves++;break;
                default:if(h.isEmpty())s.empty++;break;
            }
            if(h.containsUnit()){int rank=h.unit.strength;if(rank>=1&&rank<=4)s.units[rank-1]++;s.army+=rank;if(h.unit.isReadyToMove())s.ready++;}
            boolean border=false,shared=false,neutral=false;int threat=0,tower=fort(h);
            for(int d=0;d<6;d++){
                Hex n=h.getAdjacentHex(d);if(n==null||!n.active||!visible(n,observer))continue;
                if(n.fraction==h.fraction){tower=Math.max(tower,fort(n));continue;}
                if(n.fraction==GameRules.NEUTRAL_FRACTION){neutral=true;continue;}
                if(n.fraction==observer||h.fraction==observer&&country(n.fraction))shared=true;
                if(!hostile(gc,h.fraction,n.fraction))continue;
                border=true;threat=Math.max(threat,n.containsUnit()?n.unit.strength:1);
            }
            if(neutral)s.neutralBorder++;
            if(shared)s.shared++;
            if(border){
                s.border++;
                int defense=h.getDefenseNumber(); // for fog, avoid hidden friendly defenders
                if(GameRules.fogOfWarEnabled&&h.fraction!=observer){
                    defense=Math.max(fort(h),h.objectInside==Obj.TOWN?1:0);
                    if(h.containsUnit())defense=Math.max(defense,h.unit.strength);
                    for(int d=0;d<6;d++){
                        Hex n=h.getAdjacentHex(d);if(n==null||!n.active||n.fraction!=h.fraction||!visible(n,observer))continue;
                        defense=Math.max(defense,Math.max(fort(n),n.objectInside==Obj.TOWN?1:0));
                        if(n.containsUnit())defense=Math.max(defense,n.unit.strength);
                    }
                }
                if(defense>=Math.max(2,threat))s.protectedBorder++;
                if(tower>=Math.max(2,threat))s.fortifiedBorder++;
                if(h.containsBuilding()&&defense<threat)s.exposed++;
            }
        }
        for(Province p:gc.fieldManager.provinces){
            int f=p.getFraction();if(!country(f)||!data[f].finance)continue;
            Stats s=data[f];int profit=p.getProfit();
            s.provinces++;s.largest=Math.max(s.largest,p.hexList.size());
            s.cash+=p.money;s.income+=p.getIncome();s.taxes+=p.getTaxes();s.profit+=profit;s.unitTax+=p.getUnitsTaxes();s.towerTax+=p.getTowerTaxes();
            s.trade+=p.getCommerceIncome();s.administration+=p.getAdministrationCost();s.richest=Math.max(s.richest,p.money);s.minProfit=Math.min(s.minProfit,profit);s.price+=p.getCurrentFarmPrice();
            if((long)p.money+profit<0)s.insolvent++;
        }
        ArrayList<Stats> order=new ArrayList<>();
        DiplomaticEntity me=GameRules.diplomacyEnabled?gc.fieldManager.diplomacyManager.getEntity(observer):null;
        for(Stats s:data){
            if(s==null||s.land==0&&s.f!=observer)continue;
            if(me!=null){
                DiplomaticEntity e=gc.fieldManager.diplomacyManager.getEntity(s.f);
                if(e!=null&&s.f!=observer){int r=me.getRelation(e);s.relation=r==DiplomaticRelation.FRIEND?1:r==DiplomaticRelation.ENEMY?-1:0;}
                if(e!=null&&s.finance)for(DiplomaticEntity other:gc.fieldManager.diplomacyManager.entities){
                    if(!other.alive||other==e)continue;int r=e.getRelation(other);if(r==DiplomaticRelation.FRIEND)s.friends++;if(r==DiplomaticRelation.ENEMY)s.enemies++;
                }
            }else if(s.f!=observer)s.relation=-1;
            order.add(s);
        }
        order.sort(Comparator.comparingInt((Stats s)->s.f==observer?0:1).thenComparingInt(s->-s.shared).thenComparingInt(s->-s.land).thenComparingInt(s->s.f));
        float[] x=new float[FEATURES*SLOTS];int map=GameRules.fogOfWarEnabled?visibleLand:total;
        for(int slot=0;slot<order.size()&&slot<SLOTS;slot++){
            Stats s=order.get(slot),prior=previous[s.f];int o=slot*FEATURES;double n=Math.max(1,s.land);int f=s.f;
            x[o]=1;x[o+1]=s.finance?1:0;x[o+2]=norm(s.land,map);x[o+3]=log(s.provinces,5);x[o+4]=norm(s.largest,n);
            if(s.finance){
                x[o+5]=log(s.cash,14);x[o+6]=log(s.cash/n,7);x[o+7]=log(s.income/n,4);x[o+8]=log(s.taxes/n,5);x[o+9]=log(s.profit/n,5);
                x[o+10]=log(s.unitTax/n,5);x[o+11]=log(s.towerTax/n,4);x[o+12]=log(s.trade/n,4);x[o+13]=log(s.administration/n,4);
                CountryLedger l=GameRules.countryLedger;
                if(GameRules.usesNationalEconomy()){
                    x[o+14]=log(l.debt(f),12);x[o+15]=log(l.interest(f),8);x[o+16]=log(l.food(f),12);x[o+17]=log(l.materials(f),12);
                    x[o+18]=log(l.missed(f),5);x[o+19]=norm(FiscalPolicy.get(GameRules.fiscalPolicyCode,f),2);x[o+20]=log(l.creditRoom(f,s.land),12);
                }
                x[o+40]=norm(s.insolvent,Math.max(1,s.provinces));x[o+41]=log(s.richest,12);
                x[o+42]=s.minProfit==Long.MAX_VALUE?0:log(s.minProfit,10);x[o+43]=log(s.price/(double)Math.max(1,s.provinces),8);
            }
            x[o+21]=norm(s.farms,n);x[o+22]=norm(s.towers,n);x[o+23]=norm(s.forts,n);x[o+24]=norm(s.capitals,n);
            x[o+25]=norm(s.trees,n);x[o+26]=norm(s.graves,n);x[o+27]=norm(s.empty,n);
            for(int i=0;i<4;i++)x[o+28+i]=norm(s.units[i],n);
            x[o+32]=norm(s.ready,n);x[o+33]=norm(s.army,4*n);
            x[o+34]=norm(s.protectedBorder,s.border);x[o+35]=norm(s.fortifiedBorder,s.border);x[o+36]=norm(s.border,n);x[o+37]=norm(s.shared,n);x[o+38]=norm(s.neutralBorder,n);x[o+39]=s.relation;
            if(prior!=null){
                x[o+44]=norm(s.land-prior.land,Math.max(4,n*.3));x[o+45]=s.finance&&prior.finance?log((s.profit-prior.profit)/n,5):0;
                x[o+46]=norm(s.army-prior.army,Math.max(4,n*.3));x[o+47]=norm(s.farms-prior.farms,Math.max(3,n*.2));x[o+48]=norm(s.towers+s.forts-prior.towers-prior.forts,Math.max(3,n*.2));
            }
            x[o+49]=norm(s.friends,SLOTS-1);x[o+50]=norm(s.enemies,SLOTS-1);x[o+51]=norm(s.exposed,n);
        }
        for(int f=0;f<data.length;f++)previous[f]=data[f]!=null&&data[f].land>0?data[f]:null;
        return x;
    }
}
