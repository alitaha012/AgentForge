import 'package:flutter/material.dart';

import '../models.dart';
import '../theme.dart';

/// One step of a run: what kind of step, who did it, and what it said.
class EventTile extends StatelessWidget {
  const EventTile({super.key, required this.event, this.trailing});
  final RunEvent event;
  final Widget? trailing;

  Color _color(BuildContext context) {
    switch (event.kind) {
      case 'error':
      case 'blocked':
      case 'limit':
        return Tokens.fault;
      case 'approval_requested':
        return Tokens.pending;
      case 'agent_result':
      case 'final':
        return Tokens.running;
      default:
        return Theme.of(context).colorScheme.onSurface.withValues(alpha: 0.55);
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final who = event.who;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            who.isEmpty ? event.label : '${event.label} · $who',
            style: t.labelMedium?.copyWith(color: _color(context), fontWeight: FontWeight.w600),
          ),
          if (event.text.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Text(event.text, maxLines: 6, overflow: TextOverflow.ellipsis, style: t.bodyMedium),
            ),
          if (trailing != null) Padding(padding: const EdgeInsets.only(top: 8), child: trailing),
        ],
      ),
    );
  }
}

/// The team's final answer, in a card that is easy to read and copy.
class AnswerCard extends StatelessWidget {
  const AnswerCard({super.key, required this.text, this.footer});
  final String text;
  final Widget? footer;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Answer', style: t.labelMedium?.copyWith(color: Tokens.running, fontWeight: FontWeight.w600)),
            const SizedBox(height: 6),
            SelectableText(text, style: t.bodyLarge),
            if (footer != null) ...[const SizedBox(height: 12), footer!],
          ],
        ),
      ),
    );
  }
}
