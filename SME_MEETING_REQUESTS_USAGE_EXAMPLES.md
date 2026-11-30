# SME Meeting Requests - Usage Examples

## Scenario 1: SME Sends Meeting Request to User

### From the SME Console (Frontend)

**Step 1:** SME navigates to user profile  
**Step 2:** SME clicks "Schedule Meeting" button  
**Step 3:** SME sees form with:
- Subject field (pre-filled or blank)
- Message text area (with templates: Intro, Followup, Urgent)
- Scheduling URL (auto-populated from profile if configured)

**Step 4:** SME fills in and sends:
```json
{
  "subject": "Let's discuss your Layer 3 progress",
  "message_text": "I'd like to review your positioning strategy and discuss next steps for your brand. Looking forward to catching up!"
}
```

### Backend Code (Python)

```python
from app.services import sme_meeting_service

result = sme_meeting_service.send_meeting_request(
    sme_id='SMEID001',
    user_id='USER0001',
    subject='Let\'s discuss your Layer 3 progress',
    message_text='I\'d like to review your positioning strategy and discuss next steps for your brand. Looking forward to catching up!'
)

if result['status'] == 'sent':
    request_id = result['request_id']
    # Notification: 'Meeting request sent to user@example.com'
else:
    # Handle error
    error_msg = result['message']
```

### What Happens

**Database:**
```sql
INSERT INTO sme_meeting_requests (
    id, sme_id, user_id, subject, message_text, 
    scheduling_url, status, created_at
) VALUES (
    'REQ123456', 'SMEID001', 'USER0001',
    'Let\'s discuss your Layer 3 progress',
    'I\'d like to review your positioning strategy...',
    'https://calendly.com/smi-expert',
    'sent', NOW()
);
```

**Email to User:**
```
From: SimiSI <noreply@simisi.local>
To: user@example.com
Subject: Let's discuss your Layer 3 progress

Hi [User Name],

Smi Expert from SimiSI would like to schedule a brief 15-20 minute 
meeting with you to discuss your simulation and next steps.

I'd like to review your positioning strategy and discuss next steps 
for your brand. Looking forward to catching up!

You can schedule a meeting directly using this link:
https://calendly.com/smi-expert

Or reply to this email to let them know what times work better for you.

— Smi Expert
SimiSI
```

**In-App Notification to User:**
- Type: `sme_meeting_request`
- Title: "Meeting Request"
- Body: "Smi Expert has requested to schedule a meeting with you."
- Link: `/notifications/sme-meeting/REQ123456`

---

## Scenario 2: User Schedules Meeting

### From User Dashboard (Frontend)

**Step 1:** User sees notification or checks email  
**Step 2:** User clicks "Schedule Meeting" or Calendly link  
**Step 3:** User selects time slot: **Dec 20, 2024 at 2:00 PM**  
**Step 4:** User clicks "Confirm" (or confirms in Calendly)

### Backend Code (Python)

```python
from datetime import datetime
from app.services import sme_meeting_service

result = sme_meeting_service.respond_to_meeting_request(
    request_id='REQ123456',
    user_id='USER0001',
    status='scheduled',
    scheduled_time=datetime(2024, 12, 20, 14, 0, 0),
    notes='Looking forward to our meeting!'
)

if result['status'] == 'updated':
    # Success - meeting scheduled
    pass
else:
    # Error
    error_msg = result['message']
```

### What Happens

**Database - sme_meeting_requests Updated:**
```sql
UPDATE sme_meeting_requests 
SET status = 'scheduled',
    scheduled_at = '2024-12-20 14:00:00',
    response_at = NOW(),
    response_notes = 'Looking forward to our meeting!'
WHERE id = 'REQ123456';
```

**Database - sme_scheduled_meetings Created:**
```sql
INSERT INTO sme_scheduled_meetings (
    id, request_id, sme_id, user_id, 
    scheduled_time, confirmed_at, notes
) VALUES (
    'MTG789012', 'REQ123456', 'SMEID001', 'USER0001',
    '2024-12-20 14:00:00', NOW(), 'Looking forward to our meeting!'
);
```

