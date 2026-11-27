String _s(dynamic v) => v == null ? '' : v.toString();

/// A team the signed-in person can see.
class Team {
  Team({required this.id, required this.name, required this.active,
      required this.role, required this.owner});

  factory Team.fromJson(Map<String, dynamic> j) => Team(
        id: _s(j['id']),
        name: _s(j['name']),
        active: j['active'] == null || j['active'] == 1 || j['active'] == true,
        role: _s(j['role']).isEmpty ? 'owner' : _s(j['role']),
        owner: _s(j['owner']),
      );

  final String id;
  final String name;
  final bool active;
  final String role;
  final String owner;

  /// Viewers can read a team's runs but not start one.
  bool get canRun => role == 'owner' || role == 'operator';
}

/// One line of the run history.
class RunSummary {
  RunSummary({required this.id, required this.teamId, required this.teamName,
      required this.message, required this.status, required this.created,
      required this.finished, required this.cost});

  factory RunSummary.fromJson(Map<String, dynamic> j) => RunSummary(
        id: _s(j['id']),
        teamId: _s(j['team_id']),
        teamName: _s(j['team_name']),
        message: _s(j['message']),
        status: _s(j['status']),
        created: (j['created'] as num?)?.toDouble() ?? 0,
        finished: (j['finished'] as num?)?.toDouble() ?? 0,
        cost: (j['estimated_cost_usd'] as num?)?.toDouble() ?? 0,
      );

  final String id;
  final String teamId;
  final String teamName;
  final String message;
  final String status;
  final double created;
  final double finished;
  final double cost;

  bool get running => finished == 0 && status.isEmpty;
  DateTime get when =>
      DateTime.fromMillisecondsSinceEpoch((created * 1000).round());
}

/// A step that is waiting for a person to say yes or no.
class Approval {
  Approval({required this.id, required this.runId, required this.agent,
      required this.instruction});

  factory Approval.fromJson(Map<String, dynamic> j) => Approval(
        id: _s(j['id']),
        runId: _s(j['run_id']),
        agent: _s(j['agent']),
        instruction: _s(j['instruction']),
      );

  final String id;
  final String runId;
  final String agent;
  final String instruction;
}

/// One thing that happened during a run (a step of the team's work).
class RunEvent {
  RunEvent({required this.kind, this.agent = '', this.text = '', this.to = '',
      this.approvalId = '', this.runId = ''});

  factory RunEvent.fromJson(Map<String, dynamic> j) => RunEvent(
        kind: _s(j['kind']),
        agent: _s(j['agent']),
        text: _s(j['text']),
        to: _s(j['to']),
        approvalId: _s(j['approval_id']),
        runId: _s(j['run_id']),
      );

  /// A saved trace row has `detail` where a live event has `text`.
  factory RunEvent.fromTrace(Map<String, dynamic> j) => RunEvent(
        kind: _s(j['kind']),
        agent: _s(j['agent']),
        text: _s(j['detail']),
      );

  final String kind;
  final String agent;
  final String text;
  final String to;
  final String approvalId;
  final String runId;

  static const _words = {
    'delegate': 'handed to',
    'thinking': 'thinking',
    'tool_call': 'used a tool',
    'tool_result': 'tool answered',
    'agent_result': 'answered',
    'final': 'final answer',
    'error': 'failed',
    'blocked': 'blocked',
    'retry': 'retrying',
    'fallback': 'switched model',
    'plan': 'plan',
    'parallel': 'in parallel',
    'resumed': 'resumed',
    'files_produced': 'files from this run',
    'approval_requested': 'needs your OK',
    'approval_decided': 'approval',
    'memory_saved': 'kept for next time',
    'limit': 'stopped',
    'cancelled': 'cancelled',
    'usage': 'usage',
  };

  /// Plain-language label for the kind of step.
  String get label => _words[kind] ?? kind.replaceAll('_', ' ');

  /// Bookkeeping events that are not worth showing to a person.
  bool get quiet =>
      kind == 'run_started' || kind == 'run_finished' || kind == 'approval_waiting';

  String get who => kind == 'delegate' && to.isNotEmpty ? '$agent → $to' : agent;
}
