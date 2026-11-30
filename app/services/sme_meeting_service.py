"""SIM-PRD-SME-003 — SME Meeting Request Service.

Handles sending meeting request emails to assigned users, tracking scheduled meetings,
and managing meeting request responses.
"""
import logging
from datetime import datetime
from flask import current_app, url_for

logger = logging.getLogger(__name__)


def send_meeting_request(sme_id: str, user_id: str, subject: str, message_text: str, 
                        template_name: str = None) -> dict:
    """Send a meeting request email from an SME to an assigned user.
    
    Args:
        sme_id: The SME's ID
        user_id: The assigned user's ID
        subject: Email subject line
        message_text: Custom message from SME (or templated if template_name provided)
        template_name: Optional template name ('intro', 'followup', 'urgent')
        
    Returns:
        {'status': 'sent'|'error', 'request_id': '...', 'message': '...'}
    """
    from app.extensions import db
    from app.models.sme import SimiSME, SmeMeetingRequest
    from app.models.user import User
    from app.models.profile import UserProfile
    
    # Verify SME exists and is active
    sme = SimiSME.query.get(sme_id)
    if not sme:
        return {'status': 'error', 'message': 'SME not found'}
    if sme.status != SimiSME.STATUS_ACTIVE:
        return {'status': 'error', 'message': 'SME is not active'}
    
    # Verify user exists
    user = User.query.get(user_id)
    if not user:
        return {'status': 'error', 'message': 'User not found'}
    
    # Verify user is assigned to this SME
    profile = UserProfile.query.filter_by(user_id=user_id, sme_id=sme_id).first()
    if not profile:
        return {'status': 'error', 'message': 'User is not assigned to this SME'}
    
    # Get SME's scheduling URL (if configured)
    scheduling_url = sme.scheduling_url
    
    # Create meeting request record
    from utils.id_gen import generate_id
    request = SmeMeetingRequest(
        id=generate_id(),
        sme_id=sme_id,
        user_id=user_id,
        subject=subject,
        message_text=message_text,
        scheduling_url=scheduling_url,
        status=SmeMeetingRequest.STATUS_SENT,
    )
    
    try:
        db.session.add(request)
        db.session.flush()
        
        # Send email to user
        _send_meeting_request_email(sme, user, subject, message_text, scheduling_url)
        
        # Create in-app notification
        _create_meeting_notification(sme, user, request.id)
        
        db.session.commit()
        
        logger.info(f'Meeting request sent from {sme_id} to {user_id} (request_id={request.id})')
        return {
            'status': 'sent',
            'request_id': request.id,
            'message': f'Meeting request sent to {user.email}'
        }
    except Exception as e:
        logger.error(f'Failed to send meeting request: {e}', exc_info=True)
        db.session.rollback()
        return {'status': 'error', 'message': str(e)}


def _send_meeting_request_email(sme, user, subject: str, message_text: str, 
                               scheduling_url: str = None):
    """Send the meeting request email to the user."""
    from app.services import email_service
    
    sme_name = sme.full_name
    user_first = (user.full_name or '').strip().split()[0] or 'there'
    
    # Only an http(s) link goes in the email (a stored value predating validation included).
    from utils.validators import safe_url
    scheduling_url = safe_url(scheduling_url) if scheduling_url else ''
    if scheduling_url and not scheduling_url.startswith(('http://', 'https://')):
        scheduling_url = ''

    # Build email body
    email_body = f"""Hi {user_first},

{sme_name} from SimiSI would like to schedule a brief 15-20 minute meeting with you to discuss your simulation and next steps.

{message_text}
"""
    
    link_in_message = bool(scheduling_url) and scheduling_url in (message_text or '')
    if scheduling_url and not link_in_message:
        email_body += f"\nYou can schedule a meeting directly using this link: {scheduling_url}\n"
        email_body += "Or reply to this email to propose a time that works better for you.\n"
    else:
        email_body += "\nPlease reply to this email to let them know what times work best for you.\n"
    
    email_body += f"\n— {sme_name}\nSimiSI"
    
    # Build HTML email. The helpers don't escape, and the subject and message
    # are SME-typed: escape everything that isn't our own markup.
    from html import escape as _esc
    html_body = email_service._html_wrap(
        email_service._h1(_esc(subject)) +
        email_service._p(f"Hi {_esc(user_first)},") +
        email_service._p(f"{_esc(sme_name)} from SimiSI would like to schedule a brief 15-20 minute meeting with you to discuss your simulation and next steps.") +
        email_service._p(_linked(_esc(message_text), scheduling_url).replace('\n', '<br>')),
        preheader=f"Meeting request from {_esc(sme_name)}",
    )
    
    if scheduling_url and not link_in_message:
        html_body = html_body.replace(
            '</body>',
            f"""<div style="margin:20px 0;">
            <p><a href="{_esc(scheduling_url, quote=True)}" style="color:#14b8a6;text-decoration:none;">Schedule a meeting directly →</a></p>
            <p style="font-size:14px;color:#6b7280;">Or reply to this email to propose a time.</p>
            </div>
            </body>"""
        )
    
    # Send via email service
    email_service._send(
        subject=subject,
        recipients=[user.email],
        body=email_body,
        html=html_body,
    )