**In-App Notification to SME:**
- Type: `sme_meeting_scheduled`
- Title: "Meeting Confirmed"
- Body: "Your meeting has been scheduled for December 20, 2024 at 2:00 PM."
- Link: `/notifications/sme-meeting/REQ123456`

---

## Scenario 3: User Declines Meeting

### From User Dashboard (Frontend)

**Step 1:** User sees meeting request  
**Step 2:** User clicks "Decline" button  
**Step 3:** User optionally provides reason  
**Step 4:** User clicks "Send" to confirm decline

### Backend Code (Python)

```python
from app.services import sme_meeting_service

result = sme_meeting_service.respond_to_meeting_request(
    request_id='REQ123456',
    user_id='USER0001',
    status='declined',
    notes='Too busy this week - can we reschedule for next month?'
)

if result['status'] == 'updated':
    # Decline recorded
    pass
```

### What Happens

**Database - sme_meeting_requests Updated:**
```sql
UPDATE sme_meeting_requests 
SET status = 'declined',
    response_at = NOW(),
    response_notes = 'Too busy this week - can we reschedule for next month?'
WHERE id = 'REQ123456';
```

**In-App Notification to SME:**
- Type: `sme_meeting_declined`
- Title: "Meeting Request Declined"
- Body: "The user declined your meeting request. Reason: Too busy this week - can we reschedule for next month?"
- Link: `/notifications/sme-meeting/REQ123456`

---

## Scenario 4: SME Configures Scheduling URL

### From SME Profile Settings

**Step 1:** SME navigates to Settings → Integrations  
**Step 2:** SME enters Calendly or Cal.com link  
**Step 3:** SME clicks "Save"

### Backend Code (Python)

```python
from app.services import sme_meeting_service

result = sme_meeting_service.update_sme_scheduling_url(
    'SMEID001',
    'https://calendly.com/smi-expert/15-min'
)

if result['status'] == 'updated':
    # URL updated
    url = result['scheduling_url']
```

### Database Update

```sql
UPDATE simi_smes 
SET scheduling_url = 'https://calendly.com/smi-expert/15-min',
    updated_at = NOW()
WHERE id = 'SMEID001';
```

---

## Scenario 5: SME Views All Pending Requests

### From SME Console Dashboard

**API Call:**
```
GET /api/sme/meeting-requests
```

### Backend Code (Python)

```python
from app.services import sme_meeting_service

requests = sme_meeting_service.get_sme_meeting_requests(
    sme_id='SMEID001',
    limit=50
)

for req in requests:
    print(f"Request {req['id']} to {req['sme_name']}: {req['status']}")
    # Request REQ123456 to John Doe: scheduled
    # Request REQ789012 to Jane Smith: sent
    # Request REQ345678 to Bob Johnson: declined
```

### Response

```json
{
  "meeting_requests": [
    {
      "id": "REQ123456",
      "sme_id": "SMEID001",
      "sme_name": "Smi Expert",
      "user_id": "USER0001",
      "subject": "Let's discuss your Layer 3 progress",
      "message_text": "I'd like to review...",
      "scheduling_url": "https://calendly.com/smi-expert",
      "status": "scheduled",
      "scheduled_at": "2024-12-20T14:00:00",
      "created_at": "2024-11-30T10:15:30",
      "updated_at": "2024-11-30T11:45:00"
    },
    {
      "id": "REQ789012",
      "sme_id": "SMEID001",
      "sme_name": "Smi Expert",
      "user_id": "USER0002",
      "subject": "Follow-up meeting",
      "message_text": "Would love to touch base...",
      "scheduling_url": "https://calendly.com/smi-expert",
      "status": "sent",
      "scheduled_at": null,
      "created_at": "2024-11-30T10:30:00",
      "updated_at": "2024-11-30T10:30:00"
    }
  ],
  "total": 2
}
```

---

## Scenario 6: User Views All Received Meeting Requests

### From User Dashboard

