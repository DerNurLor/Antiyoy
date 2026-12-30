#!/usr/bin/env python3
"""Exercise the Java writer, independent Python validator, browser reader, and phone upload."""
import io,json,struct,subprocess,sys,tempfile,zipfile,zlib
from pathlib import Path
HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
import match_review as review
import human_replay,mobile_link,model_format as fmt

STUBS={
 'Hex': 'public class Hex { public int index1,index2,fraction,objectInside; public boolean active=true; public Unit unit; Hex(int i,int j,int f){index1=i;index2=j;fraction=f;} }',
 'Unit': 'public class Unit { public int strength; }',
 'Province': 'public class Province { public int money; public int getFraction(){return 0;} }',
 'Obj': 'public class Obj { public static final int TOWN=3,TOWER=4,FARM=6,STRONG_TOWER=7; }',
 'NeuralLegalActions': 'public class NeuralLegalActions { public static final int END=0; }',
 'FieldManager': 'import java.util.*; public class FieldManager { public ArrayList<Hex> activeHexes=new ArrayList<>(); public ArrayList<Province> provinces=new ArrayList<>(); public Hex getHex(int a,int b){for(Hex h:activeHexes)if(h.index1==a&&h.index2==b)return h;return null;} }',
 'GameController': 'public class GameController { public int turn; public FieldManager fieldManager=new FieldManager(); }',
}
GAME_RULES='''package yio.tro.antiyoy.gameplay.rules; public class GameRules {public static int fractionsQuantity=11;public static final int NEUTRAL_FRACTION=7;public static boolean fogOfWarEnabled;public static boolean usesNationalEconomy(){return false;}public static class Ledger{public int debt(int f){return 0;}}public static Ledger countryLedger=new Ledger();}'''
FIXTURE='''package yio.tro.antiyoy.gameplay;
import java.io.*;import java.nio.file.*;
public class Fixture {
 static void check(boolean b){if(!b)throw new AssertionError();}
 static void run(File dir,boolean undo)throws Exception{
  GameController g=new GameController();Hex a=new Hex(0,0,0),b=new Hex(0,1,7),c=new Hex(0,2,8),d=new Hex(1,2,10);
  g.fieldManager.activeHexes.add(c);g.fieldManager.activeHexes.add(a);g.fieldManager.activeHexes.add(d);g.fieldManager.activeHexes.add(b);
  MatchReview.start(dir,g);check(MatchReview.status(g).contains("\\"review_share\\":5000"));
  var first=MatchReview.checkpoint(g);
  if(undo){b.fraction=0;MatchReview.action(g,0,10,a,b);a.objectInside=6;MatchReview.action(g,0,5,null,a);b.fraction=7;a.objectInside=0;MatchReview.restore(g,first);}
  a.objectInside=4;MatchReview.action(g,0,6,null,a);
  g.turn=8;MatchReview.turnEnded(g,0);b.fraction=8;MatchReview.action(g,8,10,c,b);
  g.turn=0;MatchReview.turnEnded(g,8);MatchReview.finish(g);check(new File(dir,MatchReview.FILE).isFile());
 }
 public static void main(String[] args)throws Exception{File a=new File(args[0],"a"),b=new File(args[0],"b");a.mkdir();b.mkdir();run(a,true);run(b,false);check(java.util.Arrays.equals(Files.readAllBytes(new File(a,MatchReview.FILE).toPath()),Files.readAllBytes(new File(b,MatchReview.FILE).toPath())));System.out.println("VISUAL JOURNAL: grouped undo byte equality, AI and round transitions PASS");}
}'''

def reject(fn):
    try:fn()
    except (ValueError,FileNotFoundError):return
    raise AssertionError('Invalid review accepted')

