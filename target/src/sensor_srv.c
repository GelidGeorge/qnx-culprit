/*
 * sensor_srv: resource manager serving /dev/sensor. Each read() returns one
 * 32-bit sample after DEMO_SENSOR_WORK_US of simulated acquisition and filtering.
 *
 * It's single-threaded at base priority DEMO_PRIO_SENSOR. Normally QNX priority
 * inheritance runs the receiving thread at the client's priority while it
 * serves motor_ctl. With "-b inversion" the channel is created with
 * _NTO_CHF_FIXED_PRIORITY, so the server stays at its low base priority and any
 * mid-priority thread (the planner) can preempt it while motor_ctl waits:
 * classic priority inversion.
 */
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <errno.h>
#include <sched.h>
#include <sys/iofunc.h>
#include <sys/dispatch.h>
#include "demo.h"

static resmgr_connect_funcs_t connect_funcs;
static resmgr_io_funcs_t      io_funcs;
static iofunc_attr_t          attr;
static uint32_t               nreq;

static int cur_priority(void)
{
    struct sched_param p;
    if (SchedGet(0, 0, &p) == -1) return -1;
    return p.sched_curpriority;
}

static int io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    int st = iofunc_read_verify(ctp, msg, ocb, NULL);
    if (st != EOK) return st;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;

    uint32_t n = ++nreq;
    uint64_t t = demo_now_ns();
    demo_trace(DEMO_EV_SRV_BEGIN, (int)n, cur_priority());

    demo_spin_us(DEMO_SENSOR_WORK_US);                 /* acquire + filter */
    int32_t sample = (int32_t)(1000 + (n % 50));   /* fake encoder value */

    demo_trace(DEMO_EV_SRV_END, (int)n, (int)((demo_now_ns() - t) / 1000));

    size_t nb = msg->i.nbytes < sizeof sample ? msg->i.nbytes : sizeof sample;
    _IO_SET_READ_NBYTES(ctp, nb);
    MsgReply(ctp->rcvid, (long)nb, &sample, nb);
    return _RESMGR_NOREPLY;
}

int main(int argc, char **argv)
{
    enum demo_bug bug = DEMO_BUG_NONE;
    int opt;
    while ((opt = getopt(argc, argv, "b:")) != -1) {
        if (opt == 'b') bug = demo_parse_bug(optarg);
    }
    if ((int)bug < 0) { fprintf(stderr, "sensor_srv: unknown bug\n"); return 1; }

    if (demo_setup_thread("sensor_srv", DEMO_PRIO_SENSOR) == -1) return 1;

    unsigned chflags = _NTO_CHF_DISCONNECT | _NTO_CHF_UNBLOCK;
    if (bug == DEMO_BUG_INVERSION) chflags |= _NTO_CHF_FIXED_PRIORITY;   /* THE BUG */
    int chid = ChannelCreate(chflags);
    if (chid == -1) { perror("ChannelCreate"); return 1; }

    dispatch_t *dpp = dispatch_create_channel(chid, DISPATCH_FLAG_NOLOCK);
    if (!dpp) { perror("dispatch_create_channel"); return 1; }

    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &io_funcs);
    io_funcs.read = io_read;
    iofunc_attr_init(&attr, S_IFCHR | 0666, NULL, NULL);

    resmgr_attr_t rattr = { .nparts_max = 1, .msg_max_size = 2048 };
    if (resmgr_attach(dpp, &rattr, DEMO_SENSOR_PATH, _FTYPE_ANY, 0,
                      &connect_funcs, &io_funcs, &attr) == -1) {
        perror("resmgr_attach");
        return 1;
    }

    char banner[64];
    snprintf(banner, sizeof banner, "sensor_srv bug=%s fixed_prio=%d",
             demo_bug_name(bug), bug == DEMO_BUG_INVERSION);
    demo_trace_str(1, banner);
    printf("%s\n", banner);
    fflush(stdout);

    dispatch_context_t *ctp = dispatch_context_alloc(dpp);
    for (;;) {
        dispatch_context_t *c = dispatch_block(ctp);
        if (!c) { if (errno == EINTR) continue; perror("dispatch_block"); return 1; }
        ctp = c;
        dispatch_handler(ctp);
    }
}