**API Call:**
```
GET /api/sme-advisor/meeting-requests
```

### Backend Code (Python)

```python
from app.services import sme_meeting_service

requests = sme_meeting_service.get_user_meeting_requests(
    user_id='USER0001'
)

pending = [r for r in requests if r['status'] == 'sent']
scheduled = [r for r in requests if r['status'] == 'scheduled']

print(f"Pending: {len(pending)}")
print(f"Scheduled: {len(scheduled)}")
```

---

## Scenario 7: Query Scheduled Meetings

### For Calendar Display or Export

```python
from app.services import sme_meeting_service
from datetime import datetime, timedelta

# Get all meetings for SME in next 30 days
upcoming = sme_meeting_service.get_scheduled_meetings(
    sme_id='SMEID001'
)

for meeting in upcoming:
    if datetime.fromisoformat(meeting['scheduled_time']) < datetime.utcnow() + timedelta(days=30):
        print(f"Meeting with {meeting['sme_name']} on {meeting['scheduled_time']}")
```

---

## Scenario 8: Email Template Selection

### SME Chooses Template

```python
from app.services import sme_meeting_service

# Get available templates
templates = sme_meeting_service.get_meeting_templates()

# Use intro template
intro = templates['intro']
print(f"Subject: {intro['subject']}")
print(f"Body: {intro['body']}")

# Send using template
result = sme_meeting_service.send_meeting_request(
    sme_id='SMEID001',
    user_id='USER0001',
    subject=intro['subject'],
    message_text=intro['body'] + "\n\nSome personalization here..."
)
```

**Available Templates:**

1. **Intro:**
   ```
   Subject: Let's Connect!
   Body: I'd love to chat about your simulation and how we can help 
   you reach your goals. Let's set up a quick 15-20 minute call.
   ```

2. **Followup:**
   ```
   Subject: Following Up
   Body: I wanted to follow up on our previous conversation and see 
   how I can support you moving forward. Would you have time for a brief meeting?
   ```

3. **Urgent:**
   ```
   Subject: Time-Sensitive Discussion
   Body: I have some important updates regarding your simulation that 
   I'd like to discuss with you in person. Can we schedule a quick call?
   ```

---

## Database Queries

### Get All Meeting Requests for an SME

```sql
SELECT * FROM sme_meeting_requests 
WHERE sme_id = 'SMEID001'
ORDER BY created_at DESC;
```

### Get Scheduled Meetings in Next 7 Days

```sql
SELECT m.*, r.subject, r.message_text
FROM sme_scheduled_meetings m
JOIN sme_meeting_requests r ON m.request_id = r.id
WHERE m.scheduled_time BETWEEN NOW() AND DATE_ADD(NOW(), INTERVAL 7 DAY)
ORDER BY m.scheduled_time ASC;
```

### Get Confirmation Rate for an SME

```sql
SELECT 
    COUNT(*) as total_sent,
    SUM(CASE WHEN status = 'scheduled' THEN 1 ELSE 0 END) as confirmed,
    SUM(CASE WHEN status = 'declined' THEN 1 ELSE 0 END) as declined,
    ROUND(100 * SUM(CASE WHEN status = 'scheduled' THEN 1 ELSE 0 END) / COUNT(*), 1) as confirmation_rate
FROM sme_meeting_requests
WHERE sme_id = 'SMEID001';
```

---

## Error Handling Examples

### Try-Catch Pattern

```python
from app.services import sme_meeting_service

try:
    result = sme_meeting_service.send_meeting_request(
        sme_id='SMEID001',
        user_id='INVALID_USER',  # This will fail
        subject='Meeting',
        message_text='Hi'
    )
    
    if result['status'] == 'error':
        # Handle error gracefully
        error_msg = result['message']
        print(f"Error: {error_msg}")
        # Output: Error: User is not assigned to this SME
    else:
        # Success
        request_id = result['request_id']
        
except Exception as e:
    # Handle unexpected errors
    print(f"Unexpected error: {e}")
```

### Common Error Messages

