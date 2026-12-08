/*
 * logger: message-passing log server registered as DD_LOGGER_NAME.
 *
 * Pulses (DD_PULSE_LOG) are the intended interface: they're queued without
 * blocking the sender and handled cheaply. A synchronous struct dd_log_msg is
 * handled the "slow" way (DD_LOGGER_WORK_US, standing in for formatting +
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
#include "dd.h"

typedef union {
    uint16_t          type;
    struct _pulse     pulse;
    struct dd_log_msg log;
    char              raw[256];
} logger_msg_t;

int main(int argc, char **argv)
{
    enum dd_bug bug = DD_BUG_NONE;
    int opt;
    while ((opt = getopt(argc, argv, "b:")) != -1) {
        if (opt == 'b') bug = dd_parse_bug(optarg);
    }
    if ((int)bug < 0) { fprintf(stderr, "logger: unknown bug\n"); return 1; }

    if (dd_setup_thread("logger", DD_PRIO_LOGGER) == -1) return 1;

    name_attach_t *att = name_attach(NULL, DD_LOGGER_NAME, 0);
    if (!att) { perror("name_attach"); return 1; }

    char banner[64];
    snprintf(banner, sizeof banner, "logger bug=%s", dd_bug_name(bug));
    dd_trace_str(1, banner);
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
            } else if (m.pulse.code == DD_PULSE_LOG) {
                uint64_t t = dd_now_ns();
                dd_trace(DD_EV_LOG_BEGIN, (int)++nmsg, 0);
                dd_spin_us(30);                   /* append to ring buffer */
                dd_trace(DD_EV_LOG_END, (int)nmsg, (int)((dd_now_ns() - t) / 1000));
            }
            continue;
        }

        if (m.type == _IO_CONNECT) {              /* name_open() handshake */
            MsgReply(rcvid, EOK, NULL, 0);
            continue;
        }
        if (m.type == DD_LOG_MSG_TYPE) {
            uint64_t t = dd_now_ns();
            dd_trace(DD_EV_LOG_BEGIN, (int)++nmsg, 1);
            dd_spin_us(DD_LOGGER_WORK_US);        /* format + write + fsync */
            dd_trace(DD_EV_LOG_END, (int)nmsg, (int)((dd_now_ns() - t) / 1000));
            MsgReply(rcvid, EOK, NULL, 0);
            continue;
        }
        MsgError(rcvid, ENOSYS);
    }
}
