# BlackGram for Android

BlackGram is an Android messenger by **BlackGram**. It is built on the open-source
[Telegram for Android](https://github.com/DrKLO/Telegram) code, licensed under
**GNU GPL v2 or later** (see `LICENSE`). BlackGram is an unofficial, independent
app and is not affiliated with Telegram.

> Status: stage 1 (renaming and a stable build). The app still contains the original
> Telegram network layer (MTProto); it is being replaced step by step with the
> BlackGram server. See `docs/STAGE1_AUDIT.md` for the audit and the plan.

## Build

Needs JDK 17, Android SDK 36, NDK 27.2.12479018, CMake 3.22.1.
Main module: `:TMessagesProj_App`. Debug APK:

    ./gradlew :TMessagesProj_App:assembleAfatDebug

CI: `.github/workflows/blackgram-build.yml` (manual run, or push to `rename-blackgram`).
Repository secrets `API_ID` and `API_HASH` are required for now (see the audit).

## Licence and attribution

All upstream copyright and licence notices stay in the source files. Modified
versions must remain under GPL and their source must be published.
Original work: Copyright Nikolai Kudashov and Telegram contributors.