def _create_meeting_notification(sme, user, request_id: str):
    """Create an in-app notification for the meeting request."""
    from app.extensions import db
    from app.models.notification import Notification
    from utils.id_gen import generate_id
    
    notification = Notification(
        id=generate_id(),
        user_id=user.id,
        notification_type='sme_meeting_request',
        title='Meeting Request',
        body=f'{sme.full_name} has requested to schedule a meeting with you.',
        cta_url='/dashboard#sme-meetings',          # the member's dashboard card
        priority='normal',
    )
    db.session.add(notification)


def respond_to_meeting_request(request_id: str, user_id: str, status: str, 
                              scheduled_time: datetime = None, notes: str = None) -> dict:
    """Handle user response to a meeting request.
    
    Args:
        request_id: The meeting request ID
        user_id: The user responding
        status: 'scheduled' or 'declined'
        scheduled_time: When the meeting is scheduled (if status='scheduled')
        notes: Optional response notes
        
    Returns:
        {'status': 'updated'|'error', 'message': '...'}
    """
    from app.extensions import db
    from app.models.sme import SmeMeetingRequest, SmeScheduledMeeting
    
    request = SmeMeetingRequest.query.filter_by(id=request_id, user_id=user_id).first()
    if not request:
        return {'status': 'error', 'message': 'Meeting request not found'}
    
    if request.status != SmeMeetingRequest.STATUS_SENT:
        return {'status': 'error', 'message': 'Meeting request is not pending'}
    
    try:
        if status == 'scheduled':
            if not scheduled_time:
                return {'status': 'error', 'message': 'scheduled_time is required'}
            
            # Update request status
            request.status = SmeMeetingRequest.STATUS_SCHEDULED
            request.scheduled_at = scheduled_time
            request.response_at = datetime.utcnow()
            request.response_notes = notes
            
            # Create scheduled meeting record
            from utils.id_gen import generate_id
            meeting = SmeScheduledMeeting(
                id=generate_id(),
                request_id=request_id,
                sme_id=request.sme_id,
                user_id=user_id,
                scheduled_time=scheduled_time,
                notes=notes,
            )
            db.session.add(meeting)
            
            # Notify SME of confirmed meeting
            _notify_sme_meeting_scheduled(request, scheduled_time)
            
            logger.info(f'Meeting scheduled: {request_id} at {scheduled_time}')
        
        elif status == 'declined':
            request.status = SmeMeetingRequest.STATUS_DECLINED
            request.response_at = datetime.utcnow()
            request.response_notes = notes
            
            # Notify SME that meeting was declined
            _notify_sme_meeting_declined(request, notes)
            
            logger.info(f'Meeting request declined: {request_id}')
        
        else:
            return {'status': 'error', 'message': f'Invalid status: {status}'}
        
        db.session.commit()
        return {'status': 'updated', 'message': f'Meeting request marked as {status}'}
    
    except Exception as e:
        logger.error(f'Failed to respond to meeting request: {e}', exc_info=True)
        db.session.rollback()
        return {'status': 'error', 'message': str(e)}


