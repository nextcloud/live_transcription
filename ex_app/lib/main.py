#
# SPDX-FileCopyrightText: 2025 Nextcloud GmbH and Nextcloud contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
#

import logging
import os
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Event

import urllib3

# isort: off
from livetypes import (
	LanguageModel,
	RoomLanguageSetRequest,
	SpreedClientException,
	SupportedTranslationLanguages,
	TargetLanguageSetRequest,
	TranscribeRequest,
	TranslateFatalException,
	TranslateLangPairException,
	TranscriptTargetNotFoundException,
	ASRException,
)
from dotenv import load_dotenv
load_dotenv()

# skip certificate verification for all nc_py_api connections if env var is set
__skip_cert_verify = os.environ.get("SKIP_CERT_VERIFY", "false").lower()
if __skip_cert_verify in ("true", "1"):
	os.environ["NPA_NC_CERT"] = "false"
	urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
# isort: on

import uvicorn
from capabilities import get_supported_translation_languages
from fastapi import Body, FastAPI
from fastapi.responses import JSONResponse
from fastapi.routing import APIRouter
from logger import get_logging_config, setup_logging
from meta_translator import MetaTranslator
from models import (
	MODEL_DIR_NAME,
	MODEL_FILES_PATTERNS,
	MODEL_REPO,
	MODEL_REVISION,
	SUPPORTED_LANGUAGE_MAP,
	VAD_MODEL_NAME,
	VAD_MODEL_URL,
)
from nc_py_api import AsyncNextcloudApp, NextcloudApp
from nc_py_api.ex_app import AppAPIAuthMiddleware, persistent_storage, run_app, set_handlers, setup_nextcloud_logging
from service import Application
from utils import get_hpb_settings

LOGGER_CONFIG_NAME = "../../logger_config.yaml"
LOGGER = logging.getLogger("lt")
SERVICE: Application
ENABLED = Event()
MODELS_TO_FETCH: dict[str, dict] = {}
# A model supplied with LT_ASR_MODEL_DIR or LT_ASR_VAD_MODEL replaces the
# default one, so the default is not downloaded.
if not os.environ.get("LT_ASR_MODEL_DIR"):
	# one multilingual model covers every supported language
	MODELS_TO_FETCH[MODEL_REPO] = {
		"local_dir": os.path.join(persistent_storage(), MODEL_DIR_NAME),
		"revision": MODEL_REVISION,
		"allow_patterns": sorted({name for files in MODEL_FILES_PATTERNS.values() for name in files.values()}),
	}
if not os.environ.get("LT_ASR_VAD_MODEL"):
	MODELS_TO_FETCH[VAD_MODEL_URL] = {
		"save_path": os.path.join(persistent_storage(), VAD_MODEL_NAME),
		"max_retries": 5,
	}


def remove_vosk_models() -> None:
	"""Delete the Vosk models that versions before 3.0.0 downloaded.

	Those versions downloaded the Nextcloud-AI/vosk-models repo into the root of
	the persistent storage: a vosk-model-* folder per language, the repo's
	README.md and .gitattributes, and the download metadata in .cache/huggingface.
	"""
	storage = Path(persistent_storage())
	models = list(storage.glob("vosk-model-*"))
	if not models:
		return
	for path in [*models, storage / ".cache" / "huggingface", storage / "README.md", storage / ".gitattributes"]:
		try:
			if path.is_dir():
				shutil.rmtree(path)
			elif path.exists():
				path.unlink()
		except OSError as e:
			LOGGER.warning("Could not delete %s of the old Vosk models", path, exc_info=e)
	LOGGER.warning("Deleted the old Vosk models from %s", storage)


@asynccontextmanager
async def lifespan(app: FastAPI):
	global SERVICE
	remove_vosk_models()
	set_handlers(app, enabled_handler, models_to_fetch=MODELS_TO_FETCH)
	SERVICE = Application()
	nc = NextcloudApp()
	if nc.enabled_state:
		ENABLED.set()
		try:
			SERVICE.hpb_settings = get_hpb_settings()
		except Exception as e:
			LOGGER.warning("Failed to get the HPB settings when app is enabled", exc_info=e)
	LOGGER.info("App is %s on startup", "enabled" if ENABLED.is_set() else "disabled")
	yield


