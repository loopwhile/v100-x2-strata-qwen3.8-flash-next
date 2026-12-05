// Optional, process-local CUDA activity collector for the Stage 13 solo diagnostics.
#include <cupti.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static FILE *output;
static unsigned long dropped;
static unsigned long records;
static unsigned long read_errors;

static int check(CUptiResult result, const char *operation) {
    if (result == CUPTI_SUCCESS)
        return 1;
    const char *info = NULL;
    cuptiGetResultString(result, &info);
    fprintf(stderr, "stage13 CUPTI: %s failed: %s\n", operation, info ? info : "unknown");
    return 0;
}

static void CUPTIAPI allocate(uint8_t **buffer, size_t *size, size_t *max_records) {
    *size = 4 * 1024 * 1024;
    *max_records = 0;
    if (posix_memalign((void **)buffer, 8, *size) != 0) {
        *buffer = NULL;
        *size = 0;
    }
}

static void CUPTIAPI complete(CUcontext context, uint32_t stream, uint8_t *buffer,
                             size_t size, size_t valid_size) {
    (void)size;
    if (!output || valid_size == 0) {
        free(buffer);
        return;
    }
    flockfile(output);
    CUpti_Activity *activity = NULL;
    for (;;) {
        CUptiResult result = cuptiActivityGetNextRecord(buffer, valid_size, &activity);
        if (result == CUPTI_ERROR_MAX_LIMIT_REACHED)
            break;
        if (!check(result, "read activity")) {
            ++read_errors;
            break;
        }
        if (records >= 4000000) {
            ++dropped;
            continue;
        }
        if (activity->kind == CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL) {
            const CUpti_ActivityKernel9 *k = (const CUpti_ActivityKernel9 *)activity;
            fprintf(output, "kernel\t%" PRIu64 "\t%" PRIu64 "\t%u\t%u\t%d,%d,%d\t%d,%d,%d\t%u\t%s\n",
                    k->start, k->end, k->streamId, k->correlationId,
                    k->gridX, k->gridY, k->gridZ, k->blockX, k->blockY, k->blockZ,
                    k->registersPerThread, k->name ? k->name : "");
            ++records;
        } else if (activity->kind == CUPTI_ACTIVITY_KIND_MEMCPY) {
            const CUpti_ActivityMemcpy6 *m = (const CUpti_ActivityMemcpy6 *)activity;
            fprintf(output, "copy\t%" PRIu64 "\t%" PRIu64 "\t%u\t%u\t%u\t%" PRIu64 "\n",
                    m->start, m->end, m->streamId, m->correlationId, m->copyKind, m->bytes);
            ++records;
        }
    }
    size_t missed = 0;
    if (check(cuptiActivityGetNumDroppedRecords(context, stream, &missed), "get dropped records"))
        dropped += missed;
    fflush(output);
    funlockfile(output);
    free(buffer);
}

static void stamp(const char *label) {
    struct timespec now;
    uint64_t gpu_time = 0;
    if (clock_gettime(CLOCK_MONOTONIC, &now) == 0 &&
        check(cuptiGetTimestamp(&gpu_time), "get timestamp"))
        fprintf(output, "%s\t%" PRIu64 "\t%" PRIu64 "\n", label, gpu_time,
                ((uint64_t)now.tv_sec * UINT64_C(1000000000)) + (uint64_t)now.tv_nsec);
}

static void finish(void) {
    if (!output)
        return;
    int ok = check(cuptiActivityFlushAll(0), "flush activities");
    stamp("clock-end");
    fprintf(output, "status\t%lu\t%lu\t%d\t%lu\n", records, dropped, ok, read_errors);
    fflush(output);
}

__attribute__((constructor)) static void configure(void) {
    const char *path = getenv("STRATA_PHASE1_ACTIVITY");
    char exe[4096];
    ssize_t n = readlink("/proc/self/exe", exe, sizeof(exe) - 1);
    if (!path || n <= 0)
        return;
    exe[n] = '\0';
    if (strcmp(exe, "/opt/strata/engine/strata") != 0)
        return;
    output = fopen(path, "w");
    if (!output) {
        perror("stage13 CUPTI output");
        return;
    }
    if (!check(cuptiActivityRegisterCallbacks(allocate, complete), "register activity callbacks") ||
        !check(cuptiActivityEnable(CUPTI_ACTIVITY_KIND_CONCURRENT_KERNEL), "enable CUDA kernel timing") ||
        !check(cuptiActivityEnable(CUPTI_ACTIVITY_KIND_MEMCPY), "enable CUDA copy timing")) {
        fprintf(output, "status\t0\t0\t0\n");
        fflush(output);
        return;
    }
    stamp("clock-start");
    fflush(output);
    atexit(finish);
}
