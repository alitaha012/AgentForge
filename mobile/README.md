# AgentForge mobile

The phone app for AgentForge. It signs in to your own AgentForge server (the
same account as the web app) and lets you:

- see your teams and give one a task, watching each step as it happens
- answer approvals ("this agent wants to run - OK?") right in the run, or from
  the Approvals tab, which shows a badge when something is waiting
- read the history of past runs, and rate an answer

It needs no changes on the server. Use an https address when the server is on
the internet; a plain `http://` address on your own network also works.

## First run (once)

Install Flutter (https://docs.flutter.dev/get-started/install), then, from this folder:

    flutter create . --project-name agentforge_mobile --org com.agentforge --platforms=android,ios
    flutter pub get
    flutter test
    flutter run

`flutter create .` adds the android/ and ios/ folders around the code that is already here
and leaves lib/, test/ and pubspec.yaml alone.

Android blocks plain http by default. To use an http address on your network, add
`android:usesCleartextTraffic="true"` to the `<application>` tag in
`android/app/src/main/AndroidManifest.xml`. Prefer https for anything else.

## How it is built

- `lib/client.dart` talks to the server (sign-in cookie kept by hand, kept in secure storage)
- `lib/sse.dart` reads the live run stream
- `lib/state.dart` holds sign-in and the lists (Riverpod)
- `lib/app.dart` has the routes (go_router); `lib/screens/` has the screens
- the colours match the web app (see `DESIGN.md` in the project root)
