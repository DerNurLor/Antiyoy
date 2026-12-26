package yio.tro.antiyoy.gameplay.rules;

/** Integer-only transfer accounting. No rounding loss, overdraft or receiver overflow. */
public final class FinanceTransfer {
    private FinanceTransfer() {}

    public static final class Result {
        public final int amount;
        public final int[] debits, credits;
        private Result(int amount, int[] debits, int[] credits) {
            this.amount = amount;
            this.debits = debits;
            this.credits = credits;
        }
    }

    public static Result plan(int requested, int[] sender, int[] recipient, int[] land) {
        if (recipient.length != land.length) throw new IllegalArgumentException("Invalid recipient weights");
        long net = 0, capacity = 0;
        int[] debitWeights = new int[sender.length];
        int[] creditWeights = new int[recipient.length];
        for (int i = 0; i < sender.length; i++) {
            net += sender[i];
            debitWeights[i] = Math.max(0, sender[i]);
        }
        for (int i = 0; i < recipient.length; i++) {
            capacity += Math.min(Integer.MAX_VALUE, (long) Integer.MAX_VALUE - recipient[i]);
            creditWeights[i] = Math.max(1, land[i]);
        }
        int amount = (int) Math.min(Math.max(0, requested), Math.max(0, Math.min(net, capacity)));
        int[] debits = distribute(amount, debitWeights);
        int[] credits = distribute(amount, creditWeights);
        int left = 0;
        for (int i = 0; i < credits.length; i++) {
            int room = (int) Math.min(Integer.MAX_VALUE, (long) Integer.MAX_VALUE - recipient[i]);
            if (credits[i] > room) {
                left += credits[i] - room;
                credits[i] = room;
            }
        }
        for (int i = 0; i < credits.length && left > 0; i++) {
            int room = (int) Math.min(Integer.MAX_VALUE, (long) Integer.MAX_VALUE - recipient[i]);
            int extra = Math.min(left, room - credits[i]);
            credits[i] += extra;
            left -= extra;
        }
        if (left != 0) throw new IllegalStateException("Insufficient credit capacity");
        return new Result(amount, debits, credits);
    }

    private static int[] distribute(int amount, int[] weights) {
        int[] shares = new int[weights.length];
        long total = 0;
        for (int weight : weights) total += weight;
        if (amount == 0 || total == 0) return shares;
        int left = amount;
        for (int i = 0; i < weights.length; i++) {
            shares[i] = (int) ((long) amount * weights[i] / total);
            left -= shares[i];
        }
        for (int i = 0; i < weights.length && left > 0; i++) {
            if (weights[i] == 0) continue;
            shares[i]++;
            left--;
        }
        return shares;
    }
}
