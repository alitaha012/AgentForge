import 'dart:async';
import 'dart:convert';

import 'package:dio/dio.dart';

import 'models.dart';
import 'sse.dart';

const sessionCookie = 'agentforge_session';

/// An error with a message that is fine to show to a person.
class ApiException implements Exception {
  ApiException(this.message, {this.status});
  final String message;
  final int? status;
  @override
  String toString() => message;
}

/// "192.168.1.5:8000" -> "http://192.168.1.5:8000"; "myteam.example.com" ->
/// "https://myteam.example.com". Local addresses default to http, anything
/// else to https.
String normalizeServer(String raw) {
  var s = raw.trim();
  if (s.isEmpty) return '';
  if (!s.contains('://')) {
    final local = RegExp(r'^(localhost|\d{1,3}(\.\d{1,3}){3})(:\d+)?(/|$)');
    s = '${local.hasMatch(s) ? 'http' : 'https'}://$s';
  }
  while (s.endsWith('/')) {
    s = s.substring(0, s.length - 1);
  }
  return s;
}

/// Talks to an AgentForge server. Sign-in is the same cookie the web app
/// uses; it is kept by hand so it can be stored safely and sent on every call.
class ApiClient {
  ApiClient({this.onUnauthorized});

  /// Called when the server says the saved sign-in is no longer valid.
  final void Function()? onUnauthorized;

  String server = '';
  String? cookie;

  final Dio _dio = Dio(BaseOptions(
    connectTimeout: const Duration(seconds: 15),
    receiveTimeout: const Duration(seconds: 60),
    validateStatus: (_) => true,
  ));

  Map<String, String> get _headers =>
      {if (cookie != null) 'Cookie': '$sessionCookie=$cookie'};

  String _reach(DioException e) {
    if (e.type == DioExceptionType.cancel) return 'Cancelled.';
    return 'Could not reach the server. Check the address and your connection.';
  }

  ApiException _failure(int? status, dynamic data) {
    var message = 'Something went wrong ($status).';
    if (data is Map && data['detail'] is String) {
      message = data['detail'] as String;
    } else if (data is Map && data['detail'] is List) {
      message = 'Please check what you entered.';
    }
    if (status == 401 && cookie != null) {
      cookie = null;
      onUnauthorized?.call();
    }
    return ApiException(message, status: status);
  }

  Future<Map<String, dynamic>> _call(String method, String path,
      {Map<String, dynamic>? body}) async {
    if (server.isEmpty) throw ApiException('Enter the server address first.');
    final Response<dynamic> r;
    try {
      r = await _dio.request<dynamic>('$server$path',
          data: body, options: Options(method: method, headers: _headers));
    } on DioException catch (e) {
      throw ApiException(_reach(e));
    }
    final status = r.statusCode ?? 0;
    if (status < 200 || status >= 300) throw _failure(status, r.data);
    return r.data is Map<String, dynamic>
        ? r.data as Map<String, dynamic>
        : <String, dynamic>{};
  }

  /// Sign in; keeps the session cookie. Returns the username.
  Future<String> login(String username, String password) async {
    if (server.isEmpty) throw ApiException('Enter the server address first.');
    final Response<dynamic> r;
    try {
      r = await _dio.post<dynamic>('$server/api/auth/login',
          data: {'username': username.trim(), 'password': password});
    } on DioException catch (e) {
      throw ApiException(_reach(e));
    }
    final status = r.statusCode ?? 0;
    if (status != 200) throw _failure(status, r.data);
    final found = r.headers['set-cookie'] ?? const <String>[];
    for (final c in found) {
      if (c.startsWith('$sessionCookie=')) {
        cookie = c.substring(sessionCookie.length + 1).split(';').first;
      }
    }
    if (cookie == null || cookie!.isEmpty) {
      throw ApiException('The server did not start a session. Is this an AgentForge server?');
    }
    final data = r.data;
    return data is Map && data['username'] is String
        ? data['username'] as String
        : username.trim();
  }

  Future<void> logout() async {
    try {
      await _call('POST', '/api/auth/logout');
    } on ApiException {
      // Signing out locally is enough if the server cannot be reached.
    }
  }

  /// Is the saved sign-in still good? Returns the username or null.
  Future<String?> me() async {
    try {
      final d = await _call('GET', '/api/auth/me');
      return d['username'] as String?;
    } on ApiException {
      return null;
    }
  }

  Future<List<Team>> teams() async {
    final d = await _call('GET', '/api/teams');
    return [for (final t in (d['teams'] as List? ?? const [])) Team.fromJson(t as Map<String, dynamic>)];
  }

  Future<List<RunSummary>> runs() async {
    final d = await _call('GET', '/api/runs');
    return [for (final r in (d['runs'] as List? ?? const [])) RunSummary.fromJson(r as Map<String, dynamic>)];
  }

  Future<List<RunEvent>> trace(String runId) async {
    final d = await _call('GET', '/api/runs/$runId/trace');
    return [for (final e in (d['trace'] as List? ?? const [])) RunEvent.fromTrace(e as Map<String, dynamic>)];
  }

  Future<List<Approval>> pendingApprovals() async {
    final d = await _call('GET', '/api/approvals/pending');
    return [for (final a in (d['approvals'] as List? ?? const [])) Approval.fromJson(a as Map<String, dynamic>)];
  }

  Future<void> decide(String approvalId, bool approve) async {
    await _call('POST', '/api/approvals/$approvalId/decide', body: {'approve': approve});
  }

  Future<void> cancel(String runId) async {
    await _call('POST', '/api/runs/$runId/cancel');
  }

  Future<void> rate(String runId, int rating, {String comment = ''}) async {
    await _call('POST', '/api/runs/$runId/feedback',
        body: {'rating': rating, 'comment': comment});
  }

  /// Start a run and stream what the team does, one event at a time.
  Stream<RunEvent> runTeam(String teamId, String message, CancelToken cancel) async* {
    if (server.isEmpty) throw ApiException('Enter the server address first.');
    final Response<ResponseBody> r;
    try {
      r = await _dio.post<ResponseBody>('$server/api/teams/$teamId/run',
          data: {'message': message},
          cancelToken: cancel,
          options: Options(
            responseType: ResponseType.stream,
            receiveTimeout: Duration.zero,
            headers: {..._headers, 'Accept': 'text/event-stream'},
          ));
    } on DioException catch (e) {
      throw ApiException(_reach(e));
    }
    final status = r.statusCode ?? 0;
    if (status != 200) {
      final bytes = <int>[];
      await for (final b in r.data!.stream) {
        bytes.addAll(b);
      }
      dynamic body;
      try {
        body = jsonDecode(utf8.decode(bytes, allowMalformed: true));
      } on FormatException {
        body = null;
      }
      throw _failure(status, body);
    }
    final text = r.data!.stream.cast<List<int>>().transform(utf8.decoder);
    try {
      await for (final obj in sseEvents(text)) {
        yield RunEvent.fromJson(obj);
      }
    } on DioException catch (e) {
      if (e.type != DioExceptionType.cancel) throw ApiException(_reach(e));
    }
  }
}
