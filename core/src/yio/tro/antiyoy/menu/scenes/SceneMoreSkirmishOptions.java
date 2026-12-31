package yio.tro.antiyoy.menu.scenes;

import com.badlogic.gdx.Gdx;
import com.badlogic.gdx.Preferences;
import yio.tro.antiyoy.gameplay.MapGenerator;
import yio.tro.antiyoy.gameplay.NeuralSearch;
import yio.tro.antiyoy.gameplay.SearchBoard;
import yio.tro.antiyoy.ai.neural.NeuralRuntime;
import yio.tro.antiyoy.gameplay.TerrainSettings;
import yio.tro.antiyoy.stuff.ModLabels;
import yio.tro.antiyoy.menu.*;
import yio.tro.antiyoy.menu.color_picking.ColorHolderElement;
import yio.tro.antiyoy.menu.slider.SliderBehavior;
import yio.tro.antiyoy.menu.slider.SliderYio;
import yio.tro.antiyoy.stuff.GraphicsYio;
import yio.tro.antiyoy.menu.behaviors.Reaction;
import yio.tro.antiyoy.stuff.LanguagesManager;

public class SceneMoreSkirmishOptions extends AbstractScene{


    private ButtonYio label;
    ColorHolderElement colorHolderElement;
    public CheckButtonYio chkSlayRules;
    public CheckButtonYio chkFogOfWar;
    public CheckButtonYio chkDiplomacy;
    public CheckButtonYio chkEconomy;
    SliderYio provincesSlider;
    SliderYio treesSlider;
    private ButtonYio terrainLabel;
    private SliderYio aiStyleSlider;
    private SliderYio[] terrainSliders;
    private static final String[] TERRAIN_KEYS={"terrain_land","terrain_roughness","terrain_lakes","terrain_rivers","terrain_forest"};
    private static final int[] TERRAIN_MIN={35,0,0,0,0};
    private static final int[] TERRAIN_MAX={85,100,100,4,100};
    private static final int[] TERRAIN_DEFAULT={60,50,20,1,65};


    public SceneMoreSkirmishOptions(MenuControllerYio menuControllerYio) {
        super(menuControllerYio);

        colorHolderElement = null;
        chkSlayRules = null;
        provincesSlider = null;
        treesSlider = null;
    }


    @Override
    public void create() {
        menuControllerYio.beginMenuCreation();
        menuControllerYio.getYioGdxGame().beginBackgroundChange(2, true, true);
        menuControllerYio.spawnBackButton(231, Reaction.rbSaveMoreSkirmishOptions).setTouchOffset(0);

        createLabel();
        createCheckButtons();
        createColorHolder();
        createProvincesSlider();
        createTreesSlider();
        ButtonYio terrainButton = buttonFactory.getButton(generateRectangle(0.72,0.90,0.23,0.07), 73301, ModLabels.get("Terrain", "Мир"));
        terrainButton.setAnimation(Animation.up);
        terrainButton.setReaction(new Reaction() {
            @Override public void perform(ButtonYio b) { saveValues(); createTerrainPage(); }
        });

        ButtonYio aiButton=buttonFactory.getButton(generateRectangle(.48,.90,.21,.07),73305,ModLabels.get("AI","ИИ"));
        aiButton.setAnimation(Animation.up);
        aiButton.setReaction(new Reaction(){@Override public void perform(ButtonYio b){saveValues();createAiPage();}});
        loadValues();

        menuControllerYio.endMenuCreation();

    }


