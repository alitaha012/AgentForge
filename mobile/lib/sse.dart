import 'dart:convert';

/// Turns the text of a server-sent-events stream into the JSON objects the
/// server sends. Each event is one or more `data:` lines ended by a blank
/// line. Comments (lines starting with ":") and anything that is not a JSON
/// object are skipped, so a keep-alive or a half-broken line never ends a run.
Stream<Map<String, dynamic>> sseEvents(Stream<String> chunks) async* {
  var buffer = '';
  await for (final chunk in chunks) {
    buffer += chunk.replaceAll('\r\n', '\n');
    while (true) {
      final end = buffer.indexOf('\n\n');
      if (end < 0) break;
      final block = buffer.substring(0, end);
      buffer = buffer.substring(end + 2);
      final event = parseSseBlock(block);
      if (event != null) yield event;
    }
  }
  final rest = parseSseBlock(buffer);
  if (rest != null) yield rest;
}

/// One event block -> its JSON object, or null if it has none.
Map<String, dynamic>? parseSseBlock(String block) {
  final data = <String>[];
  for (final line in block.split('\n')) {
    if (line.startsWith('data:')) {
      var v = line.substring(5);
      if (v.startsWith(' ')) v = v.substring(1);
      data.add(v);
    }
  }
  if (data.isEmpty) return null;
  try {
    final decoded = jsonDecode(data.join('\n'));
    return decoded is Map<String, dynamic> ? decoded : null;
  } on FormatException {
    return null;
  }
}
