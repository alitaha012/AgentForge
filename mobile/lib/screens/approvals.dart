import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../models.dart';
import '../state.dart';
import 'widgets.dart';

class ApprovalsScreen extends ConsumerWidget {
  const ApprovalsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return AsyncList<Approval>(
      value: ref.watch(approvalsProvider),
      onRefresh: () async {
        ref.invalidate(approvalsProvider);
        await ref.read(approvalsProvider.future);
      },
      emptyTitle: 'Nothing is waiting for you',
      emptyHint: 'When a team needs your OK before it acts, it will appear here.',
      itemBuilder: (context, a) => ApprovalCard(approval: a),
    );
  }
}

/// One request with Approve and Reject. Tells the server, then refreshes.
class ApprovalCard extends ConsumerStatefulWidget {
  const ApprovalCard({super.key, required this.approval});
  final Approval approval;

  @override
  ConsumerState<ApprovalCard> createState() => _ApprovalCardState();
}

class _ApprovalCardState extends ConsumerState<ApprovalCard> {
  bool _busy = false;

  Future<void> _decide(bool approve) async {
    setState(() => _busy = true);
    try {
      await ref.read(apiProvider).decide(widget.approval.id, approve);
      ref.invalidate(approvalsProvider);
    } catch (e) {
      if (mounted) showError(context, e);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('${widget.approval.agent} wants to run', style: t.titleSmall),
            const SizedBox(height: 6),
            Text(widget.approval.instruction, maxLines: 8, overflow: TextOverflow.ellipsis),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: _busy ? null : () => _decide(false),
                    child: const Text('Reject'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: FilledButton(
                    onPressed: _busy ? null : () => _decide(true),
                    child: const Text('Approve'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
