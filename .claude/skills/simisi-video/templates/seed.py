"""Seed fictional demo data through the real routes and services, in an
in-memory SQLite app. No server, no network, no real email. capture.py imports
this module and uses app / client / login / serve and the ids below.

Copy to .ds_tmp/<slug>/seed.py and fill in the TODO section. Rules:
- Every name, company, email and figure is fictional (use *.example domains).
- Create data the way a user would: client.post to the real API routes, or the
  service functions the routes call (the matching test_*.py shows how).
- Stub anything that would leave the machine (email, Stripe, Apollo, BLS...).
"""
import os
import random
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
os.environ.setdefault('SECRET_KEY', 'video-only-secret-key-1234567890')

import requests  # noqa: E402
requests.post = requests.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network'))

from cryptography.fernet import Fernet  # noqa: E402
from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402
from utils.id_gen import generate_id  # noqa: E402

app = create_app('testing')
app.config.update(SQLALCHEMY_DATABASE_URI='sqlite:///:memory:', ENCRYPTION_KEY=Fernet.generate_key().decode(),
                  SERVER_NAME=None)
ctx = app.app_context()
ctx.push()
db.create_all()
from flask import g  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.profile import UserProfile  # noqa: E402

# Outbound email off (add any other senders the flow touches).
import app.services.email_service as es  # noqa: E402
for _name in dir(es):
    if _name.startswith('send_'):
        setattr(es, _name, lambda *a, **k: None)

random.seed(11)
now = datetime.utcnow()
client = app.test_client()


def user(email, name, admin=False, **profile):
    u = User(id=generate_id(), email=email, full_name=name, password_hash='x', is_admin=admin, email_verified=True,
             onboarding_completed_at=now)
    db.session.add(u)
    db.session.flush()
    db.session.add(UserProfile(user_id=u.id, username=email.split('@')[0].replace('.', '-')[:30], display_name=name,
                               **profile))
    db.session.commit()
    return u


def login(uid):
    """Act as this user for the next requests (None = signed out)."""
    g.pop('_login_user', None)
    with client.session_transaction() as s:
        s.clear()
        if uid:
            s['_user_id'], s['_fresh'] = uid, True


def serve(route, req):
    """Playwright route handler: answer http://simisi.test/... from the test client."""
    from urllib.parse import urlsplit
    try:
        if any(h in req.url for h in ('cdn.jsdelivr.net', 'fonts.googleapis.com', 'fonts.gstatic.com')):
            return route.continue_()
        if 'js.stripe.com' in req.url:
            return route.fulfill(status=200, body='window.Stripe=function(){return{elements:function(){return{create:'
                                 'function(){return{mount:function(){},on:function(){}}}}}}}};',
                                 headers={'content-type': 'application/javascript'})
        u = urlsplit(req.url)
        if u.netloc != 'simisi.test':
            return route.abort()
        if u.path.startswith('/static/media/') and u.path.endswith('.mp4'):
            return route.fulfill(status=204, body='')      # no byte ranges here; videos are not captured
        r = client.open(u.path + ('?' + u.query if u.query else ''), method=req.method, data=req.post_data_buffer,
                        headers={'Content-Type': req.headers.get('content-type', '')})
        return route.fulfill(status=r.status_code,
                             headers={k: v for k, v in r.headers.items() if k.lower() != 'content-length'},
                             body=r.get_data())
    except Exception:
        import traceback
        traceback.print_exc()
        return route.abort()


# ── TODO: the demo world ────────────────────────────────────────────────────
# DEMO = user('maya.torres@example.com', 'Maya Torres')
# login(DEMO.id)
# client.post('/api/...', json={...})
# Export the ids capture.py needs as module-level names.
