package yio.tro.antiyoy.gameplay;

/** Immutable terrain settings for new non-Slay skirmishes. */
public final class TerrainSettings {
    public static final TerrainSettings DEFAULT = new TerrainSettings(60, 50, 20, 1, 65);
    public final int land, roughness, lakes, rivers, forestClustering;
    /** False only for historical benchmark maps, whose seeds must produce the old terrain. */
    public final boolean connectedLand;
    public TerrainSettings(int land, int roughness, int lakes, int rivers, int forestClustering) {
        this(land, roughness, lakes, rivers, forestClustering, true);
    }
    public TerrainSettings(int land, int roughness, int lakes, int rivers, int forestClustering, boolean connectedLand) {
        this.connectedLand = connectedLand;
        this.land = clamp(land, 35, 85);
        this.roughness = clamp(roughness, 0, 100);
        this.lakes = clamp(lakes, 0, 100);
        this.rivers = clamp(rivers, 0, 4);
        this.forestClustering = clamp(forestClustering, 0, 100);
    }
    private static int clamp(int x, int lo, int hi) { return Math.max(lo, Math.min(hi, x)); }
}
