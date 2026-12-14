#
# SPDX-FileCopyrightText: 2022 MCODING, LLC
# SPDX-FileCopyrightText: 2025 Nextcloud GmbH and Nextcloud contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
#

import datetime as dt
import json
import logging
import logging.config
import logging.handlers
import os
import traceback
from time import gmtime
from typing import Literal

from ruamel.yaml import YAML

__all__ = ["ExtraFormatter", "JSONFormatter", "env_log_level", "setup_logging"]

LOG_RECORD_BUILTIN_ATTRS = {
	"args",
	"asctime",
	"created",
	"exc_info",
	"exc_text",
	"filename",
	"funcName",
	"levelname",
	"levelno",
	"lineno",
	"module",
	"msecs",
	"message",
	"msg",
	"name",
	"pathname",
	"process",
	"processName",
	"relativeCreated",
	"stack_info",
	"thread",
	"threadName",
	"taskName",
}


def _get_record_extra(record: logging.LogRecord) -> dict[str, object]:
	return {
		key: val
		for key, val in record.__dict__.items()
		if key not in LOG_RECORD_BUILTIN_ATTRS
	}


class ExtraFormatter(logging.Formatter):
	def __init__(
		self,
		format: str | None = None,  # noqa: A002
		datefmt: str | None = None,
		style: Literal["%", "{", "$"] = "%",
		validate: bool = True,
		*,
		defaults: dict[str, object] | None = None,
	):
		super().__init__(fmt=format, datefmt=datefmt, style=style, validate=validate, defaults=defaults)

	def format(self, record: logging.LogRecord) -> str:
		record_copy = logging.makeLogRecord(record.__dict__.copy())
		record_copy.extra = json.dumps(_get_record_extra(record), default=str, sort_keys=True)
		return super().format(record_copy)


class JSONFormatter(logging.Formatter):
	def __init__(
		self,
		*,
		fmt_keys: dict[str, str] | None = None,
	):
		super().__init__()
		self.fmt_keys = fmt_keys if fmt_keys is not None else {}

	def format(self, record: logging.LogRecord) -> str:
		message = self._prepare_log_dict(record)
		return json.dumps(message, default=str)

	def _prepare_log_dict(self, record: logging.LogRecord):
		always_fields = {
			"message": record.getMessage(),
			"timestamp": dt.datetime.fromtimestamp(
				record.created, tz=dt.UTC,
			).isoformat(),
			"version": os.getenv("APP_VERSION", "unknown"),
		}

		if isinstance(record.exc_info, bool):
			always_fields["exc_info"] = traceback.format_exc()
		elif record.exc_info is not None:
			try:
				always_fields["exc_info"] = self.formatException(record.exc_info)
			except Exception:
				always_fields["exc_info"] = str(record.exc_info)

		if record.stack_info is not None:
			always_fields["stack_info"] = self.formatStack(record.stack_info)

		message = {
			key: msg_val
			if (msg_val := always_fields.pop(val, None)) is not None
			else getattr(record, val)
			for key, val in self.fmt_keys.items()
		}
		message.update(always_fields)

		extra_fields = _get_record_extra(record)
		for key, val in extra_fields.items():
			message[key] = val

		return message


def get_logging_config(config_path: str) -> dict:
	with open(config_path) as f:
		try:
			yaml = YAML(typ="safe")
			config: dict = yaml.load(f)

			persistent_storage = os.getenv("APP_PERSISTENT_STORAGE", "persistent_storage")
			if (config.get("handlers", {}).get("file_json", {}).get("filename")):
				if (
					not config["handlers"]["file_json"]["filename"].startswith(persistent_storage)
					and not config["handlers"]["file_json"]["filename"].startswith("/")
				):
					config["handlers"]["file_json"]["filename"] = os.path.join(
						persistent_storage,
						config["handlers"]["file_json"]["filename"],
					)
				# create logs directory if it doesn"t exist
				os.makedirs(os.path.dirname(config["handlers"]["file_json"]["filename"]), exist_ok=True)
		except Exception as e:
			raise AssertionError("Error: could not load config from logger_config.yaml file") from e

	return config


def env_log_level() -> int:
	"""Level that LT_LOG_LEVEL sets for the app's loggers, INFO when it is unset or unknown.

	Call it after logging is configured, so that the warning for an unknown value is shown.
	"""
	name = (os.getenv("LT_LOG_LEVEL") or "INFO").upper()
	level = logging.getLevelNamesMapping().get(name)
	if level is None:
		logging.getLogger("lt").warning("LT_LOG_LEVEL=%r is not a log level, using INFO", name)
		return logging.INFO
	return level


def setup_logging(config: dict):
	logging.config.dictConfig(config)
	logging.Formatter.converter = gmtime

	level = env_log_level()
	lt_logger = logging.getLogger("lt")
	lt_logger.setLevel(level)
	# Lower a handler's own level when needed, so that DEBUG reaches stderr.
	for handler in lt_logger.handlers:
		handler.setLevel(min(handler.level, level))
