#
# SPDX-FileCopyrightText: 2025 Nextcloud GmbH and Nextcloud contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
#
"""Streaming ASR websocket server that uses sherpa-onnx.

The websocket protocol it speaks with ``transcriber.py``. A config message is
always acknowledged with success, because a language the model has no prompt
for falls back to automatic detection, and ``eof`` is the only other control
message:

    C->S  {"config": {"language": "en", "sample_rate": 48000}}
    S->C  {"success": true[, "text": "..."]}
    C->S  <binary s16le mono PCM>
    S->C  exactly one of {"partial": "..."} | {"text": "..."}
    C->S  {"eof": 1}
    S->C  {"text": "..."}                         then the connection closes

A config message on a connection that already sent audio ends the utterance
in progress, and the reply carries its words since the last final in "text",
the same as the reply to eof.

The server must send exactly one reply for each binary frame, because the
client waits for that reply before it sends the next frame. A text message
that is not valid JSON, not an object, an invalid config or an unknown control
message gets ``{"success": false, "error": "..."}``. A sample rate outside
8000 to 192000 Hz is invalid. On an internal error the server closes the
connection with code 1011.

All connections share one ``OnlineRecognizer``, because each recognizer loads
its own copy of the weights (approximately 730 MiB), while the ``OnlineStream``
of each speaker costs approximately 1 MiB. Decoding runs on ``Lanes``, a set of
decode threads which releases the GIL and does not block the event loop.

A silero VAD gates each stream. Without it, a silent participant costs 85 % to
97 % of the CPU time of a speaking one, because the encoder runs regardless of
content. A four-person call is then slower than realtime on a 4-core host.
"""

import asyncio
import json
import logging
import math
import os
import queue
import threading
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from enum import Enum, auto
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
import sherpa_onnx
import websockets as ws
from dotenv import load_dotenv
from logger import env_log_level
from models import (
	DETECT_LANGUAGE,
	LANGUAGE_PROMPTS,
	MODEL_DIR_NAME,
	MODEL_FILES_PATTERNS,
	VAD_MODEL_NAME,
	supported_language,
)
from nc_py_api.ex_app import persistent_storage
from utils import asr_server_url, internal_asr_disabled

load_dotenv()

LOGGER = logging.getLogger("lt.asr_server")


class Connection(Enum):
	"""What the connection does after a control message."""

	KEEP_OPEN = auto()
	CLOSE = auto()


# Sample rate of the model's feature extractor. sherpa-onnx resamples other
# rates itself, with one stateful resampler for each stream. The rate must not
# change in a stream, because sherpa-onnx then calls exit(-1).
ENGINE_RATE = 16000

# Client sample rates that are accepted. sherpa-onnx builds a resampler from
# the rate and exits the process on a bad configuration, so other values are
# rejected before they reach it.
MIN_SAMPLE_RATE = 8000
MAX_SAMPLE_RATE = 192000

# Characters of a client message that are logged.
LOG_MESSAGE_CHARS = 200

# silero v6 frame size at 16 kHz
VAD_WINDOW = 512

# Number of audio chunks to prepend for sherpa from the silent zone when VAD
# detects audio. See Session.__init__.
PRE_SPEECH_CHUNKS = 4

# Seconds of decoded audio after which an endpoint resets the stream. Earlier
# endpoints keep it. reset() returns the encoder caches and decoder state to
# their initial values, which often loses the first words of the next sentence.
#
# The token list grows, is re-read for each chunk (0.4 ms after 10 minutes) and
# consumes memory, so the stream has to be reset at some point.
CONTEXT_RESET_SECONDS = 300.0

# Send a final for the settled part of an utterance after this much audio
# without a final. Translation uses only finals, and the endpoint rules wait for
# a pause, so a speaker who does not pause is otherwise not translated until
# MAX_UTTERANCE_SECONDS, if ever. This does not reset the stream, so no word is
# cut from the transcript but can happen for translations.
EARLY_FINAL_SECONDS = 10.0

# The hard limit on an utterance. Reaching it resets the decoder
# and the encoder caches wherever it lands, so the words around the cut lose their
# context.
# Early finals already deliver text during long speech, thus this only
# guards a monologue. Not resetting is cheap: one stream decoded for 10 minutes
# without a reset held memory at 1030 MiB and decode time at 86 ms per chunk,
# and only re-reading the text grew, from 0.1 ms to 0.4 ms per chunk.
MAX_UTTERANCE_SECONDS = 600.0

# Seconds of decoded audio without a new token after which an endpoint that a
# kept stream inherited counts again, see Session.__collect. The count is audio
# and not wall-clock time, so a slower CPU does not shorten it. The value is the
# default of sherpa-onnx rule 1, which ends an utterance without tokens on a
# fresh stream, so a kept stream behaves the same way.
NO_TOKEN_SECONDS = 2.4

