import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../format.dart';
import '../models.dart';
import '../state.dart';
import 'events.dart';
import 'widgets.dart';

final _traceProvider = FutureProvider.autoDispose.family<List<RunEvent>, String>(
  (ref, runId) => ref.watch(apiProvider).trace(runId),
);

/// What happened in a past run: the question, the steps, and the answer.
class RunDetailScreen extends ConsumerWidget {
  const RunDetailScreen({super.key, required this.runId, this.summary});
  final String runId;
  final RunSummary? summary;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final t = Theme.of(context).textTheme;
    final trace = ref.watch(_traceProvider(runId));
    return Scaffold(
      appBar: AppBar(title: Text(summary?.teamName.isNotEmpty == true ? summary!.teamName : 'Run')),
      body: trace.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (e, _) => Center(
          child: Padding(
            padding: const EdgeInsets.all(32),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(e.toString(), textAlign: TextAlign.center),
                const SizedBox(height: 12),
                FilledButton(
                  onPressed: () => ref.invalidate(_traceProvider(runId)),
                  child: const Text('Try again'),
                ),
              ],
            ),
          ),
        ),
        data: (events) {
          final shown = events.where((e) => !e.quiet && e.kind != 'final').toList();
          final answer = events.where((e) => e.kind == 'final').map((e) => e.text).join('\n');
          return ListView(
            padding: const EdgeInsets.all(16),
            children: [
              if (summary != null) ...[
                Row(
                  children: [
                    Expanded(child: Text(summary!.message, style: t.titleMedium)),
                    const SizedBox(width: 8),
                    StatusChip(summary!.status),
                  ],
                ),
                const SizedBox(height: 4),
                Text(ago(summary!.when), style: t.bodySmall),
                const SizedBox(height: 12),
              ],
              if (answer.isNotEmpty) AnswerCard(text: answer),
              if (shown.isNotEmpty) ...[
                const SizedBox(height: 16),
                Text('Steps', style: t.titleSmall),
                for (final e in shown) EventTile(event: e),
              ],
              if (shown.isEmpty && answer.isEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 48),
                  child: Text('This run has no recorded steps.', textAlign: TextAlign.center, style: t.bodyMedium),
                ),
            ],
          );
        },
      ),
    );
  }
}