APP = FastAPI(lifespan=lifespan)
APP.add_middleware(AppAPIAuthMiddleware)  # set global AppAPI authentication middleware
ROUTER_V1 = APIRouter(prefix="/api/v1", tags=["v1"])

@APP.exception_handler(SpreedClientException)
async def spreed_client_exception_handler(request, exc: SpreedClientException):
	return JSONResponse(
		status_code=500,
		content={"error": str(exc)},
	)


@APP.get("/enabled")
async def get_enabled():
	return {"enabled": ENABLED.is_set()}


@ROUTER_V1.post("/call/set-language",
	responses={
		200: {"description": "Language set successfully for the call"},
		400: {"description": "No language ID provided."},
		404: {"description": "Spreed client not found for the provided room token."},
		500: {"description": "Failed to set language for the call."}
	},
	description=(
		"Set the transcription language of a call."
		' A language ID that is not in /languages falls back to "detect_language", which detects the spoken language.'
	),
)
async def set_call_language(req: RoomLanguageSetRequest):
	try:
		if not req.langId:
			return JSONResponse(
				status_code=400,
				content={"error": "No language ID provided."},
			)
		await SERVICE.set_call_language(req)
		return JSONResponse(status_code=200, content={"message": "Language set successfully for the call"})
	except ASRException as e:
		LOGGER.exception("ASRException during set_call_language", exc_info=e)
		return JSONResponse(status_code=e.retcode, content={"error": str(e)})
	except SpreedClientException as e:
		return JSONResponse(status_code=404, content={"error": str(e)})
	except Exception as e:
		LOGGER.exception("Exception during set_call_language", exc_info=e)
		return JSONResponse(status_code=500, content={"error": "Failed to set language for the call"})


# for translation
@ROUTER_V1.get("/translation/languages", responses={
		200: {"description": "Supported origin and target translation languages fetched successfully."},
		500: {"description": "An error occurred while fetching supported origin and target translation languages."},
		550: {"description": (
			"A fatal error occurred while fetching supported origin and target translation languages."
			" Do not retry any further attempts until the underlying issue is resolved."
			" The translation provider may be not installed or misconfigured. See the logs for details."
		)},
	},
	response_model=None,
	description=(
		"Fetch supported origin and target translation languages."
		' The origin language list can contain "detect_language" as a special value indicating auto-detection support.'
	),
)
async def get_translation_languages(roomToken: str) -> SupportedTranslationLanguages | JSONResponse:
	try:
		return await MetaTranslator.get_translation_languages()
	except TranslateFatalException as e:
		LOGGER.warning("TranslateFatalException during get_translation_languages", exc_info=e)
		return JSONResponse(
			status_code=550,
			content={"error": "A fatal error occurred while fetching translation languages."},
		)
	except Exception as e:
		LOGGER.exception("Exception during get_translation_languages", exc_info=e)
		return JSONResponse(
			status_code=500,
			content={"error": "An error occurred while fetching translation languages."},
		)


# for translation
@ROUTER_V1.post("/translation/set-target-language",
	description=(
		"Set the target translation language for a participant in a call."
		" Set langId to null to disable translation for the participant."
	),
	responses={
		200: {"description": "Target translation language set successfully for the participant."},
		400: {"description": "Invalid, unsupported or same language ID provided as the origin language."},
		404: {"description": "Spreed client not found for the provided room token."},
		412: {"description": (
			"The participant has not yet enabled transcription in the call,"
			" which is required to receive translated text."
		)},
		500: {"description": "Failed to set the target translation language for the participant."},
		550: {"description": (
			"A fatal error occurred while setting the target translation language for the participant."
			" Do not retry any further translation attempts until the underlying issue is resolved."
			" The translation provider may be not installed or misconfigured. See the logs for details."
		)},
	})
async def set_target_language(req: TargetLanguageSetRequest):
	try:
		await SERVICE.set_target_language(req)
		return JSONResponse(
			status_code=200,
			content={"message": "Target translation language set successfully for the participant."},
		)
	except TranslateLangPairException as e:
		return JSONResponse(status_code=400, content={"error": str(e)})
	except SpreedClientException as e:
		return JSONResponse(status_code=404, content={"error": str(e)})
	except TranscriptTargetNotFoundException as e:
		return JSONResponse(status_code=412, content={"error": str(e)})
	except TranslateFatalException as e:
		LOGGER.warning("TranslateFatalException during set_target_language", exc_info=e)
		return JSONResponse(status_code=550, content={"error": str(e)})
	except Exception as e:
		LOGGER.exception("Exception during set_target_language", exc_info=e)
		return JSONResponse(
			status_code=500,
			content={"error": "Failed to set the target translation language for the participant."},
		)