# Chunks that are decoded after a counted endpoint before the VAD gate takes over
# again. Rule 2 counts an endpoint 1.2 s after the last token. A word that starts
# in that pause, such as a "yes" 0.5 s after a sentence, can be in the stream at
# the endpoint before its token is out, because the encoder only encodes a chunk
# once part of the next chunk has arrived. Without this chunk the VAD found the
# next chunk silent and kept it out of the stream, and the word came out only
# when the speaker talked again.
POST_SPEECH_CHUNKS = 1

# Tokens that end a sentence: includes the CJK (Chinese, Japanese, Korean) full stop,
# fullwidth ? and !, the Devanagari danda and the Arabic question mark.
SENTENCE_ENDS = (".", "?", "!", "\u3002", "\uff1f", "\uff01", "\u0964", "\u061f")

# Threads that decode one chunk. Not configurable as a 320 ms chunk is too small
# to divide across cores, and more threads made every speaker slower.
ASR_PER_STREAM_THREADS = 1


def settled_end(tokens: list[str], start: int) -> int:
	"""Index after the last token in tokens[start:] that later decoding cannot change.

	Greedy search only appends tokens, so a word is complete when a later token
	starts a new word with a space. The last word is never complete. A sentence
	end is preferred, so that an early final is a full sentence. Scripts without
	spaces between words have only the sentence ends. Returns start if no token
	is settled.
	"""
	for i in range(len(tokens) - 2, start - 1, -1):
		# A following digit means a decimal point, as in "3.5".
		if tokens[i].rstrip().endswith(SENTENCE_ENDS) and not tokens[i + 1].lstrip()[:1].isdigit():
			return i + 1
	for i in range(len(tokens) - 1, start, -1):
		if tokens[i].startswith(" "):
			return i
	return start


def available_cores() -> int:
	"""Number of cores that this process can use.

	Read the cgroup CPU quota first, because the Python APIs do not see it.
	cpu_count(), process_cpu_count() and sched_getaffinity() all give the machine's
	values instead of the cgroup limited one, which is how docker limits the containers
	in ex-app deployments.
	Also the number of decode lanes if LT_MAX_WORKERS is not set, one for each core.
	"""
	try:
		quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
		if quota != "max" and int(period) > 0:
			# A fractional quota still gets one full worker.
			return max(1, math.ceil(int(quota) / int(period)))
	except (OSError, ValueError):
		pass
	# process_cpu_count() is new in Python 3.13 and uses the CPU affinity.
	count = getattr(os, "process_cpu_count", os.cpu_count)
	return count() or 1


# Low-pass FIR filter to downsample the audio to ENGINE_RATE for the VAD. The
# recognizer resamples internally, but the VAD does not, and it reads each
# 512-sample window as 32 ms.
#
# The recognizer does not get this downsampled audio, because this short filter
# is less accurate than the Kaldi resampler in sherpa-onnx. On 90 s of speech it
# saved only 0.15 % of realtime in CPU time and increased the WER by 0.40
# points. It is sufficient for a speech or silence decision, but not for the
# model's features.
FIR_TAPS = 97


def _design_lowpass(decimation: int) -> np.ndarray:
	"""Windowed-sinc low pass at the decimated Nyquist frequency."""
	n = np.arange(FIR_TAPS) - (FIR_TAPS - 1) / 2
	cutoff = 0.5 / decimation
	taps = 2 * cutoff * np.sinc(2 * cutoff * n) * np.hamming(FIR_TAPS)
	return (taps / taps.sum()).astype(np.float32)


class Decimator:
	"""Integer-factor downsampler that keeps the filter and phase state between chunks.

	It converts the client's 48 kHz audio to the 16 kHz that the VAD reads, a
	factor of 3. First, the low-pass filter removes everything above the new
	8 kHz Nyquist frequency (half the sample rate), or those frequencies would
	alias into the speech band. One 320 ms chunk is then 15360 samples in and
	5120 out, which `__has_speech()` reads as exactly 10 full 512-sample
	windows, with no remainder to carry.

	A new filter for each chunk causes a discontinuity at each chunk boundary,
	which occurs about three times a second.
	"""

	def __init__(self, factor: int):
		self.__factor = factor
		self.__taps = _design_lowpass(factor)
		self.__tail = np.zeros(FIR_TAPS - 1, dtype=np.float32)
		self.__phase = 0

	def __call__(self, pcm: np.ndarray) -> np.ndarray:
		buf = np.concatenate((self.__tail, pcm))
		filtered = np.convolve(buf, self.__taps, mode="valid")
		out = filtered[self.__phase::self.__factor]
		self.__phase = (self.__phase - len(filtered)) % self.__factor
		self.__tail = buf[len(buf) - (FIR_TAPS - 1):]
		return np.ascontiguousarray(out, dtype=np.float32)