with tempfile.TemporaryDirectory() as t:
    root=Path(t);src=root/'src';src.mkdir();files=[]
    for name,body in STUBS.items():
        p=src/(name+'.java');p.write_text('package yio.tro.antiyoy.gameplay; '+body);files.append(p)
    for name,body in [('GameRules',GAME_RULES),('Fixture',FIXTURE)]:
        p=src/(name+'.java');p.write_text(body);files.append(p)
    subprocess.run(['javac','-d',str(root/'classes'),str(HERE.parent/'core/src/yio/tro/antiyoy/gameplay/MatchReview.java'),*map(str,files)],check=True)
    subprocess.run(['java','-cp',str(root/'classes'),'yio.tro.antiyoy.gameplay.Fixture',str(root)],check=True)
    f=root/'a'/review.NAME;raw=f.read_bytes();assert review.validate(io.BytesIO(raw))=={'frames':6,'cells':4,'rounds':2}
    for broken in (raw[:-1],raw+b'\0\0\0\0',b'BAD!'+raw[4:]):reject(lambda:review.validate(io.BytesIO(broken)))
    # First frame score forged beyond available material; wrong delta index.
    start=12+8*4
    bad=bytearray(raw);struct.pack_into('>i',bad,start+24,999999);reject(lambda:review.validate(io.BytesIO(bad)))
    bad=bytearray(raw);struct.pack_into('>i',bad,start+review.FRAME.size,4);reject(lambda:review.validate(io.BytesIO(bad)))
    subprocess.run(['node','-e', '''const assert=require('node:assert/strict'),fs=require('node:fs');const {parse,classification}=require(process.argv[1]);const b=fs.readFileSync(process.argv[2]);const r=parse(b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength));assert.equal(r.frames.length,6);assert.equal(r.frames[0].share,5000);assert.equal(r.frames[1].actor,0);assert.equal(classification(r.frames[1]),'strong');assert.equal(r.frames[3].actor,8);assert.equal(r.frames[4].round,2);assert.equal(r.position(0)[1]&31,7);assert.equal(r.position(5)[1]&31,8);assert.equal(r.position(1)[0]>>5&7,4);assert.equal(r.position(0)[0]>>5&7,0);console.log('BROWSER REPLAY: seek, positions, multi-country evaluation PASS');''',str(HERE/'review-ui.js'),str(f)],check=True)
    # Real scoped phone-link upload, duplicate equality and legacy visual absence.
    link=mobile_link.MobileLink(root);n=64;
    payload=bytes(fmt.MODEL_SIZE-24);model=struct.pack('>4I',0x41594e34,fmt.INPUTS,n,fmt.ACTIONS)+payload+struct.pack('>Q',zlib.crc32(payload));(root/'champion.bin').write_bytes(model)
    digest,_=link.model()
    manifest=dict(schema=1,outcome='lost',winner=8,model_sha256=digest,size=9,bots=9,seed=5,compatible=True,eligible=False,invalid='',actions=2,turns=1,skipped=0,family_rows=0,spatial_rows=0,timestamp_ms=1,recording_revision=3,undo_count=1,discarded_actions=2)
    def packet(visual):
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as z:
            z.writestr('human-result.json',json.dumps(manifest))
            if visual is not None:z.writestr(review.NAME,visual)
        return out.getvalue()
    def accept(data,id='a'*20):return link.accept(id,io.BytesIO(data),len(data))
    assert accept(packet(raw))['ok'];assert accept(packet(raw))['duplicate'];reject(lambda:accept(packet(None)))
    reject(lambda:accept(packet(raw[:-1]),'b'*20));assert not (root/'play-sessions'/('b'*20)).exists()
    assert accept(packet(None),'c'*20)['ok'];rows=review.listing(root)['items'];assert {x['id']:x['visual'] for x in rows}=={'a'*20:True,'c'*20:False}
    with review.open_review(root,'a'*20) as r:assert r.read()==raw
    reject(lambda:review.open_review(root,'../secret'));reject(lambda:review.open_review(root,'c'*20))
    print('VISUAL REPLAY: streaming validation, archive, safe paths, Android upload and exact retry PASS')
