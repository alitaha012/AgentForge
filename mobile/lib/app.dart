import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'models.dart';
import 'screens/approvals.dart';
import 'screens/home.dart';
import 'screens/login.dart';
import 'screens/run.dart';
import 'screens/run_detail.dart';
import 'screens/runs.dart';
import 'screens/teams.dart';
import 'state.dart';
import 'theme.dart';

final routerProvider = Provider<GoRouter>((ref) {
  // Re-check the redirect whenever someone signs in or out.
  final refresh = ValueNotifier<int>(0);
  ref.listen<AuthState>(authProvider, (_, __) => refresh.value++);
  ref.onDispose(refresh.dispose);

  return GoRouter(
    initialLocation: '/teams',
    refreshListenable: refresh,
    redirect: (context, state) {
      final auth = ref.read(authProvider);
      final at = state.matchedLocation;
      if (!auth.ready) return at == '/splash' ? null : '/splash';
      if (!auth.signedIn) return at == '/login' ? null : '/login';
      if (at == '/login' || at == '/splash') return '/teams';
      return null;
    },
    routes: [
      GoRoute(
        path: '/splash',
        builder: (_, __) => const Scaffold(body: Center(child: CircularProgressIndicator())),
      ),
      GoRoute(path: '/login', builder: (_, __) => const LoginScreen()),
      StatefulShellRoute.indexedStack(
        builder: (_, __, shell) => HomeShell(shell: shell),
        branches: [
          StatefulShellBranch(routes: [
            GoRoute(path: '/teams', builder: (_, __) => const TeamsScreen()),
          ]),
          StatefulShellBranch(routes: [
            GoRoute(path: '/runs', builder: (_, __) => const RunsScreen()),
          ]),
          StatefulShellBranch(routes: [
            GoRoute(path: '/approvals', builder: (_, __) => const ApprovalsScreen()),
          ]),
        ],
      ),
      GoRoute(
        path: '/team/:id',
        builder: (_, state) {
          final team = state.extra is Team ? state.extra as Team : null;
          return RunScreen(teamId: state.pathParameters['id']!, team: team);
        },
      ),
      GoRoute(
        path: '/run/:id',
        builder: (_, state) => RunDetailScreen(
          runId: state.pathParameters['id']!,
          summary: state.extra is RunSummary ? state.extra as RunSummary : null,
        ),
      ),
    ],
  );
});

class AgentForgeApp extends ConsumerWidget {
  const AgentForgeApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return MaterialApp.router(
      title: 'AgentForge',
      theme: buildTheme(Brightness.light),
      darkTheme: buildTheme(Brightness.dark),
      routerConfig: ref.watch(routerProvider),
    );
  }
}
