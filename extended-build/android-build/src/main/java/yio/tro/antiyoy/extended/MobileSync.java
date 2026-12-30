package yio.tro.antiyoy.extended;

import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.text.InputType;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import org.json.JSONObject;
import java.io.*;
import java.net.*;
import java.security.SecureRandom;
import java.util.*;
import java.util.concurrent.*;
import java.util.zip.*;
import yio.tro.antiyoy.ai.Difficulty;
import yio.tro.antiyoy.ai.master.AiNeural;
import yio.tro.antiyoy.ai.neural.NeuralPolicy;
import yio.tro.antiyoy.ai.neural.NeuralRuntime;
import yio.tro.antiyoy.gameplay.GameController;
import yio.tro.antiyoy.gameplay.HumanExperience;
import yio.tro.antiyoy.gameplay.rules.GameRules;

/** Private LAN/ADB transport. The renderer never performs network I/O.
 * Checkpoints are frozen for an entire match; a downloaded candidate is used only next match.
 */
final class MobileSync {
    private final AndroidLauncher activity;
    private final File model;
    private final SharedPreferences prefs;
    private final ScheduledExecutorService executor=Executors.newSingleThreadScheduledExecutor();
    private final java.util.concurrent.atomic.AtomicBoolean queued=new java.util.concurrent.atomic.AtomicBoolean();
    private volatile String status="Не подключено";
    // Only the single synchronization executor accesses this map.
    private final Map<String,Long> retryAfter=new HashMap<>();
    private static final long REJECT_RETRY_MS=10*60*1000L;
    private static final int MAX_REPLAYS_PER_SYNC=8;
    private static final class UploadResult{
        int sent,rejected;
    }
    private static final String[] FILES={"human-result.json","human-family.bin","human-spatial.bin","match-review.bin"};
    MobileSync(AndroidLauncher a,File model){
        activity=a;this.model=model;prefs=a.getSharedPreferences("training_pc",0);
        executor.scheduleWithFixedDelay(()->sync(false),0,30,TimeUnit.SECONDS);
    }
    void close(){executor.shutdownNow();}
    void trigger(){if(executor.isShutdown()||!queued.compareAndSet(false,true))return;try{executor.execute(()->{try{sync(true);}finally{queued.set(false);}});}catch(RejectedExecutionException e){queued.set(false);}}
    private void toast(String msg){activity.runOnUiThread(()->Toast.makeText(activity,msg,Toast.LENGTH_LONG).show());}
    private static String normalize(String value)throws Exception{
        URL u=new URL(value.trim());String host=u.getHost();
        if(!u.getProtocol().equals("http")&&!u.getProtocol().equals("https"))throw new IOException("HTTP или HTTPS");
        if(u.getUserInfo()!=null||u.getQuery()!=null||u.getRef()!=null||(!u.getPath().isEmpty()&&!u.getPath().equals("/"))||u.getPort()<1||u.getPort()>65535)throw new IOException("Адрес должен содержать IP и порт");
        // Literal IPv4 only: no DNS redirects or public destinations.
        if(!host.matches("[0-9]{1,3}(\\.[0-9]{1,3}){3}"))throw new IOException("Введи локальный IPv4 компьютера");
        String[] parts=host.split("\\.");int[] ip=new int[4];for(int i=0;i<4;i++){ip[i]=Integer.parseInt(parts[i]);if(ip[i]>255||!parts[i].equals(""+ip[i]))throw new IOException("Неверный IP");}
        if(!(ip[0]==127||ip[0]==10||ip[0]==192&&ip[1]==168||ip[0]==172&&ip[1]>=16&&ip[1]<=31||ip[0]==169&&ip[1]==254||ip[0]==100&&ip[1]>=64&&ip[1]<=127))throw new IOException("Только локальная сеть или ADB");
        return u.getProtocol()+"://"+host+":"+u.getPort();
    }
    void dialog(){
        LinearLayout form=new LinearLayout(activity);form.setOrientation(LinearLayout.VERTICAL);form.setPadding(32,12,32,12);
        TextView info=new TextView(activity);info.setText(status+"\nWi-Fi: адрес ПК из панели. USB: adb reverse tcp:8765 tcp:8765.\nМодель обновится для следующей партии.");
        form.addView(info);
        EditText url=new EditText(activity);url.setSingleLine();url.setHint("http://192.168.1.10:8765");url.setText(prefs.getString("url","http://127.0.0.1:8765"));url.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI);form.addView(url);
        EditText token=new EditText(activity);token.setSingleLine();token.setHint("Ключ из панели ПК (пусто — оставить)");token.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);form.addView(token);
        AlertDialog d=new AlertDialog.Builder(activity).setTitle("Модель с компьютера").setView(form).setPositiveButton("Подключить / обновить",null).setNeutralButton("Отключить",(w,k)->{prefs.edit().remove("token").apply();status="Отключено; локальная модель сохранена";toast(status);}).setNegativeButton("Закрыть",null).create();
        d.setOnShowListener(v->d.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(w->{
            try{
                String address=normalize(url.getText().toString()),key=token.getText().toString().trim();
                String old=prefs.getString("url","");
                if(key.isEmpty()&&address.equals(old))key=prefs.getString("token","");
                if(!key.matches("[A-Za-z0-9_-]{30,100}"))throw new IOException("Введи действующий ключ из панели");
                prefs.edit().putString("url",address).putString("token",key).apply();
                status="Синхронизация…";trigger();d.dismiss();
            }catch(Exception e){url.setError(e.getMessage());}
        }));d.show();
    }
    private File outbox(String address)throws Exception{return new File(activity.getFilesDir(),"mobile-outbox/"+NeuralRuntime.sha256(address.getBytes("UTF-8")));}
    private static String id(){byte[] b=new byte[10];new SecureRandom().nextBytes(b);StringBuilder s=new StringBuilder();for(byte v:b)s.append(String.format(Locale.ROOT,"%02x",v&255));return s.toString();}
    void match(GameController gc){
        try{
            String address=prefs.getString("url",""),key=prefs.getString("token","");
            String hash=NeuralRuntime.importedHash();
            if(key.isEmpty()||hash==null||!prefs.getBoolean("known:"+address+":"+hash,false)||GameRules.difficulty!=Difficulty.NEURAL||gc.playersNumber!=1||GameRules.slayRules||GameRules.replayMode)return;
            for(int i=0;i<gc.getAiList().size();i++)if(i!=GameRules.NEUTRAL_FRACTION&&!(gc.getAiList().get(i) instanceof AiNeural))return;
            int bots=HumanExperience.opponentsForSlots(GameRules.fractionsQuantity);
            if(bots<1||bots>HumanExperience.MAX_OPPONENTS)return;
            File dir=new File(outbox(address),id());
            if(!dir.mkdirs())throw new IOException("Не удалось создать журнал игры");
            HumanExperience.start(dir,gc,hash,gc.initialParameters.levelSize,bots,gc.initialParameters.campaignLevelIndex,
                !GameRules.extendedEconomy&&!GameRules.diplomacyEnabled&&!GameRules.fogOfWarEnabled);
        }catch(Exception e){toast("Не удалось начать запись опыта: "+e.getMessage());}
    }
    private HttpURLConnection connect(String address,String path,String key)throws Exception{
        HttpURLConnection c=(HttpURLConnection)new URL(address+path).openConnection();
        c.setInstanceFollowRedirects(false);c.setConnectTimeout(5000);c.setReadTimeout(30000);
        c.setRequestProperty("Authorization","Bearer "+key);c.setUseCaches(false);return c;
    }
    private void sync(boolean manual){
        String address=prefs.getString("url",""),key=prefs.getString("token","");
        if(key.isEmpty())return;
        try{
            // Send committed experience first even while the latest checkpoint is unavailable.
            UploadResult result=upload(address,key,manual);
            if(!connectionMatches(address,key))return;
            download(address,key);
            if(!connectionMatches(address,key))return;
            status="Подключено"+(result.sent>0?" · отправлено партий: "+result.sent:"")+" · модель актуальна для новой игры"
                +(result.rejected>0?" · отклонено ПК, сохранено для повторной отправки: "+result.rejected:"");
            if(manual)toast(status);
        }catch(Exception e){
            if(connectionMatches(address,key)){status="Нет синхронизации: "+e.getMessage()+". Повтор автоматически.";if(manual)toast(status);}
        }
    }
    private boolean connectionMatches(String address,String key){
        return address.equals(prefs.getString("url",""))&&key.equals(prefs.getString("token",""));
    }
    private void download(String address,String key)throws Exception{
        HttpURLConnection c=connect(address,"/api/mobile/model",key);
        File tmp=null;
        try{
            String previous=prefs.getString("synced:"+address,"");
            // Do not skip if a manual model import/reset replaced the local file.
            if(model.isFile()&&!previous.isEmpty()&&previous.equals(prefs.getString("installed","")))c.setRequestProperty("If-None-Match","\""+previous+"\"");
            int code=c.getResponseCode();
            if(code==304)return;
            if(code!=200)throw new IOException("Модель: HTTP "+code);
            String etag=c.getHeaderField("ETag");
            if(etag==null||!etag.matches("\"[a-f0-9]{64}\""))throw new IOException("Отсутствует хеш модели");
            String expected=etag.substring(1,65);
            File dir=model.getParentFile();if(!dir.exists()&&!dir.mkdirs())throw new IOException("Нет каталога модели");
            tmp=File.createTempFile("network-", ".tmp",dir);
            java.security.MessageDigest md=java.security.MessageDigest.getInstance("SHA-256");
            try(InputStream in=c.getInputStream();FileOutputStream out=new FileOutputStream(tmp)){
                byte[] buf=new byte[65536];int n;long size=0;
                while((n=in.read(buf))!=-1){size+=n;if(size>NeuralPolicy.MAX_MODEL_BYTES)throw new IOException("Модель слишком большая");md.update(buf,0,n);out.write(buf,0,n);}
                out.getFD().sync();
            }
            StringBuilder hash=new StringBuilder();for(byte x:md.digest())hash.append(String.format(Locale.ROOT,"%02x",x&255));
            if(!expected.contentEquals(hash)||!NeuralPolicy.supportsSize(tmp.length()))throw new IOException("Модель повреждена");
            try(InputStream in=new FileInputStream(tmp)){NeuralPolicy.read(in);}
            // If user changed connections while the transfer ran, keep their selection.
            if(!connectionMatches(address,key))return;
            synchronized(activity){
                if(!tmp.renameTo(model))throw new IOException("Не удалось заменить модель");
                prefs.edit().putString("synced:"+address,expected).putString("installed",expected).putBoolean("known:"+address+":"+expected,true).commit();
                NeuralRuntime.requestRefresh();
            }
        }finally{c.disconnect();if(tmp!=null)tmp.delete();}
    }
    private UploadResult upload(String address,String key,boolean manual)throws Exception{
        UploadResult result=new UploadResult();
        File[] dirs=outbox(address).listFiles();if(dirs==null)return result;
        int attempted=0;long now=android.os.SystemClock.elapsedRealtime();
        for(Iterator<Map.Entry<String,Long>> it=retryAfter.entrySet().iterator();it.hasNext();)if(it.next().getValue()<=now)it.remove();
        Arrays.sort(dirs,(a,b)->Long.compare(a.lastModified(),b.lastModified()));
        for(File dir:dirs){
            if(!dir.getName().matches("[a-f0-9]{20}")||!new File(dir,FILES[0]).isFile())continue;
            if(!connectionMatches(address,key))break;
            String retryKey=address+"/"+dir.getName();
            if(!manual&&retryAfter.containsKey(retryKey)){result.rejected++;continue;}
            if(attempted>=MAX_REPLAYS_PER_SYNC)continue;
            attempted++;
            File zip=File.createTempFile("replay-", ".zip",activity.getCacheDir());
            try{
                try(ZipOutputStream out=new ZipOutputStream(new FileOutputStream(zip))){
                    byte[] buf=new byte[65536];for(String name:FILES){
                        File f=new File(dir,name);if(!f.isFile())continue;
                        out.putNextEntry(new ZipEntry(name));try(InputStream in=new FileInputStream(f)){int n;while((n=in.read(buf))!=-1)out.write(buf,0,n);}out.closeEntry();
                    }
                }
                HttpURLConnection c=connect(address,"/api/mobile/replay/"+dir.getName(),key);
                try{
                    c.setRequestMethod("POST");c.setDoOutput(true);c.setRequestProperty("Content-Type","application/zip");c.setFixedLengthStreamingMode(zip.length());
                    try(InputStream in=new FileInputStream(zip);OutputStream out=c.getOutputStream()){byte[] buf=new byte[65536];int n;while((n=in.read(buf))!=-1)out.write(buf,0,n);}
                    int response=c.getResponseCode();
                    if(response==400){
                        retryAfter.put(retryKey,android.os.SystemClock.elapsedRealtime()+REJECT_RETRY_MS);
                        result.rejected++;continue;
                    }
                    if(response!=200)throw new IOException("Запись партии: HTTP "+response);
                    // A generic HTTP 200 (proxy, captive portal, stale endpoint)
                    // is not a durable acknowledgement of this particular session.
                    ByteArrayOutputStream body=new ByteArrayOutputStream();
                    try(InputStream in=c.getInputStream()){
                        byte[] buf=new byte[4096];int n;
                        while((n=in.read(buf))!=-1){if(body.size()+n>8192)throw new IOException("Слишком большой ответ ПК");body.write(buf,0,n);}
                    }
                    JSONObject ack=new JSONObject(body.toString("UTF-8"));
                    if(!Boolean.TRUE.equals(ack.opt("ok"))||!dir.getName().equals(ack.opt("session")))
                        throw new IOException("ПК не подтвердил запись этой партии");
                    // Remove only after confirmed server commit. Remove the manifest
                    // first so an interruption during local cleanup cannot re-upload
                    // a partial packet; if removal fails, retain all replay bytes.
                    if(new File(dir,FILES[0]).delete()){
                        for(int i=1;i<FILES.length;i++)new File(dir,FILES[i]).delete();
                        dir.delete();
                    }
                    retryAfter.remove(retryKey);result.sent++;
                }finally{c.disconnect();}
            }finally{zip.delete();}
        }
        return result;
    }
    void localModelChanged(){prefs.edit().remove("installed").apply();NeuralRuntime.requestRefresh();}
}
