package yio.tro.antiyoy.extended;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.widget.Toast;
import com.badlogic.gdx.backends.android.AndroidApplication;
import com.badlogic.gdx.backends.android.AndroidApplicationConfiguration;
import yio.tro.antiyoy.PlatformType;
import yio.tro.antiyoy.YioGdxGame;
import yio.tro.antiyoy.ai.neural.NeuralPolicy;
import yio.tro.antiyoy.ai.neural.NeuralRuntime;
import java.io.*;

public final class AndroidLauncher extends AndroidApplication {
    private static final int PICK_MODEL=7301;
    private File customModel;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        customModel=new File(getFilesDir(),"ai/neural-policy.bin");
        NeuralRuntime.configureImport(customModel,
            ()->runOnUiThread(this::selectModel),
            ()->runOnUiThread(this::resetModel));
        AndroidApplicationConfiguration configuration = new AndroidApplicationConfiguration();
        configuration.useImmersiveMode = true;
        YioGdxGame.platformType = PlatformType.android;
        initialize(new YioGdxGame(), configuration);
    }
    private void selectModel(){
        Intent intent=new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);intent.setType("*/*");
        try{startActivityForResult(intent,PICK_MODEL);}
        catch(Exception e){notifyUser("Cannot open file picker / Не удалось открыть файлы");}
    }
    private void resetModel(){
        if(customModel.exists()&&!customModel.delete()){notifyUser("Could not remove model / Не удалось удалить модель");return;}
        notifyUser("Restart game to use built-in model / Перезапустите игру");
    }
    private void notifyUser(String msg){Toast.makeText(this,msg,Toast.LENGTH_LONG).show();}
    @Override public void onActivityResult(int requestCode,int resultCode,Intent data){
        super.onActivityResult(requestCode,resultCode,data);
        if(requestCode!=PICK_MODEL||resultCode!=Activity.RESULT_OK||data==null||data.getData()==null)return;
        // The serialized model is a fixed-size matrix, not executable code. Validate before replacing.
        File temporary=new File(customModel.getParentFile(),"import.tmp");
        try(InputStream input=getContentResolver().openInputStream(data.getData())){
            if(input==null)throw new IOException("No model stream");
            ByteArrayOutputStream bytes=new ByteArrayOutputStream(NeuralPolicy.MODEL_BYTES);
            byte[] buf=new byte[4096];int r;
            while((r=input.read(buf))!=-1){
                if(bytes.size()+r>NeuralPolicy.MAX_MODEL_BYTES)throw new IOException("Wrong model size");
                bytes.write(buf,0,r);
            }
            byte[] payload=bytes.toByteArray();
            if(!NeuralPolicy.supportsSize(payload.length))throw new IOException("Wrong model size");
            NeuralPolicy.read(new ByteArrayInputStream(payload));
            File dir=customModel.getParentFile();
            if(!dir.isDirectory()&&!dir.mkdirs())throw new IOException("Cannot create model directory");
            try(FileOutputStream dst=new FileOutputStream(temporary)){dst.write(payload);dst.getFD().sync();}
            if(!temporary.renameTo(customModel))throw new IOException("Cannot replace model atomically");
            notifyUser("Model imported. Restart game / Модель загружена. Перезапустите игру");
        }catch(Exception e){notifyUser("Invalid model, previous weights kept / Неверная модель, прежние веса сохранены");}
        finally{if(temporary.exists())temporary.delete();}
    }
}
