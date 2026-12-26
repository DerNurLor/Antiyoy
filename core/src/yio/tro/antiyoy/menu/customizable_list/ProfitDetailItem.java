package yio.tro.antiyoy.menu.customizable_list;

import yio.tro.antiyoy.gameplay.GameController;
import yio.tro.antiyoy.gameplay.Obj;
import yio.tro.antiyoy.gameplay.Province;
import yio.tro.antiyoy.gameplay.rules.FiscalPolicy;
import yio.tro.antiyoy.gameplay.rules.CountryLedger;
import yio.tro.antiyoy.gameplay.rules.ResourceEconomy;
import yio.tro.antiyoy.gameplay.rules.GameRules;
import yio.tro.antiyoy.stuff.ModLabels;
import yio.tro.antiyoy.menu.MenuControllerYio;
import yio.tro.antiyoy.menu.render.AbstractRenderCustomListItem;
import yio.tro.antiyoy.menu.render.MenuRender;
import yio.tro.antiyoy.stuff.Fonts;
import yio.tro.antiyoy.stuff.GraphicsYio;
import yio.tro.antiyoy.stuff.LanguagesManager;
import yio.tro.antiyoy.stuff.RenderableTextYio;

public class ProfitDetailItem extends AbstractCustomListItem{

    public IncomeType incomeType;
    public RenderableTextYio title;
    public RenderableTextYio value;
    public boolean highlightEnabled;


    @Override
    protected void initialize() {
        title = new RenderableTextYio();
        title.setFont(Fonts.smallerMenuFont);
        value = new RenderableTextYio();
        value.setFont(Fonts.smallerMenuFont);
        highlightEnabled = false;
    }


    @Override
    protected void move() {
        moveRenderableTextByDefault(title);

        value.centerVertical(viewPosition);
        value.position.x = (float) (viewPosition.x + viewPosition.width - 0.04f * GraphicsYio.width - value.width);
        value.updateBounds();
    }


    public void setIncomeType(IncomeType incomeType) {
        this.incomeType = incomeType;

        switch (incomeType) {
            case bank_interest: title.setString(ModLabels.get("Bank interest", "Проценты банка")); break;
            case national_food: title.setString(ModLabels.get("Food reserves", "Запас еды страны")); break;
            case national_materials: title.setString(ModLabels.get("Material reserves", "Запас материалов")); break;
            case national_treasury: title.setString(ModLabels.get("National treasury", "Казна страны")); break;
            case national_profit: title.setString(ModLabels.get("Country balance", "Баланс страны")); break;
            case bank_debt: title.setString(ModLabels.get("Bank debt", "Долг банку")); break;
            case credit_room: title.setString(ModLabels.get("Credit available", "Доступный кредит")); break;
            case borrow: title.setString(ModLabels.get("Borrow (tap)", "Взять кредит (нажать)")); break;
            case repay: title.setString(ModLabels.get("Repay (tap)", "Погасить (нажать)")); break;
            case fiscal_policy: title.setString(ModLabels.get("Tax policy (tap)", "Налоги (нажать)")); break;
            case population: title.setString(ModLabels.get("Population", "Население")); break;
            case food_balance: title.setString(ModLabels.get("Food balance", "Продовольствие")); break;
            case material_balance: title.setString(ModLabels.get("Material balance", "Материалы")); break;
            case resource_market: title.setString(ModLabels.get("Resource sales/imports", "Рынок ресурсов")); break;
            case foreign_trade: title.setString(ModLabels.get("Foreign trade", "Внешняя торговля")); break;
            case supply: title.setString(ModLabels.get("Army supply", "Снабжение")); break;
            case fiscal_adjustment: title.setString(ModLabels.get("Tax adjustment", "Налоговая надбавка")); break;
            case commerce: title.setString(yio.tro.antiyoy.stuff.ModLabels.get("Commerce", "Торговля")); break;
            case administration: title.setString(yio.tro.antiyoy.stuff.ModLabels.get("Administration", "Управление")); break;
            case balance: title.setString(yio.tro.antiyoy.stuff.ModLabels.get("Net per turn", "Баланс за ход")); break;
            case treasury: title.setString(yio.tro.antiyoy.stuff.ModLabels.get("Treasury", "Казна")); break;
            case forecast: title.setString(yio.tro.antiyoy.stuff.ModLabels.get("Forecast: 5 turns", "Прогноз: 5 ходов")); break;
            default: title.setString(LanguagesManager.getInstance().getString("" + incomeType)); break;
        }
        title.updateMetrics();
    }


    private String castInt(long x) {
        if (x > 0) {
            return "+" + x;
        }
        return "" + x;
    }


    public void updateValue() {
        Province selected = customizableListYio.menuControllerYio.yioGdxGame.gameController.fieldManager.selectedProvince;
        if (incomeType == IncomeType.fiscal_policy && selected != null) {
            int policy = selected.getFiscalPolicy();
            value.setString(policy == FiscalPolicy.LOW ? ModLabels.get("Low", "Низкие") :
                    policy == FiscalPolicy.HIGH ? ModLabels.get("High", "Высокие") : ModLabels.get("Normal", "Средние"));
        } else if (incomeType == IncomeType.population || incomeType == IncomeType.treasury ||
                incomeType == IncomeType.national_food || incomeType == IncomeType.national_materials ||
                incomeType == IncomeType.national_treasury || incomeType == IncomeType.bank_debt ||
                incomeType == IncomeType.credit_room || incomeType == IncomeType.borrow || incomeType == IncomeType.repay) {
            value.setString("" + getIncomeValue(incomeType));
        } else {
            value.setString(castInt(getIncomeValue(incomeType)));
        }
        value.updateMetrics();
    }


