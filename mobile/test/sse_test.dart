import 'package:agentforge_mobile/sse.dart';
import 'package:flutter_test/flutter_test.dart';

Stream<String> chunks(List<String> parts) => Stream.fromIterable(parts);

void main() {
  test('reads events split across chunks', () async {
    final out = await sseEvents(chunks([
      'data: {"kind":"run_started","run_id":"r1"}\n',
      '\ndata: {"kind":"final","text":"Hi"}\n\n',
    ])).toList();
    expect(out.map((e) => e['kind']), ['run_started', 'final']);
    expect(out[1]['text'], 'Hi');
  });

  test('skips comments, junk and non-objects', () async {
    final out = await sseEvents(chunks([
      ': keep-alive\n\n',
      'data: not json\n\n',
      'data: [1,2]\n\n',
      'data: {"kind":"ok"}\n\n',
    ])).toList();
    expect(out, [
      {'kind': 'ok'}
    ]);
  });

  test('handles CRLF line endings and a last event with no blank line', () async {
    final out = await sseEvents(chunks([
      'data: {"kind":"a"}\r\n\r\n',
      'data: {"kind":"b"}',
    ])).toList();
    expect(out.map((e) => e['kind']), ['a', 'b']);
  });

  test('keeps unicode text intact', () async {
    final out = await sseEvents(chunks(['data: {"text":"مرحبا"}\n\n'])).toList();
    expect(out.single['text'], 'مرحبا');
  });
}