    private void createAiPage(){
        menuControllerYio.beginMenuCreation();
        menuControllerYio.spawnBackButton(73306,new Reaction(){
            @Override public void perform(ButtonYio b){
                Gdx.app.getPreferences("skirmish").putInteger("ai_style",aiStyleSlider.getValueIndex()).flush();
                create();
            }
        }).setTouchOffset(0);
        if(NeuralRuntime.canLocalSearch()){
            ButtonYio mcts=buttonFactory.getButton(generateRectangle(.50,.90,.45,.07),73312,"MCTS");
            mcts.setTextLine("MCTS: "+searchModeLabel(NeuralRuntime.selectedLocalSearchBudget()));
            menuControllerYio.getButtonRenderer().renderButton(mcts);
            mcts.setAnimation(Animation.up);mcts.setTouchOffset(0);
            mcts.setReaction(new Reaction(){@Override public void perform(ButtonYio b){
                Gdx.app.getPreferences("skirmish").putInteger("ai_style",aiStyleSlider.getValueIndex()).flush();
                createMctsPage();
            }});
        }
        ButtonYio panel=buttonFactory.getButton(generateRectangle(.05,.52,.9,.29),73307," ");
        panel.setTouchable(false);panel.setAnimation(Animation.fixed_up);
        if(aiStyleSlider==null){
            aiStyleSlider=new SliderYio(menuControllerYio,-1);
            aiStyleSlider.setValues(0,0,5,Animation.none);
            aiStyleSlider.setPosition(generateRectangle(.15,0,.70,0));
            aiStyleSlider.setVerticalTouchOffset(.045f*GraphicsYio.height);
            aiStyleSlider.setBehavior(new SliderBehavior(){
                @Override public String getValueString(SliderYio sy){return yio.tro.antiyoy.ai.AiPersonality.styleLabel(sy.getValueIndex());}
            });
            menuControllerYio.addElementToScene(aiStyleSlider);
        }
        aiStyleSlider.setParentElement(panel,.18);
        aiStyleSlider.setLiteralTitle(ModLabels.get("AI personalities","Характеры ИИ"));
        aiStyleSlider.setValueIndex(Math.max(0,Math.min(5,Gdx.app.getPreferences("skirmish").getInteger("ai_style",0))));
        aiStyleSlider.appear();
        if(yio.tro.antiyoy.ai.neural.NeuralRuntime.canImport()){
            int source=yio.tro.antiyoy.ai.neural.NeuralRuntime.checkpointSource();
            String description=source==yio.tro.antiyoy.ai.neural.NeuralRuntime.SOURCE_IMPORTED
                ?ModLabels.get("Custom neural model","Своя нейросеть")
                :source==yio.tro.antiyoy.ai.neural.NeuralRuntime.SOURCE_PACKAGED
                ?ModLabels.get("Built-in neural model","Встроенная нейросеть")
                :ModLabels.get("Model unavailable","Модель отсутствует");
            ButtonYio status=buttonFactory.getButton(generateRectangle(.05,.40,.90,.075),73308,description);
            status.setTouchable(false);status.setAnimation(Animation.up);
            ButtonYio load=buttonFactory.getButton(generateRectangle(.05,.30,.90,.075),73309,ModLabels.get("Import neural model","Загрузить модель"));
            load.setAnimation(Animation.up);
            load.setReaction(new Reaction(){@Override public void perform(ButtonYio b){yio.tro.antiyoy.ai.neural.NeuralRuntime.requestImport();}});
            if(yio.tro.antiyoy.ai.neural.NeuralRuntime.canConnect()){
                ButtonYio connect=buttonFactory.getButton(generateRectangle(.05,.20,.90,.075),73311,ModLabels.get("Connect training PC","Подключить ПК"));
                connect.setAnimation(Animation.up);
                connect.setReaction(new Reaction(){@Override public void perform(ButtonYio b){yio.tro.antiyoy.ai.neural.NeuralRuntime.requestConnect();}});
            }
            ButtonYio reset=buttonFactory.getButton(generateRectangle(.05,.10,.90,.075),73310,ModLabels.get("Restore built-in model","Вернуть встроенную модель"));
            reset.setAnimation(Animation.up);
            reset.setReaction(new Reaction(){@Override public void perform(ButtonYio b){yio.tro.antiyoy.ai.neural.NeuralRuntime.requestReset();}});
        }
        menuControllerYio.endMenuCreation();
    }

    private static String searchModeLabel(int budget){
        if(budget==NeuralSearch.FAST)return ModLabels.get("Fast","Быстро");
        if(budget==NeuralSearch.DEEP)return ModLabels.get("Deep","Глубоко");
        return ModLabels.get("Off","Выкл.");
    }