    private long getIncomeValue(IncomeType incomeType) {
        MenuControllerYio menuControllerYio = customizableListYio.menuControllerYio;
        GameController gameController = menuControllerYio.yioGdxGame.gameController;
        Province selectedProvince = gameController.fieldManager.selectedProvince;

        if (selectedProvince == null) return 0;
        if (incomeType.isNationalDetail()) {
            if (!GameRules.usesNationalEconomy()) return 0;
            CountryLedger ledger = GameRules.countryLedger;
            int faction = selectedProvince.getFraction(), lands = selectedProvince.getCountryLands();
            switch (incomeType) {
                case bank_interest: return -selectedProvince.getInterestShare();
                case national_food: return ledger.food(faction);
                case national_materials: return ledger.materials(faction);
                case bank_debt: return ledger.debt(faction);
                case credit_room: return ledger.creditRoom(faction, lands);
                case borrow: return Math.min(ledger.chunk(lands), Math.min(ledger.creditRoom(faction, lands),
                        (long)Integer.MAX_VALUE - selectedProvince.money));
                case repay: return Math.min(ledger.chunk(lands), Math.min(ledger.debt(faction), Math.max(0, selectedProvince.money)));
                case national_treasury: case national_profit:
                    long total = 0;
                    for (Province province : gameController.fieldManager.provinces) {
                        if (province.getFraction() != faction) continue;
                        total += incomeType == IncomeType.national_treasury ? province.money : province.getProfit();
                    }
                    return total;
                default: return 0;
            }
        }
        ResourceEconomy.Budget budget = incomeType.isResourceDetail() && incomeType != IncomeType.fiscal_policy ?
                selectedProvince.getResourceBudget() : ResourceEconomy.EMPTY;
        switch (incomeType) {
            case fiscal_policy: return selectedProvince.getFiscalPolicy();
            case population: return budget.population;
            case food_balance: return budget.foodBalance;
            case material_balance: return budget.materialBalance;
            case resource_market: return budget.market;
            case foreign_trade: return budget.trade;
            case supply: return -budget.supply;
            case fiscal_adjustment: return budget.tax;
            case commerce: return selectedProvince.getCommerceIncome();
            case administration: return -selectedProvince.getAdministrationCost();
            case balance: return selectedProvince.getProfit();
            case treasury: return selectedProvince.money;
            case forecast: return selectedProvince.forecastTreasury(5);
            default:
                System.out.println("IncomeDetailItem.updateValue(): problem");
                return 0;
            case lands:
                return selectedProvince.hexList.size();
            case farms:
                return 4 * selectedProvince.countObjects(Obj.FARM);
            case diplomacy:
                return getDiplomacyIncome(selectedProvince);
            case trees:
                int treesQuantity = selectedProvince.countObjects(Obj.PINE) + selectedProvince.countObjects(Obj.PALM);
                return -1 * treesQuantity;
            case units:
                return -1 * selectedProvince.getUnitsTaxes();
            case towers:
                return -1 * selectedProvince.getTowerTaxes();
        }
    }


    private long getDiplomacyIncome(Province selectedProvince) {
        int fullIncome = selectedProvince.getProfit();
        long partialIncome = 0;
        for (IncomeType type : IncomeType.values()) {
            if (type == IncomeType.diplomacy || !type.isMoneyComponent()) continue;
            partialIncome += getIncomeValue(type);
        }
        return fullIncome - partialIncome;
    }


    @Override
    protected double getWidth() {
        return getDefaultWidth();
    }


    @Override
    protected double getHeight() {
        return 0.07f * GraphicsYio.height;
    }


    @Override
    protected void onPositionChanged() {
        title.delta.x = 0.04f * GraphicsYio.width;
        title.delta.y = (float) (getHeight() / 2 + title.height / 2);
    }


    @Override
    protected void onClicked() {
        if (!GameRules.usesResourceEconomy() ||
                (incomeType != IncomeType.fiscal_policy && incomeType != IncomeType.borrow && incomeType != IncomeType.repay)) return;
        GameController controller = customizableListYio.menuControllerYio.yioGdxGame.gameController;
        Province selected = controller.fieldManager.selectedProvince;
        if (selected == null || !controller.isPlayerTurn() || !controller.isCurrentTurn(selected.getFraction())) return;
        boolean changed = incomeType == IncomeType.fiscal_policy ?
                controller.changeFiscalPolicy(selected.getFraction(), (selected.getFiscalPolicy() + 1) % 3, true) :
                controller.changeBankLoan(selected, incomeType == IncomeType.borrow, true);
        if (!changed) return;
        for (AbstractCustomListItem item : customizableListYio.items) {
            if (item instanceof ProfitDetailItem) ((ProfitDetailItem) item).updateValue();
        }
    }


    @Override
    protected void onLongTapped() {

    }


    public void setHighlightEnabled(boolean highlightEnabled) {
        this.highlightEnabled = highlightEnabled;
    }


    @Override
    public AbstractRenderCustomListItem getRender() {
        return MenuRender.renderProfitDetailItem;
    }
}
