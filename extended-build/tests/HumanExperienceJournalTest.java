import java.nio.file.*;
import java.util.*;
import javax.tools.ToolProvider;

/** Runs the real file journal with a minimal engine/observer fixture, independent of OpenGL. */
public class HumanExperienceJournalTest {
    private static Path source(Path dir,String name,String contents)throws Exception{
        Path file=dir.resolve(name+".java");
        Files.createDirectories(file.getParent());Files.writeString(file,contents);return file;
    }
    public static void main(String[] args)throws Exception{
        Path dir=Files.createTempDirectory("human-journal-test-");
        try{
            List<String> files=new ArrayList<>(List.of("-d",dir.toString(),
                Path.of(args[0],"core/src/yio/tro/antiyoy/gameplay/HumanExperience.java").toString()));
            Map<String,String> stubs=Map.of(
                "gameplay/GameController","package yio.tro.antiyoy.gameplay; import java.util.*; import yio.tro.antiyoy.ai.master.AiNeural; public class GameController {public int turn; public final AiNeural observer=new AiNeural(); public List<AiNeural> getAiList(){return List.of(observer);} public boolean isPlayerTurn(){return turn==0;}}",
                "gameplay/MatchReview","package yio.tro.antiyoy.gameplay; public class MatchReview {public static void start(java.io.File d,GameController g){} public static void finish(GameController g){} }",
                "gameplay/Province","package yio.tro.antiyoy.gameplay; public class Province {}",
                "gameplay/Unit","package yio.tro.antiyoy.gameplay; public class Unit {}",
                "gameplay/Hex","package yio.tro.antiyoy.gameplay; public class Hex {}",
                "gameplay/NeuralLegalActions","package yio.tro.antiyoy.gameplay; public class NeuralLegalActions {public static final int END=0;}",
                "gameplay/rules/GameRules","package yio.tro.antiyoy.gameplay.rules; public class GameRules {public static boolean replayMode,inEditorMode; public static final int MAX_FRACTIONS_QUANTITY=17,NEUTRAL_FRACTION=7;}",
                "ai/neural/NeuralPolicy","package yio.tro.antiyoy.ai.neural; public class NeuralPolicy {public static final int INPUTS=3,POINTER_WIDTH=2,CANDIDATE_FEATURES=2,ACTIONS=4,COUNTRY_SLOTS=16;}",
                "ai/master/AiNeural","""
                    package yio.tro.antiyoy.ai.master;
                    import java.util.*;
                    import yio.tro.antiyoy.gameplay.*;
                    public class AiNeural {
                        public int turns,selected;
                        public record DemonstrationState(int turns,int selected){}
                        public DemonstrationState snapshotDemonstration(){return new DemonstrationState(turns,selected);}
                        public void restoreDemonstration(DemonstrationState s){turns=s.turns();selected=s.selected();}
                        public void beginDemonstrationTurn(){turns++;selected=0;}
                        public void demonstrationCommitted(){selected++;}
                        public List<HumanExperience.Decision> demonstrate(int type,Province p,Unit u,Hex h){
                            if(type==3)return null;
                            float[] features={turns,selected,type};
                            var family=new HumanExperience.Decision(features,7,type,null);
                            if(type==0)return List.of(family);
                            return List.of(family,new HumanExperience.Decision(features,3,type-1,new float[][]{{1,2},{3,4}}));
                        }
                    }
                    """);
            for(var entry:stubs.entrySet())files.add(source(dir,"yio/tro/antiyoy/"+entry.getKey(),entry.getValue()).toString());
            files.add(source(dir,"JournalFixture","""
                import java.nio.file.*;
                import java.util.*;
                import yio.tro.antiyoy.gameplay.*;
                public class JournalFixture {
                    static void check(boolean ok){if(!ok)throw new AssertionError();}
                    static void move(GameController gc,int type){HumanExperience.commit(HumanExperience.before(gc,type,null,null,null));}
                    static final String HASH="a".repeat(64);
                    static void start(Path p,GameController gc)throws Exception{HumanExperience.start(Files.createDirectory(p).toFile(),gc,HASH,1,1,1,true);}
                    public static void main(String[] args)throws Exception{
                        Path base=Path.of(args[0]),record=base.resolve("record"),baseline=base.resolve("baseline");
                        for(int bots=1;bots<=15;bots++){
                            int slots=HumanExperience.slotsForOpponents(bots);
                            check(slots<=17&&HumanExperience.opponentsForSlots(slots)==bots);
                        }
                        check(HumanExperience.slotsForOpponents(9)==11&&HumanExperience.slotsForOpponents(15)==17);
                        GameController gc=new GameController();
                        start(record,gc);
                        var first=HumanExperience.checkpoint(gc);
                        move(gc,1);
                        HumanExperience.restore(gc,first);
                        check(gc.observer.turns==0&&gc.observer.selected==0);
                        check(Files.size(record.resolve("human-family.bin"))==0&&Files.size(record.resolve("human-spatial.bin"))==0);
                        move(gc,2);
                        // One engine snapshot can undo several actions at once,
                        // including unsupported/skipped actions.
                        var group=HumanExperience.checkpoint(gc);
                        for(int i=0;i<9;i++)move(gc,1);
                        move(gc,3);
                        HumanExperience.restore(gc,group);
                        check(gc.observer.turns==1&&gc.observer.selected==1);
                        move(gc,2);move(gc,1);move(gc,0);
                        var nextTurn=HumanExperience.checkpoint(gc);
                        move(gc,2);
                        HumanExperience.restore(gc,nextTurn);
                        move(gc,1);
                        HumanExperience.finished(gc,0);
                        String meta=Files.readString(record.resolve("human-result.json"));
                        check(meta.contains("\\"eligible\\":true")&&meta.contains("\\"actions\\":5")
                            &&meta.contains("\\"turns\\":2")&&meta.contains("\\"skipped\\":0")
                            &&meta.contains("\\"undo_count\\":3")&&meta.contains("\\"discarded_actions\\":12"));
                        GameController clean=new GameController();
                        start(baseline,clean);
                        move(clean,2);move(clean,2);move(clean,1);move(clean,0);move(clean,1);
                        HumanExperience.finished(clean,0);
                        for(String name:List.of("human-family.bin","human-spatial.bin"))
                            check(Arrays.equals(Files.readAllBytes(record.resolve(name)),Files.readAllBytes(baseline.resolve(name))));
                        // An untracked/stale snapshot fails closed, not as a fabricated win.
                        GameController unknown=new GameController();Path wrong=base.resolve("wrong");
                        start(wrong,unknown);move(unknown,2);HumanExperience.restore(unknown,first);
                        HumanExperience.finished(unknown,0);
                        meta=Files.readString(wrong.resolve("human-result.json"));
                        check(meta.contains("\\"invalid\\":\\"undo_untracked\\"")&&meta.contains("\\"eligible\\":false"));
                        HumanExperience.close();
                        System.out.println("HUMAN JOURNAL: first action, grouped rollback, next turn, exact binary comparison and stale snapshot PASS");
                    }
                }
                """).toString());
            // The test compiles the production HumanExperience, not a duplicate implementation.
            if(ToolProvider.getSystemJavaCompiler().run(null,null,null,files.toArray(String[]::new))!=0)throw new AssertionError("Journal compilation failed");
            try(var loader=new java.net.URLClassLoader(new java.net.URL[]{dir.toUri().toURL()})){
                loader.loadClass("JournalFixture").getMethod("main",String[].class).invoke(null,(Object)new String[]{dir.toString()});
            }
        }finally{
            try(var walk=Files.walk(dir)){
                for(Path file:walk.sorted(Comparator.reverseOrder()).toList())Files.delete(file);
            }
        }
    }
}
