import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../format.dart';
import '../models.dart';
import '../state.dart';
import 'widgets.dart';

class RunsScreen extends ConsumerWidget {
  const RunsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return AsyncList<RunSummary>(
      value: ref.watch(runsProvider),
      onRefresh: () async {
        ref.invalidate(runsProvider);
        await ref.read(runsProvider.future);
      },
      emptyTitle: 'No runs yet',
      emptyHint: 'Ask a team to do something and it will show up here.',
      itemBuilder: (context, run) {
        final t = Theme.of(context).textTheme;
        return Card(
          child: InkWell(
            borderRadius: BorderRadius.circular(10),
            onTap: () => context.push('/run/${run.id}', extra: run),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(child: Text(run.teamName.isEmpty ? 'Team' : run.teamName, style: t.titleSmall)),
                      StatusChip(run.status),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Text(run.message, maxLines: 2, overflow: TextOverflow.ellipsis, style: t.bodyMedium),
                  const SizedBox(height: 6),
                  Text(ago(run.when), style: t.bodySmall),
                ],
              ),
            ),
          ),
        );
      },
    );
  }
}
