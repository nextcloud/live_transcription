<!--
  - SPDX-FileCopyrightText: 2026 Nextcloud GmbH and Nextcloud contributors
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
# Speech recognition

## Engine

Transcription runs on [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) with
NVIDIA's [nemotron-3.5-asr-streaming-0.6b](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b),
a cache-aware FastConformer transducer that emits text while the speaker is still
talking. One 651 MB model covers all 28 supported languages, four of them in two
regions, plus eight languages with a lower accuracy, and writes punctuation
and capital letters. The app downloads it on first start into its persistent storage,
together with a 1.3 MB [silero VAD](https://github.com/snakers4/silero-vad) v6.

The model weights are licensed under [OpenMDW-1.1](https://openmdw.ai/license/1-1/),
which places no restrictions on the transcripts the model produces.

The supported languages are Arabic, Bulgarian, Chinese, Croatian, Czech, Danish, Dutch,
English, Estonian, Finnish, French, German, Hindi, Hungarian, Italian, Japanese,
Korean, Norwegian, Polish, Portuguese, Romanian, Russian, Slovak, Spanish, Swedish,
Turkish, Ukrainian, Vietnamese.

Greek (`el`), Hebrew (`he`), Latvian (`lv`), Lithuanian (`lt`), Maltese (`mt`),
Norwegian Nynorsk (`nn`), Slovenian (`sl`) and Thai (`th`) are offered as well, with a
**lower accuracy**. NVIDIA lists them as adaptation-ready: the model has a prompt for
them, but they need fine-tuning for full transcription. Expect more errors and missed
words than in the languages above, and test them before you rely on them.

English, French, Portuguese and Spanish also come in a second region: `en_GB`, `fr_CA`,
`pt_BR` and `es_US`. The bare ids keep their previous meaning, which is US English,
France French, European Portuguese and Spain Spanish. Translation sends a regional id
to the translation provider as it is when the provider lists it, and as its bare
language otherwise.

The default language is **automatic detection**, which recognises the spoken
language by itself and follows a speaker who changes language mid-call. It is also
what a room gets when its language is not in the list above, instead of an error.
Naming the language is still worth it when you know it: a wrong explicit language
produces little or no text, but a right one is never worse than detection. A room
with automatic detection is translated with the translation provider's own
language detection.

## Sizing: how one example host performs

The numbers below are measured and not estimated. They are a worked example of what
to expect and not a guarantee. Your own figures will differ with another CPU, another
chunk size, or other languages.

**The example host**

| | |
|---|---|
| CPU | 4 cores, x86-64, **no GPU** |
| RAM | 12 GB |
| Model | `nemotron-3.5-asr-streaming-0.6b`, int8 ONNX, 320 ms chunk (the default) |
| `LT_MAX_WORKERS` | 4 (the default: one per core) |
| Threads per decode | 1 |
| Voice activity detection | on (the default) |
| Audio | 48 kHz mono, 320 ms per chunk, as the app sends it |

Each participant holds one websocket connection. In the measurement every speaker
used a **different recording in a different language**, thus no two streams shared a
transcript or a language prompt.

**Memory**

Memory is dominated by the model, which is loaded once and shared by everyone. The
number of participants has little effect:

| Participants | Speaking | Resident memory |
|---|---|---|
| (idle, model loaded) | - | 1007 MiB |
| 2 | 1 | 1062 MiB |
| 4 | 2 | 1116 MiB |
| 16 | 2 | 1195 MiB |
| 16 | 4 | 1200 MiB |

A 16-person call costs about the same as a 2-person call. The first participants look
expensive at approximately 39 MiB each, and the later ones almost free at
approximately 1 MiB each. The cause is that the early cost is the inference engine's
per-thread memory arenas, which are allocated once and then reused.

**Budget approximately 1.2 GB for the steady state, and give the container 1.5 GB.**
Do not budget per participant.

**Speed is the real limit**

Memory is nearly identical whether one person speaks or four, but responsiveness is
not. Each speaker sent a different recording paced in real time for 20 s, and
waited for each reply as the app does. "Behind" is how far the last reply trailed
the end of the audio:

| Speaking | Chunk | Reply delay (p95) | Behind | Keeps pace |
|---|---|---|---|---|
| 4 | 320 ms | 0.12 s | 0.00 s | yes |
| 16 | 320 ms | 0.37 s | 0.26 s | yes |
| 2 | 400 ms | 0.19 s | 0.18 s | yes |
| 4 | 400 ms | 0.20 s | 0.22 s | yes |
| 8 | 400 ms | 0.37 s | 0.37 s | yes |
| 12 | 400 ms | 0.47 s | 0.50 s | yes |
| 16 | 400 ms | 0.63 s | 0.68 s | yes |

The app sends 320 ms chunks because that is the model's own chunk, thus every send
completes one decode and no audio waits for the next send.

Up to one speaker per core, each one is decoded on its own lane. Past that, a free
lane decodes all the speakers waiting for it in one batch, which shares the cost
of the encoder. With 16 speakers that used 76 CPU seconds, against 101 seconds and
a 7.4 s lag for the earlier server that gave each speaker its own turn. Batching
costs some accuracy: scored against the slower 1120 ms model, the word error rate
of 8 batched speakers went from 7.7 % to 8.6 %.

Size by *simultaneous speakers* and not by participants. More speakers need more
cores or another server, and more memory does not help. `LT_MAX_WORKERS` sets the
number of decode lanes, and the default is one per core. Leave it there: a lane
beyond the cores rarely finds more than one speaker waiting, so it takes turns on
the cores instead of batching. With 16 speakers, 8 lanes fell 6.7 s behind where
4 lanes kept pace.

Nothing is refused. Every speaker who connects is transcribed, and past what the
host can carry they all fall behind together rather than some being turned away.

Each lane decodes a chunk with a single thread, and this is not configurable. More
threads per decode multiply with the lanes: one thread per core gave 16 threads per
decode on a 16-thread host, and 16 of those in flight. A 320 ms chunk is too small to
divide profitably, and the threads spend the difference spinning rather than working.
Measured with four speakers on this host, 4 threads per decode instead of 1 cost
28.1 CPU seconds instead of 12.8 and pushed p95 from 210 ms to 384 ms, so it is
slower *and* dearer in both directions.

**Why idle participants are cheap**

The engine has no silence detection of its own. Without a voice activity detector it
spends 85 % to 97 % as much CPU on a silent stream as on a speaking one, and four
participants would exceed realtime even with one person talking. The VAD is what
makes listeners cost approximately 1 MiB and almost no CPU. Disable it with
`LT_ASR_DISABLE_VAD` only when debugging.

The detector is silero v6.2.3, the 16 kHz export, and two of its settings are exposed:

| Variable | Default | What it does |
|---|---|---|
| `LT_ASR_VAD_THRESHOLD` | 0.5 | Speech probability above which a 32 ms window counts as speech. Raise it in a noisy room, at the cost of clipping quiet speakers. |
| `LT_ASR_VAD_MIN_SILENCE` | 0.25 s | How long the gate stays open after the last speech. This is shorter than silero's own 0.5 s, because the gate only decides whether a chunk is worth decoding, while the endpoint rules decide where an utterance ends. |

The gate decides *whether to spend CPU*, not where utterances begin or end. It never
drops the onset of a word: the four chunks before speech is detected are replayed into
the recognizer, so the model still hears the attack of the first syllable. That matters
because silero is causal and needs roughly one and a half windows of speech before it
triggers, so the chunk that first tests positive already starts mid-word.

An endpoint does not reset the model's state, because the model often lost the first
words of a sentence that started from a reset state. A speaker who resumes after a
pause continues the same stream, and the stream is reset at the first endpoint after
5 minutes of decoded audio. On two English recordings sped up 1.5 times, with a 4 s
silence before each of 24 sentences, a reset at each endpoint lost 44 leading words,
and keeping the stream lost 11.

**Stability**

Memory settles rather than creeping. In a 20-minute soak with 8 connected
participants holding one connection each, 2 of them speaking continuously for
161 audio-minutes in total, resident memory rose from 1090 MiB to 1110 MiB and then
stopped. The last 8 minutes were flat at 1110 MiB, and the measured growth rate fell
from 0.0099 to 0.0022 MiB per audio-second.

A rate that decays shows one-off allocation being reused, whereas a leak holds the
rate constant. Thus treat approximately 1.2 GB as the steady state, and keep the
1.5 GB allowance for headroom.

## Environment variables

The description of each deploy-time variable is in `appinfo/info.xml`. That includes the VAD tuning
variables explained above, and the optional `LT_ASR_MODEL_DIR`, `LT_ASR_VAD_MODEL` and `LT_LOG_LEVEL`
of the internal speech recognition server. `COMPUTE_DEVICE` is described in the image variants section below.

The pre-3.0 names `LT_DISABLE_INTERNAL_VOSK` and `LT_VOSK_SERVER_URL` still work when
the new ones are unset, with a deprecation warning in the log. They will be removed in
the next major release.

## Image variants

The Dockerfile is multi-stage and builds two runtime images, selected with
`--target`:

| Target | Base | Use it for |
|---|---|---|
| `runtime-cpu` (default) | `debian:13-slim` | every CPU deployment; published for amd64, and also builds for arm64 |
| `runtime-cuda` | `nvidia/cuda:12.8.1-cudnn-runtime-ubuntu24.04` | NVIDIA GPUs, amd64 only |

```bash
docker build -t live_transcription .                        # CPU
docker build --target runtime-cuda -t live_transcription:cuda .
```

The CPU image needs no GPU libraries at all, so it stays around 810 MB. The CUDA
image is larger, because the CUDA runtime and cuDNN alone are over a gigabyte.

**Why the CUDA image installs a different wheel.** sherpa-onnx on PyPI is
CPU-only, and asking a CPU wheel for the CUDA provider falls back to the CPU
silently rather than failing. The CUDA image therefore installs the CUDA wheel
that upstream publishes at <https://k2-fsa.github.io/sherpa/onnx/cuda.html>.
The `sherpa-onnx` pin in `requirements.txt` selects the release for both images.
When you change it, set `SHERPA_ONNX_CUDA_ORT_VERSION` in the Dockerfile to the
onnxruntime version in the new wheel's file name.

**Why the `cudnn-` tags.** The CUDA execution provider links against
`libcudnn.so.9`, which the plain `devel` and `runtime` CUDA images do not carry.
Only the `cudnn-` flavours ship it. The base is CUDA 12.8, because 12.4 to 12.6
lack symbols that the wheel's onnxruntime CUDA provider imports from
`libcudart`. With a base that is too old or lacks cuDNN, the provider fails to
load at runtime and the server falls back to the CPU, which looks like a GPU
that is simply slow.

Run the CUDA image with the NVIDIA container runtime, for example
`docker run --gpus all`, and set `COMPUTE_DEVICE=cuda`. The host needs only the
NVIDIA driver, because the CUDA toolkit is inside the image.

**AMD and Intel GPUs are not supported.** sherpa-onnx exposes exactly two GPU
build switches, `SHERPA_ONNX_ENABLE_GPU` for NVIDIA and
`SHERPA_ONNX_ENABLE_DIRECTML` for Windows. There is no ROCm, HIP or Vulkan
backend, so an AMD or Intel GPU runs the CPU image.
