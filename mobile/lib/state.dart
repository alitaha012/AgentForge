import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'client.dart';
import 'models.dart';

/// Who is signed in, and to which server.
class AuthState {
  const AuthState({this.ready = false, this.username, this.server = ''});

  /// False until the saved sign-in has been checked at start-up.
  final bool ready;
  final String? username;
  final String server;

  bool get signedIn => username != null;
}

const _storage = FlutterSecureStorage();
const _serverKey = 'server';
const _cookieKey = 'cookie';

final apiProvider = Provider<ApiClient>(
  (ref) => ApiClient(onUnauthorized: () => ref.read(authProvider.notifier).expired()),
);

class AuthController extends Notifier<AuthState> {
  @override
  AuthState build() {
    Future.microtask(restore);
    return const AuthState();
  }

  ApiClient get _api => ref.read(apiProvider);

  /// Pick up the saved server and sign-in, and check it still works.
  Future<void> restore() async {
    String? server;
    String? cookie;
    try {
      server = await _storage.read(key: _serverKey);
      cookie = await _storage.read(key: _cookieKey);
    } catch (_) {
      // Storage can fail on a fresh install; start signed out.
    }
    _api.server = server ?? '';
    _api.cookie = cookie;
    String? name;
    if (cookie != null && cookie.isNotEmpty && (server ?? '').isNotEmpty) {
      name = await _api.me();
    }
    if (name == null) {
      _api.cookie = null;
      await _storage.delete(key: _cookieKey);
    }
    state = AuthState(ready: true, username: name, server: server ?? '');
  }

  /// Throws [ApiException] with a message fit to show.
  Future<void> signIn(String server, String username, String password) async {
    _api.server = normalizeServer(server);
    final name = await _api.login(username, password);
    await _storage.write(key: _serverKey, value: _api.server);
    await _storage.write(key: _cookieKey, value: _api.cookie);
    state = AuthState(ready: true, username: name, server: _api.server);
  }

  Future<void> signOut() async {
    await _api.logout();
    await expired();
  }

  /// The server no longer accepts the saved sign-in.
  Future<void> expired() async {
    _api.cookie = null;
    await _storage.delete(key: _cookieKey);
    state = AuthState(ready: true, server: state.server);
  }
}

final authProvider = NotifierProvider<AuthController, AuthState>(AuthController.new);

// Lists reload on their own when a different person signs in.
final teamsProvider = FutureProvider.autoDispose<List<Team>>((ref) {
  ref.watch(authProvider.select((a) => a.username));
  return ref.watch(apiProvider).teams();
});

final runsProvider = FutureProvider.autoDispose<List<RunSummary>>((ref) {
  ref.watch(authProvider.select((a) => a.username));
  return ref.watch(apiProvider).runs();
});

final approvalsProvider = FutureProvider.autoDispose<List<Approval>>((ref) {
  ref.watch(authProvider.select((a) => a.username));
  return ref.watch(apiProvider).pendingApprovals();
});
