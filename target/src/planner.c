/*
 * planner: bursty background computation (path planning). It computes for
 * DD_PLANNER_BURST_US, then sleeps DD_PLANNER_IDLE_US, forever.
 *
 * Normally it runs at DD_PRIO_PLANNER, below motor_ctl but above sensor_srv's
 * base priority. With "-b hog" it runs at DD_PRIO_HOG, above motor_ctl, and
 * each burst starves the control loop.
 */
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <time.h>
#include "dd.h"

int main(int argc, char **argv)
{
    enum dd_bug bug = DD_BUG_NONE;
    int opt;
    while ((opt = getopt(argc, argv, "b:")) != -1) {
        if (opt == 'b') bug = dd_parse_bug(optarg);
    }
    if ((int)bug < 0) { fprintf(stderr, "planner: unknown bug\n"); return 1; }

    int prio = bug == DD_BUG_HOG ? DD_PRIO_HOG : DD_PRIO_PLANNER;   /* THE BUG */
    if (dd_setup_thread("planner", prio) == -1) return 1;

    char banner[64];
    snprintf(banner, sizeof banner, "planner bug=%s prio=%d", dd_bug_name(bug), prio);
    dd_trace_str(1, banner);
    printf("%s\n", banner);
    fflush(stdout);

    struct timespec idle = {
        .tv_sec = DD_PLANNER_IDLE_US / 1000000,
        .tv_nsec = (DD_PLANNER_IDLE_US % 1000000) * 1000L,
    };
    for (uint32_t n = 1;; n++) {
        dd_trace(DD_EV_PLAN_BURST, (int)n, DD_PLANNER_BURST_US);
        dd_spin_us(DD_PLANNER_BURST_US);
        dd_trace(DD_EV_PLAN_IDLE, (int)n, 0);
        nanosleep(&idle, NULL);
    }
}