| Error | Cause | Solution |
|-------|-------|----------|
| "SME not found" | Invalid sme_id | Verify SME ID |
| "SME is not active" | SME status is inactive | Activate SME |
| "User not found" | Invalid user_id | Verify user ID |
| "User is not assigned to this SME" | User not in SME's caseload | Assign user to SME |
| "Meeting request not found" | Invalid request_id | Verify request ID |
| "Meeting request is not pending" | Already responded to | Cannot respond twice |

---

## Testing Examples

### Unit Test

```python
def test_send_meeting_request():
    from app.services import sme_meeting_service
    
    result = sme_meeting_service.send_meeting_request(
        sme_id='SMEID001',
        user_id='USER0001',
        subject='Test Meeting',
        message_text='This is a test'
    )
    
    assert result['status'] == 'sent'
    assert 'request_id' in result
    assert result['request_id'] is not None

def test_respond_to_meeting():
    from datetime import datetime, timedelta
    from app.services import sme_meeting_service
    
    # First send a request
    send_result = sme_meeting_service.send_meeting_request(
        sme_id='SMEID001',
        user_id='USER0001',
        subject='Test',
        message_text='Test'
    )
    request_id = send_result['request_id']
    
    # Then respond to it
    response_result = sme_meeting_service.respond_to_meeting_request(
        request_id=request_id,
        user_id='USER0001',
        status='scheduled',
        scheduled_time=datetime.utcnow() + timedelta(days=5)
    )
    
    assert response_result['status'] == 'updated'
```

---

## Integration Examples

### With User Dashboard

```javascript
// Fetch pending meeting requests
async function getPendingMeetingRequests() {
    const response = await fetch('/api/sme-advisor/meeting-requests');
    const data = await response.json();
    return data.meeting_requests;
}

// Schedule a meeting
async function scheduleMeeting(requestId, scheduledTime, notes) {
    const response = await fetch(
        `/api/sme-advisor/meeting-requests/${requestId}/schedule`,
        {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                scheduled_time: scheduledTime.toISOString(),
                notes: notes
            })
        }
    );
    return await response.json();
}

// Decline a meeting
async function declineMeeting(requestId, reason) {
    const response = await fetch(
        `/api/sme-advisor/meeting-requests/${requestId}/decline`,
        {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ notes: reason })
        }
    );
    return await response.json();
}
```

### With SME Console

```javascript
// Send meeting request
async function sendMeetingRequest(userId, subject, messageText) {
    const response = await fetch(
        `/api/sme/users/${userId}/send-meeting-request`,
        {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                subject: subject,
                message_text: messageText
            })
        }
    );
    return await response.json();
}

// Get meeting templates
async function getTemplates() {
    const response = await fetch('/api/sme/meeting-templates');
    return await response.json();
}
```

---

## Monitoring & Analytics

### Track Meeting Request Metrics

```python
from app.models import SmeMeetingRequest, SmeScheduledMeeting
from datetime import datetime, timedelta

# Meeting requests sent today
today_requests = SmeMeetingRequest.query.filter(
    SmeMeetingRequest.created_at >= datetime.utcnow().replace(hour=0, minute=0, second=0),
    SmeMeetingRequest.sme_id == 'SMEID001'
).count()

# Confirmation rate
all_requests = SmeMeetingRequest.query.filter_by(sme_id='SMEID001').all()
scheduled = sum(1 for r in all_requests if r.status == 'scheduled')
confirmation_rate = (scheduled / len(all_requests) * 100) if all_requests else 0

# Average response time
response_times = []
for req in all_requests:
    if req.response_at:
        delta = (req.response_at - req.created_at).total_seconds() / 3600
        response_times.append(delta)
avg_response_hours = sum(response_times) / len(response_times) if response_times else 0

print(f"Today's requests: {today_requests}")
print(f"Confirmation rate: {confirmation_rate:.1f}%")
print(f"Avg response time: {avg_response_hours:.1f} hours")
```

---

**Version:** 1.0  
**Last Updated:** 2026-11-30  
**Status:** Complete ✅
