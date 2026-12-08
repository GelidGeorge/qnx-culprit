/*
 * Deadline Detective demo target: shared definitions.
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
 *
 * Every process pins itself to CPU 0 so the contention is deterministic.
 */
#ifndef DD_H
#define DD_H

#include <stdint.h>
#include <string.h>
#include <time.h>
#include <sys/neutrino.h>
#include <sys/trace.h>

/* ---- scheduling (SCHED_FIFO priorities) ---- */
#define DD_PRIO_MOTOR       50
#define DD_PRIO_PLANNER     30   /* "hog" bug raises it to DD_PRIO_HOG */
#define DD_PRIO_HOG         60
#define DD_PRIO_SENSOR      10   /* base priority; inherits from clients unless fixed */
#define DD_PRIO_LOGGER      10

/* ---- timing ---- */
#define DD_PERIOD_US        1000 /* 1 kHz */
#define DD_DEADLINE_US      700  /* cycle must finish within 700 us of its release */
#define DD_SENSOR_WORK_US   150  /* sensor_srv spends this per read */
#define DD_MOTOR_WORK_US    100  /* motor_ctl control-law compute per cycle */
#define DD_LOGGER_WORK_US   2500 /* logger's slow handling of a synchronous message */
#define DD_LOG_EVERY        100  /* motor_ctl logs once per this many cycles */
#define DD_PLANNER_BURST_US 6000 /* planner computes this long ... */
#define DD_PLANNER_IDLE_US  14000/* ... then sleeps this long */

/* ---- names ---- */
#define DD_SENSOR_PATH      "/dev/sensor"
#define DD_LOGGER_NAME      "dd_logger"

/* ---- trace user events (class _NTO_TRACE_USER, codes 0..1023) ----
 * Simple user events carry two 32-bit ints (d0, d1).
 */
enum dd_event {
    DD_EV_CYCLE_START  = 100, /* d0 = cycle, d1 = release lateness (us)        */
    DD_EV_CYCLE_END    = 101, /* d0 = cycle, d1 = response time from release (us) */
    DD_EV_DEADLINE_MISS= 102, /* d0 = cycle, d1 = overrun past deadline (us)    */
    DD_EV_SENSOR_REQ   = 110, /* d0 = cycle, d1 = 0  (motor_ctl -> sensor_srv)  */
    DD_EV_SENSOR_REPLY = 111, /* d0 = cycle, d1 = wait (us)                     */
    DD_EV_LOG_SEND     = 120, /* d0 = cycle, d1 = 1 blocking / 0 pulse          */
    DD_EV_LOG_DONE     = 121, /* d0 = cycle, d1 = wait (us)                     */
    DD_EV_SRV_BEGIN    = 130, /* sensor_srv: d0 = request no, d1 = its priority */
    DD_EV_SRV_END      = 131, /* sensor_srv: d0 = request no, d1 = work (us)    */
    DD_EV_PLAN_BURST   = 140, /* planner: d0 = burst no, d1 = burst length (us) */
    DD_EV_PLAN_IDLE    = 141, /* planner: d0 = burst no, d1 = 0                 */
    DD_EV_LOG_BEGIN    = 150, /* logger: d0 = msg no, d1 = 1 sync / 0 pulse     */
    DD_EV_LOG_END      = 151, /* logger: d0 = msg no, d1 = work (us)            */
};

/* Log message to the logger (synchronous MsgSend). */
#define DD_LOG_MSG_TYPE     0x4444
#define DD_PULSE_LOG        (_PULSE_CODE_MINAVAIL + 1)
#define DD_PULSE_TICK       (_PULSE_CODE_MINAVAIL + 2)

struct dd_log_msg {
    uint16_t type;        /* DD_LOG_MSG_TYPE */
    uint16_t pad;
    uint32_t cycle;
    char     text[48];
};

enum dd_bug { DD_BUG_NONE, DD_BUG_INVERSION, DD_BUG_HOG, DD_BUG_LOGBLOCK };

static inline enum dd_bug dd_parse_bug(const char *s)
{
    if (!s || !strcmp(s, "none"))      return DD_BUG_NONE;
    if (!strcmp(s, "inversion"))       return DD_BUG_INVERSION;
    if (!strcmp(s, "hog"))             return DD_BUG_HOG;
    if (!strcmp(s, "logblock"))        return DD_BUG_LOGBLOCK;
    return (enum dd_bug)-1;
}

static inline const char *dd_bug_name(enum dd_bug b)
{
    switch (b) {
    case DD_BUG_NONE:      return "none";
    case DD_BUG_INVERSION: return "inversion";
    case DD_BUG_HOG:       return "hog";
    case DD_BUG_LOGBLOCK:  return "logblock";
    }
    return "?";
}

/* ---- helpers ---- */
static inline uint64_t dd_now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

/* Busy-compute for roughly us microseconds (simulated work, no syscalls). */
static inline void dd_spin_us(unsigned us)
{
    uint64_t end = dd_now_ns() + (uint64_t)us * 1000ull;
    volatile uint32_t x = 1;
    while (dd_now_ns() < end) {
        for (int i = 0; i < 200; i++) x = x * 1664525u + 1013904223u;
    }
}

static inline void dd_trace(int code, int d0, int d1)
{
    (void)TraceEvent(_NTO_TRACE_INSERTSUSEREVENT, code, d0, d1);
}

static inline void dd_trace_str(int code, const char *s)
{
    (void)TraceEvent(_NTO_TRACE_INSERTUSRSTREVENT, code, s);
}

int dd_setup_thread(const char *name, int prio);   /* dd_common.c */

#endif /* DD_H */