def _env_float(name: str, default: float) -> float:
	raw = os.environ.get(name)
	if not raw:
		return default
	try:
		return float(raw)
	except ValueError:
		LOGGER.warning("%s=%r is not a number, using %s", name, raw, default)
		return default


def _env_int(name: str, default: int) -> int:
	raw = os.environ.get(name)
	if not raw:
		return default
	try:
		return int(raw)
	except ValueError:
		LOGGER.warning("%s=%r is not an integer, using %s", name, raw, default)
		return default


def model_paths(model_dir: str) -> dict[str, str] | None:
	"""Paths of the first export in MODEL_FILES_PATTERNS whose files all exist."""
	for files in MODEL_FILES_PATTERNS.values():
		paths = {role: os.path.join(model_dir, name) for role, name in files.items()}
		if all(os.path.exists(p) for p in paths.values()):
			return paths
	return None


async def wait_for_model(model_dir: str):
	"""Wait until the model files exist and their sizes stop changing.

	supervisord starts this server together with the main app, but the app
	downloads the model only in `/init`, which Nextcloud calls after the
	container is healthy. If this server exits, it only restarts again and again
	during the download, so wait for the files.
	"""  # noqa
	announced = False
	sizes: dict[str, int] = {}
	while True:
		paths = model_paths(model_dir)
		if paths:
			# huggingface_hub writes the files in place, so a file is complete only
			# when two consecutive checks give the same size.
			current = {p: os.path.getsize(p) for p in paths.values()}
			if current == sizes and all(current.values()):
				return
			sizes = current
		elif not announced:
			LOGGER.info(
				"Waiting for the ASR model to be downloaded to %s",
				model_dir, extra={"tag": "asr"},
			)
			announced = True
		await asyncio.sleep(2)


async def wait_for_vad(vad_model: str, explicit: bool):
	"""Wait until the VAD model exists.

	/init downloads only the default path. A path set with LT_ASR_VAD_MODEL that
	does not exist is a configuration error, and waiting does not correct it.

	Raises
	------
		FileNotFoundError: when an explicit path does not exist
	"""  # noqa
	if os.path.exists(vad_model):
		return
	if explicit:
		raise FileNotFoundError(f"LT_ASR_VAD_MODEL points at {vad_model}, which does not exist")
	loop = asyncio.get_running_loop()
	next_log = loop.time()
	while not os.path.exists(vad_model):
		if loop.time() >= next_log:
			LOGGER.info("Waiting for the VAD model to be downloaded to %s", vad_model, extra={"tag": "asr"})
			next_log = loop.time() + 30  # log at 30s intervals
		await asyncio.sleep(2)


def build_recognizer(model_dir: str) -> sherpa_onnx.OnlineRecognizer:
	"""Build the shared recognizer.

	Raises
	------
		FileNotFoundError: when a model file is missing
	"""  # noqa
	paths = model_paths(model_dir)
	if paths is None:
		raise FileNotFoundError(f"No complete ASR model export in {model_dir}")
	# onnxruntime finds encoder.data next to encoder.onnx.
	paths.pop("encoder_data", None)

	provider = "cuda" if os.environ.get("COMPUTE_DEVICE", "cpu").lower() == "cuda" else "cpu"
	if provider == "cuda":
		# The PyPI wheel is CPU-only and silently uses the CPU. Log the request,
		# so that a sherpa-onnx fallback message in the log has context.
		LOGGER.info("COMPUTE_DEVICE=cuda: requesting the CUDA provider")

	return sherpa_onnx.OnlineRecognizer.from_transducer(
		# One thread for each decode; the lanes give the concurrency. A 320 ms
		# chunk is too small to divide across cores, and the onnxruntime
		# threads spin between operators, which uses CPU for no work.
		num_threads=ASR_PER_STREAM_THREADS,
		provider=provider,
		decoding_method="greedy_search",
		enable_endpoint_detection=True,
		# force an endpoint when none is detected so far, it clears the encoder and
		# the decoder caches at this point.
		# sherpa-onnx measures this length from the last reset()
		rule3_min_utterance_length=MAX_UTTERANCE_SECONDS,
		**paths,  # type: ignore[arg-type]
	)


