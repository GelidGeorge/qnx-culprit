/*
 * motor_ctl: the 1 kHz control loop whose deadline we care about.
 *
 * A periodic timer delivers a pulse every DEMO_PERIOD_US. Each cycle reads the
 * sensor (/dev/sensor, served by sensor_srv), runs the control law, and every
 * DEMO_LOG_EVERY cycles logs a status line. A cycle must finish within
 * DEMO_DEADLINE_US of its ideal release time (t0 + n * period).
 *
 * Logging is a non-blocking pulse to the logger. With "-b logblock" it becomes a
 * synchronous MsgSend(), which blocks the loop while the logger does slow I/O.
 *
 * Trace markers (user events, see demo.h) record releases, sensor round trips,
 * logging and deadline misses so the analyzer can line them up with kernel events.
 *
 * With "-b mutex" or "-b mutexfix" a calibration thread (priority DEMO_PRIO_CALIB) updates
 * a table every DEMO_CALIB_EVERY_US, holding a mutex for DEMO_CALIB_HOLD_US; each cycle
 * reads the table under the same mutex. "mutex" creates it with PTHREAD_PRIO_NONE (no
 * priority inheritance); "mutexfix" keeps QNX's default, PTHREAD_PRIO_INHERIT.
 *
 *   motor_ctl [-b bug] [-d seconds]
 */
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <signal.h>
#include <time.h>
#include <pthread.h>
#include <sys/dispatch.h>
#include "demo.h"

static pthread_mutex_t calib_mu;
static volatile int32_t calib_table[16];

static void *calib_thread(void *arg)
{
    if (demo_setup_thread("calibrate", DEMO_PRIO_CALIB) == -1) return NULL;
    struct timespec every = { 0, DEMO_CALIB_EVERY_US * 1000L };
    for (uint32_t n = 1;; n++) {
        nanosleep(&every, NULL);
        demo_spin_us((n * 389u) % DEMO_CALIB_PREP_US);  /* prepare the update, no lock held;
                                                         * how long varies from update to update */
        pthread_mutex_lock(&calib_mu);
        demo_trace(DEMO_EV_CALIB_LOCK, (int)n, 0);
        demo_spin_us(DEMO_CALIB_HOLD_US);          /* recompute the table */
        for (int i = 0; i < 16; i++) calib_table[i] = (int32_t)(n + i);
        demo_trace(DEMO_EV_CALIB_UNLOCK, (int)n, 0);
        pthread_mutex_unlock(&calib_mu);
    }
    return NULL;
}