    private ButtonYio searchPanel(int id,double y,double h,String... lines){
        ButtonYio button=buttonFactory.getButton(generateRectangle(.05,y,.90,h),id," ");
        button.cleatText();
        for(String line:lines)button.addTextLine(line);
        menuControllerYio.getButtonRenderer().renderButton(button);
        button.setAnimation(Animation.up);button.setTouchable(false);
        return button;
    }

    private void createMctsPage(){
        menuControllerYio.beginMenuCreation();
        menuControllerYio.spawnBackButton(73313,new Reaction(){@Override public void perform(ButtonYio b){createAiPage();}}).setTouchOffset(0);
        searchPanel(73314,.78,.08,ModLabels.get("Search (MCTS)","Просчёт ходов (MCTS)"));
        int selected=NeuralRuntime.selectedLocalSearchBudget();
        int[] budgets={0,NeuralSearch.FAST,NeuralSearch.DEEP};
        String[] labels={ModLabels.get("Off — normal neural AI","Выкл. — обычная сеть"),
            ModLabels.get("Fast — 16 simulations","Быстро — 16 симуляций"),
            ModLabels.get("Deep — 48 simulations","Глубоко — 48 симуляций")};
        for(int i=0;i<budgets.length;i++){
            final int mode=budgets[i];
            ButtonYio button=buttonFactory.getButton(generateRectangle(.05,.68-i*.105,.90,.085),73315+i,labels[i]);
            button.setTextLine((selected==mode?"[+] ":"")+labels[i]);
            menuControllerYio.getButtonRenderer().renderButton(button);
            button.setAnimation(Animation.up);button.setTouchOffset(0);
            button.setReaction(new Reaction(){@Override public void perform(ButtonYio b){
                Gdx.app.getPreferences("skirmish").putInteger(NeuralRuntime.LOCAL_SEARCH_PREF,mode).flush();
                createMctsPage();
            }});
        }
        searchPanel(73318,.24,.21,
            ModLabels.get("Select Neural AI difficulty","Выбери сложность «Нейросеть»"),
            ModLabels.get("Classic rules without fog/diplomacy","Обычные правила, без тумана/дипломатии"),
            ModLabels.get("Up to "+SearchBoard.MAX_CELLS+" map cells","До "+SearchBoard.MAX_CELLS+" клеток карты"),
            ModLabels.get("Applies when loading a game","Применится при загрузке партии"));
        NeuralRuntime.LocalSearchSummary last=NeuralRuntime.localSearchSummary();
        String status=last.status.equals("active")?"MCTS "+last.active:last.status.equals("unsupported")?ModLabels.get("Unsupported map/rules","Правила/карта не поддерживаются"):
            last.status.equals("no_model")?ModLabels.get("No neural model","Нет модели"):
            last.status.equals("non_neural")?ModLabels.get("Different difficulty","Другая сложность"):ModLabels.get("Not used","Не использовался");
        searchPanel(73319,.06,.15,ModLabels.get("Last game: ","Последняя партия: ")+status,
            ModLabels.get("Searches / changed moves: ","Просчётов / замен ходов: ")+last.calls+" / "+last.changed,
            ModLabels.get("Fallbacks / errors: ","Возврат к сети / ошибки: ")+last.fallbacks+" / "+last.errors);
        menuControllerYio.endMenuCreation();
    }

    public TerrainSettings readTerrainSettings() {
        Preferences p=Gdx.app.getPreferences("skirmish");
        return new TerrainSettings(p.getInteger(TERRAIN_KEYS[0],60),p.getInteger(TERRAIN_KEYS[1],50),
                p.getInteger(TERRAIN_KEYS[2],20),p.getInteger(TERRAIN_KEYS[3],1),p.getInteger(TERRAIN_KEYS[4],65));
    }

