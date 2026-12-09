# Build the demo target for QNX 8.0 aarch64le. Run inside the qnx-build container
# with the SDP environment sourced (culprit/target/deploy.sh does this).
CC      = qcc -Vgcc_ntoaarch64le
CFLAGS  = -O2 -g -Wall -Wextra -Wno-unused-parameter -std=gnu11 -Iinclude
OUT     = build/aarch64le
PROGS   = motor_ctl sensor_srv planner logger

all: $(addprefix $(OUT)/,$(PROGS))

$(OUT)/%: src/%.c src/demo_common.c include/demo.h | $(OUT)
	$(CC) $(CFLAGS) -o $@ src/$*.c src/demo_common.c

$(OUT):
	mkdir -p $@

clean:
	rm -rf build

.PHONY: all clean
