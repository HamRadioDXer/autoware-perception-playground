#include <cuda_runtime.h>
#include <cuda_fp16.h>
#include <stddef.h>

__global__ void normalize_chw(const unsigned char *src, half *dst, size_t n) {
    size_t i = static_cast<size_t>(blockIdx.x) * blockDim.x + threadIdx.x;
    if (i < n) dst[i] = __float2half_rn(static_cast<float>(src[i]) / 255.0f);
}

extern "C" int meteor_dla_normalize(const unsigned char *src, void *dst,
                                    size_t n, cudaStream_t stream) {
    normalize_chw<<<(n + 255) / 256, 256, 0, stream>>>(src, static_cast<half *>(dst), n);
    return static_cast<int>(cudaGetLastError());
}
