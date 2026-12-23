"""The only file that touches the rest of SimiSI. Subclass Adapters and fill in what exists.

A method left as it is reports "not connected". The agent then says so instead of guessing.
Return plain dicts whose keys match COLUMNS. Dates are datetime.date or 'YYYY-MM-DD'.
Use user IDs only: no names, emails or resume text leave the database through these methods.
"""

COLUMNS = {
    "signups": "week_start,channel,visitors,signups,activated,spend",
    "users": "user_id,cohort,signup,resume,zones,bio,simulation,workshop_invited,workshop_completed,nps",
    "customers": "user_id,signup,activated,first_paid,paid_simulations,zones_simulated,coaching_sessions,first_result,last_contact",
}


class NotConnected(Exception):
    pass


class Adapters:
    # --- Data the reports read (read-only) ---
    def signups(self):
        """One row per Monday-start week and channel."""
        raise NotConnected("Weekly signups are not connected to the SimiSI database yet")

    def users(self):
        """One row per user, with the date each onboarding step was finished."""
        raise NotConnected("Onboarding data is not connected to the SimiSI database yet")

    def customers(self):
        """One row per user, with payment and result dates."""
        raise NotConnected("Payment data is not connected to the SimiSI database yet")

    # --- Actions that run only after an admin approves a draft. Return a short note for the log. ---
    def send_email(self, to, subject, body, idempotency_key):
        raise NotConnected("Approved. Email sending is not connected, so copy the text and send it yourself")

    def publish_article(self, title, markdown, approved_by, idempotency_key):
        raise NotConnected("Approved. Publishing is not connected, so copy the text into the Journal")
