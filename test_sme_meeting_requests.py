"""Test SME Meeting Requests (SIM-PRD-SME-003).

SMEs can send meeting request emails to assigned users to schedule 15-20 minute meetings.
Users receive emails and in-app notifications with optional calendar/scheduling links.

    python test_sme_meeting_requests.py
"""
import json
import os
import sys
import warnings
from datetime import datetime, timedelta

warnings.filterwarnings('ignore')
os.environ.setdefault('DATABASE_URL', 'sqlite:///:memory:')
os.environ.setdefault('SECRET_KEY', 'test-only')
os.environ.setdefault('MAIL_DEFAULT_SENDER', 'test@simisi.local')
os.environ.setdefault('EMAIL_PROVIDER', 'smtp')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PASS, FAIL = [], []


def check(label, condition, detail=''):
    (PASS if condition else FAIL).append(label)
    status = 'ok  ' if condition else 'FAIL'
    print(f'  {status} {label}', end='')
    if detail and not condition:
        print(f'  -- {detail}', end='')
    print()


def main():
    from app import create_app
    from app.extensions import db
    app = create_app('testing')
    app.config.update(
        SQLALCHEMY_DATABASE_URI='sqlite:///:memory:',
        WTF_CSRF_ENABLED=False,
        PROPAGATE_EXCEPTIONS=True,
        TESTING=True,
    )
    with app.app_context():
        from app import models as _models  # noqa: F401
        db.create_all()
        
        from flask import g
        from app.models.user import User
        from app.models.profile import UserProfile
        from app.models.sme import SimiSME, SmeMeetingRequest, SmeScheduledMeeting
        from app.services import sme_meeting_service
        from utils.id_gen import generate_id
        
        print('\n1. SME Meeting Request Models')
        
        # Create test users and SME
        sme_user = User(
            id='SMEUSER01', email='sme@test.local', full_name='Smi Expert',
            password_hash='x', email_verified=True,
            onboarding_completed_at=datetime.utcnow()
        )
        member_user = User(
            id='MEMBERXX', email='member@test.local', full_name='Member User',
            password_hash='x', email_verified=True,
            onboarding_completed_at=datetime.utcnow()
        )
        db.session.add_all([sme_user, member_user])
        
        sme = SimiSME(
            id='SMEID001', first_name='Smi', last_name='Expert',
            email='sme@test.local', auth_user_id='SMEUSER01',
            status=SimiSME.STATUS_ACTIVE, capacity=50
        )
        sme.zones = ['marketing']
        db.session.add(sme)
        
        profile = UserProfile(user_id='MEMBERXX', username='memberxx', sme_id='SMEID001')
        db.session.add(profile)
        db.session.commit()
        
        check('SME created with zones', sme.zones == ['marketing'])
        check('User assigned to SME', profile.sme_id == 'SMEID001')
        
        print('\n2. SME Meeting Request Service')
        
        # Test send_meeting_request with custom message
        result = sme_meeting_service.send_meeting_request(
            sme_id='SMEID001',
            user_id='MEMBERXX',
            subject='Quick sync about your simulation',
            message_text='I want to discuss your Layer 3 strategy and next steps.',
        )
        
        check('Meeting request sent successfully', result['status'] == 'sent', result)
        request_id = result.get('request_id')
        check('Request ID generated', bool(request_id), result)
        
        # Verify meeting request was created
        req = SmeMeetingRequest.query.get(request_id)
        check('Meeting request stored in database', req is not None)
        check('Request links SME to user', req.sme_id == 'SMEID001' and req.user_id == 'MEMBERXX')
        check('Request subject and message set', 
              req.subject == 'Quick sync about your simulation' and 
              'Layer 3 strategy' in req.message_text)
        check('Request status is sent', req.status == SmeMeetingRequest.STATUS_SENT)
        check('Request has timestamps', req.created_at is not None)
        
        print('\n3. Scheduling URL Management')
        
        # Update SME scheduling URL
        result = sme_meeting_service.update_sme_scheduling_url(
            'SMEID001', 'https://calendly.com/smi-expert'
        )
        check('Scheduling URL updated', result['status'] == 'updated')
        
        # Refresh SME from database to get updated value
        db.session.refresh(sme)
        check('Scheduling URL stored on SME', sme.scheduling_url == 'https://calendly.com/smi-expert')
        
        # Get scheduling URL
        url = sme_meeting_service.get_sme_scheduling_url('SMEID001')
        check('Scheduling URL retrieved', url == 'https://calendly.com/smi-expert')
        
        print('\n4. Email Templates')
        
        templates = sme_meeting_service.get_meeting_templates()
        check('Email templates available', len(templates) > 0)
        check('Intro template exists', 'intro' in templates)
        check('Followup template exists', 'followup' in templates)
        check('Urgent template exists', 'urgent' in templates)
        check('Each template has subject and body',
              all('subject' in t and 'body' in t for t in templates.values()))
        
        print('\n5. User Response: Schedule Meeting')
        
        # User schedules the meeting
        scheduled_time = datetime.utcnow() + timedelta(days=5, hours=2)
        result = sme_meeting_service.respond_to_meeting_request(
            request_id=request_id,
            user_id='MEMBERXX',
            status='scheduled',
            scheduled_time=scheduled_time,
            notes='Let\'s discuss on Wednesday afternoon'
        )
        
        check('Meeting scheduled response successful', result['status'] == 'updated', result)
        
        # Verify meeting request was updated
        req = SmeMeetingRequest.query.get(request_id)
        check('Request status updated to scheduled', 
              req.status == SmeMeetingRequest.STATUS_SCHEDULED)
        check('Scheduled time recorded', req.scheduled_at == scheduled_time)
        check('User notes recorded', 'Wednesday' in (req.response_notes or ''))
        
        # Verify scheduled meeting was created
        meeting = SmeScheduledMeeting.query.filter_by(request_id=request_id).first()
        check('Scheduled meeting record created', meeting is not None)
        check('Meeting links SME and user', 
              meeting.sme_id == 'SMEID001' and meeting.user_id == 'MEMBERXX')
        check('Meeting time recorded', meeting.scheduled_time == scheduled_time)
        
        print('\n6. User Response: Decline Meeting')
        
        # Create another meeting request for decline test
        result = sme_meeting_service.send_meeting_request(
            sme_id='SMEID001',
            user_id='MEMBERXX',
            subject='Follow-up meeting',
            message_text='Would love to touch base again.',
        )
        request_id_2 = result.get('request_id')
        
        # User declines the meeting
        result = sme_meeting_service.respond_to_meeting_request(
            request_id=request_id_2,
            user_id='MEMBERXX',
            status='declined',
            notes='Too busy this week'
        )
        
        check('Meeting decline successful', result['status'] == 'updated')
        
        req2 = SmeMeetingRequest.query.get(request_id_2)
        check('Request status updated to declined', 
              req2.status == SmeMeetingRequest.STATUS_DECLINED)
        check('Decline reason recorded', 'too busy' in (req2.response_notes or '').lower())
        
        # Verify no scheduled meeting was created for declined request
        meeting2 = SmeScheduledMeeting.query.filter_by(request_id=request_id_2).first()
        check('No scheduled meeting created for declined request', meeting2 is None)
        
        print('\n7. Query Meeting Requests')
        
        # Get SME's meeting requests
        sme_reqs = sme_meeting_service.get_sme_meeting_requests('SMEID001')
        check('SME can list their meeting requests', len(sme_reqs) >= 2)
        
        # Get user's meeting requests
        user_reqs = sme_meeting_service.get_user_meeting_requests('MEMBERXX')
        check('User can list meeting requests sent to them', len(user_reqs) >= 2)
        
        print('\n8. Query Scheduled Meetings')
        
        # Get scheduled meetings for SME
        sme_meetings = sme_meeting_service.get_scheduled_meetings(sme_id='SMEID001')
        check('SME can list their scheduled meetings', len(sme_meetings) >= 1)
        check('Scheduled meetings have meeting time', 
              all('scheduled_time' in m for m in sme_meetings))
        
        # Get all scheduled meetings
        all_meetings = sme_meeting_service.get_scheduled_meetings()
        check('Can query all scheduled meetings', len(all_meetings) >= 1)
        
        print('\n9. Error Cases')
        
        # Try to send request to non-assigned user
        other_user = User(
            id='OTHERUSE', email='other@test.local', full_name='Other User',
            password_hash='x', email_verified=True,
            onboarding_completed_at=datetime.utcnow()
        )
        db.session.add(other_user)
        db.session.commit()
        
        result = sme_meeting_service.send_meeting_request(
            sme_id='SMEID001',
            user_id='OTHERUSE',
            subject='Meeting',
            message_text='Hi',
        )
        check('Cannot send request to non-assigned user', 
              result['status'] == 'error' and 'not assigned' in result['message'].lower())
        
        # Try to respond to request with invalid user
        result = sme_meeting_service.respond_to_meeting_request(
            request_id=request_id,
            user_id='OTHERUSE',
            status='scheduled',
            scheduled_time=datetime.utcnow() + timedelta(days=1)
        )
        check('Cannot respond to others\' meeting requests', 
              result['status'] == 'error' and 'not found' in result['message'].lower())
        
        # Try to respond to already processed request
        result = sme_meeting_service.respond_to_meeting_request(
            request_id=request_id,
            user_id='MEMBERXX',
            status='declined',
        )
        check('Cannot respond to already processed request', 
              result['status'] == 'error' and 'pending' in result['message'].lower())
        
        print('\n10. Data Models Export')
        from app.models import SmeMeetingRequest as ImportedRequest
        from app.models import SmeScheduledMeeting as ImportedMeeting
        
        check('SmeMeetingRequest model exported', ImportedRequest is not None)
        check('SmeScheduledMeeting model exported', ImportedMeeting is not None)
        
        print('\n11. to_dict() Methods')
        
        req_dict = req.to_dict()
        check('Meeting request dict has id', 'id' in req_dict and req_dict['id'])
        check('Meeting request dict has sme_name', 'sme_name' in req_dict)
        check('Meeting request dict has status', req_dict['status'] == 'scheduled')
        check('Meeting request dict has timestamps', 'created_at' in req_dict and 'updated_at' in req_dict)
        
        meeting_dict = meeting.to_dict()
        check('Scheduled meeting dict has id', 'id' in meeting_dict and meeting_dict['id'])
        check('Scheduled meeting dict has scheduled_time', 'scheduled_time' in meeting_dict)
        check('Scheduled meeting dict has sme_name', 'sme_name' in meeting_dict)

        print('\n8. Email safety')
        import app.services.email_service as _es
        from app.models.sme import SimiSME as _SME
        sent = []
        _orig_send = _es._send
        _es._send = lambda **k: sent.append(k)
        try:
            _sme = _SME.query.get('SMEID001')
            _sme.scheduling_url = 'https://cal.example/x" onclick="steal()'
            db.session.commit()
            res = sme_meeting_service.send_meeting_request(
                sme_id='SMEID001', user_id='MEMBERXX', subject='<script>alert(1)</script> Hello',
                message_text='<b>bold</b>\nsecond line')
            html = (sent[-1].get('html') or '') if sent else ''
            check('subject and message are escaped in the email HTML', res.get('status') == 'sent'
                  and '<script>alert(1)' not in html and '&lt;script&gt;' in html
                  and '<b>bold</b>' not in html and '&lt;b&gt;bold' in html, res)
            check('message line breaks kept', 'bold&lt;/b&gt;<br>second line' in html)
            check('an unsafe stored scheduling link is left out of the email',
                  'onclick' not in html and 'cal.example' not in html)
            _sme.scheduling_url = 'https://cal.example/rosa?a=1&b=2'
            db.session.commit()
            sme_meeting_service.send_meeting_request(sme_id='SMEID001', user_id='MEMBERXX',
                                                     subject='Hi', message_text='Talk soon')
            html = sent[-1].get('html') or ''
            check('a valid scheduling link is included, attribute-escaped',
                  'href="https://cal.example/rosa?a=1&amp;b=2"' in html)
        finally:
            _es._send = _orig_send
    
    print(f'\n{len(PASS)} passed, {len(FAIL)} failed')
    for label in FAIL:
        print(f'  FAILED: {label}')
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
