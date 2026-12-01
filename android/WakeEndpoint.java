import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.AudioTrack;
import android.media.MediaRecorder;
import android.os.SystemClock;
import android.util.Log;

/** Foreground-service local wake -> conversation -> standby loop. */

/** Foreground-service local wake -> conversation -> standby loop. */
public final class WakeEndpoint {
    /** 60 ms chirp: instant evidence that the wake word landed. */
    private static void cue() {
        int rate=16000,n=rate*60/1000;
        short[] buf=new short[n];
        for(int i=0;i<n;i++){
            double env=Math.sin(Math.PI*i/n);
            buf[i]=(short)(2200*env*Math.sin(2*Math.PI*880*i/rate));
        }
        AudioTrack track=new AudioTrack(AudioManager.STREAM_MUSIC,rate,AudioFormat.CHANNEL_OUT_MONO,
            AudioFormat.ENCODING_PCM_16BIT,Math.max(buf.length*2,3200),AudioTrack.MODE_STATIC);
        try {
            track.write(buf,0,n);track.play();SystemClock.sleep(70);
        } finally { track.release(); }
    }
    private static boolean waitForWake(KwsEngine engine,long deadline) throws Exception {
        int min=AudioRecord.getMinBufferSize(16000,AudioFormat.CHANNEL_IN_STEREO,AudioFormat.ENCODING_PCM_16BIT);
        AudioRecord capture=new AudioRecord(MediaRecorder.AudioSource.MIC,16000,
            AudioFormat.CHANNEL_IN_STEREO,AudioFormat.ENCODING_PCM_16BIT,Math.max(min,32000));
        double previousInput=0,previousOutput=0,alpha=Math.exp(-2*Math.PI*60/16000);
        try {
            if(capture.getState()!=AudioRecord.STATE_INITIALIZED) throw new IllegalStateException("Standby microphone unavailable");
            capture.startRecording();
            UiBridge.state("standby",false,false);
            short[] stereo=new short[640];
            int quiet=0;
            while(SessionControl.enabled && SystemClock.elapsedRealtime()<deadline) {
                if("wake".equals(SessionControl.poll())) {
                    UiBridge.state("connecting",true,true);return true;
                }
                int count=capture.read(stereo,0,stereo.length,AudioRecord.READ_NON_BLOCKING);
                if(count<0 || count%2!=0) throw new IllegalStateException("Standby capture failed");
                if(count==0) { SystemClock.sleep(5);continue; }
                // Silence gate: skip inference when nobody is speaking, which keeps
                // the wake engine from holding a core all day on this CPU.
                double energy=0;for(int i=0;i<count;i++){double v=stereo[i];energy+=v*v;}
                energy/=count;
                if(energy<400) {
                    if(quiet<3){quiet++;}
                    if(quiet>=3) continue;
                } else if(quiet>=3) {engine.reset();quiet=0;}
                float[] mono=new float[count/2];
                for(int i=0;i<mono.length;i++) {
                    double sample=stereo[2*i];
                    double filtered=alpha*(previousOutput+sample-previousInput);
                    previousInput=sample;previousOutput=filtered;
                    mono[i]=(float)(Math.max(-32768,Math.min(32767,filtered*12))/32768.0);
                }
                boolean detected=engine.feed(mono);
                if(detected) {
                    Log.i("DoubaoTiming","wake_hit="+SystemClock.elapsedRealtime());
                    UiBridge.state("connecting",true,true);cue();return true;
                }
            }
            return false;
        } finally {
            if(capture.getRecordingState()==AudioRecord.RECORDSTATE_RECORDING)capture.stop();
            capture.release();
        }
    }
    public static void runForever(String model,String config) throws Exception {
        PcmPlayer.context();SessionControl.enabled=true;
        UiBridge.state("standby",false,true);
        try(KwsEngine engine=new KwsEngine(model)) {
            SessionControl.engine=engine;
            while(SessionControl.enabled) {
                engine.reset();
                if(!waitForWake(engine,Long.MAX_VALUE))break;
                Log.i("DoubaoTiming","session_start="+SystemClock.elapsedRealtime());
                try {AudioEndpoint.run(new String[]{config});}
                catch(Exception e) {System.out.println("SESSION_FAILED "+e.getClass().getSimpleName());UiBridge.state("error",false,false);}
                SessionControl.clear();SystemClock.sleep(500);
            }
        } finally {SessionControl.engine=null;}
    }
}