def _notify_sme_meeting_scheduled(request, scheduled_time: datetime):
    """Send notification to SME that meeting was scheduled."""
    from app.extensions import db
    from app.models.notification import Notification
    from utils.id_gen import generate_id
    
    sme = request.sme
    if not sme or not sme.auth_user_id:
        return
    
    time_str = scheduled_time.strftime('%B %d, %Y at %I:%M %p') + ' UTC'
    notification = Notification(
        id=generate_id(),
        user_id=sme.auth_user_id,
        notification_type='sme_meeting_scheduled',
        title='Meeting Confirmed',
        body=f'{_member_name(request.user_id)} confirmed a meeting for {time_str}.',
        cta_url=f'/sme/users/{request.user_id}#meetings',
        priority='normal',
    )
    db.session.add(notification)


def _linked(escaped_text: str, url: str) -> str:
    """Make the SME's own (validated) scheduling link clickable inside an
    already-escaped message."""
    if not url:
        return escaped_text
    from html import escape as _e
    u = _e(url, quote=True)
    return escaped_text.replace(_e(url), f'<a href="{u}" style="color:#0d9488;">{_e(url)}</a>')


# Notifications an SME gets when a member answers; their cta_url is
# /sme/users/<member_id>#meetings, the page that shows the full reply.
REPLY_TYPES = ('sme_meeting_scheduled', 'sme_meeting_declined')


def _reply_query(auth_user_id):
    from app.models.notification import Notification
    return Notification.query.filter(Notification.user_id == auth_user_id,
                                     Notification.notification_type.in_(REPLY_TYPES),
                                     Notification.read_at.is_(None))


def unread_reply_count(auth_user_id) -> int:
    """Meeting replies the SME hasn't opened yet (the red dot on SME Console)."""
    if not auth_user_id:
        return 0
    try:
        return _reply_query(auth_user_id).count()
    except Exception:
        return 0


def unread_replies_by_member(auth_user_id) -> dict:
    """{member_id: unread replies}, for the caseload flags."""
    out = {}
    for n in _reply_query(auth_user_id).all():
        url = n.cta_url or ''
        if url.startswith('/sme/users/'):
            mid = url[len('/sme/users/'):].split('#')[0].split('?')[0]
            out[mid] = out.get(mid, 0) + 1
    return out


def mark_replies_read(auth_user_id, member_id) -> int:
    """The SME opened the member's page, where the reply is shown: mark read."""
    from datetime import datetime
    from app.extensions import db
    rows = [n for n in _reply_query(auth_user_id).all()
            if (n.cta_url or '').split('#')[0] == '/sme/users/%s' % member_id]
    for n in rows:
        n.read_at = datetime.utcnow()
    if rows:
        db.session.commit()
    return len(rows)


def _member_name(user_id) -> str:
    try:
        from app.models.user import User
        u = User.query.get(user_id)
        return (u.full_name or 'The member') if u else 'The member'
    except Exception:
        return 'The member'


def pending_for_member(user_id) -> list:
    """Requests waiting on the member's answer, newest first, for the dashboard
    card. The scheduling link is passed through only if it's a safe http(s) URL."""
    from app.models.sme import SmeMeetingRequest
    from utils.validators import safe_url
    out = []
    for r in SmeMeetingRequest.query.filter_by(user_id=user_id, status='sent').order_by(
            SmeMeetingRequest.created_at.desc()).limit(5).all():
        d = r.to_dict()
        link = safe_url(d.get('scheduling_url') or '')
        d['scheduling_url'] = link if link.startswith(('http://', 'https://')) else ''
        out.append(d)
    return out


def _notify_sme_meeting_declined(request, reason: str = None):
    """Send notification to SME that meeting was declined."""
    from app.extensions import db
    from app.models.notification import Notification
    from utils.id_gen import generate_id
    
    sme = request.sme
    if not sme or not sme.auth_user_id:
        return
    
    body = f'{_member_name(request.user_id)} declined your meeting request.'
    if reason:
        body += f' Reason: {reason}'
    
    notification = Notification(
        id=generate_id(),
        user_id=sme.auth_user_id,
        notification_type='sme_meeting_declined',
        title='Meeting Request Declined',
        body=body,
        cta_url=f'/sme/users/{request.user_id}#meetings',
        priority='normal',
    )
    db.session.add(notification)


