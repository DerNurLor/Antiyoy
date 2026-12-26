package yio.tro.antiyoy.gameplay;

/** Faction 7 remains neutral for compatibility with all existing saves. */
public final class ColorCycle {
    public static final int LEGACY_SLOTS=11, NEUTRAL=7, SLOTS=17;
    private ColorCycle() {}
    public static int toIndex(int c) { return c>NEUTRAL?c-1:c; }
    public static int fromIndex(int i) { return i>=NEUTRAL?i+1:i; }
    public static int map(int fraction,int offset,int slots) {
        if(fraction==NEUTRAL || offset==0) return fraction;
        if(fraction<0||fraction>=SLOTS) return 0;
        if(slots<=NEUTRAL && offset>=0 && offset<=NEUTRAL && fraction<NEUTRAL)
            return (fraction+offset)%NEUTRAL;
        if(slots<=LEGACY_SLOTS && offset>=0 && offset<LEGACY_SLOTS && fraction<LEGACY_SLOTS) {
            int c=(fraction+offset)%LEGACY_SLOTS;
            return c==NEUTRAL?(NEUTRAL+offset)%LEGACY_SLOTS:c;
        }
        int index=mod(toIndex(fraction)+toIndex(Math.max(0,Math.min(SLOTS-1,offset))),SLOTS-1);
        return fromIndex(index);
    }
    private static int mod(int a,int n){return ((a%n)+n)%n;}
    public static int shift(int fraction,int delta,int slots) {
        if(fraction==NEUTRAL) return fraction;
        int n=slots>(NEUTRAL)?slots-1:slots;
        return n<=0?fraction:fromIndex(mod(toIndex(fraction)+delta,n));
    }
}