def build_vad(vad_model: str) -> sherpa_onnx.VoiceActivityDetector:
	"""Build one speaker's VAD. start() has already waited for the model file."""

	config = sherpa_onnx.VadModelConfig()
	config.silero_vad.model = vad_model
	# silero's default minimum silence is 0.5 s. This gate only decides if a
	# chunk gets decoded, and the endpoint rules decide where an utterance ends,
	# so a shorter silence saves CPU time.
	config.silero_vad.min_silence_duration = _env_float("LT_ASR_VAD_MIN_SILENCE", 0.25)
	config.silero_vad.threshold = _env_float("LT_ASR_VAD_THRESHOLD", 0.5)
	# min_speech_duration and max_speech_duration stay at silero's defaults
	# (0.25 s and 20 s), because they only limit the queued speech segments,
	# which this server does not read. window_size must stay 512: sherpa-onnx
	# exits for any other size with a silero v5 or later model, which this is.
	config.sample_rate = ENGINE_RATE
	config.provider = "cpu"
	config.num_threads = 1
	# Keep the buffer longer than max_speech_duration (20 s). Otherwise a long
	# utterance causes an overflow log and a reallocation.
	return sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=30)


class Lanes:
	"""Decode threads that batch the streams that wait for them.

	Each lane takes the waiting jobs from the shared queue and decodes their
	streams in one decode_streams() call. A batch shares one encoder run, which
	costs less than separate decodes. Batches form only when more streams wait than there are lanes.

	A stream decoded in a batch can give a different result than alone, because
	the int8 encoder uses one quantisation scale for each batch. The WER changes
	degrades very slightly when that happens.
	"""

	def __init__(self, recognizer: sherpa_onnx.OnlineRecognizer, count: int):
		self.__recognizer = recognizer
		self.__count = count
		self.__jobs: queue.SimpleQueue = queue.SimpleQueue()
		for i in range(count):
			threading.Thread(target=self.__work, name=f"asr-{i}", daemon=True).start()

	async def submit(
		self,
		ingest: Callable[[], sherpa_onnx.OnlineStream | None] | None,
		collect: Callable[[bool], object],
	):
		"""Run ingest on a lane, decode the stream that it returns, then return collect(decoded).

		ingest gives audio to a stream and returns that stream, or None if no
		decode is necessary. If ingest is None, only collect runs on a lane: use
		this for state changes that must not occur during a decode of the stream.
		"""
		loop = asyncio.get_running_loop()
		future = loop.create_future()
		self.__jobs.put((ingest, collect, loop, future))
		return await future

	def __work(self):
		while True:
			jobs = [self.__jobs.get()]
			# Take only this lane's share of the waiting jobs, so that the other
			# lanes also get work.
			share = math.ceil((1 + self.__jobs.qsize()) / self.__count)
			with suppress(queue.Empty):
				while len(jobs) < share:
					jobs.append(self.__jobs.get_nowait())

			streams: list[sherpa_onnx.OnlineStream | None] = []
			errors: list[BaseException | None] = []
			for ingest, _, _, _ in jobs:
				try:
					streams.append(ingest() if ingest else None)
					errors.append(None)
				except BaseException as e:  # noqa: BLE001
					streams.append(None)
					errors.append(e)

			batch_error: BaseException | None = None
			try:
				ready = [s for s in streams if s is not None and self.__recognizer.is_ready(s)]
				while ready:
					if len(ready) == 1:
						self.__recognizer.decode_stream(ready[0])
					else:
						self.__recognizer.decode_streams(ready)
					ready = [s for s in ready if self.__recognizer.is_ready(s)]
			except BaseException as e:  # noqa: BLE001
				batch_error = e

			for (_, collect, loop, future), stream, error in zip(jobs, streams, errors, strict=True):
				error = error or batch_error
				if error is None:
					try:
						result = collect(stream is not None)
					except BaseException as e:  # noqa: BLE001
						error = e
				if error is None:
					loop.call_soon_threadsafe(_resolve, future, result, None)
				else:
					loop.call_soon_threadsafe(_resolve, future, None, error)


def _resolve(future: asyncio.Future, result, error: BaseException | None):
	# A closed connection cancels its future.
	if future.done():
		return
	if error is None:
		future.set_result(result)
	else:
		future.set_exception(error)


