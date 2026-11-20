<!--
  - SPDX-FileCopyrightText: 2025 Nextcloud GmbH and Nextcloud contributors
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
# Live transcriptions in Nextcloud Talk

[![REUSE status](https://api.reuse.software/badge/github.com/nextcloud/live_transcription)](https://api.reuse.software/info/github.com/nextcloud/live_transcription)

Provides live transcriptions and translations in Nextcloud Talk calls. High-performance backend (HPB) is required for this app to work.  
And a translation provider for the translation feature to work: https://docs.nextcloud.com/server/latest/admin_manual/ai/overview.html#ai-overview-feature-matrix

### Install

The installation steps can be found here: https://docs.nextcloud.com/server/latest/admin_manual/ai/app_live_transcription.html#installation

> [!IMPORTANT]
> Environment variables "LT_HPB_URL" and "LT_INTERNAL_SECRET" are required to be set in "Deploy Options" near the "Deploy and Enable" button before the install.

### Upgrade from a version before 3.0.0

Versions before 3.0.0 used Vosk and downloaded 6.3 GB of Vosk models into the app's
persistent storage. On its first start, 3.0.0 deletes them: the `vosk-model-*` folders,
and the `README.md`, `.gitattributes` and `.cache/huggingface` that came with them.

### Using an external speech recognition server

Set `LT_DISABLE_INTERNAL_ASR=true` and point `LT_ASR_SERVER_URL` at your own server.
The server must answer **exactly one** JSON message per binary audio frame, because the client
blocks on a reply after every frame:

```
C->S  {"config": {"language": "en", "sample_rate": 48000}}
S->C  {"success": true}
C->S  <binary s16le mono PCM>
S->C  {"partial": "..."}  or  {"text": "..."}     one, per frame
C->S  {"eof": 1}
S->C  {"text": "..."}
```

`{"text": ...}` is final text, which triggers translation. It is sent at a pause, and
also after 10 s of speech without one, in which case it carries the words decided so
far and the next partials continue from there.
`{"partial": ...}` is interim text that follows the last final.

See [doc/speech_recognition.md](doc/speech_recognition.md) for the speech recognition engine, sizing and image variants.

### Environment variables

`example.env` contains all the environment variables needed to run the app. You can copy it to `.env` and change the values as needed.
The description of each variable other than AppAPI variables is in the `appinfo/info.xml` file.

### Dev Docker Setup

1. `docker build -t ghcr.io/nextcloud-releases/live_transcription .`
2. Register a HaRP/Docker socket proxy deploy daemon:
   https://docs.nextcloud.com/server/latest/admin_manual/exapps_management/AppAPIAndExternalApps.html
   https://docs.nextcloud.com/server/latest/admin_manual/exapps_management/DeployConfigurations.html
3. Add a ghcr.io override to it: `occ app_api:daemon:registry:add --registry-from=ghcr.io --registry-to=local <deploy_daemon_name>`. Either use a new deploy daemon (with the same underlying DSP) or remember to remove this override later.
4. Register the app: `occ app_api:app:register live_transcription <deploy_daemon_name> --info-xml /path/to/live_transcription/appinfo/info.xml --wait-finish --env LT_HPB_URL=wss://nextcloud.local/standalone-signaling/spreed --env LT_INTERNAL_SECRET=7890`. Other environment variables can be added with `--env <name>=<value>`. Make sure to change the `LT_HPB_URL` to match your setup.

### Dev Bare-metal Setup

1. `cp example.env .env`, adjust the values in `.env` as needed.
2. `python -m venv .venv`
3. `. .venv/bin/activate`
4. `pip install -r requirements_dev.txt`
5. `python ex_app/lib/asr_server.py`

_in another terminal_

6. `. .venv/bin/activate`
7. `python ex_app/lib/main.py`

_in yet another terminal_

8. Register a manual deploy daemon: `occ app_api:daemon:register manual_install "Manual Install" "manual-install" "http" host.docker.internal "http://nextcloud.local"`. Change `host.docker.internal` to `localhost` if you're not using NC in docker.
9. Register the app: `occ app_api:app:register live_transcription manual_install --json-info "{\"id\":\"live_transcription\",\"name\":\"Live Transcription\",\"daemon_config_name\":\"manual_install\",\"version\":\"0.1.0\",\"secret\":\"12345\",\"port\":23000}" --wait-finish`

### HPB setup

1. The following `docker compose.yml` to set up the High Performance Backend (HPB) server. It is configured for Julius' docker dev setup.

```yaml
services:
  nc-talk:
    image: ghcr.io/nextcloud-releases/aio-talk:latest
    init: true
    ports:
      - 3478:3478/tcp
      - 3478:3478/udp
      - 8081:8081/tcp
    environment:
      SKIP_CERT_VERIFY: true
      NC_DOMAIN: "nextcloud${DOMAIN_SUFFIX}"
      TALK_PORT: 3478
      TURN_SECRET: "1234"
      SIGNALING_SECRET: "4567"
      INTERNAL_SECRET: "7890"
    restart: unless-stopped
```

2. Add location redirects in your nginx config:

```nginx
location /standalone-signaling/ {
  proxy_http_version 1.1;
  proxy_set_header Host $host;
  proxy_set_header X-Real-IP $remote_addr;
  proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
  proxy_pass http://nc-talk:8011/;
}

location /standalone-signaling/spreed {
  proxy_http_version 1.1;
  proxy_set_header Upgrade $http_upgrade;
  proxy_set_header Connection "Upgrade";
  proxy_set_header Host $host;
  proxy_set_header X-Real-IP $remote_addr;
  proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
  proxy_pass http://nc-talk:8011/spreed;
}
```

This should be added to the `location /` block of your Nextcloud server. Make sure to change the `proxy_pass` URL to match your setup.
For Julius' docker dev, this should go into `data/nginx/vhost.d/nextcloud.local_location`.

Small issue: The entire nginx stack fails to work if `spreedbackend` is not reachable/resolvable. Using a variable can fix this but I haven't got it to work yet. For now, make sure to have the HPB server running to avoid this issue, or use a static IP address.

6. In Talk, the HPB URL would be `https://nextcloud.local/standalone-signaling/` and the shared secret would be `4567`. Replace `nextcloud.local` here if you're not using the docker dev setup. `http` can also be used but microphone is not allowed in the browser for insecure connections.

TURN server setup would looks like:

|turn:only|localhost:3478|1234|UDP and TCP|
|-|-|-|-|

`localhost` here is the host at which the local PC running the browser should reach the TURN server.

And with that, the HPB should be working.
If it's not, debugging can be done through
1. the logs of the HPB's docker compose: `docker compose logs -f`
2. error messages in the HPB server settings in Talk
3. the browser console when opening a Talk room in the `Network` tab with `WS` filter
4. checking reachability of ports with `nc -zv -w 5 <host> <port>`

### Integration test

`.github/workflows/integration-test.yml` builds the CPU image (`runtime-cpu`) from the checked-out code and runs it in a real Talk call. It sets up Nextcloud with Talk and AppAPI and an HPB (signaling server and Janus on the host network). The app downloads the ASR and VAD models on `/init` as in production, and the workflow caches the persistent storage keyed on `ex_app/lib/models.py`, which pins them.

The app container gets its environment from `example.env`. The workflow copies the file and overrides only what depends on the runner: `AA_VERSION` and `APP_VERSION` from the checked-out `info.xml` files, `APP_HOST`, `APP_PERSISTENT_STORAGE`, `NEXTCLOUD_URL` and `LT_HPB_URL`. The HPB uses `LT_INTERNAL_SECRET` from the file as its internal secret, and the AppAPI registration uses `APP_ID`, `APP_SECRET`, `APP_PORT` and `APP_VERSION`. Keep the values in `example.env` unquoted, because `docker run --env-file` keeps quotes as part of the value.

The call has three users, each with the user name as the password:

| User | Joins with | Does |
|---|---|---|
| `user-starter` | headless Chromium (`tests/integration/start_call.py`) | starts the call in the Talk web UI |
| `user-speaker` | `tests/integration/talk_participant.py speaker --video` | publishes a speech recording in a loop and a moving video test pattern through the SFU |
| `user-listener` | `tests/integration/talk_participant.py listener --stay` | enables live transcription, counts the transcript messages on its signaling connection and stays in the call until the workflow stops it |

The transcription check passes when the listener receives 10 transcripts attributed to `user-speaker`, at least one of them final and one matching the spoken words. The whole test passes when, in addition, both memory checks below pass, the transcripts resume after the ASR server restart, and the listener leaves the call with exit code 0. After each join, `tests/integration/check_call.sh` checks the call with `occ talk:monitor:room`, `talk:monitor:calls` and `talk:active-calls` and fails early if a participant is missing. `tests/integration/bg.sh` keeps the participants running across the workflow steps and fails a wait as soon as one of them exits.

Two checks go beyond "transcripts arrive" and catch memory leaks in the app process `main.py`. Both use `tests/integration/check_memory.sh`, which samples the anonymous memory of the whole container (all processes together, from its cgroup on the host, without the page cache) every 5 s for 90 s. It fails when that memory grows by more than 50 MiB, when the kernel kills a process of the container for lack of memory, or when the container restarts.

- Video. The cameras of `user-starter` and `user-speaker` are on during the first memory check. An app that accepts the video tracks decodes every frame into a queue that nothing reads. Unfixed, the app grew by about 16 MiB per second for each camera, from 131 MiB to 2144 MiB in about 60 s with two cameras.
- ASR server restart. The workflow kills the ASR server process in the container, supervisord restarts it, and the listener must receive 10 more transcripts. Then the second memory check runs. An app that keeps the speaker's connection open after its ASR websocket closed decodes that speaker's audio into a queue that nothing reads, and the speaker gets no more transcripts for the rest of the call. Unfixed, the app grew by 1.15 MiB per second for each speaker, from 146 MiB to 775 MiB in under 5 minutes with two speakers.

The fixed app grew from 141.6 MiB to 142.0 MiB over an 8 minute call with two cameras and stayed at 141.8 MiB after its ASR connections were cut. All of these numbers come from a local 4-core host and not from a CI runner.

The two Python participants authenticate with an app password. With the login password, every request logs the user in again, and Talk ends the room session of a user who logs out, so the participant would drop out of the conversation right after joining it.
