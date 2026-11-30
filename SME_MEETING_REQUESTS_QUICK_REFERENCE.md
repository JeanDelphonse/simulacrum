# SME Meeting Requests - Quick Reference

## Quick Start

### For SMEs: Send a Meeting Request
```python
from app.services import sme_meeting_service

result = sme_meeting_service.send_meeting_request(
    sme_id='SMEID001',
    user_id='USERID01',
    subject='Let\'s discuss your strategy',
    message_text='I want to review your Layer 3 progress and discuss next steps.'
)
# Returns: {'status': 'sent', 'request_id': 'REQ123456', 'message': '...'}
```

### For Users: Respond to Meeting Request
```python
from datetime import datetime, timedelta
from app.services import sme_meeting_service

# Schedule the meeting
result = sme_meeting_service.respond_to_meeting_request(
    request_id='REQ123456',
    user_id='USERID01',
    status='scheduled',
    scheduled_time=datetime.utcnow() + timedelta(days=5),
    notes='Wednesday afternoon works for me'
)
# Returns: {'status': 'updated', 'message': '...'}

# Or decline
result = sme_meeting_service.respond_to_meeting_request(
    request_id='REQ123456',
    user_id='USERID01',
    status='declined',
    notes='Too busy this week'
)
```

## API Endpoints

### SME Console

```bash
# Get/update scheduling URL (Calendly, Cal.com, etc.)
GET  /api/sme/scheduling-url
PUT  /api/sme/scheduling-url

# Get available email templates
GET  /api/sme/meeting-templates

# Send meeting request to assigned user
POST /api/sme/users/{user_id}/send-meeting-request

# List meeting requests sent by SME
GET  /api/sme/meeting-requests?user_id=&limit=50

# List scheduled meetings for SME
GET  /api/sme/scheduled-meetings?limit=50
```

### User Dashboard

```bash
# List all meeting requests received
GET  /api/sme-advisor/meeting-requests

# Schedule a meeting
POST /api/sme-advisor/meeting-requests/{request_id}/schedule

# Decline a meeting
POST /api/sme-advisor/meeting-requests/{request_id}/decline
```

## Database

### Create Tables
```bash
mysql -u user -p database < sql/083_sme_meeting_requests.sql
```

### Query Meeting Requests
```sql
-- All requests sent by an SME
SELECT * FROM sme_meeting_requests 
WHERE sme_id = 'SMEID001' 
ORDER BY created_at DESC;

-- Scheduled meetings
SELECT * FROM sme_scheduled_meetings 
WHERE sme_id = 'SMEID001' 
ORDER BY scheduled_time;
```

## Notification Types

Three new notification types (auto-created for users):

| Type | Recipient | Trigger |
|------|-----------|---------|
| `sme_meeting_request` | User | SME sends meeting request |
| `sme_meeting_scheduled` | SME | User confirms meeting |
| `sme_meeting_declined` | SME | User declines meeting |

All are:
- Email-enabled by default
- Non-digestible (immediate delivery)
- Customizable in user settings

## Models

```python
from app.models import SmeMeetingRequest, SmeScheduledMeeting

# Meeting request
req = SmeMeetingRequest.query.get('REQ123456')
req.status  # 'sent', 'scheduled', 'declined', 'expired'
req.sme_id, req.user_id
req.message_text, req.subject
req.scheduling_url
req.scheduled_at, req.response_at, req.response_notes
req.to_dict()  # JSON representation

# Scheduled meeting
meeting = SmeScheduledMeeting.query.get('MTG123456')
meeting.scheduled_time
meeting.is_cancelled
meeting.to_dict()
```

## Email Templates

```python
templates = sme_meeting_service.get_meeting_templates()
# Returns:
# {
#   'intro': {
#     'subject': 'Let\'s Connect!',
#     'body': 'I\'d love to chat about...'
#   },
#   'followup': {...},
#   'urgent': {...}
# }
```