    private void createTerrainPage() {
        menuControllerYio.beginMenuCreation();
        menuControllerYio.spawnBackButton(73302,new Reaction() {
            @Override public void perform(ButtonYio b) { saveTerrainPage(); create(); }
        });
        terrainLabel=buttonFactory.getButton(generateRectangle(.05,.06,.90,.80),73303," ");
        terrainLabel.setTouchable(false);
        terrainLabel.setAnimation(Animation.fixed_up);
        if(terrainSliders==null){
            terrainSliders=new SliderYio[5];
            for(int i=0;i<5;i++){
                final int k=i;
                SliderYio slider=new SliderYio(menuControllerYio,-1);
                int step=i==3?1:5;
                slider.setValues(0,0,(TERRAIN_MAX[i]-TERRAIN_MIN[i])/step,Animation.none);
                slider.setPosition(generateRectangle(.15,0,.70,0));
                slider.setVerticalTouchOffset(.042f*GraphicsYio.height);
                slider.setBehavior(new SliderBehavior(){
                    @Override public String getValueString(SliderYio sy){
                        int val=TERRAIN_MIN[k]+(k==3?1:5)*sy.getValueIndex();
                        return val+(k==3?"":"%");
                    }
                });
                menuControllerYio.addElementToScene(slider);
                terrainSliders[i]=slider;
            }
        }
        String[] names={ModLabels.get("Land", "Суша"),ModLabels.get("Noise / coast", "Шум / берега"),
                ModLabels.get("Lakes","Озера"),ModLabels.get("Rivers","Реки"),
                ModLabels.get("Forest clusters","Лесные массивы")};
        Preferences p=Gdx.app.getPreferences("skirmish");
        for(int i=0;i<5;i++){
            SliderYio slider=terrainSliders[i];
            slider.setParentElement(terrainLabel,.10+i*.135);
            slider.setLiteralTitle(names[i]);
            int v=Math.max(TERRAIN_MIN[i],Math.min(TERRAIN_MAX[i],p.getInteger(TERRAIN_KEYS[i],TERRAIN_DEFAULT[i])));
            slider.setValueIndex((v-TERRAIN_MIN[i])/(i==3?1:5));
            slider.appear();
        }
        ButtonYio reset=buttonFactory.getButton(generateRectangle(.53,.90,.42,.07),73304,ModLabels.get("Defaults","Сброс"));
        reset.setAnimation(Animation.up);
        reset.setReaction(new Reaction(){
            @Override public void perform(ButtonYio b){
                for(int i=0;i<5;i++) terrainSliders[i].setValueIndex((TERRAIN_DEFAULT[i]-TERRAIN_MIN[i])/(i==3?1:5));
                saveTerrainPage();
            }
        });
        menuControllerYio.endMenuCreation();
    }

    private void saveTerrainPage(){
        Preferences p=Gdx.app.getPreferences("skirmish");
        for(int i=0;i<5;i++) p.putInteger(TERRAIN_KEYS[i],TERRAIN_MIN[i]+(i==3?1:5)*terrainSliders[i].getValueIndex());
        p.flush();
    }


    private void createTreesSlider() {
        initTreesSlider();
        treesSlider.appear();
    }


    private void initTreesSlider() {
        if (treesSlider != null) return;
        treesSlider = new SliderYio(menuControllerYio, -1);
        treesSlider.setValues(0, 0, MapGenerator.treesPercentages.length - 1, Animation.none);
        treesSlider.setPosition(generateRectangle(0.15, 0, 0.7, 0));
        treesSlider.setParentElement(label, 0.05);
        treesSlider.setTitle("trees");
        treesSlider.setVerticalTouchOffset(0.04f * GraphicsYio.height);
        treesSlider.setBehavior(getTreesSliderBehavior());
        menuControllerYio.addElementToScene(treesSlider);
    }


    private SliderBehavior getTreesSliderBehavior() {
        return new SliderBehavior() {
            @Override
            public String getValueString(SliderYio sliderYio) {
                return MapGenerator.treesPercentages[sliderYio.getValueIndex()] + "%";
            }
        };
    }


    private void createProvincesSlider() {
        initProvincesSlider();
        provincesSlider.appear();
    }


    private void initProvincesSlider() {
        if (provincesSlider != null) return;
        provincesSlider = new SliderYio(menuControllerYio, -1);
        provincesSlider.setValues(0, 0, 3, Animation.none);
        provincesSlider.setPosition(generateRectangle(0.15, 0, 0.7, 0));
        provincesSlider.setParentElement(label, 0.16);
        provincesSlider.setTitle("provinces");
        provincesSlider.setVerticalTouchOffset(0.04f * GraphicsYio.height);
        provincesSlider.setBehavior(getProvincesSliderBehavior());
        menuControllerYio.addElementToScene(provincesSlider);
    }


