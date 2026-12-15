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
- ASR server restart. The workflow kills the ASR server process in the container and supervisord restarts it. The app must connect both speakers to the restarted server within 120 s, which the server's log shows with one "Language set to" line for each connection, and then the listener must receive 10 more transcripts. Then the second memory check runs. An app that keeps the speaker's connection open after its ASR websocket closed decodes that speaker's audio into a queue that nothing reads, and the speaker gets no more transcripts for the rest of the call. Unfixed, the app grew by 1.15 MiB per second for each speaker, from 146 MiB to 775 MiB in under 5 minutes with two speakers.

The fixed app grew from 141.6 MiB to 142.0 MiB over an 8 minute call with two cameras and stayed at 141.8 MiB after its ASR connections were cut. All of these numbers come from a local 4-core host and not from a CI runner.

The two Python participants authenticate with an app password. With the login password, every request logs the user in again, and Talk ends the room session of a user who logs out, so the participant would drop out of the conversation right after joining it.

### Stress test

`.github/workflows/stress-test.yml` runs one Talk call with many participants against the CPU image, on `stable35` with Talk 25 only. The integration test shows that transcripts arrive at all. The stress test shows that they still arrive on time, to every listener and attributed to the right speaker, when the app serves one websocket message per listener for each transcript and participants come and go.

The setup is that of the integration test, with two differences. There is no browser, because a speaker starts the call. Nextcloud and the signaling server listen on all interfaces, and the participants and the app reach both at `10.201.0.1`, the host address of the bridge described below. The app still runs on the host network with `APP_HOST=127.0.0.1`.

The call has 108 users, each with the user name as the password:

| Users | Do |
|---|---|
| `stress-speaker-1`, `stress-speaker-2` | publish speech recordings through the SFU and take turns: each turn lasts 60 s, the next speaker starts 5 s before the current turn ends, so both speak for 5 s, and after every second turn nobody speaks for 10 s. Outside its turns a speaker sends silence, like an open microphone. |
| `stress-transient-1` .. `stress-transient-3` | publish audio like the speakers and say "yes" once and, at least 60 s later, "okay" once in the whole call, like participants who mostly listen |
| `stress-phrase-1` .. `stress-phrase-3` | publish audio and say 3 short phrases in the whole call, such as "excuse me" or "what time is it" |
| `stress-listener-001` .. `stress-listener-100` | enable live transcription and record every transcript with its speaker and its arrival time |

A turn plays recordings of one language from `tests/integration/audio` one after another, with 1.5 s between them, so a speaker talks for a minute in one language, as in a real call: English, German, Spanish, French, Italian, Russian, Ukrainian and Hindi. The recordings of a language take turns, so the next turn in that language continues with the next recording. Each speaker starts in a language of its own, chosen with the seed, and keeps it, as people in a real call do. Three turns of the whole call change the speaker's language (`--language-switches 3`), one in each third of the call, to a language that nobody speaks at that time. The room has no language set, so the app detects the language of each speaker. `schedule.json` names the language of each turn and each recording it plays, with its offset in the turn. The recordings are single sentences of FLEURS, CC BY 4.0, and a LibriVox recording of a Hindi short story, public domain. `tests/integration/audio/REUSE.md` gives their sources, and `REUSE.toml` declares their licenses. `audio/clips.json` gives for each recording its language, the pinned source, the checksums, the reference transcript and the words that a transcript of it must contain.

`tests/integration/stress_netns.sh up 108` creates a bridge `ltsbr0` with the host address `10.201.0.1/16` and one network namespace for each participant, connected to the bridge with a veth pair. `tests/integration/stress_call.py` forks one process for each participant. Each process enters its own namespace, drops root, and then joins. Thus every participant reaches Nextcloud, the HPB and Janus from its own IP address, and each speaker offers ICE candidates of its own address, like real clients on separate machines. At most 8 participants join or leave at the same time, and the PHP dev server runs 16 workers, so that the requests do not queue behind each other. Janus gathers its ICE candidates on the bridge only (`--ice-enforce-list=ltsbr0`): on the host network it also sees the host end of every veth pair, and with 102 of them libnice aborts when the first speaker publishes.

A listener process is synchronous (`requests` and the synchronous websocket client) and takes about 30 MiB of RSS, 9 MiB of it not shared with the other forks. A speaker also runs aiortc, which needs asyncio, on a thread of its own, and takes about 90 MiB. The 108 processes need about 1.5 GiB in total.

