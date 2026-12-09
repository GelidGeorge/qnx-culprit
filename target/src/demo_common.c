#include <stdio.h>
#include <pthread.h>
#include <sched.h>
#include <errno.h>
#include "demo.h"

/* Name the calling thread, pin it to CPU 0 and make it SCHED_FIFO at prio. */
int demo_setup_thread(const char *name, int prio)
{
    pthread_setname_np(pthread_self(), name);

    if (ThreadCtl(_NTO_TCTL_RUNMASK, (void *)(uintptr_t)0x1) == -1) {
        perror("ThreadCtl(RUNMASK)");
        return -1;
    }

    struct sched_param sp = { .sched_priority = prio };
    int rc = pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
    if (rc != 0) {
        fprintf(stderr, "%s: pthread_setschedparam(%d): %s\n", name, prio, strerror(rc));
        return -1;
    }
    return 0;
}