class Session:
	"""Per-connection decoding state: one speaker, one language."""

	def __init__(
		self,
		recognizer: sherpa_onnx.OnlineRecognizer,
		lanes: Lanes,
		vad_model: str | None,
	):
		self.__recognizer = recognizer
		self.__lanes = lanes
		self.__vad_model = vad_model
		self.__stream: sherpa_onnx.OnlineStream | None = None
		# The VAD keeps speech and silence state, so each speaker needs its own. It
		# is None without vad_model or at a sample rate it cannot take, and then the
		# gate lets every chunk through.
		self.__vad: sherpa_onnx.VoiceActivityDetector | None = None
		self.__vad_tail = np.empty(0, dtype=np.float32)
		self.__vad_decimator: Decimator | None = None
		# True from a counted endpoint until a decoded chunk opens the next
		# utterance. The gate drops silent chunks only in that time.
		self.__between_utterances = True
		# The post-speech chunks still to decode, see POST_SPEECH_CHUNKS.
		self.__post_speech = 0
		# True when __ingest has fed a post-speech chunk that __collect has not read yet.
		self.__post_speech_chunk = False
		# Audio kept while the gate is closed, to replay before the first
		# decoded chunk. silero triggers only after approximately 1.5 windows of
		# speech, so the chunk that opens the gate starts in a word. The trigger
		# can come two chunks after the speech starts.
		self.__pre_speech: deque[np.ndarray] = deque(maxlen=PRE_SPEECH_CHUNKS)
		# Tokens of the stream that a final already sent. The next final starts
		# after them.
		self.__sent_tokens = 0
		# Seconds of audio fed to the stream since the last final.
		self.__since_final = 0.0
		# Seconds of audio fed to the stream since it was created, or since reset()
		# set its encoder caches and decoder state back to their initial values.
		self.__since_reset = 0.0
		self.__language = DETECT_LANGUAGE
		self.__sample_rate = 48000

	@property
	def language(self) -> str:
		return self.__language

	async def __run_on_lane(self, fn, *args):
		return await self.__lanes.submit(None, lambda _decoded: fn(*args))

	def __create_stream(self) -> sherpa_onnx.OnlineStream:
		stream = self.__recognizer.create_stream()
		# set_language() already changed an id without a prompt to DETECT_LANGUAGE.
		stream.set_option("language", LANGUAGE_PROMPTS[self.__language])
		return stream

	def __reset_stream(self):
		self.__stream = self.__create_stream()
		self.__vad_tail = np.empty(0, dtype=np.float32)
		self.__between_utterances = True
		self.__post_speech = 0
		self.__post_speech_chunk = False
		self.__pre_speech.clear()
		self.__sent_tokens = 0
		self.__since_final = 0.0
		self.__since_reset = 0.0

		# The VAD needs audio at exactly ENGINE_RATE. An integer ratio covers
		# what WebRTC sends: 48 kHz (commonly), or 16 kHz.
		factor, remainder = divmod(self.__sample_rate, ENGINE_RATE)
		if remainder or factor < 1:
			LOGGER.warning(
				"Sample rate %d is not a whole multiple of %d, running without a VAD, "
				"silent participants will cost CPU time",
				self.__sample_rate, ENGINE_RATE, extra={"tag": "asr"},
			)
			self.__vad = None
			self.__vad_decimator = None
			return

		self.__vad_decimator = Decimator(factor) if factor > 1 else None
		if self.__vad_model is None:
			return
		if self.__vad is None:
			self.__vad = build_vad(self.__vad_model)
		else:
			self.__vad.reset()

	async def set_language(self, requested: str, sample_rate: int | None) -> str:
		"""Switch the language and the sample rate, and return the text since the last final.

		Both changes need a new stream. The new stream would lose the words that the old
		stream decoded but did not send in a final yet, so finalise the old stream first and
		return its words.
		"""
		language = supported_language(requested)
		if language != requested:
			LOGGER.info(
				"Unsupported language %r, detecting the spoken language instead",
				requested,
				extra={"tag": "asr"},
			)

		# Finalise before the sample rate changes, because __finalise feeds silence
		# at the current rate.
		text = (await self.__run_on_lane(self.__finalise)).strip()

		if sample_rate is not None:
			rate = sample_rate
			if self.__stream is not None and rate != self.__sample_rate:
				# sherpa-onnx exits the process if the rate changes in a stream,
				# so start a new stream.
				LOGGER.info(
					"Sample rate changed %d -> %d, rebuilding the stream",
					self.__sample_rate,
					rate,
					extra={"tag": "asr"},
				)
				self.__stream = None
			self.__sample_rate = rate

		self.__language = language
		# A new stream uses the new prompt from the next chunk.
		await self.__run_on_lane(self.__reset_stream)
		LOGGER.info(
			"Language set to %s (prompt %s) at %d Hz",
			language,
			LANGUAGE_PROMPTS[language],
			self.__sample_rate,
			extra={"tag": "asr"},
		)
		return text

	def __has_speech(self, pcm: np.ndarray) -> bool:
		"""Gate on the VAD, which only accepts exact 512-sample windows."""
		if self.__vad is None:
			return True

		vad_pcm = self.__vad_decimator(pcm) if self.__vad_decimator else pcm
		buf = np.concatenate((self.__vad_tail, vad_pcm)) if self.__vad_tail.size else vad_pcm
		usable_samples = (buf.size // VAD_WINDOW) * VAD_WINDOW
		for start in range(0, usable_samples, VAD_WINDOW):
			self.__vad.accept_waveform(buf[start:start + VAD_WINDOW])
		self.__vad_tail = buf[usable_samples:].copy()

		# The VAD also keeps each completed speech segment, with a copy of its
		# audio, in an unbounded queue. This server does not use the segments,
		# so discard them, or they use memory for the full call.
		while not self.__vad.empty():
			self.__vad.pop()

		return self.__vad.is_speech_detected()

	def __ingest(self, pcm: np.ndarray) -> sherpa_onnx.OnlineStream | None:
		"""Feed a chunk, and return the stream if it now needs decoding."""
		if self.__stream is None:
			return None

		# The endpoint rules count only decoded frames, so an open utterance must
		# also be decoded during a pause, or it does not end and its final is not
		# sent. Thus the gate drops silent chunks only between utterances, and only
		# after the post-speech chunks. Audio given to the stream but not decoded
		# would only build a backlog, which would then be decoded at the next word.
		if self.__post_speech > 0:
			self.__post_speech -= 1
			self.__post_speech_chunk = True
		elif self.__between_utterances and not self.__has_speech(pcm):
			self.__pre_speech.append(pcm)
			return None

		# Replay the look-back chunks that the gate kept, before this chunk. The loop
		# empties the queue, so each chunk is replayed once.
		while self.__pre_speech:
			replay = self.__pre_speech.popleft()
			self.__since_final += replay.size / self.__sample_rate
			self.__since_reset += replay.size / self.__sample_rate
			self.__stream.accept_waveform(self.__sample_rate, replay)
		self.__stream.accept_waveform(self.__sample_rate, pcm)
		self.__since_final += pcm.size / self.__sample_rate
		self.__since_reset += pcm.size / self.__sample_rate
		return self.__stream

	def __collect(self, decoded: bool) -> tuple[str, bool]:
		"""Read the result of the chunk that __ingest fed."""
		if not decoded or self.__stream is None:
			return "", False

		# todo: add "inverse text normalisation" later
		# Read the result before reset(), because reset() clears it. Join the
		# tokens instead of reading .text, because finals cut at a token index.
		# Both give the same text, because no inverse text normalisation or
		# homophone replacer is configured.
		tokens = self.__recognizer.get_result_all(self.__stream).tokens

		# After a counted endpoint is_endpoint() stays true. On a post-speech chunk
		# without a new token, the stale_endpoint check below would ignore that
		# endpoint and set __between_utterances to False, and the following chunks
		# would be decoded without the VAD until NO_TOKEN_SECONDS had passed. Returning
		# here keeps __between_utterances True, so the VAD decides about the next
		# chunk. The post-speech chunk also does not count towards NO_TOKEN_SECONDS.
		post_speech, self.__post_speech_chunk = self.__post_speech_chunk, False
		if post_speech and len(tokens) == self.__sent_tokens:
			self.__since_final = 0.0
			return "", False

		# A kept stream inherits is_endpoint() from the previous utterance, because
		# sherpa-onnx counts the silence after the last token, and only a new token
		# or reset() sets that count back to zero. The first decoded chunk of a short
		# phrase after silence has no token yet, because the encoder only encodes a
		# chunk once part of the next chunk has arrived. Counting the inherited
		# endpoint there handed the next chunk to the VAD gate. The phrase had already
		# ended, so the VAD kept that chunk out of the stream, and the phrase came out
		# only when the speaker talked again. Thus an endpoint counts only after new
		# text, or after NO_TOKEN_SECONDS of decoded audio without any.
		stale_endpoint = len(tokens) == self.__sent_tokens and self.__since_final < NO_TOKEN_SECONDS

		if self.__recognizer.is_endpoint(self.__stream) and not stale_endpoint:
			text = "".join(tokens[self.__sent_tokens:])
			# Rule 3 (MAX_UTTERANCE_SECONDS) only forces an endpoint, and this branch does
			# the reset. CONTEXT_RESET_SECONDS must stay below MAX_UTTERANCE_SECONDS, or
			# rule 3 would fire on every chunk without a reset.
			if self.__since_reset >= CONTEXT_RESET_SECONDS:
				# reset() and not a new stream, because reset() keeps the feature extractor.
				self.__recognizer.reset(self.__stream)
				self.__sent_tokens = 0
				self.__since_reset = 0.0
			else:
				# Keep the stream. The next final starts after these tokens.
				self.__sent_tokens = len(tokens)
			self.__between_utterances = True
			self.__since_final = 0.0
			self.__post_speech = POST_SPEECH_CHUNKS
			return text, True

		self.__between_utterances = False

		if self.__since_final >= EARLY_FINAL_SECONDS:
			end = settled_end(tokens, self.__sent_tokens)
			if end > self.__sent_tokens:
				text = "".join(tokens[self.__sent_tokens:end])
				self.__sent_tokens = end
				self.__since_final = 0.0
				return text, True
		return "".join(tokens[self.__sent_tokens:]), False

	async def feed(self, frame: bytes) -> str:
		if self.__stream is None:
			await self.__run_on_lane(self.__reset_stream)

		if len(frame) % 2:
			LOGGER.debug(
				"Audio frame of %d bytes is not whole int16 samples, dropping the last byte",
				len(frame), extra={"tag": "asr"},
			)
			frame = frame[:-1]

		# int16 PCM in [-32768 to 32767] to float32 in [-1, 1), as accept_waveform and the VAD expect
		pcm = np.frombuffer(frame, dtype=np.int16).astype(np.float32) / 32768.0
		text, is_final = await self.__lanes.submit(lambda: self.__ingest(pcm), self.__collect)
		stripped = text.strip()

		if is_final:
			if stripped:
				return json.dumps({"text": stripped})
			# todo: change this behaviour when the main app does not expect a reply for each audio frame
			# Each audio frame expects exactly one reply. An endpoint with no new text (noise the
			# VAD let through, or a repeated endpoint on a kept stream, see __collect) is not an utterance,
			# so answer with an empty partial, the frontend skips empty messages.
			return json.dumps({"partial": ""})
		return json.dumps({"partial": stripped})

	def __finalise(self) -> str:
		if self.__stream is None:
			return ""
		# Add silence so that the encoder processes the frames in its lookahead
		# window. Otherwise the last word is cut.
		self.__stream.accept_waveform(
			self.__sample_rate,
			np.zeros(self.__sample_rate // 2, dtype=np.float32),
		)
		self.__stream.input_finished()
		while self.__recognizer.is_ready(self.__stream):
			self.__recognizer.decode_stream(self.__stream)
		tokens = self.__recognizer.get_result_all(self.__stream).tokens
		return "".join(tokens[self.__sent_tokens:])

	async def flush(self) -> str:
		text = await self.__run_on_lane(self.__finalise)
		self.__stream = None
		self.__vad_tail = np.empty(0, dtype=np.float32)
		return json.dumps({"text": text.strip()})


def parse_config(config: object) -> tuple[str | None, int | None]:
	"""Return the language and sample rate of a config message, each None if absent.

	Raises
	------
		ValueError: when the config or one of its values is invalid
	"""  # noqa
	if not isinstance(config, dict):
		raise ValueError("config must be an object")

	language = config.get("language")
	if language is not None and (not isinstance(language, str) or language.strip() == ""):
		raise ValueError("language must be a non-empty string")

	sample_rate = config.get("sample_rate")
	if sample_rate is not None:
		if (
			isinstance(sample_rate, bool)  # bool is an int subclass, it passes the int check below
			or not isinstance(sample_rate, int | float)
			or not math.isfinite(sample_rate)
			or sample_rate != int(sample_rate)
		):
			raise ValueError("sample_rate must be a whole number")
		sample_rate = int(sample_rate)
		if not MIN_SAMPLE_RATE <= sample_rate <= MAX_SAMPLE_RATE:
			raise ValueError(f"sample_rate must be between {MIN_SAMPLE_RATE} and {MAX_SAMPLE_RATE}")

	return language, sample_rate


# todo: how to host this asr-server independently so it scales, or have a role for k8s?
async def recognize(
	websocket: ws.ServerConnection,
	recognizer: sherpa_onnx.OnlineRecognizer,
	lanes: "Lanes",
	vad_model: str | None,
):
	session = Session(recognizer, lanes, vad_model)
	LOGGER.debug("Connection from %s", websocket.remote_address, extra={"tag": "asr"})

	try:
		while True:
			message = await websocket.recv()

			if isinstance(message, str):
				if await handle_control(websocket, session, message) is Connection.CLOSE:
					break
				continue

			await websocket.send(await session.feed(message))
	except ws.exceptions.ConnectionClosedOK:
		LOGGER.debug("Client closed the connection: %s", websocket.remote_address, extra={"tag": "asr"})
	except ws.exceptions.ConnectionClosedError as e:
		# A client that drops without a close frame, common on bad networks.
		LOGGER.warning("Client connection lost: %s", e, extra={"tag": "asr"})
	except ws.exceptions.WebSocketException as e:
		LOGGER.error("Websocket error: %s", e, extra={"tag": "asr"})
	except Exception as e:
		LOGGER.exception("ASR session failed", exc_info=e, extra={"tag": "asr"})
		# Without this the handler returns normally and websockets closes with
		# 1000, which the client cannot tell apart from a normal end.
		with suppress(ws.exceptions.WebSocketException):
			await websocket.close(1011, "internal error")
	# The session is not torn down explicitly: a lane can still be running one
	# of its jobs, and it is freed when that job and this handler drop it.


async def handle_control(websocket: ws.ServerConnection, session: Session, message: str) -> Connection:
	"""Reply to a text message."""
	try:
		request = json.loads(message)
	except json.JSONDecodeError:
		await reject(websocket, "invalid JSON", message)
		return Connection.KEEP_OPEN
	if not isinstance(request, dict):
		await reject(websocket, "a control message must be an object", message)
		return Connection.KEEP_OPEN

	if "config" in request:
		try:
			language, sample_rate = parse_config(request["config"] or {})
		except ValueError as e:
			await reject(websocket, str(e), message)
			return Connection.KEEP_OPEN
		if language is not None or sample_rate is not None:
			text = await session.set_language(language if language is not None else session.language, sample_rate)
		else:
			text = ""
		# An unsupported language changes to automatic detection, so a valid
		# config message always succeeds.
		await websocket.send(json.dumps({"success": True, **({"text": text} if text else {})}))
		return Connection.KEEP_OPEN

	if request.get("eof") == 1:
		await websocket.send(await session.flush())
		return Connection.CLOSE

	await reject(websocket, "unknown control message", message)
	return Connection.KEEP_OPEN


async def reject(websocket: ws.ServerConnection, error: str, message: str):
	"""Log an invalid control message and reply with the reason."""
	LOGGER.warning(
		"Rejected a control message (%s): %s",
		error, message[:LOG_MESSAGE_CHARS], extra={"tag": "asr"},
	)
	await websocket.send(json.dumps({"success": False, "error": error}))


async def start():
	# As in logger_config.yaml, libraries at WARNING, the app's own logger at LT_LOG_LEVEL.
	logging.basicConfig(
		level=logging.WARNING,
		format="%(asctime)s %(levelname)s %(name)s: %(message)s",
	)
	LOGGER.setLevel(env_log_level())

	if internal_asr_disabled():
		LOGGER.info("LT_DISABLE_INTERNAL_ASR is set, not starting the internal ASR server")
		return

	server_url = asr_server_url()
	parsed = urlparse(server_url)
	interface = parsed.hostname
	if not interface:
		raise ValueError("LT_ASR_SERVER_URL must contain a valid hostname or IP address")
	# don't catch the exception here, it should fail if the port is not an integer
	port = parsed.port or 2702

	model_dir = os.environ.get("LT_ASR_MODEL_DIR") or os.path.join(persistent_storage(), MODEL_DIR_NAME)
	vad_override = os.environ.get("LT_ASR_VAD_MODEL")
	vad_model: str | None = vad_override or os.path.join(persistent_storage(), VAD_MODEL_NAME)

	# The app's /init handler downloads both after this process starts. Wait for
	# them, or the server starts without a VAD on a new installation.
	await wait_for_model(model_dir)
	if os.environ.get("LT_ASR_DISABLE_VAD", "false").lower() in ("1", "true"):
		LOGGER.warning(
			"VAD disabled: every silent participant will cost nearly as much CPU as a speaking one",
			extra={"tag": "asr"},
		)
		vad_model = None
	else:
		await wait_for_vad(vad_model, explicit=bool(vad_override))

	recognizer = build_recognizer(model_dir)
	LOGGER.info("Loaded the ASR model from %s", model_dir, extra={"tag": "asr"})

	# _env_int also uses the default when the variable is empty.
	workers = max(1, _env_int("LT_MAX_WORKERS", available_cores()))
	cores = available_cores()
	if workers > cores:
		LOGGER.warning(
			"LT_MAX_WORKERS=%d is above the %d cores available. Extra lanes take "
			"turns on the cores instead of batching speakers, which lowers how "
			"many people can speak at once before captions fall behind.",
			workers, cores, extra={"tag": "asr"},
		)
	lanes = Lanes(recognizer, workers)

	async def handler(websocket: ws.ServerConnection):
		await recognize(websocket, recognizer, lanes, vad_model)

	# PCM compresses only to 0.76 of its size, and deflate uses CPU on the event
	# loop. An external client can offer permessage-deflate, so refuse it here.
	async with ws.serve(handler, interface, port, compression=None):
		LOGGER.info(
			"ASR server listening on ws://%s:%d (%d workers, %d threads per decode)",
			interface, port, workers, ASR_PER_STREAM_THREADS,
			extra={"tag": "asr"},
		)
		await asyncio.Future()


if __name__ == "__main__":
	with suppress(KeyboardInterrupt):
		asyncio.run(start())