Each participant drops once at a random point of the call with a probability of 0.15. Half of the drops are clean: the participant leaves the call and the room and closes its websocket. The other half are abrupt: the participant closes its sockets without leaving, and a speaker also stops its peer connection without signaling it. The participant rejoins 2 to 8 s later with a new HPB session, a speaker publishes again and a listener enables transcription again. The random choices derive from `--seed`, which the workflow sets to `run-<run id>` (`STRESS_SEED`), thus a run can be repeated with the same drops, recordings and network profiles.

Each participant also gets a network profile. Most networks in a real call are fine, so most profiles are plain, and each impairment hits a few participants only:

| Profile | Share | Network |
|---|---|---|
| plain | 59 % | its own address on the bridge |
| nat | 10 % | behind the NAT router `ltsr-nat`, which masquerades all of them to one address, like a home or office network |
| turnonly | 5 % | behind the router `ltsr-fw`, whose firewall lets out only TCP to Nextcloud and the HPB and the TURN port, like a corporate network: media must go through the TURN relay |
| latency | 7 % | 150 ms delay with 20 ms jitter in each direction |
| jitter | 5 % | 40 ms delay with 40 ms jitter, which also reorders packets |
| lossy | 5 % | 30 ms delay and 3 % packet loss |
| slow | 4 % | 60 ms delay and 96 kbit/s in each direction |
| blip | 5 % | loses its network for 5 to 15 s once |
| outage | 4 % | behind the NAT router, loses its network for 45 to 70 s once |

`stress_netns.sh` builds the routers and applies delay, jitter, loss and rate with `tc netem` on both ends of the participant's veth. A lost network is `netem loss 100%` in both directions: nothing closes, no FIN and no RST reaches either side, as when a laptop leaves its WLAN, and every side has to notice by its own timeouts. `stress_call.py` runs as root and cuts and heals the links on schedule. The workflow runs coturn on the bridge address with a shared secret and adds it to Talk with `occ talk:stun:add` and `occ talk:turn:add`, so the participants get it in their signaling settings, as browsers do.

A participant reconnects as Talk's web client does. Like the browser, it sends no pings of its own and only answers those of the HPB, which pings every 45 s and drops a client 30 s after a missing pong. The participant notices a lost network when its connection breaks, and then first resumes its HPB session with its resume id, at 1, 2, 4, 8 and 16 s with jitter, which keeps the session, its call and its transcription. When the HPB no longer knows the session, after 30 s, the participant joins again with a new session: a listener enables transcription again and a speaker publishes again. A speaker whose peer connection to the SFU fails publishes again with a new session, as Talk's web client does on an ICE failure of its own publisher. Every participant records its profile, the start and end of an outage, the loss of its signaling connection, every resume and rejoin, and for a speaker the candidate pair of its media (host, srflx or relay).

The speaking schedule starts 20 s after all participants joined, so the app has subscribed to the speakers, and then lasts 10 minutes. Each participant writes its events to `<user>.jsonl`, and `stress_call.py` writes the speaking schedule to `schedule.json` and a `summary.json`. The workflow uploads all of them with the logs as an artifact.

The test fails when one of these checks fails:

- `stress_call.py` exits non-zero: a participant process crashed, or a participant failed to join twice.
- `tests/integration/stress_check.py` reads the records and fails on:
  - Participants. A participant did not join or exited non-zero, or more than 5 % of the participants lost the signaling connection without an outage of their network. A browser loses its connection now and then on a real network too, so a few such losses are allowed, but each must recover: the participant must be back in the call (resumed or with a new session) within 40 s, and must hear, or be heard, in its first turn after that.
  - Delivery. A listener got no final transcript, or fewer than 5 transcripts of a speaker, counted over the time the listener was connected.
  - Fairness. Among the listeners with a plain network that never dropped, the transcript counts differ by 10 % or more of the highest count.
  - Timeliness. The first transcript of a turn reaches a connected listener more than 8 s after the turn started, or more than 10 s when the speaker changes language with that turn, or a transcript of a speaker arrives more than 8 s after its turn ended, which shows a backlog. The report gives the p50 and p95 of the first-transcript latency.
  - Attribution. While only one speaker speaks, and more than 8 s after the turn of the other one ended, a listener gets a transcript attributed to the silent speaker.
  - Reconnects. A participant that dropped did not rejoin, a listener that rejoined got no transcript within 8 s of the next turn, or a speaker that rejoined was not transcribed in its next turn.
  - Content. A turn that was heard played a recording to its end, and no transcript of its speaker from the start of that recording until 8 s after its end contains any of the recording's expected words. This fails when the app keeps the language of the previous turn, or sends a speaker's transcripts in the wrong script.
  - Short. A "yes", an "okay" or a short phrase of a transient or phrase speaker counts as transcribed when the listeners got a transcript of it with all its expected words within 8 s after it ended. The app transcribes each speaker once and sends the same text to every listener, so the check counts utterances and not listeners. Up to 5 % of the short utterances, rounded up, may be transcribed for nobody (1 of the 15), because the model and the VAD gate miss a short word after a long silence at some positions on the 320 ms chunk grid. An utterance that some listeners got and a connected listener did not fails the check, because that is a delivery fault. A short utterance after a long silence is where the VAD gate and the endpoint of a kept stream can hold words back. Delivery, fairness, timeliness and reconnects only count the speakers that take turns, because a short speaker says too little for them.
  - Network, for each participant with an impaired profile. A speaker behind the TURN-only firewall must send its media through the TURN relay, and one behind the NAT must not need it. A participant whose network was cut must notice it within 45 s after the network came back, must be back in the call (resumed or with a new session) within 40 s after the network came back, and must hear, or be heard, in its first turn after that. A participant with latency, jitter or loss that lost its signaling connection must recover in the same way, and counts towards the 5 % of the participants check. Latency, jitter and loss fall under the same delivery and timeliness limits as everybody else.