def get_sme_meeting_requests(sme_id: str, user_id: str = None, limit: int = 50) -> list:
    """Get meeting requests for an SME, optionally filtered by user.
    
    Args:
        sme_id: The SME's ID
        user_id: Optional user filter
        limit: Max results
        
    Returns:
        List of meeting request dicts
    """
    from app.models.sme import SmeMeetingRequest
    
    query = SmeMeetingRequest.query.filter_by(sme_id=sme_id)
    if user_id:
        query = query.filter_by(user_id=user_id)
    
    requests = query.order_by(SmeMeetingRequest.created_at.desc()).limit(limit).all()
    return [r.to_dict() for r in requests]


def get_user_meeting_requests(user_id: str, limit: int = 50) -> list:
    """Get pending meeting requests for a user.
    
    Args:
        user_id: The user's ID
        limit: Max results
        
    Returns:
        List of meeting request dicts
    """
    from app.models.sme import SmeMeetingRequest
    
    requests = SmeMeetingRequest.query.filter_by(user_id=user_id).order_by(
        SmeMeetingRequest.created_at.desc()
    ).limit(limit).all()
    return [r.to_dict() for r in requests]


def get_scheduled_meetings(sme_id: str = None, user_id: str = None, 
                          limit: int = 50) -> list:
    """Get scheduled meetings.
    
    Args:
        sme_id: Filter by SME (optional)
        user_id: Filter by user (optional)
        limit: Max results
        
    Returns:
        List of scheduled meeting dicts
    """
    from app.models.sme import SmeScheduledMeeting
    
    query = SmeScheduledMeeting.query
    if sme_id:
        query = query.filter_by(sme_id=sme_id)
    if user_id:
        query = query.filter_by(user_id=user_id)
    
    meetings = query.order_by(SmeScheduledMeeting.scheduled_time).limit(limit).all()
    return [m.to_dict() for m in meetings]


def get_sme_scheduling_url(sme_id: str) -> str:
    """Get an SME's scheduling URL (Calendly, Cal.com, etc.)."""
    from app.models.sme import SimiSME
    
    sme = SimiSME.query.get(sme_id)
    if sme and sme.scheduling_url:
        return sme.scheduling_url
    
    # Also check if SME has a coach_booking_url (from transition coaching)
    if sme and sme.coach_booking_url:
        return sme.coach_booking_url
    
    return None


def update_sme_scheduling_url(sme_id: str, url: str) -> dict:
    """Update an SME's scheduling URL."""
    from app.extensions import db
    from app.models.sme import SimiSME
    
    sme = SimiSME.query.get(sme_id)
    if not sme:
        return {'status': 'error', 'message': 'SME not found'}
    
    sme.scheduling_url = url if url else None
    db.session.commit()
    
    logger.info(f'Updated scheduling URL for SME {sme_id}')
    return {'status': 'updated', 'message': 'Scheduling URL updated'}


def get_meeting_templates(scheduling_url: str = None) -> dict:
    """Email templates for meeting requests. With the SME's scheduling link,
    every body ends with it; without one, it asks the member to reply with times."""
    from utils.validators import safe_url
    link = safe_url(scheduling_url or '')
    if not link.startswith(('http://', 'https://')):
        link = ''
    tail = ('\n\nBook a time that suits you here: ' + link) if link else \
        '\n\nReply to this email with a few times that work for you.'
    out = _base_templates()
    for t in out.values():
        t['body'] = t['body'] + tail
    return out


def _base_templates() -> dict:
    return {
        'intro': {
            'subject': 'Let\'s Connect!',
            'body': 'I\'d love to chat about your simulation and how we can help you reach your goals. Let\'s set up a quick 15-20 minute call.',
        },
        'followup': {
            'subject': 'Following Up',
            'body': 'I wanted to follow up on our previous conversation and see how I can support you moving forward. Would you have time for a brief meeting?',
        },
        'urgent': {
            'subject': 'Time-Sensitive Discussion',
            'body': 'I have some important updates regarding your simulation that I\'d like to discuss with you in person. Can we schedule a quick call?',
        },
    }
