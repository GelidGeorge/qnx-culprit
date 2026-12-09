/*
 * logger: message-passing log server registered as DEMO_LOGGER_NAME.
 *
 * Pulses (DEMO_PULSE_LOG) are the intended interface: they're queued without
 * blocking the sender and handled cheaply. A synchronous struct demo_log_msg is
 * handled the "slow" way (DEMO_LOGGER_WORK_US, standing in for formatting +
 * write + fsync) before replying, so a caller doing MsgSend() blocks for
 * that long. With priority inheritance the logger even runs that work at the
 * caller's priority.
 */
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <errno.h>
#include <sys/dispatch.h>
#include <sys/iomsg.h>
#include "demo.h"

typedef union {
    uint16_t          type;
    struct _pulse     pulse;
    struct demo_log_msg log;
    char              raw[256];
} logger_msg_t;

int main(int argc, char **argv)
{
    enum demo_bug bug = DEMO_BUG_NONE;
    int opt;
    while ((opt = getopt(argc, argv, "b:")) != -1) {
        if (opt == 'b') bug = demo_parse_bug(optarg);
    }
    if ((int)bug < 0) { fprintf(stderr, "logger: unknown bug\n"); return 1; }

    if (demo_setup_thread("logger", DEMO_PRIO_LOGGER) == -1) return 1;

    name_attach_t *att = name_attach(NULL, DEMO_LOGGER_NAME, 0);
    if (!att) { perror("name_attach"); return 1; }

    char banner[64];
    snprintf(banner, sizeof banner, "logger bug=%s", demo_bug_name(bug));
    demo_trace_str(1, banner);
    printf("%s\n", banner);
    fflush(stdout);

    uint32_t nmsg = 0;
    logger_msg_t m;
    for (;;) {
        rcvid_t rcvid = MsgReceive(att->chid, &m, sizeof m, NULL);
        if (rcvid == -1) { if (errno == EINTR) continue; perror("MsgReceive"); return 1; }

        if (rcvid == 0) {                         /* pulse */
            if (m.pulse.code == _PULSE_CODE_DISCONNECT) {
                ConnectDetach(m.pulse.scoid);
            } else if (m.pulse.code == DEMO_PULSE_LOG) {
                uint64_t t = demo_now_ns();
                demo_trace(DEMO_EV_LOG_BEGIN, (int)++nmsg, 0);
                demo_spin_us(30);                   /* append to ring buffer */
                demo_trace(DEMO_EV_LOG_END, (int)nmsg, (int)((demo_now_ns() - t) / 1000));
            }
            continue;
        }

        if (m.type == _IO_CONNECT) {              /* name_open() handshake */
            MsgReply(rcvid, EOK, NULL, 0);
            continue;
        }
        if (m.type == DEMO_LOG_MSG_TYPE) {
            uint64_t t = demo_now_ns();
            demo_trace(DEMO_EV_LOG_BEGIN, (int)++nmsg, 1);
            demo_spin_us(DEMO_LOGGER_WORK_US);        /* format + write + fsync */
            demo_trace(DEMO_EV_LOG_END, (int)nmsg, (int)((demo_now_ns() - t) / 1000));
            MsgReply(rcvid, EOK, NULL, 0);
            continue;
        }
        MsgError(rcvid, ENOSYS);
    }
}
