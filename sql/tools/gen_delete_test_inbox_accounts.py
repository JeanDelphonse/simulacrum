"""Generate sql/tools/delete_test_inbox_accounts.sql: the reviewed single-user
delete_user.sql, applied to every deactivated account on a test-automation
inbox domain (Mailosaur, MailSlurp, Testmail, Mailtrap, Inbucket).

Everything delete_user.sql keeps (audit logs, consents, payment and partner
financial records, the global opt-out list) is kept here too; only the
"which user" part changes: `= @uid` becomes `IN (SELECT id FROM zz_del_users)`.

    python sql/tools/gen_delete_test_inbox_accounts.py
"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, 'delete_user.sql')
OUT = os.path.join(HERE, 'delete_test_inbox_accounts.sql')

# Only deactivated accounts on test-inbox domains (utils/validators.py list).
DOMAINS = ('mailosaur.net', 'mailosaur.io', 'mailslurp.com', 'mailslurp.net', 'mailslurp.biz',
           'testmail.app', 'mailtrap.io', 'inbucket.org')
MATCH = ' OR '.join("LOWER(email) LIKE '%%@%s' OR LOWER(email) LIKE '%%.%s'" % (d, d) for d in DOMAINS)
TARGET = '(%s) AND deleted_at IS NOT NULL' % MATCH
IN_USERS = 'IN (SELECT id FROM zz_del_users)'

sql = open(SRC, encoding='utf-8').read()

# 1. Header: who this deletes, and the preview of accounts.
head_end = sql.index("SET @email := ")
stop_line = '-- Stop here if user_id is NULL (no such email) or orgs_they_admin > 0.\n'
body_start = sql.index(stop_line) + len(stop_line)
header = """-- delete_test_inbox_accounts.sql — permanently delete the DEACTIVATED accounts
-- registered with test-automation inboxes (Mailosaur, MailSlurp, Testmail,
-- Mailtrap, Inbucket) and everything that is theirs.
-- Generated from sql/tools/delete_user.sql by gen_delete_test_inbox_accounts.py:
-- same tables, same KEPT rows, applied to a set of accounts instead of one.
--
-- BEFORE RUNNING
--   1. Back up the database (cPanel > Backup, or phpMyAdmin > Export).
--   2. Run the whole file in one session (phpMyAdmin SQL tab).
--   3. Check the account list and preview counts it prints. The transaction
--      ends with ROLLBACK: when they look right, change that line to COMMIT
--      and run the file again.
--
-- Only accounts that are BOTH on a test-inbox domain AND already deactivated
-- (users.deleted_at set) are touched. An account on these domains that is
-- still active is left alone: deactivate it first if it should go.
--
""" + sql[sql.index('-- KEPT ON PURPOSE'):head_end]
pick = """DROP TABLE IF EXISTS zz_del_users;
CREATE TABLE zz_del_users (id VARCHAR(9) PRIMARY KEY)
  SELECT id FROM users WHERE %s;
SELECT u.id, u.full_name, u.email, u.created_at, u.deleted_at
  FROM users u WHERE u.id %s ORDER BY u.created_at;
SELECT COUNT(*) AS accounts_to_delete,
       (SELECT COUNT(*) FROM corporate_accounts WHERE admin_user_id %s) AS orgs_they_admin
  FROM zz_del_users;
-- Stop here if accounts_to_delete is 0 or orgs_they_admin > 0.
""" % (TARGET, IN_USERS, IN_USERS)
body = sql[body_start:]

# 2. The one clause that compares to the user's email.
body = body.replace(
    "LOWER(invite_email) = LOWER((SELECT email FROM users WHERE id = @uid))",
    "LOWER(invite_email) IN (SELECT LOWER(email) FROM users WHERE id %s)" % IN_USERS)
# 3. Every other reference to the one user.
body = re.sub(r'=\s*@uid\b', IN_USERS, body)
left = re.findall(r'@uid', body)
assert not left, 'unhandled @uid references: %d' % len(left)
# 4. Tidy up the helper table at the end too.
body = body.rstrip() + '\nDROP TABLE IF EXISTS zz_del_users;\n'

open(OUT, 'w', encoding='utf-8', newline='\n').write(header + pick + body)
print('wrote', OUT)