    private SliderBehavior getProvincesSliderBehavior() {
        return new SliderBehavior() {
            @Override
            public String getValueString(SliderYio sliderYio) {
                if (sliderYio.getValueIndex() == 0) {
                    return LanguagesManager.getInstance().getString("default");
                }
                return "" + sliderYio.getValueIndex();
            }
        };
    }


    private void createColorHolder() {
        initColorHolder();
        colorHolderElement.appear();
    }


    private void initColorHolder() {
        if (colorHolderElement != null) return;
        colorHolderElement = new ColorHolderElement(menuControllerYio);
        colorHolderElement.setTitle(LanguagesManager.getInstance().getString("player_color") + ":");
        colorHolderElement.setAnimation(Animation.up);
        colorHolderElement.setPosition(generateRectangle(0.1, 0.73, 0.8, 0.08));
        menuControllerYio.addElementToScene(colorHolderElement);
    }


    private void loadValues() {
        Preferences prefs = Gdx.app.getPreferences("skirmish");

        int valueIndex = prefs.getInteger("color_offset", 0);
        colorHolderElement.setValueIndex(valueIndex);

        chkSlayRules.setChecked(prefs.getBoolean("slay_rules", false));
        chkFogOfWar.setChecked(prefs.getBoolean("fog_of_war", false));
        chkDiplomacy.setChecked(prefs.getBoolean("diplomacy", false));
        chkEconomy.setTitle(yio.tro.antiyoy.stuff.ModLabels.get("Extended economy", "Расширенная экономика"));
        chkEconomy.setChecked(prefs.getBoolean("extended_economy", false));

        provincesSlider.setValueIndex(prefs.getInteger("provinces", 0));
        treesSlider.setValueIndex(prefs.getInteger("trees", 2));
    }


    public void saveValues() {
        Preferences prefs = Gdx.app.getPreferences("skirmish");

        prefs.putInteger("color_offset", colorHolderElement.getValueIndex());
        prefs.putBoolean("slay_rules", chkSlayRules.isChecked());
        prefs.putBoolean("fog_of_war", chkFogOfWar.isChecked());
        prefs.putBoolean("diplomacy", chkDiplomacy.isChecked());
        prefs.putBoolean("extended_economy", chkEconomy.isChecked());
        prefs.putInteger("provinces", provincesSlider.getValueIndex());
        prefs.putInteger("trees", treesSlider.getValueIndex());

        prefs.flush();
    }


    private void createCheckButtons() {
        initChecks();
        chkSlayRules.appear();
        chkFogOfWar.appear();
        chkDiplomacy.appear();
        chkEconomy.appear();
    }


    private void initChecks() {
        if (chkSlayRules != null) return;

        chkSlayRules = CheckButtonYio.getFreshCheckButton(menuControllerYio);
        chkSlayRules.setParent(label);
        chkSlayRules.alignTop(0.16);
        chkSlayRules.setTitle(getString("slay_rules"));
        chkSlayRules.centerHorizontal(0.05);

        chkFogOfWar = CheckButtonYio.getFreshCheckButton(menuControllerYio);
        chkFogOfWar.setParent(label);
        chkFogOfWar.alignUnderPreviousElement();
        chkFogOfWar.setTitle(getString("fog_of_war"));
        chkFogOfWar.centerHorizontal(0.05);

        chkDiplomacy = CheckButtonYio.getFreshCheckButton(menuControllerYio);
        chkDiplomacy.setParent(label);
        chkDiplomacy.alignUnderPreviousElement();
        chkDiplomacy.setTitle(getString("diplomacy"));
        chkDiplomacy.centerHorizontal(0.05);

        chkEconomy = CheckButtonYio.getFreshCheckButton(menuControllerYio);
        chkEconomy.setParent(label);
        chkEconomy.alignUnder(chkDiplomacy);
        chkEconomy.centerHorizontal(0.05);
    }


    private void createLabel() {
        label = buttonFactory.getButton(generateRectangle(0.05, 0.08, 0.9, 0.77), 232, " ");
        label.setTouchable(false);
        label.setAnimation(Animation.fixed_up);
    }


}