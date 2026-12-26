package yio.tro.antiyoy.stuff;

/** Text owned by this extension; other languages fall back to English. */
public final class ModLabels {
    private ModLabels() {}
    public static String get(String english, String russian) {
        String language = LanguagesManager.getInstance().getLanguage();
        return language != null && language.startsWith("ru") ? russian : english;
    }
}
