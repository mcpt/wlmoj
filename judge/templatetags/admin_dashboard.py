from datetime import timedelta

from django import template
from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from judge.models import Judge, Problem, Submission, Ticket

register = template.Library()


@register.simple_tag
def admin_dashboard():
    now = timezone.now()
    queue = Submission.objects.filter(status__in=Submission.IN_PROGRESS_GRADING_STATUS)
    # public problems and problems in running/upcoming contests that no online judge has loaded
    unjudgeable = Problem.objects.filter(Q(is_public=True) | Q(contests__contest__end_time__gt=now)) \
        .exclude(judges__online=True).distinct().order_by('code')
    errors = Submission.objects.filter(result='IE', date__gte=now - timedelta(days=1)) \
        .select_related('problem', 'user__user').order_by('-date')
    tickets = Ticket.objects.filter(is_open=True).select_related('user__user').order_by('-time')
    # long-dead judges stay in the table forever, so only list ones seen in the last 30 days
    judges = list(Judge.objects.filter(Q(online=True) | Q(start_time__gte=now - timedelta(days=30)))
                  .order_by('-online', 'is_disabled', 'name'))
    return {
        'server_stats': bool(settings.SERVER_STATS_TARGETS),
        'judges': judges,
        'old_judge_count': Judge.objects.count() - len(judges),
        'queued': queue.filter(status='QU').count(),
        'grading': queue.exclude(status='QU').count(),
        'oldest': queue.order_by('date').first(),
        'unjudgeable': unjudgeable[:10],
        'unjudgeable_count': unjudgeable.count(),
        'errors': errors[:10],
        'error_count': errors.count(),
        'tickets': tickets[:5],
        'ticket_count': tickets.count(),
    }
