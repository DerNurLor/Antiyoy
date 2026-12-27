import java.nio.file.*;
import java.util.*;
import javax.tools.*;
import com.sun.source.util.JavacTask;

public class Verify {
    public static void main(String[] args) throws Exception {
        Path repo = Path.of(args[0]).toAbsolutePath();
        Path root = repo.resolve("core/src/yio/tro/antiyoy");
        JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
        if (compiler == null) throw new IllegalStateException("Java compiler module required");
        // Parse all the modified Java files (separate from dependency/type checking).
        var diagnostics = new DiagnosticCollector<JavaFileObject>();
        try (var manager = compiler.getStandardFileManager(diagnostics, null, null)) {
            var files = new ArrayList<Path>();
            if (args.length > 1) {
                for (String line : Files.readAllLines(Path.of(args[1]))) {
                    if (line.endsWith(".java")) files.add(repo.resolve(line));
                }
            } else {
                try (var stream = Files.walk(root)) {
                    stream.filter(x -> x.toString().endsWith(".java")).forEach(files::add);
                }
            }
            if (args.length > 2) files.add(Path.of(args[2]));
            var task = (JavacTask) compiler.getTask(null, manager, diagnostics,
                    List.of("-proc:none"), null, manager.getJavaFileObjectsFromPaths(files));
            for (var unit : task.parse()) { }
            for (var d : diagnostics.getDiagnostics()) {
                if (d.getKind() == Diagnostic.Kind.ERROR) throw new AssertionError(d);
            }
            System.out.println("Java syntax: " + files.size() + " files PASS");
        }
        // Compile real pure logic with only language/graphics dependencies stubbed.
        Path testDir = Files.createTempDirectory("antiyoy-unit-");
        try {
            Path stub = testDir.resolve("LanguagesManager.java");
            Files.writeString(stub, "package yio.tro.antiyoy.stuff; public class LanguagesManager { public static LanguagesManager getInstance(){return new LanguagesManager();} public String getLanguage(){return \"ru_RU\";} public String getString(String x){return x;} }");
            Path tests = testDir.resolve("PolicyTest.java");
            Files.writeString(tests, """
                package yio.tro.antiyoy.ai.master;
                import yio.tro.antiyoy.ai.*;
                import yio.tro.antiyoy.ai.LeaguePolicy;
                import yio.tro.antiyoy.gameplay.*;
                import yio.tro.antiyoy.gameplay.rules.*;
                import java.util.Random;
                public class PolicyTest {
                    static int checks;
                    static void check(boolean b) { checks++; if (!b) throw new AssertionError("case " + checks); }
                    static void transfer(int request, int[] send, int[] receive, int[] land, int expected) {
                        FinanceTransfer.Result r = FinanceTransfer.plan(request,send,receive,land);
                        check(r.amount == expected);
                        long d = 0, c = 0;
                        for(int i=0;i<send.length;i++) {
                            check(r.debits[i]>=0 && r.debits[i]<=Math.max(0,send[i]));
                            d += r.debits[i];
                        }
                        for(int i=0;i<receive.length;i++) {
                            check(r.credits[i]>=0 && (long)receive[i]+r.credits[i]<=Integer.MAX_VALUE);
                            c += r.credits[i];
                        }
                        check(d==expected && c==expected);
                    }
                    public static void main(String[] args) {
                        check(ExtendedEconomy.administration(12) == 0);
                        check(ExtendedEconomy.administration(20) == 1);
                        check(ExtendedEconomy.administration(100) == 17);
                        check(ExtendedEconomy.commerce(20, 3) == 3);
                        check(ExtendedEconomy.commerce(20, 10) == 5);
                        check(ExtendedEconomy.commerce(3, 5) == 0);
                        check(ExtendedEconomy.forecast(100, -15, 20, 5) == 5);
                        check(ExtendedEconomy.forecast(Integer.MAX_VALUE, Integer.MAX_VALUE, 0, 5) == 12884901882L);
                        check(!ExtendedEconomy.canFinance(100, 4, 101, 0, 3, 0));
                        check(!ExtendedEconomy.canFinance(30, 2, 20, 7, 4, 0));
                        check(ExtendedEconomy.canFinance(100, 10, 20, 5, 4, 10));
                        check(!ExtendedEconomy.canFinance(20, 50, 15, 0, 4, 10));
                        check(StrategicPolicy.chooseProfile(Difficulty.ADAPTIVE, 25, 6, 0, 10) == Difficulty.GUARDIAN);
                        check(StrategicPolicy.chooseProfile(Difficulty.ADAPTIVE, 2, 0, 5, 10) == Difficulty.ECONOMIST);
                        check(StrategicPolicy.chooseProfile(Difficulty.ADAPTIVE, 25, 0, 0, 10) == Difficulty.CONQUEROR);
                        check(StrategicPolicy.chooseProfile(Difficulty.ADAPTIVE, 25, 0, 10, 10) == Difficulty.STRATEGIST);
                        check(StrategicPolicy.chooseProfile(Difficulty.ECONOMIST, 25, 6, 0, 10) == Difficulty.ECONOMIST);
                        check(StrategicPolicy.horizon(Difficulty.ECONOMIST) > StrategicPolicy.horizon(Difficulty.CONQUEROR));
                        check(!StrategicPolicy.canSpend(Difficulty.ECONOMIST, 12, 20, 4, 16, 0, false));
                        check(StrategicPolicy.canSpend(Difficulty.ECONOMIST, 12, 20, 4, 16, 0, true));
                        int[] ids = {1, 2, 4, 9, 16, 36, 64};
                        for (int i=0;i<ids.length;i++) {
                            int size = LevelSize.fromIndex(i);
                            check(size == ids[i]);
                            check(LevelSize.columns(size) * LevelSize.rows(size) == size);
                            check(Math.min(3, LevelSize.columns(size)) * Math.min(3, LevelSize.rows(size)) <= 9);
                            check(LevelSize.isExtended(size) == (i >= 4));
                            check(!LevelSize.convertToString(i).isEmpty());
                        }
                        for (int i = 0; i < Difficulty.COUNT; i++) check(!Difficulty.convertToString(i).isEmpty());
                        java.util.HashSet<AiPersonality> types=new java.util.HashSet<>();
                        for(int i=0;i<13;i++)if(i!=7)types.add(AiPersonality.forFaction(456,i,0));
                        check(types.size()==12);
                        check(AiPersonality.forFaction(456,3,0)==AiPersonality.forFaction(456,3,0));
                        AiDoctrine easy=new AiDoctrine(Difficulty.EASY,AiPersonality.BALANCED);
                        AiDoctrine elite=new AiDoctrine(Difficulty.GRANDMASTER,AiPersonality.BALANCED);
                        check(elite.actions>easy.actions&&elite.radius>easy.radius&&elite.horizon>easy.horizon);
                        check(AiDoctrine.tier(Difficulty.NEURAL)==AiDoctrine.tier(Difficulty.GRANDMASTER));
                        check(elite.defense>easy.defense&&elite.economy>easy.economy);
                        check(elite.threat(1,4,3,1,3)>easy.threat(1,4,3,1,3));
                        check(elite.threat(2,3,4,.1,3)<elite.threat(2,3,4,1,3));
                        check(!elite.finances(30,40,5,40,36,false));
                        check(elite.finances(30,80,10,15,1,false));
                        check(new AiDoctrine(Difficulty.GRANDMASTER,AiPersonality.FORTRESS).defense>new AiDoctrine(Difficulty.GRANDMASTER,AiPersonality.CONQUEROR).defense);
                        check(new AiDoctrine(Difficulty.GRANDMASTER,AiPersonality.TRADER).economy>new AiDoctrine(Difficulty.GRANDMASTER,AiPersonality.MILITARIST).economy);
                        check(AiPersonality.CONQUEROR.aggression>AiPersonality.DIPLOMAT.aggression);
                        System.out.println("AI doctrine: personality diversity, difficulty, forecast, solvency PASS");
                        System.out.println("v0.1 regression: " + checks + " checks PASS");
                        int prior = checks;
                        int code = 0;
                        for (int i = 0; i < FiscalPolicy.FACTIONS; i++) code = FiscalPolicy.set(code, i, 2);
                        check(code == FiscalPolicy.MAX_CODE);
                        for (int i = 0; i < FiscalPolicy.FACTIONS; i++) check(FiscalPolicy.get(code, i) == 2);
                        code = FiscalPolicy.set(code, 5, 1);
                        check(FiscalPolicy.get(code, 5) == 1);
                        check(FiscalPolicy.get(code, 4) == 2);
                        check(FiscalPolicy.get(code, 6) == 2);
                        check(FiscalPolicy.set(code, -1, 1) == code);
                        check(FiscalPolicy.get(code, FiscalPolicy.FACTIONS) == 0);
                        check(FiscalPolicy.normalize(-1) == 0);
                        check(FiscalPolicy.normalize(FiscalPolicy.MAX_CODE+1) == 0);
                        check(FiscalPolicy.parse("bad") == 0);
                        check(FiscalPolicy.parse(String.valueOf(code)) == code);
                        GameRules.applyEconomy(0, code);
                        check(GameRules.getEconomyRevision() == 0 && GameRules.fiscalPolicyCode == 0);
                        GameRules.applyEconomy(1, code);
                        check(GameRules.getEconomyRevision() == 1 && !GameRules.usesResourceEconomy());
                        GameRules.applyEconomy(2, code);
                        check(GameRules.getEconomyRevision() == 2 && GameRules.fiscalPolicyCode == code);
                        GameRules.slayRules = true;
                        check(GameRules.getEconomyRevision() == 0);
                        GameRules.slayRules = false;
                        check(GameRules.usesResourceEconomy());
                        GameRules.defaultValues();
                        check(GameRules.getEconomyRevision() == 0 && GameRules.fiscalPolicyCode == 0);
                        check(ResourceEconomy.hexDistance(0,0,3,-2) == 3);
                        check(ResourceEconomy.hexDistance(0,0,-3,2) == 3);
                        check(ResourceEconomy.hexDistance(0,0,2,2) == 4);
                        check(ResourceEconomy.supplyCost(2,4,false) == 0);
                        check(ResourceEconomy.supplyCost(2,5,false) == 2);
                        check(ResourceEconomy.supplyCost(2,12,false) == 4);
                        check(ResourceEconomy.supplyCost(2,12,true) == 2);
                        check(ResourceEconomy.supplyCost(4,100,false) == 12);
                        ResourceEconomy.Budget b = ResourceEconomy.calculate(20,3,4,1,1,6,6,4,FiscalPolicy.BALANCED);
                        check(b.population == 26);
                        check(b.foodProduced == 28 && b.foodNeeded == 19 && b.foodBalance == 9);
                        check(b.materialProduced == 9 && b.materialNeeded == 6 && b.materialBalance == 3);
                        check(b.market == 7 && b.trade == 3 && b.supply == 4 && b.tax == 0);
                        check(b.net() == 6);
                        check(ResourceEconomy.calculate(20,3,4,1,1,6,6,4,FiscalPolicy.LOW).net() == 6);
                        check(ResourceEconomy.calculate(20,3,4,1,1,6,6,4,FiscalPolicy.HIGH).net() == 6);
                        check(ResourceEconomy.market(20,-3,-2,0) == -8);
                        check(ResourceEconomy.calculate(0,0,0,0,0,0,0,0,0) == ResourceEconomy.EMPTY);
                        check(ResourceEconomy.calculate(20,3,4,1,1,6,6000,4,0).trade == 6);
                        ResourceEconomy.Budget famine = ResourceEconomy.calculate(3,0,0,0,0,8,0,0,0);
                        check(famine.foodBalance < 0 && famine.materialBalance < 0 && famine.market < 0);
                        check(ResourceEconomy.recruitmentResourceCost(3,famine,4,0) == 10);
                        check(ResourceEconomy.recruitmentResourceCost(20,b,1,0) >= 0);
                        transfer(7,new int[]{20,5},new int[]{0,0},new int[]{2,3},7);
                        transfer(50,new int[]{20,5},new int[]{0},new int[]{1},25);
                        transfer(10,new int[]{12,-7},new int[]{0},new int[]{1},5);
                        transfer(10,new int[]{12},new int[]{Integer.MAX_VALUE},new int[]{1},0);
                        transfer(50,new int[]{Integer.MAX_VALUE},new int[]{Integer.MAX_VALUE, Integer.MAX_VALUE-5},new int[]{99,1},5);
                        transfer(10,new int[]{100},new int[]{},new int[]{},0);
                        transfer(0,new int[]{100},new int[]{0},new int[]{1},0);
                        transfer(-1,new int[]{100},new int[]{0},new int[]{1},0);
                        transfer(Integer.MAX_VALUE,new int[]{Integer.MAX_VALUE,Integer.MAX_VALUE},new int[]{-1,Integer.MAX_VALUE},new int[]{1,1},Integer.MAX_VALUE);
                        Random random = new Random(2026);
                        for (int n = 0; n < 1000; n++) {
                            int[] send = new int[1+random.nextInt(8)], receive = new int[1+random.nextInt(8)], land = new int[receive.length];
                            long money = 0, cap = 0;
                            for (int i=0;i<send.length;i++) { send[i] = random.nextInt(2000)-300; money += send[i]; }
                            for (int i=0;i<receive.length;i++) {
                                receive[i] = n%3 == 0 ? Integer.MAX_VALUE-random.nextInt(2000) : random.nextInt(2000)-300;
                                land[i]=1+random.nextInt(100);
                                cap += (long)Integer.MAX_VALUE-receive[i];
                            }
                            int request = random.nextInt(5000);
                            transfer(request, send, receive, land, (int)Math.max(0,Math.min(request,Math.min(money,cap))));
                        }
                        System.out.println("v0.2 economy and exact transfer: " + (checks-prior) + " checks PASS (1000 seeded transfer scenarios)");
                        prior=checks;
                        CountryLedger ledger=new CountryLedger();
                        check(ledger.creditLimit(0)==0 && ledger.creditLimit(5)==20 && ledger.creditLimit(100)==400);
                        check(ledger.chunk(1)==10 && ledger.chunk(20)==40 && ledger.chunk(500)==100);
                        check(ledger.borrow(0,10,100)==40 && ledger.debt(0)==40);
                        check(ledger.interest(0)==2 && ledger.creditRoom(0,10)==0);
                        ledger.settleInterest(0,1);
                        check(ledger.debt(0)==41 && ledger.missed(0)==1 && ledger.creditRoom(0,100)==0);
                        ledger.settleInterest(0,3);
                        check(ledger.debt(0)==41 && ledger.missed(0)==0 && ledger.creditRoom(0,100)==359);
                        check(ledger.repay(0,100)==41 && ledger.debt(0)==0 && ledger.interest(0)==0);
                        check(ledger.borrow(-1,100,10)==0);
                        check(ledger.repay(2,20)==0);
                        ledger.setStocks(3,120,45);
                        ledger.borrow(3,100,100);
                        ledger.settleInterest(3,0);
                        String encoded=ledger.encode();
                        CountryLedger copy=new CountryLedger();
                        check(copy.decode(encoded) && copy.encode().equals(encoded));
                        check(copy.food(3)==120 && copy.materials(3)==45 && copy.debt(3)==105 && copy.missed(3)==1);
                        check(!copy.decode("bad") && copy.food(3)==0 && copy.debt(3)==0);
                        check(!copy.decode(encoded.replaceFirst("120","-1")) && copy.food(3)==0);
                        check(copy.decode("") && copy.debt(3)==0);
                        GameRules.applyEconomy(3, code, encoded);
                        check(GameRules.usesNationalEconomy() && GameRules.getEconomyRevision()==3);
                        check(GameRules.countryLedger.debt(3)==105 && GameRules.fiscalPolicyCode==code);
                        GameRules.slayRules=true;
                        check(!GameRules.usesNationalEconomy() && GameRules.getEconomyRevision()==0);
                        GameRules.slayRules=false;
                        GameRules.applyEconomy(2, code, encoded);
                        check(!GameRules.usesNationalEconomy() && GameRules.countryLedger.food(3)==0);
                        GameRules.defaultValues();
                        check(GameRules.countryLedger.debt(3)==0 && GameRules.getEconomyRevision()==0);
                        StockEconomy.Settlement stocked=StockEconomy.settle(20,0,0,15,12,FiscalPolicy.BALANCED);
                        check(stocked.food.stock==11 && stocked.food.exported==4 && stocked.materials.stock==9 && stocked.materials.exported==3);
                        check(stocked.market==7);
                        StockEconomy.Settlement deficit=StockEconomy.settle(20,10,4,-12,-6,FiscalPolicy.BALANCED);
                        check(deficit.food.stock==0 && deficit.food.imported==2 && deficit.materials.imported==2 && deficit.market==-6);
                        StockEconomy.Settlement retained=StockEconomy.settle(20,10,8,1,1,FiscalPolicy.HIGH);
                        check(retained.food.exported==1 && retained.materials.exported==1 && retained.market==1);
                        StockEconomy.Settlement cap=StockEconomy.settle(5,100,80,0,0,FiscalPolicy.BALANCED);
                        check(cap.food.stock==10 && cap.materials.stock==5 && cap.food.discarded==90 && cap.materials.discarded==75);
                        AlliedTrade.Sale trade=AlliedTrade.offer(100,50,20,10,7,100);
                        check(trade.food==2 && trade.materials==2 && trade.payment==6);
                        trade=AlliedTrade.offer(10,6,20,100,100,100);
                        check(trade.payment==0);
                        trade=AlliedTrade.offer(100,50,20,10,7,3);
                        check(trade.food==1 && trade.materials==1 && trade.payment==3);
                        int[][] graph={{1,-1,-1,-1,-1,-1},{0,2,-1,-1,-1,-1},{1,3,-1,-1,-1,-1},
                                {2,4,-1,-1,-1,-1},{3,-1,-1,-1,-1,-1},{-1,-1,-1,-1,-1,-1}};
                        int[] distances=RouteSupply.distances(6,new int[]{0},(cell,dir)->graph[cell][dir]);
                        check(java.util.Arrays.equals(distances,new int[]{0,1,2,3,4,-1}));
                        distances=RouteSupply.distances(6,new int[]{0,4,0,-1},(cell,dir)->graph[cell][dir]);
                        check(java.util.Arrays.equals(distances,new int[]{0,1,2,1,0,-1}));
                        check(RouteSupply.unitCost(2,4,false)==0);
                        check(RouteSupply.unitCost(2,9,false)==4);
                        check(RouteSupply.unitCost(2,9,true)==6);
                        check(RouteSupply.unitCost(2,-1,true)==8);
                        check(RouteSupply.borderWeight(2,8)==4 && RouteSupply.borderWeight(2,9)==2 && RouteSupply.borderWeight(2,17)==0);
                        check(RouteSupply.borderWeight(2,-1)==0);
                        int[] cuts=CutAnalyzer.detached(6,0,(cell,dir)->graph[cell][dir]);
                        check(java.util.Arrays.equals(cuts,new int[]{0,3,2,1,0,0}));
                        int[][] cycle={{1,3,-1,-1,-1,-1},{0,2,-1,-1,-1,-1},{1,3,-1,-1,-1,-1},{0,2,-1,-1,-1,-1}};
                        cuts=CutAnalyzer.detached(4,0,(cell,dir)->cycle[cell][dir]);
                        check(java.util.Arrays.equals(cuts,new int[]{0,0,0,0}));
                        cuts=CutAnalyzer.detached(50000,0,(cell,dir)->dir==0 && cell>0 ? cell-1 : dir==1 && cell<49999 ? cell+1 : -1);
                        check(cuts[1]==49998 && cuts[49998]==1 && cuts[49999]==0);
                        ResourceEconomy.Budget balanced=ResourceEconomy.calculate(20,3,4,1,1,6,6,4,0);
                        for (int policy=0;policy<=2;policy++) {
                            ResourceEconomy.Budget direct=ResourceEconomy.calculate(20,3,4,1,1,6,6,4,policy);
                            check(balanced.withFiscalPolicy(20,policy).net()==direct.net());
                        }
                        boolean[] legal=new boolean[LookaheadPlanner.ACTIONS];
                        java.util.Arrays.fill(legal,true);
                        int[] salary={2,6,18,36};
                        double[] scores=LookaheadPlanner.evaluate(new LookaheadPlanner.Input(35,12,12,5,20,0,0,0,0,5,salary,legal,legal));
                        check(LookaheadPlanner.best(scores)==LookaheadPlanner.FARM);
                        double[] repeat=LookaheadPlanner.evaluate(new LookaheadPlanner.Input(35,12,12,5,20,0,0,0,0,5,salary,legal,legal));
                        check(java.util.Arrays.equals(scores,repeat));
                        boolean[] holdOnly=new boolean[LookaheadPlanner.ACTIONS]; holdOnly[0]=true;
                        scores=LookaheadPlanner.evaluate(new LookaheadPlanner.Input(5,10,12,5,20,0,0,0,0,5,salary,holdOnly,legal));
                        check(LookaheadPlanner.best(scores)==LookaheadPlanner.HOLD);
                        scores=LookaheadPlanner.evaluate(new LookaheadPlanner.Input(20,3,12,4,10,0,12,0,0,4,salary,legal,legal));
                        check(LookaheadPlanner.best(scores)!=LookaheadPlanner.FARM);
                        check(LookaheadPlanner.best(scores)!=LookaheadPlanner.UNIT4);
                        for (int seat=0;seat<11;seat++) {
                            if (seat==7) continue;
                            java.util.HashSet<Integer> profiles=new java.util.HashSet<>();
                            for(int game=0;game<LeaguePolicy.MATCHES;game++) profiles.add(LeaguePolicy.profile(seat,7,game));
                            check(profiles.size()==6 && profiles.contains(Difficulty.MASTER) && profiles.contains(Difficulty.ADAPTIVE));
                        }
                        check(LeaguePolicy.winner(new int[]{0,1,0,3},3)==1);
                        check(LeaguePolicy.winner(new int[]{1,1,0},7)==-1);
                        check(LeaguePolicy.winner(new int[]{0,0,0},7)==-1);
                        check(LeaguePolicy.aliveCount(new int[]{0,1,2,4},3)==2);
                        Random generated = new Random(30303);
                        for(int trial=0;trial<1000;trial++) {
                            int stock=generated.nextInt(300), balance=generated.nextInt(250)-125, capacity=generated.nextInt(200);
                            StockEconomy.Flow flow=StockEconomy.flow(stock,balance,capacity/3,capacity,generated.nextInt(30));
                            check(flow.stock>=0 && flow.stock<=capacity && flow.imported>=0 && flow.exported>=0 && flow.discarded>=0);
                            check(stock+balance+flow.imported==flow.stock+flow.exported+flow.discarded);
                            int total=generated.nextInt(100000), landTotal=0;
                            int[] lands=new int[1+generated.nextInt(10)];
                            for(int i=0;i<lands.length;i++) { lands[i]=1+generated.nextInt(100); landTotal+=lands[i]; }
                            int prefix=0,distributed=0;
                            for(int land:lands) {
                                distributed+=CountryLedger.share(total,prefix,land,landTotal); prefix+=land;
                            }
                            check(distributed==total);
                            int food=generated.nextInt(1000), material=generated.nextInt(1000), needs=generated.nextInt(500), area=1+generated.nextInt(500), room=generated.nextInt(1000);
                            AlliedTrade.Sale sale=AlliedTrade.offer(food,material,area,needs,needs,room);
                            check(sale.food>=0 && sale.materials>=0 && sale.food<=food && sale.materials<=material);
                            check(sale.payment==2*sale.food+sale.materials && sale.payment<=room && sale.food<=needs && sale.materials<=needs);
                        }
                        int v4=checks;
                        for(int offset=0;offset<ColorCycle.SLOTS;offset++){
                            boolean[] seen=new boolean[ColorCycle.SLOTS];
                            for(int f=0;f<ColorCycle.SLOTS;f++){
                                int c=ColorCycle.map(f,offset,ColorCycle.SLOTS);
                                check(c>=0 && c<ColorCycle.SLOTS && !seen[c]);
                                check((f==ColorCycle.NEUTRAL)==(c==ColorCycle.NEUTRAL));
                                seen[c]=true;
                            }
                        }
                        check(copy.decode(String.join(".",java.util.Collections.nCopies(11,"1:2:3:0"))));
                        check(copy.food(0)==1 && copy.materials(10)==2 && copy.food(16)==0);
                        TerrainSettings dry=new TerrainSettings(120,-5,0,0,0);
                        TerrainSettings wet=new TerrainSettings(60,80,100,4,100);
                        check(dry.land==85 && dry.roughness==0);
                        int lakeCount=0,riverCount=0;
                        for(int x=0;x<100;x++)for(int y=0;y<100;y++){
                            double a=x/100.0,by=y/100.0;
                            double n=TerrainNoise.noise(12,a*10,by*10);
                            check(n>=0 && n<=1 && n==TerrainNoise.noise(12,a*10,by*10));
                            check(!TerrainNoise.lake(12,a,by,dry,1) && !TerrainNoise.river(12,a,by,dry,.01));
                            if(TerrainNoise.lake(12,a,by,wet,1))lakeCount++;
                            if(TerrainNoise.river(12,a,by,wet,.01))riverCount++;
                        }
                        check(lakeCount>0 && riverCount>0);
                        check(CameraGeometry.fit(3840,6400,480,800)>8);
                        check(CameraGeometry.dragBound(3840,480,1)>1600);
                        check(CameraGeometry.pinch(4,100,200,.5f,10)==2);
                        check(CameraGeometry.screen(160,100,2)==30);
                        System.out.println("v0.4 terrain, palette, camera: "+(checks-v4)+" checks PASS");
                        System.out.println("v0.3 national ledger, conservation, route, planning, league: " + (checks-prior) + " checks PASS (1000 seeded cases)");
                    }
                }
                """);
            var compileFiles = List.of(stub, tests, Path.of(args[1]).toAbsolutePath().getParent().resolve("NeuralPolicyTest.java"), root.resolve("ai/neural/NeuralPolicy.java"), root.resolve("stuff/ModLabels.java"),
                    root.resolve("ai/Difficulty.java"), root.resolve("ai/AiPersonality.java"), root.resolve("ai/AiDoctrine.java"), root.resolve("gameplay/LevelSize.java"),
                    root.resolve("gameplay/rules/ExtendedEconomy.java"), root.resolve("ai/master/StrategicPolicy.java"),
                    root.resolve("gameplay/rules/GameRules.java"),
                    root.resolve("gameplay/rules/FiscalPolicy.java"),
                    root.resolve("gameplay/rules/ResourceEconomy.java"),
                    root.resolve("gameplay/rules/FinanceTransfer.java"),
                    root.resolve("gameplay/rules/CountryLedger.java"),
                    root.resolve("gameplay/rules/StockEconomy.java"),
                    root.resolve("gameplay/rules/RouteSupply.java"),
                    root.resolve("gameplay/rules/AlliedTrade.java"),
                    root.resolve("ai/master/LookaheadPlanner.java"),
                    root.resolve("ai/master/CutAnalyzer.java"),
                    root.resolve("ai/LeaguePolicy.java"), root.resolve("gameplay/TerrainSettings.java"), root.resolve("gameplay/TerrainNoise.java"), root.resolve("gameplay/CameraGeometry.java"), root.resolve("gameplay/ColorCycle.java"));
            try (var manager = compiler.getStandardFileManager(null, null, null)) {
                boolean ok = compiler.getTask(null, manager, null, List.of("-source", "8", "-target", "8", "-Xlint:-options", "-d", testDir.toString()),
                        null, manager.getJavaFileObjectsFromPaths(compileFiles)).call();
                if (!ok) throw new AssertionError("Pure rules did not compile");
            }
            String launcher = Path.of(System.getProperty("java.home"),"bin","java").toString();
            int exit = new ProcessBuilder(launcher, "-cp", testDir.toString(),
                    "yio.tro.antiyoy.ai.master.PolicyTest").inheritIO().start().waitFor();
            if (exit != 0) throw new AssertionError("Policy tests failed");
            if(new ProcessBuilder(launcher,"-cp",testDir.toString(),"NeuralPolicyTest").inheritIO().start().waitFor()!=0)throw new AssertionError("Neural policy tests failed");
        } finally {
            try (var stream = Files.walk(testDir)) {
                for (Path path : stream.sorted(Comparator.reverseOrder()).toList()) Files.delete(path);
            }
        }
        System.out.println("Note: Android/libGDX runtime, rendering, saves and full project compilation are not tested here.");
    }
}
