package yio.tro.antiyoy.gameplay.rules;

/** Route a previously charged import to allied reserve sellers at the same price as world imports. */
public final class AlliedTrade {
    private AlliedTrade() {}
    public static final class Sale {
        public final int food, materials, payment;
        Sale(int food,int materials) { this.food=food; this.materials=materials; payment=2*food+materials; }
    }
    public static Sale offer(int foodStock,int materialStock,int lands,int foodNeed,int materialsNeed,long room) {
        if (lands<=0 || room<=0) return new Sale(0,0);
        int limit=Math.max(1,lands/10);
        int food=Math.max(0,Math.min(limit, Math.min(foodNeed,foodStock-(lands+1)/2)));
        food=(int)Math.min(food, room/2);
        int materials=Math.max(0,Math.min(limit,Math.min(materialsNeed,materialStock-(lands+2)/3)));
        materials=(int)Math.min(materials,room-2L*food);
        return new Sale(food,materials);
    }
}
