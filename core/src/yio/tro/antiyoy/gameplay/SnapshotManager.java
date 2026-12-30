package yio.tro.antiyoy.gameplay;

import yio.tro.antiyoy.stuff.TimeMeasureYio;

import java.util.ArrayList;

public class SnapshotManager {

    public static final int FREE_SNAPSHOTS_LIMIT = 30;
    public static final int MAX_SNAPSHOTS = 25;

    GameController gameController;
    private ArrayList<LevelSnapshot> levelSnapshots, freeSnapshots;


    public SnapshotManager(GameController gameController) {
        this.gameController = gameController;

        levelSnapshots = new ArrayList<LevelSnapshot>();
        freeSnapshots = new ArrayList<>();
    }


    public void clear() {
        levelSnapshots.clear();
        freeSnapshots.clear();
    }


    public void onTurnStart() {
        if (freeSnapshots.size() < FREE_SNAPSHOTS_LIMIT) {
            for (LevelSnapshot levelSnapshot : levelSnapshots) {
                addFreeSnapshot(levelSnapshot);
            }
        }

        for (LevelSnapshot freeSnapshot : freeSnapshots) {
            freeSnapshot.reset();
        }

        levelSnapshots.clear();
    }


    private int snapshotLimit() {
        if (!LevelSize.isExtended(gameController.fieldManager.getLevelSize())) return MAX_SNAPSHOTS;
        int active = Math.max(1, gameController.fieldManager.activeHexes.size());
        return Math.max(2, Math.min(MAX_SNAPSHOTS, 50000 / active));
    }

    private void addFreeSnapshot(LevelSnapshot levelSnapshot) {
        if (freeSnapshots.contains(levelSnapshot)) return;
        if (freeSnapshots.size() >= Math.min(FREE_SNAPSHOTS_LIMIT, snapshotLimit())) return;

        levelSnapshot.reset();
        freeSnapshots.add(levelSnapshot);
    }


    public void takeSnapshot() {
        if (!gameController.isPlayerTurn()) return;

        LevelSnapshot snapshot = getNextSnapshot();
        snapshot.take();
        snapshot.humanCheckpoint = HumanExperience.checkpoint(gameController);
        snapshot.reviewCheckpoint = MatchReview.checkpoint(gameController);

        levelSnapshots.add(snapshot);
    }


    private LevelSnapshot getNextSnapshot() {
        if (levelSnapshots.size() >= snapshotLimit()) {
            LevelSnapshot levelSnapshot = levelSnapshots.get(0);
            levelSnapshots.remove(0);

            levelSnapshot.reset();
            return levelSnapshot;
        }

        return getFreeSnapshot();
    }


    private LevelSnapshot getFreeSnapshot() {
        while (!freeSnapshots.isEmpty()) {
            LevelSnapshot levelSnapshot = freeSnapshots.remove(freeSnapshots.size() - 1);
            if (levelSnapshot.used) continue;
            levelSnapshot.reset();
            return levelSnapshot;
        }

        return new LevelSnapshot(gameController);
    }


    public boolean undoAction() {
        // A committed turn or finished match cannot be reopened by a delayed UI event.
        if (!gameController.isPlayerTurn() || gameController.finishGameManager.isFinished()) return false;
        int lastIndex = levelSnapshots.size() - 1;
        if (lastIndex < 0) return false;

        LevelSnapshot lastSnapshot = levelSnapshots.get(lastIndex);
        lastSnapshot.recreate();
        HumanExperience.restore(gameController, lastSnapshot.humanCheckpoint);
        MatchReview.restore(gameController, lastSnapshot.reviewCheckpoint);
        lastSnapshot.humanCheckpoint = null;
        lastSnapshot.reviewCheckpoint = null;

        levelSnapshots.remove(lastSnapshot);
        addFreeSnapshot(lastSnapshot);

        return true;
    }


    public void showInConsole() {
        System.out.println();
        System.out.println("SnapshotManager.showInConsole:");
        System.out.println("used: " + levelSnapshots.size());
        System.out.println("free: " + freeSnapshots.size());
    }
}
