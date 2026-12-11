# Stage 1 audit: renaming and build base

## What was changed
- `gradle.properties`: `APP_PACKAGE=com.blackgram.messenger` (single source of the applicationId).
- `TMessagesProj_App/build.gradle`: removed the `.beta` suffix of the debug build (so the debug APK is also
  `com.blackgram.messenger`), APK file name `BlackGram.apk`.
- `BuildVars.java`: Play URL and beta check use the new package; `USE_CLOUD_STRINGS=false`,
  `CHECK_UPDATES=false` (the app must not pull language packs or updates from Telegram).
- All user-facing strings in `values*/strings.xml` (10 locales): Telegram -> BlackGram, including
  `AppName` / `AppNameBeta`. URLs, resource ids and protocol names are unchanged on purpose.
- A few hard-coded UI texts in `LoginActivity`, `ThemePreviewActivity`, `ChatAttachAlertDocumentLayout`.
- Icons: new white "B" on black for the default icon and the 5 alternative icons
  (`tools/blackgram/gen_icons.py` regenerates all of them, plus `icon_plane.xml` monochrome vector).
- `TMessagesProj_App/google-services.json`: placeholder for the BlackGram package (push disabled).
- Workflow `blackgram-build.yml`: builds `:TMessagesProj_App:assembleAfatDebug`, also on push to `rename-blackgram`.
- `README.md`, `NOTICE`: BlackGram description, GPL attribution kept.

## Namespace vs package
`applicationId` (= package on the device) is `com.blackgram.messenger`. Java packages (`org.telegram.*`) and
Gradle `namespace` values were deliberately NOT renamed: about 9000 files depend on them, the app never shows them
to users, and the two are independent in Android. Renaming Java packages is a separate, mechanical task for later.
Manifests use `${applicationId}` for providers and permissions, so they follow the new package automatically.

## Modules (which one to keep)
| Module | Verdict |
|---|---|
| `TMessagesProj` | core library, required |
| `TMessagesProj_App` | **main app**: Google services, no Huawei/Crashlytics extras, CI builds it |
| `TMessagesProj_AppStandalone` | `.web` release flavour, applies google-services too; undecided, not verified |
| `TMessagesProj_AppHuawei` | needs HMS/agconnect, not needed now |
| `TMessagesProj_AppHockeyApp` | Crashlytics beta channel of Telegram, not needed |
| `TMessagesProj_AppTests` | TL scheme tests (MTProto), obsolete once MTProto is removed |
Nothing was deleted. Other modules still carry Telegram's `google-services.json`; they will not build with the
new package until their json is replaced or they are removed from `settings.gradle` (do that after the first green build).

## Remaining Telegram dependencies (for stage 2+)
- `BuildVars`: `APP_ID`/`APP_HASH` (injected from secrets in CI), `SAFETYNET_KEY`, `GOOGLE_AUTH_CLIENT_ID`,
  `HUAWEI_*` still belong to Telegram.
- Network: `org.telegram.tgnet` (ConnectionsManager, TLRPC), native `tgnet` in `jni/`.
- `UserConfig`, `LoginActivity` (phone login through Telegram), contacts sync account type `org.telegram.messenger`.
- Strings: `*Url` resources point to telegram.org / t.me; WebView bridge names (`TelegramWebviewProxy`) are a bot
  protocol and stay until bots are re-implemented.
- Files are still stored in a `Telegram` folder (migration needed before renaming).
- Not built or tested yet: see the build status in the report.
