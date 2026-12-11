/*
 * Culprit demo target: shared definitions.
 *
 * Four processes make a small "motor controller" whose 1 kHz loop has a deadline:
 *   motor_ctl   1 kHz control loop (timer pulse), reads /dev/sensor, logs to logger
 *   sensor_srv  resource manager serving /dev/sensor
 *   planner     bursty background CPU work
 *   logger      message-passing log server
 *
 * Each process takes "-b <bug>" to switch on one of the scripted faults:
 *   none       healthy system
 *   inversion  sensor_srv's channel uses _NTO_CHF_FIXED_PRIORITY, so its thread
 *              doesn't inherit motor_ctl's priority and the planner preempts it
 *              (priority inversion)
 *   hog        planner runs above motor_ctl's priority (high-priority CPU hog)
 *   logblock   motor_ctl does a blocking MsgSend() to the slow logger inside the
 *              loop, instead of a non-blocking pulse
 *   mutex      motor_ctl shares a calibration table with a low-priority calibration
 *              thread under a mutex created with PTHREAD_PRIO_NONE: the holder does not
 *              inherit motor_ctl's priority, and the planner preempts it (priority
 *              inversion through a mutex)
 *   mutexfix   the same, with QNX's default mutex (PTHREAD_PRIO_INHERIT): the fix
 *
 * Every process pins itself to CPU 0 so the contention is deterministic.
 */
#ifndef DEMO_H
#define DEMO_H

#include <stdint.h>
#include <string.h>
#include <time.h>
#include <sys/neutrino.h>
#include <sys/trace.h>

/* ---- scheduling (SCHED_FIFO priorities) ---- */
#define DEMO_PRIO_MOTOR       50
#define DEMO_PRIO_PLANNER     30   /* "hog" bug raises it to DEMO_PRIO_HOG */
#define DEMO_PRIO_HOG         60
#define DEMO_PRIO_SENSOR      10   /* base priority; inherits from clients unless fixed */
#define DEMO_PRIO_LOGGER      10

/* ---- timing ---- */
#define DEMO_PERIOD_US        1000 /* 1 kHz */
#define DEMO_DEADLINE_US      700  /* cycle must finish within 700 us of its release */
#define DEMO_SENSOR_WORK_US   150  /* sensor_srv spends this per read */
#define DEMO_MOTOR_WORK_US    100  /* motor_ctl control-law compute per cycle */
#define DEMO_LOGGER_WORK_US   2500 /* logger's slow handling of a synchronous message */
#define DEMO_LOG_EVERY        100  /* motor_ctl logs once per this many cycles */
#define DEMO_PLANNER_BURST_US 6000 /* planner computes this long ... */
#define DEMO_PLANNER_IDLE_US  14000/* ... then sleeps this long */
#define DEMO_PRIO_CALIB       10   /* mutex bugs: the calibration thread in motor_ctl */
#define DEMO_CALIB_PREP_US    1700 /* it prepares an update without the mutex (0 to this
                                      long: the work varies), then ... */
#define DEMO_CALIB_HOLD_US    300  /* ... writes the table under the mutex this long, ... */
#define DEMO_CALIB_EVERY_US   2000 /* ... this often */

/* ---- names ---- */
#define DEMO_SENSOR_PATH      "/dev/sensor"
#define DEMO_LOGGER_NAME      "demo_logger"

/* ---- trace user events (class _NTO_TRACE_USER, codes 0..1023) ----
 * Simple user events carry two 32-bit ints (d0, d1).
 */
