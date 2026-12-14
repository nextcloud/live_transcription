<!--
  - SPDX-FileCopyrightText: 2026 Nextcloud GmbH and Nextcloud contributors
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
# Speech recordings of the stress test

The speakers of the stress test (`stress_call.py`) play these recordings. They are
reused under the licenses below, which `REUSE.toml` at the root of the repository
also declares for each file. `clips.json` lists for each file the language, the
source, the pinned download URL, the checksum of the source file, the checksum of
the file here and the reference transcript.

Every file was converted with `ffmpeg` to Opus, mono, 16 kHz, 32 kbit/s
(`-ac 1 -ar 16000 -c:a libopus -b:a 32k -application voip`). Apart from that
conversion, the excerpt of the LibriVox recording and the trimmed silence of the
LinguaLibre recordings, the recordings are unchanged.

## FLEURS (CC BY 4.0)

`fleurs-<language>-<id>.opus` are single utterances of FLEURS, a dataset of read
Wikipedia sentences in 102 languages by Google:

- Alexis Conneau, Min Ma, Simran Khanuja, Yu Zhang, Vera Axelrod, Siddharth Dalmia,
  Jason Riesa, Clara Rivera and Ankur Bapna. "FLEURS: Few-shot Learning Evaluation
  of Universal Representations of Speech". 2022 IEEE Spoken Language Technology
  Workshop (SLT), 2023. https://arxiv.org/abs/2205.12446
- Dataset: https://huggingface.co/datasets/google/fleurs, revision
  `70bb2e84b976b7e960aa89f1c648e09c59f894dd`
- License: Creative Commons Attribution 4.0 International,
  https://creativecommons.org/licenses/by/4.0/

| File | Language | FLEURS split and id |
|---|---|---|
| `fleurs-en-1544.opus` | English | en_us, dev, 1544 |
| `fleurs-en-1646.opus` | English | en_us, dev, 1646 |
| `fleurs-en-1533.opus` | English | en_us, dev, 1533 |
| `fleurs-en-1566.opus` | English | en_us, dev, 1566 |
| `fleurs-en-1616.opus` | English | en_us, dev, 1616 |
| `fleurs-en-1540.opus` | English | en_us, dev, 1540 |
| `fleurs-de-1551.opus` | German | de_de, dev, 1551 |
| `fleurs-de-1585.opus` | German | de_de, dev, 1585 |
| `fleurs-de-1644.opus` | German | de_de, dev, 1644 |
| `fleurs-de-1552.opus` | German | de_de, dev, 1552 |
| `fleurs-de-1516.opus` | German | de_de, dev, 1516 |
| `fleurs-de-1658.opus` | German | de_de, dev, 1658 |
| `fleurs-de-1649.opus` | German | de_de, dev, 1649 |
| `fleurs-es-1565.opus` | Spanish | es_419, dev, 1565 |
| `fleurs-es-1635.opus` | Spanish | es_419, dev, 1635 |
| `fleurs-es-1567.opus` | Spanish | es_419, dev, 1567 |
| `fleurs-es-1570.opus` | Spanish | es_419, dev, 1570 |
| `fleurs-es-1654.opus` | Spanish | es_419, dev, 1654 |
| `fleurs-es-1593.opus` | Spanish | es_419, dev, 1593 |
| `fleurs-fr-1646.opus` | French | fr_fr, dev, 1646 |
| `fleurs-fr-1520.opus` | French | fr_fr, dev, 1520 |
| `fleurs-fr-1599.opus` | French | fr_fr, dev, 1599 |
| `fleurs-fr-1558.opus` | French | fr_fr, dev, 1558 |
| `fleurs-fr-1541.opus` | French | fr_fr, dev, 1541 |
| `fleurs-fr-1639.opus` | French | fr_fr, dev, 1639 |
| `fleurs-fr-1526.opus` | French | fr_fr, dev, 1526 |
| `fleurs-it-1548.opus` | Italian | it_it, dev, 1548 |
| `fleurs-it-1523.opus` | Italian | it_it, dev, 1523 |
| `fleurs-it-1585.opus` | Italian | it_it, dev, 1585 |
| `fleurs-it-1638.opus` | Italian | it_it, dev, 1638 |
| `fleurs-it-1561.opus` | Italian | it_it, dev, 1561 |
| `fleurs-it-1636.opus` | Italian | it_it, dev, 1636 |
| `fleurs-ru-1592.opus` | Russian | ru_ru, dev, 1592 |
| `fleurs-ru-1573.opus` | Russian | ru_ru, dev, 1573 |
| `fleurs-ru-1514.opus` | Russian | ru_ru, dev, 1514 |
| `fleurs-ru-1535.opus` | Russian | ru_ru, dev, 1535 |
| `fleurs-ru-1600.opus` | Russian | ru_ru, dev, 1600 |
| `fleurs-ru-1565.opus` | Russian | ru_ru, dev, 1565 |
| `fleurs-uk-1650.opus` | Ukrainian | uk_ua, dev, 1650 |
| `fleurs-uk-1510.opus` | Ukrainian | uk_ua, dev, 1510 |
| `fleurs-uk-1569.opus` | Ukrainian | uk_ua, dev, 1569 |
| `fleurs-uk-1629.opus` | Ukrainian | uk_ua, dev, 1629 |
| `fleurs-uk-1633.opus` | Ukrainian | uk_ua, dev, 1633 |
| `fleurs-uk-1588.opus` | Ukrainian | uk_ua, dev, 1588 |
| `fleurs-hi-1559.opus` | Hindi | hi_in, dev, 1559 |
| `fleurs-hi-1648.opus` | Hindi | hi_in, dev, 1648 |
| `fleurs-hi-1784.opus` | Hindi | hi_in, test, 1784 |
| `fleurs-hi-1603.opus` | Hindi | hi_in, dev, 1603 |
| `fleurs-hi-1510.opus` | Hindi | hi_in, dev, 1510 |
| `fleurs-hi-1651.opus` | Hindi | hi_in, dev, 1651 |