- `tests/integration/check_memory.sh` samples the anonymous memory of the app container and fails above 70 MiB of growth, on a kill for lack of memory, or on a restart. It starts 160 s after all participants joined, after the first two turns, and runs until 10 s before the schedule ends. The app and the ASR server allocate while they transcribe the first turns, and the check would count that warm-up as growth if it started earlier. The limit is higher than the integration test's 50 MiB, because the first turn in a language that has not played yet comes inside the check: in three local runs memory rose in one step of 12.6, 20 and 44.3 MiB about 5 s into the first English turn, and then stayed flat for the rest of the check, with a total growth of 34.1, 31.7 and 47.1 MiB.
- The app log, `docker logs live_transcription` and `lt.log`, contains `Timeout while sending`, `Error in Transcriber`, `Traceback` or `Cannot continue further`. The workflow prints the matching lines.
- After the participants left, `occ talk:active-calls` still reports a call after 60 s, or the HPB stats (`/api/v1/stats`) still show a room or a session after 120 s. The app joins the HPB as an internal client without a Nextcloud session, so only the HPB stats show that the app left. The app leaves when the last user leaves, or 60 s after its last transcript receiver left, and the HPB keeps the session of a connection that closed without a `bye` for 30 s.

These limits are a first setting from local runs on a 4-core host. No CI runner has run the job yet; tighten them after the first runs show what the runner achieves.

The job runs nightly, on pushes to `master` and `stable*`, on demand (`workflow_dispatch`), and on pull requests that change `ex_app/`, `tests/integration/stress_*`, `Dockerfile`, `requirements.txt`, `supervisord.conf` or the workflow file. It has a timeout of 40 minutes.

To run it locally, set up Postgres, Nextcloud with Talk and AppAPI, the HPB, coturn and the app as the workflow does, with `NC_URL=http://10.201.0.1:8080`. Create the namespaces first, because the services use the address of the bridge. The namespaces need root, and `stress_netns.sh` also inserts `iptables` rules that accept traffic from the bridge in `INPUT` and `FORWARD`, which `down` removes again. Nextcloud uses port 8080, the signaling server port 8081 and coturn port 3478, and they must be free on the host.

```bash
SEED=local-1
python3 tests/integration/stress_call.py --url http://10.201.0.1:8080 --token unused --seed "$SEED" \
  --speakers 2 --transient 3 --phrase 3 --listeners 100 --write-plan network-plan.txt
sudo tests/integration/stress_netns.sh up 108 network-plan.txt
# Postgres, coturn, the HPB, Nextcloud with the STUN and TURN server, the users, the conversation
# and the app as in the workflow
mkdir -p call/stress
sudo -E "$(command -v python3)" tests/integration/stress_call.py --url http://10.201.0.1:8080 --token "$TOKEN" \
  --speakers 2 --transient 3 --phrase 3 --listeners 100 --password-prefix '' --minutes 10 --seed "$SEED" \
  --turn 60 --overlap 5 --pause 10 --language-switches 3 --start-delay 20 --drop-probability 0.15 \
  --uid "$(id -u)" --gid "$(id -g)" --out call/stress > call/stress.log 2>&1 &
# once stress.log shows READY: the warm-up, then the memory check until the schedule ends
sleep 160; tests/integration/check_memory.sh live_transcription 450 70
wait
python3 tests/integration/stress_check.py call/stress
sudo tests/integration/stress_netns.sh down
```

`sudo` replaces `PATH`, thus the command passes the path of the `python3` that has the test dependencies (`aiortc av numpy requests websockets`).