enum demo_event {
    DEMO_EV_CYCLE_START  = 100, /* d0 = cycle, d1 = release lateness (us)        */
    DEMO_EV_CYCLE_END    = 101, /* d0 = cycle, d1 = response time from release (us) */
    DEMO_EV_DEADLINE_MISS= 102, /* d0 = cycle, d1 = overrun past deadline (us)    */
    DEMO_EV_SENSOR_REQ   = 110, /* d0 = cycle, d1 = 0  (motor_ctl -> sensor_srv)  */
    DEMO_EV_SENSOR_REPLY = 111, /* d0 = cycle, d1 = wait (us)                     */
    DEMO_EV_LOG_SEND     = 120, /* d0 = cycle, d1 = 1 blocking / 0 pulse          */
    DEMO_EV_LOG_DONE     = 121, /* d0 = cycle, d1 = wait (us)                     */
    DEMO_EV_SRV_BEGIN    = 130, /* sensor_srv: d0 = request no, d1 = its priority */
    DEMO_EV_SRV_END      = 131, /* sensor_srv: d0 = request no, d1 = work (us)    */
    DEMO_EV_PLAN_BURST   = 140, /* planner: d0 = burst no, d1 = burst length (us) */
    DEMO_EV_PLAN_IDLE    = 141, /* planner: d0 = burst no, d1 = 0                 */
    DEMO_EV_LOG_BEGIN    = 150, /* logger: d0 = msg no, d1 = 1 sync / 0 pulse     */
    DEMO_EV_LOG_END      = 151, /* logger: d0 = msg no, d1 = work (us)            */
    DEMO_EV_CALIB_LOCK   = 160, /* calibration thread: d0 = update no, d1 = 0     */
    DEMO_EV_CALIB_UNLOCK = 161, /* calibration thread: d0 = update no, d1 = 0     */
};

/* Log message to the logger (synchronous MsgSend). */
#define DEMO_LOG_MSG_TYPE     0x4444
#define DEMO_PULSE_LOG        (_PULSE_CODE_MINAVAIL + 1)
#define DEMO_PULSE_TICK       (_PULSE_CODE_MINAVAIL + 2)

struct demo_log_msg {
    uint16_t type;        /* DEMO_LOG_MSG_TYPE */
    uint16_t pad;
    uint32_t cycle;
    char     text[48];
};

enum demo_bug { DEMO_BUG_NONE, DEMO_BUG_INVERSION, DEMO_BUG_HOG, DEMO_BUG_LOGBLOCK,
                DEMO_BUG_MUTEX, DEMO_BUG_MUTEXFIX };

static inline enum demo_bug demo_parse_bug(const char *s)
{
    if (!s || !strcmp(s, "none"))      return DEMO_BUG_NONE;
    if (!strcmp(s, "inversion"))       return DEMO_BUG_INVERSION;
    if (!strcmp(s, "hog"))             return DEMO_BUG_HOG;
    if (!strcmp(s, "logblock"))        return DEMO_BUG_LOGBLOCK;
    if (!strcmp(s, "mutex"))           return DEMO_BUG_MUTEX;
    if (!strcmp(s, "mutexfix"))        return DEMO_BUG_MUTEXFIX;
    return (enum demo_bug)-1;
}

static inline const char *demo_bug_name(enum demo_bug b)
{
    switch (b) {
    case DEMO_BUG_NONE:      return "none";
    case DEMO_BUG_INVERSION: return "inversion";
    case DEMO_BUG_HOG:       return "hog";
    case DEMO_BUG_LOGBLOCK:  return "logblock";
    case DEMO_BUG_MUTEX:     return "mutex";
    case DEMO_BUG_MUTEXFIX:  return "mutexfix";
    }
    return "?";
}

/* ---- helpers ---- */
static inline uint64_t demo_now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

/* Busy-compute for roughly us microseconds (simulated work, no syscalls). */
static inline void demo_spin_us(unsigned us)
{
    uint64_t end = demo_now_ns() + (uint64_t)us * 1000ull;
    volatile uint32_t x = 1;
    while (demo_now_ns() < end) {
        for (int i = 0; i < 200; i++) x = x * 1664525u + 1013904223u;
    }
}

static inline void demo_trace(int code, int d0, int d1)
{
    (void)TraceEvent(_NTO_TRACE_INSERTSUSEREVENT, code, d0, d1);
}

static inline void demo_trace_str(int code, const char *s)
{
    (void)TraceEvent(_NTO_TRACE_INSERTUSRSTREVENT, code, s);
}

int demo_setup_thread(const char *name, int prio);   /* demo_common.c */

#endif /* DEMO_H */
