/*
 * planner: bursty background computation (path planning). It computes for
 * DEMO_PLANNER_BURST_US, then sleeps DEMO_PLANNER_IDLE_US, forever.
 *
 * Normally it runs at DEMO_PRIO_PLANNER, below motor_ctl but above sensor_srv's
 * base priority. With "-b hog" it runs at DEMO_PRIO_HOG, above motor_ctl, and
 * each burst starves the control loop.
 */
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <time.h>
#include "demo.h"

int main(int argc, char **argv)
{
    enum demo_bug bug = DEMO_BUG_NONE;
    int opt;
    while ((opt = getopt(argc, argv, "b:")) != -1) {
        if (opt == 'b') bug = demo_parse_bug(optarg);
    }
    if ((int)bug < 0) { fprintf(stderr, "planner: unknown bug\n"); return 1; }

    int prio = bug == DEMO_BUG_HOG ? DEMO_PRIO_HOG : DEMO_PRIO_PLANNER;   /* THE BUG */
    if (demo_setup_thread("planner", prio) == -1) return 1;

    char banner[64];
    snprintf(banner, sizeof banner, "planner bug=%s prio=%d", demo_bug_name(bug), prio);
    demo_trace_str(1, banner);
    printf("%s\n", banner);
    fflush(stdout);

    struct timespec idle = {
        .tv_sec = DEMO_PLANNER_IDLE_US / 1000000,
        .tv_nsec = (DEMO_PLANNER_IDLE_US % 1000000) * 1000L,
    };
    for (uint32_t n = 1;; n++) {
        demo_trace(DEMO_EV_PLAN_BURST, (int)n, DEMO_PLANNER_BURST_US);
        demo_spin_us(DEMO_PLANNER_BURST_US);
        demo_trace(DEMO_EV_PLAN_IDLE, (int)n, 0);
        nanosleep(&idle, NULL);
    }
}