## Scheduling URLs

```python
# Get SME's scheduling URL
url = sme_meeting_service.get_sme_scheduling_url('SMEID001')
# Returns: 'https://calendly.com/smi-expert' or None

# Update SME's scheduling URL
result = sme_meeting_service.update_sme_scheduling_url(
    'SMEID001',
    'https://calendly.com/smi-expert'
)
```

## Common Queries

```python
from app.models import SmeMeetingRequest, SmeScheduledMeeting

# Get pending requests for a user
pending = SmeMeetingRequest.query.filter_by(
    user_id='USERID01',
    status='sent'
).all()

# Get scheduled meetings for a user in the next 7 days
from datetime import datetime, timedelta
meetings = SmeScheduledMeeting.query.filter(
    SmeScheduledMeeting.user_id == 'USERID01',
    SmeScheduledMeeting.scheduled_time.between(
        datetime.utcnow(),
        datetime.utcnow() + timedelta(days=7)
    )
).order_by(SmeScheduledMeeting.scheduled_time).all()

# Get all requests for an SME with their status breakdown
reqs = SmeMeetingRequest.query.filter_by(sme_id='SMEID001').all()
status_counts = {}
for req in reqs:
    status_counts[req.status] = status_counts.get(req.status, 0) + 1
# Example: {'sent': 2, 'scheduled': 5, 'declined': 1}
```

## Error Handling

```python
result = sme_meeting_service.send_meeting_request(...)

if result['status'] == 'error':
    # Handle error
    error_msg = result['message']
    # Possible errors:
    # - 'SME not found'
    # - 'SME is not active'
    # - 'User not found'
    # - 'User is not assigned to this SME'
```

## Testing

```bash
# Run the test suite
python test_sme_meeting_requests.py

# Expected output: 45 passed, 0 failed
```

## Configuration

### SME Profile Settings

SMEs can configure their scheduling URL via:
- API: `PUT /api/sme/scheduling-url`
- DB: `simi_smes.scheduling_url`
- Fallback: `simi_smes.coach_booking_url` (from transition coaching)

### Admin Settings (Future)

```python
# In admin panel (not yet implemented)
platform_settings = {
    'sme_meeting_duration': 15,  # minutes
    'sme_meeting_reminder_hours': 24,  # before meeting
    'sme_meeting_max_pending': 10,  # per SME
}
```

## Logging

All operations are logged:

```python
# In sme_meeting_service.py
logger.info(f'Meeting request sent from {sme_id} to {user_id} (request_id={request.id})')
logger.info(f'Meeting scheduled: {request_id} at {scheduled_time}')
logger.error(f'Failed to send meeting request: {e}', exc_info=True)
```

Access logs also recorded via SME console:

```python
from app.services import sme_console_service as svc
svc.log_access(g.sme.id, 'send_meeting_request', user_id=user_id)
```

## Integration Points

### With Email Service
- Uses: `app/services/email_service._send()`
- Uses: `app/services/email_service._html_wrap()`
- Uses: Standard SimiSI email styling

### With Notifications
- Creates: `app/models/notification.Notification`
- Types: `sme_meeting_request`, `sme_meeting_scheduled`, `sme_meeting_declined`
- Respects: User notification preferences

### With SME Console
- Routes: `app/blueprints/sme/routes.py`
- RBAC: `@sme_required` decorator
- Logging: `SmeAccessLog`

## Performance Considerations

- **Indexes:** All queries use indexed columns
- **Relationships:** Lazy-loaded for efficiency
- **Email:** Sent synchronously (consider async in future)
- **Queries:** Use `.limit()` to prevent huge result sets

## Compliance

- **GDPR:** Respects user data minimization
- **Email Compliance:** Standard unsubscribe + Reply-STOP included
- **RBAC:** SMEs can only see assigned users
- **Audit Trail:** All operations logged in database

---

**Version:** 1.0  
**Last Updated:** 2026-11-30