@ROUTER_V1.post("/call/leave")
async def leave_call(roomToken: str = Body(embed=True)):
	try:
		await SERVICE.leave_call(roomToken)
	except Exception as e:
		LOGGER.exception("Exception during leave_call", exc_info=e)
		return JSONResponse(
			status_code=500,
			content={"error": "Failed to process leave call request."},
		)
	return JSONResponse(status_code=200, content={"message": "Leave call request processed."})


@ROUTER_V1.post("/call/transcribe",
	description=(
		"Start transcription for a participant in a call."
		" If translationTargetLangId is provided, translation will also be enabled for the participant."
	),
	responses={
		200: {"description": "Transcription or translation request processed successfully."},
		400: {"description": "Invalid, unsupported or same language ID provided as the room language for translation."},
		503: {"description": "Failed to connect to the signaling server."},
		550: {"description": (
			"A fatal error occurred while processing the transcription or translation request."
			" Do not retry any further attempts until the underlying issue is resolved."
			" The transcription or translation provider may be not installed or misconfigured."
			" See the logs for details."
		)},
	})
async def transcribe_call(req: TranscribeRequest):
	try:
		await SERVICE.transcript_req(req)
		return JSONResponse(
			status_code=200,
			content={"message": "Transcription or translation request processed successfully."},
		)
	except TranslateLangPairException as e:
		return JSONResponse(status_code=400, content={"error": str(e)})
	except TranslateFatalException as e:
		LOGGER.warning("TranslateFatalException during transcribe_call", exc_info=e)
		return JSONResponse(status_code=550, content={"error": str(e)})
	except SpreedClientException as e:
		return JSONResponse(status_code=503, content={"error": str(e)})
	except Exception as e:
		LOGGER.exception("Exception during transcribe_call", exc_info=e)
		return JSONResponse(
			status_code=500,
			content={"error": "Failed to process transcription or translation request."},
		)


@ROUTER_V1.get("/languages")
def get_supported_languages() -> dict[str, LanguageModel]:
	return SUPPORTED_LANGUAGE_MAP


APP.include_router(ROUTER_V1)


# until capabilities is supported in nc_py_api
@APP.get("/capabilities")
async def get_capabilities() -> dict[str, dict]:
	try:
		supported_translation_languages = await get_supported_translation_languages()
	except Exception as e:
		LOGGER.exception("Failed to get supported translation languages for capabilities", exc_info=e)
		supported_translation_languages = None

	return {
		f"{os.environ['APP_ID']}": {
			"version": f"{os.environ['APP_VERSION']}",
			"features": [
				"live_transcription",
				*(["live_translation"] if supported_translation_languages else []),
			],
			"live_transcription": {
				"supported_languages": SUPPORTED_LANGUAGE_MAP,
			},
			**({
				"live_translation": {
					"supported_translation_languages": supported_translation_languages,
				},
			} if supported_translation_languages else {}),
		}
	}


def enabled_handler(enabled: bool, nc: NextcloudApp | AsyncNextcloudApp) -> str:
	print(f"enabled={enabled}", flush=True)
	if enabled:
		ENABLED.set()
		try:
			SERVICE.hpb_settings = get_hpb_settings()
		except Exception as e:
			LOGGER.warning("Failed to get the HPB settings when app is enabled", exc_info=e)
	else:
		ENABLED.clear()
	return ""


if __name__ == "__main__":
	os.chdir(Path(__file__).parent)

	logging_config = get_logging_config(LOGGER_CONFIG_NAME)
	setup_logging(logging_config)
	setup_nextcloud_logging("lt", logging.WARNING)

	uv_log_config = uvicorn.config.LOGGING_CONFIG  # pyright: ignore[reportAttributeAccessIssue]
	uv_log_config["formatters"]["json"] = logging_config["formatters"]["json"]
	uv_log_config["handlers"]["file_json"] = logging_config["handlers"]["file_json"]

	uv_log_config["loggers"]["uvicorn"]["handlers"].append("file_json")
	uv_log_config["loggers"]["uvicorn.access"]["handlers"].append("file_json")

	run_app("main:APP", log_level="info")
