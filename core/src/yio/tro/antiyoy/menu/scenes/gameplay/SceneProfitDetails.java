package yio.tro.antiyoy.menu.scenes.gameplay;

import yio.tro.antiyoy.menu.Animation;
import yio.tro.antiyoy.menu.ButtonYio;
import yio.tro.antiyoy.menu.MenuControllerYio;
import yio.tro.antiyoy.menu.behaviors.Reaction;
import yio.tro.antiyoy.menu.customizable_list.*;

public class SceneProfitDetails extends AbstractModalScene{


    private Reaction rbClose;
    CustomizableListYio customizableListYio;


    public SceneProfitDetails(MenuControllerYio menuControllerYio) {
        super(menuControllerYio);
        customizableListYio = null;
    }


    private void initReactions() {
        rbClose = new Reaction() {
            @Override
            public void perform(ButtonYio buttonYio) {
                hide();
            }
        };
    }


    @Override
    public void create() {
        initReactions();
        createInvisibleCloseButton(rbClose);
        createList();
        loadValues();
    }


    private void loadValues() {
        for (AbstractCustomListItem item : customizableListYio.items) {
            if (item instanceof ProfitDetailItem) {
                ((ProfitDetailItem) item).updateValue();
            }
        }
    }


    private void createList() {
        initList();
        populateList();
        customizableListYio.appear();
    }


    private void initList() {
        if (customizableListYio != null) return;

        customizableListYio = new CustomizableListYio(menuControllerYio);
        customizableListYio.setPosition(generateRectangle(0.08, 0.08, 0.84, 0.76));
        customizableListYio.setAnimation(Animation.down);
        customizableListYio.setScrollingEnabled(true);
        menuControllerYio.addElementToScene(customizableListYio);

    }

    private void populateList() {
        customizableListYio.clearItems();
        TitleListItem titleListItem = new TitleListItem();
        titleListItem.setTitle(getString("profit"));
        customizableListYio.addItem(titleListItem);

        // Tax control comes first, instead of hiding it far below the fold.
        if (yio.tro.antiyoy.gameplay.rules.GameRules.usesResourceEconomy()) addIncomeRow(IncomeType.fiscal_policy);
        for (IncomeType incomeType : IncomeType.values()) {
            if (incomeType == IncomeType.fiscal_policy) continue;
            if (incomeType.isNationalDetail() && !yio.tro.antiyoy.gameplay.rules.GameRules.usesNationalEconomy()) continue;
            if (incomeType.isResourceDetail() && !yio.tro.antiyoy.gameplay.rules.GameRules.usesResourceEconomy()) continue;
            addIncomeRow(incomeType);
        }
    }

    private void addIncomeRow(IncomeType incomeType) {
            ProfitDetailItem profitDetailItem = new ProfitDetailItem();
            profitDetailItem.setIncomeType(incomeType);
            if (customizableListYio.items.size() % 2 == 1) {
                profitDetailItem.setHighlightEnabled(true);
            }
            customizableListYio.addItem(profitDetailItem);
    }


    @Override
    public void hide() {
        destroyByIndex(73182730, 73182739);
        if (customizableListYio != null) {
            customizableListYio.destroy();
        }
    }
}
