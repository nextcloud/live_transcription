# SPDX-FileCopyrightText: 2025 Nextcloud GmbH and Nextcloud contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
#
ARG DEBIAN_VERSION=13
ARG CUDA_VERSION=12.8.1
ARG UBUNTU_VERSION=24.04

ARG BASE_IMAGE=debian:${DEBIAN_VERSION}-slim
# The CUDA execution provider links against cuDNN, and only the `cudnn-` image
# tags have libcudnn.so.9. CUDA 12.8 is the oldest runtime with all the
# libcudart symbols that the CUDA wheel's onnxruntime CUDA provider uses (12.4
# to 12.6 do not have cudaLibraryLoadData and three others). The 1.13.8 and
# 2.0.3 wheels ship the same libonnxruntime_providers_cuda.so. With an older
# runtime, the server silently uses the CPU.
ARG CUDA_RUNTIME_IMAGE=nvidia/cuda:${CUDA_VERSION}-cudnn-runtime-ubuntu${UBUNTU_VERSION}

# ============================================================
# CPU runtime
# ============================================================
FROM ${BASE_IMAGE} AS runtime-cpu

ARG DEBIAN_FRONTEND=noninteractive
ARG TZ=Etc/UTC

RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        procps \
        python3 \
        python3-venv \
    && apt-get autoclean \
    && rm -rf /var/lib/apt/lists/*

COPY --chmod=775 dockerfile_scripts/install_frpc.sh /tmp/install_frpc.sh
RUN /tmp/install_frpc.sh && rm /tmp/install_frpc.sh

RUN python3 -m venv /venv

# git is needed only because requirements.txt pins supervisor to a git revision.
COPY requirements.txt /
RUN --mount=type=cache,target=/root/.cache/pip \
    /venv/bin/python3 -m pip install --root-user-action=ignore -r requirements.txt \
    && rm requirements.txt

ADD /ex_app/cs[s] /ex_app/css
ADD /ex_app/im[g] /ex_app/img
ADD /ex_app/j[s] /ex_app/js
ADD /ex_app/l10[n] /ex_app/l10n
ADD /ex_app/li[b] /ex_app/lib

COPY --chmod=775 healthcheck.sh /
COPY --chmod=775 start.sh /
COPY --chmod=775 logger_config.yaml /
COPY --chmod=644 supervisord.conf /etc/supervisor/supervisord.conf

WORKDIR /ex_app/lib
ENTRYPOINT ["/start.sh", "/venv/bin/supervisord", "-c", "/etc/supervisor/supervisord.conf"]
HEALTHCHECK --interval=20s --timeout=2s --retries=300 CMD /healthcheck.sh

# ============================================================
# CUDA runtime
# ============================================================
FROM ${CUDA_RUNTIME_IMAGE} AS runtime-cuda
# The onnxruntime version in the CUDA wheel's file name. It changes with each
# sherpa-onnx release, so https://k2-fsa.github.io/sherpa/onnx/cuda.html should be
# checked when the sherpa-onnx pin in requirements.txt is updated.
ARG SHERPA_ONNX_CUDA_ORT_VERSION=1.28.2

ARG DEBIAN_FRONTEND=noninteractive
ARG TZ=Etc/UTC
ENV NVIDIA_VISIBLE_DEVICES=all
ENV NVIDIA_DRIVER_CAPABILITIES=compute,utility

RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
        software-properties-common gpg-agent \
    && add-apt-repository -y ppa:deadsnakes/ppa \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        # The CUDA wheel's extension module links libasound.so.2 and, unlike
        # the PyPI wheel, does not bundle it.
        libasound2t64 \
        procps \
        python3.13 \
        python3.13-venv \
    && update-alternatives --install /usr/bin/python3 python3 /usr/bin/python3.13 1 \
    && apt-get autoclean \
    && rm -rf /var/lib/apt/lists/*

COPY --chmod=775 dockerfile_scripts/install_frpc.sh /tmp/install_frpc.sh
RUN /tmp/install_frpc.sh && rm /tmp/install_frpc.sh

RUN python3 -m venv /venv

COPY requirements.txt /
# The CUDA wheel takes its version from the sherpa-onnx pin in requirements.txt,
# so that the CPU and the CUDA image run the same release.
RUN --mount=type=cache,target=/root/.cache/pip \
    version="$(sed -n 's/^sherpa-onnx==\([0-9][0-9.]*\)$/\1/p' requirements.txt)" \
    && { [ -n "${version}" ] || { echo "requirements.txt must pin sherpa-onnx==<version>" >&2; exit 1; }; } \
    && /venv/bin/python3 -m pip install --root-user-action=ignore \
        "https://huggingface.co/csukuangfj2/sherpa-onnx-wheels/resolve/main/cuda/${version}/sherpa_onnx-${version}+cuda12.cudnn9.onnxruntime${SHERPA_ONNX_CUDA_ORT_VERSION}-cp313-cp313-linux_x86_64.whl" \
    && sed -i '/^sherpa-onnx==/d' requirements.txt \
    && /venv/bin/python3 -m pip install --root-user-action=ignore -r requirements.txt \
    && rm requirements.txt

ADD /ex_app/cs[s] /ex_app/css
ADD /ex_app/im[g] /ex_app/img
ADD /ex_app/j[s] /ex_app/js
ADD /ex_app/l10[n] /ex_app/l10n
ADD /ex_app/li[b] /ex_app/lib

COPY --chmod=775 healthcheck.sh /
COPY --chmod=775 start.sh /
COPY --chmod=775 logger_config.yaml /
COPY --chmod=644 supervisord.conf /etc/supervisor/supervisord.conf

WORKDIR /ex_app/lib
ENTRYPOINT ["/start.sh", "/venv/bin/supervisord", "-c", "/etc/supervisor/supervisord.conf"]
HEALTHCHECK --interval=20s --timeout=2s --retries=300 CMD /healthcheck.sh

# `docker build` with no --target produces the CPU image.
FROM runtime-cpu AS final
