"""Who the employees are, what the buttons do, and which tools each one gets."""

T = lambda label, text, web=False: {"label": label, "text": text, "web": web}
FREE = T("Something else", "Do what the brief asks, within your role.", True)

AGENTS = {
    "growth": {
        "title": "Growth & Marketing Lead", "stage": "Acquire", "folder": "simisi-growth-marketing-lead",
        "job": "Brings in new free signups through content, pages and tests.",
        "reports": ["signup_report", "ab_test_plan", "ab_test_result"], "data": ["signups"],
        "tasks": {
            "weekly-report": T("Weekly growth report", "Produce the growth report for the latest complete week."),
            "content": T("Draft content", "Draft a batch of three LinkedIn posts for the audience or theme in the brief. Save each as its own social draft.", True),
            "page": T("Improve a page", "Review the SimiSI page named in the brief (home page if none) and draft better copy, with before, after and the metric it should move.", True),
            "other": FREE}},
    "sales": {
        "title": "Partnerships & Corporate Sales Lead", "stage": "Scale", "folder": "simisi-partnerships-sales-lead",
        "job": "Wins employers, education partners and sponsors.",
        "reports": ["pipeline_report", "quote"], "data": ["deals", "rate_approvals"],
        "tasks": {
            "pipeline": T("Pipeline report", "Produce the pipeline report and draft a follow-up for each overdue action that needs a message."),
            "accounts": T("Find accounts", "Research five employers or education partners that fit the brief and have a dated reason to talk now. Save one report with an account brief for each.", True),
            "proposal": T("Write a proposal", "Write a Transition Package proposal for the account in the brief. Price it only from approved rates.", True),
            "other": FREE}},
    "onboarding": {
        "title": "Onboarding & Workshop Lead", "stage": "Activate", "folder": "simisi-onboarding-workshop-lead",
        "job": "Gets each new user to a first simulation.",
        "reports": ["activation_report", "cohort_plan"], "data": ["users"],
        "tasks": {
            "activation": T("Activation report", "Produce the activation report, name the step that loses most people, and draft one help email for that step as a campaign draft."),
            "session": T("Prepare a workshop", "Prepare a complete session pack for the workshop in the brief."),
            "other": FREE}},
    "coaching": {
        "title": "Coaching & Agent Enablement Lead", "stage": "Convert", "folder": "simisi-coaching-enablement-lead",
        "job": "Helps members get a first result and decide to pay.",
        "reports": ["conversion_report", "offer_consulting", "offer_group"], "data": ["customers"],
        "tasks": {
            "conversion": T("Conversion report", "Produce the conversion report and an ordered list of who to coach next."),
            "brief": T("Prepare a coaching session", "Prepare a coaching brief for the member described in the brief, and check that the plan adds up.", True),
            "other": FREE}},
    "ambassador": {
        "title": "Ambassador desk", "stage": "Refer", "folder": "simisi-ambassador",
        "job": "Prepares introductions and keeps the commission register.",
        "reports": ["introductions_report"], "data": ["introductions"],
        "tasks": {
            "register": T("Check the register", "Run the introduction register, list what is missing, and summarize commission states."),
            "intro": T("Draft an introduction", "Draft the introduction described in the brief, with the commission disclosed. Use the ambassador draft kind."),
            "other": FREE}},
    "events": {
        "title": "Event Organizer", "stage": "Connect", "folder": "simisi-event-organizer",
        "job": "Arranges one-to-one meetings and writes the daily article.",
        "reports": ["meetings_report", "pick_topic"], "data": ["meetings"],
        "tasks": {
            "article": T("Today's article", "Pick today's topic with pick_topic, research it, and save the article as an article draft, without the claim list. Save the claim list as a separate report.", True),
            "meetings": T("Meetings and follow-ups", "Run the meetings report and draft a message for each person who needs one."),
            "other": FREE}},
}

# Registers that admins keep by hand: columns, and the column that identifies a row
REGISTERS = {
    "deals": ("Deals", "id,account,segment,stage,seats,rate,rate_source,probability,inquiry_date,quote_sent,last_contact,next_step,next_date,owner", "id"),
    "rate_approvals": ("Approved rates", "id,account,package,rate,discount,approved_by,approved_on", "id"),
    "introductions": ("Introductions", "id,date,ambassador,client,contact,product,part_played,disclosed,status,close_date,payment_cleared,refund_end,net_revenue", "id"),
    "commission_rates": ("Commission rates", "product,rate", "product"),
    "meetings": ("Meetings", "id,person_id,type,joined,teammate,meeting_date,status,outcome,next_step,next_owner,next_due,next_done", "id"),
}

DRAFT_KINDS = {  # kind: publishing check type (None = internal, no approval)
    "report": None, "article": "article", "email": "email", "campaign": "campaign",
    "ambassador": "ambassador", "proposal": "proposal", "social": "email", "page": "page",
}

SETTINGS = {  # name: (label, starting value, help)
    "enabled": ("AI team is on", "off", "on or off"),
    "model": ("Claude model", "", "API model name, for example from the Claude models page"),
    "price_in": ("Input price, USD per million tokens", "", "From the Claude pricing page, for the model above"),
    "price_out": ("Output price, USD per million tokens", "", "From the Claude pricing page"),
    "price_search": ("Web search price, USD per 1,000", "", "From the Claude pricing page"),
    "cap_run": ("Most a single run may cost, USD", "", "Runs do not start while this is blank"),
    "cap_month": ("Most all runs may cost per month, USD", "", "Runs do not start while this is blank"),
    "max_searches": ("Web searches per request", "5", "0 turns web research off"),
    "max_turns": ("Steps per run", "30", "Safety limit"),
    "max_tokens": ("Longest single answer, tokens", "12000", ""),
    "web_search_type": ("Web search tool version", "web_search_20250305", "Change only if the API docs say so"),
    "web_fetch_type": ("Web fetch tool version", "web_fetch_20250910", "Change only if the API docs say so"),
    "timezone": ("Time zone", "America/Los_Angeles", ""),
    "attribution_days": ("Ambassador attribution period, days", "", "From the signed agreement"),
    "conversion_target": ("Free-to-paid target, 0 to 1", "0.35", "Shown on the careers page"),
    "user_goal": ("User goal", "1000", "Shown on the careers page"),
}
