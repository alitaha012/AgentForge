import 'package:agentforge_mobile/client.dart';
import 'package:agentforge_mobile/format.dart';
import 'package:agentforge_mobile/models.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('normalizeServer', () {
    test('local addresses default to http', () {
      expect(normalizeServer('192.168.1.5:8000'), 'http://192.168.1.5:8000');
      expect(normalizeServer('localhost:8000/'), 'http://localhost:8000');
    });
    test('other names default to https', () {
      expect(normalizeServer('agentforge.example.com'), 'https://agentforge.example.com');
    });
    test('an explicit scheme is kept and trailing slashes dropped', () {
      expect(normalizeServer(' http://x.example.com// '), 'http://x.example.com');
      expect(normalizeServer(''), '');
    });
  });

  group('models', () {
    test('a team shared as viewer cannot run', () {
      final t = Team.fromJson({'id': 'a', 'name': 'N', 'active': 1, 'role': 'viewer', 'owner': 'sam'});
      expect([t.canRun, t.active, t.owner], [false, true, 'sam']);
      expect(Team.fromJson({'id': 'b', 'name': 'M', 'active': 0}).active, false);
    });
    test('a live event and a saved trace row read the same', () {
      final live = RunEvent.fromJson({'kind': 'delegate', 'agent': 'sup', 'to': 'writer', 'text': 'draft it'});
      final saved = RunEvent.fromTrace({'kind': 'agent_result', 'agent': 'writer', 'detail': 'done'});
      expect([live.who, live.label], ['sup → writer', 'handed to']);
      expect([saved.text, saved.label], ['done', 'answered']);
    });
    test('bookkeeping events are quiet', () {
      expect(RunEvent(kind: 'run_started').quiet, true);
      expect(RunEvent(kind: 'final').quiet, false);
    });
    test('a run with no status and no finish time is running', () {
      final r = RunSummary.fromJson({'id': 'r', 'created': 1.0, 'finished': 0});
      expect(r.running, true);
    });
  });

  test('ago', () {
    final now = DateTime(2026, 11, 27, 12);
    expect(ago(now.subtract(const Duration(seconds: 5)), now: now), 'just now');
    expect(ago(now.subtract(const Duration(minutes: 5)), now: now), '5 min ago');
    expect(ago(now.subtract(const Duration(hours: 3)), now: now), '3 h ago');
    expect(ago(DateTime(2026, 10, 1), now: now), 'Oct 1');
  });
}
