package studio.embed;

/** Align a source cue with the host's actual event. Source and host units are both ticks. */
public record EventClock(int sourceLength, int sourceCue, int eventCue, double end) {
    public EventClock {
        if (sourceLength<1 || sourceCue<1 || sourceCue>sourceLength || eventCue<1
                || !Double.isFinite(end) || (sourceCue==sourceLength ? end!=eventCue : end<=eventCue))
            throw new IllegalArgumentException("Expected a strictly increasing timeline");
    }
    public static EventClock fit(int duration,int sourceCue,int actualTicks){
        return new EventClock(duration,sourceCue,actualTicks,(double)duration*actualTicks/sourceCue);
    }
    public double source(double age) {
        if(!Double.isFinite(age))throw new IllegalArgumentException("Non-finite age");
        if(age<=0)return 0;
        if(age>=end)return sourceLength;
        if(age<=eventCue)return age*sourceCue/eventCue;
        return sourceCue+(age-eventCue)*(sourceLength-sourceCue)/(end-eventCue);
    }
}
