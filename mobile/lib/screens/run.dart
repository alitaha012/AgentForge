import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../client.dart';
import '../models.dart';
import '../state.dart';
import 'events.dart';
import 'widgets.dart';

/// Give a team a task and watch it work. Steps appear as they happen; a step
/// that needs a person's OK shows Approve and Reject right where it is.
class RunScreen extends ConsumerStatefulWidget {
  const RunScreen({super.key, required this.teamId, this.team});
  final String teamId;
  final Team? team;

  @override
  ConsumerState<RunScreen> createState() => _RunScreenState();
}

class _RunScreenState extends ConsumerState<RunScreen> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  final _events = <RunEvent>[];
  final _decided = <String, bool>{};
  CancelToken? _cancel;
  String? _runId;
  String _asked = '';
  String _answer = '';
  String? _error;
  int _rated = 0;
  bool _running = false;

  @override
  void dispose() {
    _cancel?.cancel();
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _toEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scroll.hasClients) {
        _scroll.animateTo(_scroll.position.maxScrollExtent,
            duration: const Duration(milliseconds: 200), curve: Curves.easeOut);
      }
    });
  }

  Future<void> _send() async {
    final text = _input.text.trim();
    if (text.isEmpty || _running) return;
    FocusScope.of(context).unfocus();
    _input.clear();
    final cancel = CancelToken();
    setState(() {
      _events.clear();
      _decided.clear();
      _asked = text;
      _answer = '';
      _error = null;
      _runId = null;
      _rated = 0;
      _running = true;
      _cancel = cancel;
    });
    try {
      await for (final ev in ref.read(apiProvider).runTeam(widget.teamId, text, cancel)) {
        if (!mounted) return;
        setState(() {
          if (ev.kind == 'run_started') _runId = ev.runId;
          if (ev.kind == 'final') _answer = ev.text;
          if (ev.kind == 'approval_decided' && ev.approvalId.isNotEmpty) {
            _decided[ev.approvalId] = true;
          }
          if (!ev.quiet && ev.kind != 'final') _events.add(ev);
        });
        _toEnd();
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) {
        setState(() => _running = false);
        ref.invalidate(runsProvider);
        ref.invalidate(approvalsProvider);
      }
    }
  }

  Future<void> _stop() async {
    final id = _runId;
    try {
      if (id != null) await ref.read(apiProvider).cancel(id);
    } catch (_) {
      // The stream is closed below either way.
    }
    _cancel?.cancel();
  }

  Future<void> _decide(RunEvent ev, bool approve) async {
    try {
      await ref.read(apiProvider).decide(ev.approvalId, approve);
      if (mounted) setState(() => _decided[ev.approvalId] = approve);
    } catch (e) {
      if (mounted) showError(context, e);
    }
  }

  Future<void> _rate(int rating) async {
    final id = _runId;
    if (id == null) return;
    setState(() => _rated = rating);
    try {
      await ref.read(apiProvider).rate(id, rating);
    } catch (e) {
      if (mounted) {
        setState(() => _rated = 0);
        showError(context, e);
      }
    }
  }

  Widget _approvalButtons(RunEvent ev) {
    if (_decided.containsKey(ev.approvalId)) {
      return Text(_decided[ev.approvalId] == true ? 'Answered' : 'Rejected',
          style: Theme.of(context).textTheme.labelMedium);
    }
    return Row(
      children: [
        Expanded(child: OutlinedButton(onPressed: () => _decide(ev, false), child: const Text('Reject'))),
        const SizedBox(width: 10),
        Expanded(child: FilledButton(onPressed: () => _decide(ev, true), child: const Text('Approve'))),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final team = widget.team;
    final canRun = team?.canRun ?? true;
    final t = Theme.of(context).textTheme;
    return Scaffold(
      appBar: AppBar(title: Text(team?.name ?? 'Team')),
      body: Column(
        children: [
          Expanded(
            child: ListView(
              controller: _scroll,
              padding: const EdgeInsets.all(16),
              children: [
                if (_asked.isEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 48),
                    child: Text(
                      canRun
                          ? 'Tell the team what you need. You will see each step as it happens.'
                          : 'You can read this team\'s runs, but only owners and operators can start one.',
                      textAlign: TextAlign.center,
                      style: t.bodyMedium,
                    ),
                  )
                else
                  Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: Text(_asked, style: t.titleMedium),
                  ),
                for (final ev in _events)
                  EventTile(
                    event: ev,
                    trailing: ev.kind == 'approval_requested' && ev.approvalId.isNotEmpty
                        ? _approvalButtons(ev)
                        : null,
                  ),
                if (_running && _answer.isEmpty)
                  const Padding(
                    padding: EdgeInsets.symmetric(vertical: 12),
                    child: Center(child: CircularProgressIndicator()),
                  ),
                if (_error != null)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 8),
                    child: Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
                  ),
                if (_answer.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: AnswerCard(
                      text: _answer,
                      footer: _runId == null || _running
                          ? null
                          : Row(
                              children: [
                                IconButton(
                                  tooltip: 'Good answer',
                                  onPressed: _rated == 0 ? () => _rate(1) : null,
                                  icon: Icon(_rated == 1 ? Icons.thumb_up : Icons.thumb_up_outlined),
                                ),
                                IconButton(
                                  tooltip: 'Not good',
                                  onPressed: _rated == 0 ? () => _rate(-1) : null,
                                  icon: Icon(_rated == -1 ? Icons.thumb_down : Icons.thumb_down_outlined),
                                ),
                              ],
                            ),
                    ),
                  ),
              ],
            ),
          ),
          if (canRun)
            SafeArea(
              top: false,
              child: Padding(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                child: Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _input,
                        enabled: !_running,
                        minLines: 1,
                        maxLines: 4,
                        textInputAction: TextInputAction.send,
                        onSubmitted: (_) => _send(),
                        decoration: const InputDecoration(hintText: 'What should the team do?'),
                      ),
                    ),
                    const SizedBox(width: 8),
                    _running
                        ? IconButton.filledTonal(
                            tooltip: 'Stop',
                            onPressed: _stop,
                            icon: const Icon(Icons.stop),
                          )
                        : IconButton.filled(
                            tooltip: 'Send',
                            onPressed: _send,
                            icon: const Icon(Icons.arrow_upward),
                          ),
                  ],
                ),
              ),
            ),
        ],
      ),
    );
  }
}