## LibriVox (public domain)

`librivox-hi-himalay-ka-pathik.opus` is the part from 18 s to 80 s of the LibriVox
recording of "हिमालय का पथिक" (Himalay ka Pathik), a short story by Jaishankar
Prasad (1889–1937), read by Sonali Ekka, track 10 of "Multilingual Short Works
Collection 042 - Poetry & Prose". The part starts after the LibriVox introduction.

- Recording: https://librivox.org/multilingual-short-works-collection-042/,
  file https://archive.org/download/msw042_2609_librivox/msw042_10_himalaykapathik_prasad_sie_64kb.mp3
- License: LibriVox recordings are in the public domain, marked with the Creative
  Commons Public Domain Mark 1.0, https://creativecommons.org/publicdomain/mark/1.0/
- Text of the reference transcript: Hindi Wikisource, आकाश-दीप/हिमालय का पथिक,
  revision 391060, in the public domain

## LinguaLibre (CC0 1.0 and CC BY-SA 4.0)

`ll-en-*.opus` are LinguaLibre recordings of English words and short phrases on
Wikimedia Commons, each one person saying the word or phrase on its own. The
transient and phrase speakers of the stress test play them. Each source WAV was
checked against the sha1 that the Commons API reports, which `clips.json` gives as
`sha1_of_source`, and trimmed to at most 0.3 s of silence before and after the
speech, without cutting into it. `use` in `clips.json` says which speakers play it.

The speakers are Back ache, Flame, not lame, Grendelkhan, LetsgoLeeLee, Nattes à
chat, Pvanp7, Sapaa, She animates, Vealhurl and Wodencafe, each also the recorder,
named in the file name and on the source page.

- CC0 1.0: https://creativecommons.org/publicdomain/zero/1.0/
- CC BY-SA 4.0: https://creativecommons.org/licenses/by-sa/4.0/. The opus files
  are adaptations of these recordings and are shared under the same license.

The model writes no word for an isolated "okay" after silence on a fresh stream, in
any of the 17 recordings tried. The 8 "okay" recordings here each came out as
"okay" when played 60 s after a "yes" by another speaker on the same stream, as the
transient speakers play them.

| File | Text | Use | License | Source |
|---|---|---|---|---|
| `ll-en-yes-back-ache.opus` | yes | yes | CC BY-SA 4.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Back_ache-yes.wav |
| `ll-en-yes-grendelkhan.opus` | yes | yes | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-yes.wav |
| `ll-en-yes-letsgoleelee.opus` | yes | yes | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-LetsgoLeeLee-yes.wav |
| `ll-en-yes-she-animates.opus` | yes | yes | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-She_animates-yes.wav |
| `ll-en-excuse-me-vealhurl.opus` | excuse me | phrase | CC BY-SA 4.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Vealhurl-excuse_me.wav |
| `ll-en-no-problem-vealhurl.opus` | no problem | phrase | CC BY-SA 4.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Vealhurl-no_problem.wav |
| `ll-en-thanks-a-lot-vealhurl.opus` | thanks a lot | phrase | CC BY-SA 4.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Vealhurl-thanks_a_lot.wav |
| `ll-en-what-time-is-it-sapaa.opus` | what time is it | phrase | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Sapaa-what_time_is_it.wav |
| `ll-en-i-beg-your-pardon-sapaa.opus` | I beg your pardon | phrase | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Sapaa-I_beg_your_pardon.wav |
| `ll-en-i-know-sapaa.opus` | I know | phrase | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Sapaa-I_know.wav |
| `ll-en-me-too-flame-not-lame.opus` | me too | phrase | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Flame,_not_lame-me_too.wav |
| `ll-en-let-s-go-flame-not-lame.opus` | let's go | phrase | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Flame,_not_lame-let's_go.wav |
| `ll-en-me-too-nattes-a-chat.opus` | me too | phrase | CC BY-SA 4.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Nattes_à_chat-me_too.wav |
| `ll-en-are-you-ok-sapaa.opus` | are you OK | phrase | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Sapaa-are_you_OK.wav |
| `ll-en-okay-pvanp7.opus` | okay | okay | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Pvanp7-okay.wav |
| `ll-en-okay-unstressed-pvanp7.opus` | okay | okay | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Pvanp7-okay_(unstressed).wav |
| `ll-en-okay-wodencafe.opus` | okay | okay | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Wodencafe-okay.wav |
| `ll-en-ok-wodencafe.opus` | ok | okay | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Wodencafe-ok.wav |
| `ll-en-ok-grendelkhan.opus` | ok | okay | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-ok.wav |
| `ll-en-okay-back-ache.opus` | okay | okay | CC BY-SA 4.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Back_ache-okay.wav |
| `ll-en-ok-back-ache.opus` | ok | okay | CC BY-SA 4.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Back_ache-ok.wav |
| `ll-en-okay-she-animates.opus` | okay | okay | CC0 1.0 | https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-She_animates-okay.wav |