int main(int argc, char **argv)
{
    enum demo_bug bug = DEMO_BUG_NONE;
    int secs = 5, opt;
    while ((opt = getopt(argc, argv, "b:d:")) != -1) {
        if (opt == 'b') bug = demo_parse_bug(optarg);
        if (opt == 'd') secs = atoi(optarg);
    }
    if ((int)bug < 0 || secs <= 0) {
        fprintf(stderr, "usage: motor_ctl [-b none|inversion|hog|logblock|mutex|mutexfix] [-d seconds]\n");
        return 1;
    }

    if (demo_setup_thread("motor_ctl", DEMO_PRIO_MOTOR) == -1) return 1;

    const int use_calib = bug == DEMO_BUG_MUTEX || bug == DEMO_BUG_MUTEXFIX;
    if (use_calib) {
        pthread_mutexattr_t ma;
        pthread_mutexattr_init(&ma);
        if (bug == DEMO_BUG_MUTEX)                                         /* THE BUG */
            pthread_mutexattr_setprotocol(&ma, PTHREAD_PRIO_NONE);
        else
            pthread_mutexattr_setprotocol(&ma, PTHREAD_PRIO_INHERIT);      /* QNX's default */
        if (pthread_mutex_init(&calib_mu, &ma) != 0) { perror("pthread_mutex_init"); return 1; }
        pthread_t ct;
        if (pthread_create(&ct, NULL, calib_thread, NULL) != 0) { perror("calib thread"); return 1; }
    }

    int sensor = -1;
    for (int i = 0; i < 50 && (sensor = open(DEMO_SENSOR_PATH, O_RDONLY)) == -1; i++) usleep(100000);
    if (sensor == -1) { perror("open " DEMO_SENSOR_PATH); return 1; }

    int log_coid = -1;
    for (int i = 0; i < 50 && (log_coid = name_open(DEMO_LOGGER_NAME, 0)) == -1; i++) usleep(100000);
    if (log_coid == -1) { perror("name_open " DEMO_LOGGER_NAME); return 1; }

    int chid = ChannelCreate(_NTO_CHF_PRIVATE);
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (chid == -1 || coid == -1) { perror("channel"); return 1; }

    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, DEMO_PRIO_MOTOR, DEMO_PULSE_TICK, 0);
    timer_t tid;
    if (timer_create(CLOCK_MONOTONIC, &ev, &tid) == -1) { perror("timer_create"); return 1; }
    struct itimerspec its = {
        .it_value    = { 0, DEMO_PERIOD_US * 1000L },
        .it_interval = { 0, DEMO_PERIOD_US * 1000L },
    };

    char banner[64];
    snprintf(banner, sizeof banner, "motor_ctl bug=%s period=%dus deadline=%dus",
             demo_bug_name(bug), DEMO_PERIOD_US, DEMO_DEADLINE_US);
    demo_trace_str(1, banner);
    printf("%s\n", banner);
    fflush(stdout);

    if (timer_settime(tid, 0, &its, NULL) == -1) { perror("timer_settime"); return 1; }

    const uint64_t period = DEMO_PERIOD_US * 1000ull, deadline = DEMO_DEADLINE_US * 1000ull;
    const uint32_t ncycles = (uint32_t)secs * (1000000u / DEMO_PERIOD_US);
    uint64_t t0 = 0, worst = 0, sum = 0;
    uint32_t misses = 0, worst_cycle = 0;
    struct _pulse pulse;

    for (uint32_t n = 0; n < ncycles; n++) {
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) == -1) {
            if (errno == EINTR) { n--; continue; }
            perror("MsgReceivePulse");
            return 1;
        }
        uint64_t now = demo_now_ns();
        if (n == 0) t0 = now;
        uint64_t release = t0 + n * period;
        demo_trace(DEMO_EV_CYCLE_START, (int)n, (int)((now - release) / 1000));

        /* 1. read the sensor (MsgSend to sensor_srv under the hood) */
        int32_t sample = 0;
        uint64_t t = demo_now_ns();
        demo_trace(DEMO_EV_SENSOR_REQ, (int)n, 0);
        if (read(sensor, &sample, sizeof sample) != (ssize_t)sizeof sample) {
            perror("read sensor");
            return 1;
        }
        demo_trace(DEMO_EV_SENSOR_REPLY, (int)n, (int)((demo_now_ns() - t) / 1000));

        /* 2. control law (with the mutex bugs: using the shared calibration table) */
        if (use_calib) {
            pthread_mutex_lock(&calib_mu);
            sample += calib_table[n % 16];
            pthread_mutex_unlock(&calib_mu);
        }
        demo_spin_us(DEMO_MOTOR_WORK_US);

        /* 3. status log */
        if (n % DEMO_LOG_EVERY == 0) {
            t = demo_now_ns();
            if (bug == DEMO_BUG_LOGBLOCK) {                              /* THE BUG */
                demo_trace(DEMO_EV_LOG_SEND, (int)n, 1);
                struct demo_log_msg m = { .type = DEMO_LOG_MSG_TYPE, .cycle = n };
                snprintf(m.text, sizeof m.text, "cycle %u sample %d", n, (int)sample);
                MsgSend(log_coid, &m, sizeof m, NULL, 0);
            } else {
                demo_trace(DEMO_EV_LOG_SEND, (int)n, 0);
                MsgSendPulse(log_coid, DEMO_PRIO_LOGGER, DEMO_PULSE_LOG, (int)n);
            }
            demo_trace(DEMO_EV_LOG_DONE, (int)n, (int)((demo_now_ns() - t) / 1000));
        }

        uint64_t resp = demo_now_ns() - release;
        demo_trace(DEMO_EV_CYCLE_END, (int)n, (int)(resp / 1000));
        if (resp > deadline) {
            misses++;
            demo_trace(DEMO_EV_DEADLINE_MISS, (int)n, (int)((resp - deadline) / 1000));
        }
        sum += resp;
        if (resp > worst) { worst = resp; worst_cycle = n; }
    }

    timer_delete(tid);
    printf("motor_ctl: bug=%s cycles=%u misses=%u (%.2f%%) mean_resp=%lluus worst_resp=%lluus at cycle %u\n",
           demo_bug_name(bug), ncycles, misses, 100.0 * misses / ncycles,
           (unsigned long long)(sum / ncycles / 1000), (unsigned long long)(worst / 1000), worst_cycle);
    return 0;
}
