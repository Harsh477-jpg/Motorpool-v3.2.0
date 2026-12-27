package app.motorpool.fleet;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;

/** Sends the last readings of a trip that ended without signal, once the phone is online again. */
public class SendJob extends JobService {
    static void plan(Context context) {
        JobInfo job = new JobInfo.Builder(1, new ComponentName(context, SendJob.class)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setBackoffCriteria(30_000, JobInfo.BACKOFF_POLICY_LINEAR).build();
        context.getSystemService(JobScheduler.class).schedule(job);
    }

    @Override public boolean onStartJob(JobParameters params) {
        new Thread(() -> jobFinished(params, Server.flush(Store.get(this)) == Server.Sent.NO_SIGNAL)).start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters params) { return true; }
}
