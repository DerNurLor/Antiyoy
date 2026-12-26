package yio.tro.antiyoy.menu.customizable_list;

public enum IncomeType {

    lands,

    farms,

    diplomacy,

    units,

    towers,

    trees,
    commerce,
    administration,
    balance,
    treasury,
    forecast,
    fiscal_policy,
    population,
    food_balance,
    material_balance,
    resource_market,
    foreign_trade,
    supply,
    fiscal_adjustment,
    bank_interest,
    national_food,
    national_materials,
    national_treasury,
    national_profit,
    bank_debt,
    credit_room,
    borrow,
    repay;

    public boolean isNationalDetail() {
        return ordinal() >= bank_interest.ordinal();
    }

    public boolean isResourceDetail() {
        return ordinal() >= fiscal_policy.ordinal();
    }

    public boolean isMoneyComponent() {
        return this != balance && this != treasury && this != forecast &&
                this != fiscal_policy && this != population && this != food_balance && this != material_balance &&
                (!isNationalDetail() || this == bank_interest);
    }

}
