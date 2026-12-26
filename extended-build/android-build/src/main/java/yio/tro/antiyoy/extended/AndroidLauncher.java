package yio.tro.antiyoy.extended;

import android.os.Bundle;
import com.badlogic.gdx.backends.android.AndroidApplication;
import com.badlogic.gdx.backends.android.AndroidApplicationConfiguration;
import yio.tro.antiyoy.PlatformType;
import yio.tro.antiyoy.YioGdxGame;

public final class AndroidLauncher extends AndroidApplication {
    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        AndroidApplicationConfiguration configuration = new AndroidApplicationConfiguration();
        configuration.useImmersiveMode = true;
        YioGdxGame.platformType = PlatformType.android;
        initialize(new YioGdxGame(), configuration);
    }
}
