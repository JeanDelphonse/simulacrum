-- delete_test_inbox_accounts.sql — permanently delete the DEACTIVATED accounts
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
-- KEPT ON PURPOSE (not deleted):
--   audit_logs               audit trail (kept as evidence)
--   resume_consents          consent records must survive deletion (FR-TOS-09)
--   payment_records          financial record (tax / chargebacks)
--   commissions              partner financial record
--   partner_payouts          partner financial record
--   admin_access_audit       admin access audit trail
--   integration_audit_log    admin audit trail
--   feature_changes          admin audit trail
--   email_suppressions       global opt-out list: an opt-out must outlive the account
-- Other users' rows that merely mention this user as the actor (created_by,
-- decided_by, granted_by …) are kept with that column set to NULL.
-- If the user is the admin of a corporate account, that organisation and its
-- other members are NOT deleted — reassign it first (Admin > Organizations).
--
-- FILES ON DISK are not touched by SQL: resumes, avatars, videos and QR images
-- under the uploads folder. Remove them separately.

DROP TABLE IF EXISTS zz_del_users;
CREATE TABLE zz_del_users (id VARCHAR(9) PRIMARY KEY)
  SELECT id FROM users WHERE (LOWER(email) LIKE '%@mailosaur.net' OR LOWER(email) LIKE '%.mailosaur.net' OR LOWER(email) LIKE '%@mailosaur.io' OR LOWER(email) LIKE '%.mailosaur.io' OR LOWER(email) LIKE '%@mailslurp.com' OR LOWER(email) LIKE '%.mailslurp.com' OR LOWER(email) LIKE '%@mailslurp.net' OR LOWER(email) LIKE '%.mailslurp.net' OR LOWER(email) LIKE '%@mailslurp.biz' OR LOWER(email) LIKE '%.mailslurp.biz' OR LOWER(email) LIKE '%@testmail.app' OR LOWER(email) LIKE '%.testmail.app' OR LOWER(email) LIKE '%@mailtrap.io' OR LOWER(email) LIKE '%.mailtrap.io' OR LOWER(email) LIKE '%@inbucket.org' OR LOWER(email) LIKE '%.inbucket.org') AND deleted_at IS NOT NULL;
SELECT u.id, u.full_name, u.email, u.created_at, u.deleted_at
  FROM users u WHERE u.id IN (SELECT id FROM zz_del_users) ORDER BY u.created_at;
SELECT COUNT(*) AS accounts_to_delete,
       (SELECT COUNT(*) FROM corporate_accounts WHERE admin_user_id IN (SELECT id FROM zz_del_users)) AS orgs_they_admin
  FROM zz_del_users;
-- Stop here if accounts_to_delete is 0 or orgs_they_admin > 0.

-- Helper tables (snapshots of the ids to delete). Created before the
-- transaction because CREATE TABLE commits implicitly in MySQL.
DROP TABLE IF EXISTS zz_del_sims;
DROP TABLE IF EXISTS zz_del_actions;
DROP TABLE IF EXISTS zz_del_contacts;
DROP TABLE IF EXISTS zz_del_bio;
DROP TABLE IF EXISTS zz_del_mail;
DROP TABLE IF EXISTS zz_del_cycles;
DROP TABLE IF EXISTS zz_del_queue;
DROP TABLE IF EXISTS zz_del_steps;
DROP TABLE IF EXISTS zz_del_layers;
DROP TABLE IF EXISTS zz_del_streams;
DROP TABLE IF EXISTS zz_del_runs;
DROP TABLE IF EXISTS zz_del_plans;
DROP TABLE IF EXISTS zz_del_chatsess;
DROP TABLE IF EXISTS zz_del_pchats;
DROP TABLE IF EXISTS zz_del_convos;
DROP TABLE IF EXISTS zz_del_shares;
DROP TABLE IF EXISTS zz_del_advisor;
DROP TABLE IF EXISTS zz_del_collabs;
DROP TABLE IF EXISTS zz_del_posts;
DROP TABLE IF EXISTS zz_del_comments;
DROP TABLE IF EXISTS zz_del_partner;
DROP TABLE IF EXISTS zz_del_enroll;
DROP TABLE IF EXISTS zz_del_resumes;
DROP TABLE IF EXISTS zz_del_seats;
DROP TABLE IF EXISTS zz_del_csess;
DROP TABLE IF EXISTS zz_del_smesess;
DROP TABLE IF EXISTS zz_del_goals;
DROP TABLE IF EXISTS zz_del_ventures;
DROP TABLE IF EXISTS zz_del_ccases;
DROP TABLE IF EXISTS zz_del_spages;
DROP TABLE IF EXISTS zz_del_vartifacts;
DROP TABLE IF EXISTS zz_del_findings;
DROP TABLE IF EXISTS zz_del_members;
DROP TABLE IF EXISTS zz_del_voutreach;
DROP TABLE IF EXISTS zz_del_preview;
CREATE TABLE zz_del_sims (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_actions (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_contacts (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_bio (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_mail (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_cycles (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_queue (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_steps (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_layers (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_streams (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_runs (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_plans (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_chatsess (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_pchats (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_convos (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_shares (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_advisor (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_collabs (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_posts (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_comments (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_partner (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_enroll (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_resumes (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_seats (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_csess (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_smesess (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_goals (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_ventures (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_ccases (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_spages (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_vartifacts (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_findings (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_members (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_voutreach (id CHAR(9) PRIMARY KEY);
CREATE TABLE zz_del_preview (tbl VARCHAR(64) PRIMARY KEY, rows_to_delete INT);

START TRANSACTION;

INSERT INTO zz_del_sims SELECT id FROM simulations WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_actions SELECT id FROM agent_actions WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_contacts SELECT id FROM contacts WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_bio SELECT id FROM bio_pages WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_mail SELECT id FROM email_accounts WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_cycles SELECT id FROM layer6_cycles WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_queue SELECT id FROM layer6_action_queue WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_steps SELECT id FROM action_steps WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_layers SELECT id FROM simulation_layers WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_streams SELECT id FROM income_streams WHERE layer_id IN (SELECT id FROM zz_del_layers);
INSERT INTO zz_del_runs SELECT id FROM agent_runs WHERE user_id IN (SELECT id FROM zz_del_users) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_plans SELECT id FROM agent_plans WHERE user_id IN (SELECT id FROM zz_del_users) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_chatsess SELECT id FROM bio_chat_sessions WHERE user_id IN (SELECT id FROM zz_del_users) OR bio_page_id IN (SELECT id FROM zz_del_bio);
INSERT INTO zz_del_pchats SELECT id FROM platform_chats WHERE owner_user_id IN (SELECT id FROM zz_del_users) OR chatter_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_convos SELECT id FROM simi_conversations WHERE user_id IN (SELECT id FROM zz_del_users) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_shares SELECT id FROM agent_shares WHERE owner_user_id IN (SELECT id FROM zz_del_users) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_advisor SELECT id FROM advisor_access WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_collabs SELECT id FROM collaborations WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR invitee_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_posts SELECT id FROM blog_posts WHERE author_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_comments SELECT id FROM blog_comments WHERE user_id IN (SELECT id FROM zz_del_users) OR post_id IN (SELECT id FROM zz_del_posts);
INSERT INTO zz_del_partner SELECT id FROM referral_partners WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_enroll SELECT id FROM outreach_enrollments WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_resumes SELECT id FROM resumes WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_seats SELECT id FROM transition_seats WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_csess SELECT id FROM coaching_sessions WHERE seat_id IN (SELECT id FROM zz_del_seats);
INSERT INTO zz_del_smesess SELECT id FROM sme_sessions WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_goals SELECT id FROM goal_cards WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_ventures SELECT id FROM founder_venture WHERE owner_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_ccases SELECT id FROM concierge_case WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_spages SELECT id FROM startup_page WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_vartifacts SELECT id FROM venture_artifact WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_findings SELECT id FROM evaluation_finding WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_members SELECT id FROM venture_member WHERE user_id IN (SELECT id FROM zz_del_users) OR venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_voutreach SELECT id FROM venture_outreach_action WHERE venture_id IN (SELECT id FROM zz_del_ventures);

-- Preview: rows that will be deleted, per table.
INSERT INTO zz_del_preview SELECT 'email_logs', COUNT(*) FROM email_logs WHERE action_id IN (SELECT id FROM zz_del_actions) OR contact_id IN (SELECT id FROM zz_del_contacts) OR simulation_id IN (SELECT id FROM zz_del_sims) OR step_id IN (SELECT id FROM zz_del_steps);
INSERT INTO zz_del_preview SELECT 'layer6_outcomes', COUNT(*) FROM layer6_outcomes WHERE income_stream_id IN (SELECT id FROM zz_del_streams) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'layer6_execution_log', COUNT(*) FROM layer6_execution_log WHERE action_id IN (SELECT id FROM zz_del_actions) OR cycle_id IN (SELECT id FROM zz_del_cycles) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'action_steps', COUNT(*) FROM action_steps WHERE agent_action_id IN (SELECT id FROM zz_del_actions) OR parent_action_id IN (SELECT id FROM zz_del_queue) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'layer6_share_tokens', COUNT(*) FROM layer6_share_tokens WHERE cycle_id IN (SELECT id FROM zz_del_cycles) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'layer6_action_queue', COUNT(*) FROM layer6_action_queue WHERE agent_action_id IN (SELECT id FROM zz_del_actions) OR cycle_id IN (SELECT id FROM zz_del_cycles) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'income_streams', COUNT(*) FROM income_streams WHERE layer_id IN (SELECT id FROM zz_del_layers);
INSERT INTO zz_del_preview SELECT 'cycle_posterior_snapshots', COUNT(*) FROM cycle_posterior_snapshots WHERE cycle_id IN (SELECT id FROM zz_del_cycles) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'collab_activities', COUNT(*) FROM collab_activities WHERE collaboration_id IN (SELECT id FROM zz_del_collabs) OR collaborator_id IN (SELECT id FROM zz_del_users) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'artifact_versions', COUNT(*) FROM artifact_versions WHERE action_id IN (SELECT id FROM zz_del_actions) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'artifact_dependencies', COUNT(*) FROM artifact_dependencies WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR upstream_action_id IN (SELECT id FROM zz_del_actions);
INSERT INTO zz_del_preview SELECT 'advisor_notes', COUNT(*) FROM advisor_notes WHERE advisor_access_id IN (SELECT id FROM zz_del_advisor) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'user_feedback', COUNT(*) FROM user_feedback WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'sme_scheduled_meetings', COUNT(*) FROM sme_scheduled_meetings WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'simulation_visibility', COUNT(*) FROM simulation_visibility WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'simulation_videos', COUNT(*) FROM simulation_videos WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'simulation_layers', COUNT(*) FROM simulation_layers WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'prefill_corrections', COUNT(*) FROM prefill_corrections WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'layer6_momentum', COUNT(*) FROM layer6_momentum WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'layer6_cycles', COUNT(*) FROM layer6_cycles WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'layer6_configs', COUNT(*) FROM layer6_configs WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'collaborations', COUNT(*) FROM collaborations WHERE invitee_id IN (SELECT id FROM zz_del_users) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'blog_comment_likes', COUNT(*) FROM blog_comment_likes WHERE comment_id IN (SELECT id FROM zz_del_comments) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'artifact_bundles', COUNT(*) FROM artifact_bundles WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'ai_interactions', COUNT(*) FROM ai_interactions WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'agent_context', COUNT(*) FROM agent_context WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'agent_actions', COUNT(*) FROM agent_actions WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'advisor_access', COUNT(*) FROM advisor_access WHERE partner_id IN (SELECT id FROM zz_del_partner) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'user_profiles', COUNT(*) FROM user_profiles WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'sme_recommendations', COUNT(*) FROM sme_recommendations WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'sme_meeting_requests', COUNT(*) FROM sme_meeting_requests WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'simulations', COUNT(*) FROM simulations WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'referral_signups', COUNT(*) FROM referral_signups WHERE partner_id IN (SELECT id FROM zz_del_partner) OR referred_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'corporate_employees', COUNT(*) FROM corporate_employees WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'blog_likes', COUNT(*) FROM blog_likes WHERE post_id IN (SELECT id FROM zz_del_posts) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'blog_comments', COUNT(*) FROM blog_comments WHERE post_id IN (SELECT id FROM zz_del_posts) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'user_sessions', COUNT(*) FROM user_sessions WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'simi_messages', COUNT(*) FROM simi_messages WHERE conversation_id IN (SELECT id FROM zz_del_convos);
INSERT INTO zz_del_preview SELECT 'resumes', COUNT(*) FROM resumes WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'referral_partners', COUNT(*) FROM referral_partners WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'profile_inquiries', COUNT(*) FROM profile_inquiries WHERE profile_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'blog_reports', COUNT(*) FROM blog_reports WHERE reporter_user_id IN (SELECT id FROM zz_del_users) OR target_id IN (SELECT id FROM zz_del_comments) OR target_id IN (SELECT id FROM zz_del_posts);
INSERT INTO zz_del_preview SELECT 'blog_posts', COUNT(*) FROM blog_posts WHERE author_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'venture_suppression', COUNT(*) FROM venture_suppression WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'venture_step_event', COUNT(*) FROM venture_step_event WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'venture_plan_step', COUNT(*) FROM venture_plan_step WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'venture_outreach_action', COUNT(*) FROM venture_outreach_action WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'venture_member', COUNT(*) FROM venture_member WHERE user_id IN (SELECT id FROM zz_del_users) OR user_id IS NULL AND LOWER(invite_email) IN (SELECT LOWER(email) FROM users WHERE id IN (SELECT id FROM zz_del_users)) OR venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'venture_email_message', COUNT(*) FROM venture_email_message WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'venture_contact_access', COUNT(*) FROM venture_contact_access WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'venture_contact', COUNT(*) FROM venture_contact WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'venture_artifact', COUNT(*) FROM venture_artifact WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'venture_agent_output', COUNT(*) FROM venture_agent_output WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'user_integrations', COUNT(*) FROM user_integrations WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'user_guide_prefs', COUNT(*) FROM user_guide_prefs WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'user_feature_overrides', COUNT(*) FROM user_feature_overrides WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'user_events', COUNT(*) FROM user_events WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'user_discounts', COUNT(*) FROM user_discounts WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'user_discount_redemptions', COUNT(*) FROM user_discount_redemptions WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'user_connections', COUNT(*) FROM user_connections WHERE user_a_id IN (SELECT id FROM zz_del_users) OR user_b_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'transition_seats', COUNT(*) FROM transition_seats WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'transition_outcomes', COUNT(*) FROM transition_outcomes WHERE seat_id IN (SELECT id FROM zz_del_seats);
INSERT INTO zz_del_preview SELECT 'sync_runs', COUNT(*) FROM sync_runs WHERE account_id IN (SELECT id FROM zz_del_mail);
INSERT INTO zz_del_preview SELECT 'suppression_list', COUNT(*) FROM suppression_list WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'suggestion_blends', COUNT(*) FROM suggestion_blends WHERE share_id IN (SELECT id FROM zz_del_shares);
INSERT INTO zz_del_preview SELECT 'startup_slug_history', COUNT(*) FROM startup_slug_history WHERE startup_page_id IN (SELECT id FROM zz_del_spages);
INSERT INTO zz_del_preview SELECT 'startup_page_visit', COUNT(*) FROM startup_page_visit WHERE startup_page_id IN (SELECT id FROM zz_del_spages);
INSERT INTO zz_del_preview SELECT 'startup_page', COUNT(*) FROM startup_page WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'social_post_queue', COUNT(*) FROM social_post_queue WHERE artifact_id IN (SELECT id FROM zz_del_actions) OR simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'sme_turns', COUNT(*) FROM sme_turns WHERE session_id IN (SELECT id FROM zz_del_smesess);
INSERT INTO zz_del_preview SELECT 'sme_sessions', COUNT(*) FROM sme_sessions WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'sme_briefings', COUNT(*) FROM sme_briefings WHERE session_id IN (SELECT id FROM zz_del_smesess);
INSERT INTO zz_del_preview SELECT 'sme_access_log', COUNT(*) FROM sme_access_log WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'skill_suggestions', COUNT(*) FROM skill_suggestions WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'simulation_chat_messages', COUNT(*) FROM simulation_chat_messages WHERE session_id IN (SELECT id FROM zz_del_chatsess) OR simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'simi_conversations', COUNT(*) FROM simi_conversations WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'signing_documents', COUNT(*) FROM signing_documents WHERE action_id IN (SELECT id FROM zz_del_actions) OR simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'sender_signals', COUNT(*) FROM sender_signals WHERE account_id IN (SELECT id FROM zz_del_mail);
INSERT INTO zz_del_preview SELECT 'review_items', COUNT(*) FROM review_items WHERE account_id IN (SELECT id FROM zz_del_mail) OR contact_id IN (SELECT id FROM zz_del_contacts) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'reciprocity_ledger', COUNT(*) FROM reciprocity_ledger WHERE peer_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'published_pages', COUNT(*) FROM published_pages WHERE action_id IN (SELECT id FROM zz_del_actions) OR simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'prospect_research_runs', COUNT(*) FROM prospect_research_runs WHERE action_id IN (SELECT id FROM zz_del_actions) OR simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'proof_result', COUNT(*) FROM proof_result WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'proof_plan', COUNT(*) FROM proof_plan WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'platform_chats', COUNT(*) FROM platform_chats WHERE bio_page_id IN (SELECT id FROM zz_del_bio) OR chatter_user_id IN (SELECT id FROM zz_del_users) OR contact_id IN (SELECT id FROM zz_del_contacts) OR owner_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'platform_chat_messages', COUNT(*) FROM platform_chat_messages WHERE chat_id IN (SELECT id FROM zz_del_pchats);
INSERT INTO zz_del_preview SELECT 'plan_steps', COUNT(*) FROM plan_steps WHERE plan_id IN (SELECT id FROM zz_del_plans);
INSERT INTO zz_del_preview SELECT 'peer_invites', COUNT(*) FROM peer_invites WHERE owner_user_id IN (SELECT id FROM zz_del_users) OR peer_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'parameter_suggestions', COUNT(*) FROM parameter_suggestions WHERE peer_user_id IN (SELECT id FROM zz_del_users) OR share_id IN (SELECT id FROM zz_del_shares);
INSERT INTO zz_del_preview SELECT 'page_views', COUNT(*) FROM page_views WHERE session_id IN (SELECT id FROM zz_del_chatsess) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'outreach_sends', COUNT(*) FROM outreach_sends WHERE enrollment_id IN (SELECT id FROM zz_del_enroll) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'outreach_enrollments', COUNT(*) FROM outreach_enrollments WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'outcome_reports', COUNT(*) FROM outcome_reports WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'outcome_checkins', COUNT(*) FROM outcome_checkins WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'observability_flags', COUNT(*) FROM observability_flags WHERE run_id IN (SELECT id FROM zz_del_runs) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'notifications', COUNT(*) FROM notifications WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'notification_preferences', COUNT(*) FROM notification_preferences WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'layer_income_records', COUNT(*) FROM layer_income_records WHERE action_id IN (SELECT id FROM zz_del_actions) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'kajabi_products', COUNT(*) FROM kajabi_products WHERE action_id IN (SELECT id FROM zz_del_actions) OR artifact_id IN (SELECT id FROM zz_del_actions) OR simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'investor_update', COUNT(*) FROM investor_update WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'investor_target', COUNT(*) FROM investor_target WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'investor_link', COUNT(*) FROM investor_link WHERE startup_page_id IN (SELECT id FROM zz_del_spages) OR venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'investor_access', COUNT(*) FROM investor_access WHERE startup_page_id IN (SELECT id FROM zz_del_spages);
INSERT INTO zz_del_preview SELECT 'intro_path', COUNT(*) FROM intro_path WHERE connector_contact_id IN (SELECT id FROM zz_del_contacts) OR venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'integration_signals', COUNT(*) FROM integration_signals WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'integration_activity_log', COUNT(*) FROM integration_activity_log WHERE action_id IN (SELECT id FROM zz_del_actions) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'goal_cards', COUNT(*) FROM goal_cards WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'goal_card_agent_changes', COUNT(*) FROM goal_card_agent_changes WHERE goal_card_id IN (SELECT id FROM zz_del_goals);
INSERT INTO zz_del_preview SELECT 'founder_venture', COUNT(*) FROM founder_venture WHERE owner_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'founder_run_meta', COUNT(*) FROM founder_run_meta WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'founder_eval_cache', COUNT(*) FROM founder_eval_cache WHERE artifact_id IN (SELECT id FROM zz_del_vartifacts);
INSERT INTO zz_del_preview SELECT 'finding_rating', COUNT(*) FROM finding_rating WHERE finding_id IN (SELECT id FROM zz_del_findings) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'execution_runs', COUNT(*) FROM execution_runs WHERE obs_run_id IN (SELECT id FROM zz_del_runs) OR plan_id IN (SELECT id FROM zz_del_plans) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'evaluation_run', COUNT(*) FROM evaluation_run WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'evaluation_finding', COUNT(*) FROM evaluation_finding WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'email_campaigns', COUNT(*) FROM email_campaigns WHERE action_id IN (SELECT id FROM zz_del_actions) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'email_accounts', COUNT(*) FROM email_accounts WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'decision_right', COUNT(*) FROM decision_right WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'credit_redemptions', COUNT(*) FROM credit_redemptions WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'contacts', COUNT(*) FROM contacts WHERE source_action_id IN (SELECT id FROM zz_del_actions) OR source_cycle_id IN (SELECT id FROM zz_del_cycles) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'contact_invites', COUNT(*) FROM contact_invites WHERE contact_id IN (SELECT id FROM zz_del_contacts) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'contact_field_sources', COUNT(*) FROM contact_field_sources WHERE account_id IN (SELECT id FROM zz_del_mail) OR contact_id IN (SELECT id FROM zz_del_contacts);
INSERT INTO zz_del_preview SELECT 'contact_dnc_flags', COUNT(*) FROM contact_dnc_flags WHERE contact_id IN (SELECT id FROM zz_del_contacts);
INSERT INTO zz_del_preview SELECT 'contact_activities', COUNT(*) FROM contact_activities WHERE action_id IN (SELECT id FROM zz_del_actions) OR contact_id IN (SELECT id FROM zz_del_contacts) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'contact_account_links', COUNT(*) FROM contact_account_links WHERE account_id IN (SELECT id FROM zz_del_mail) OR contact_id IN (SELECT id FROM zz_del_contacts);
INSERT INTO zz_del_preview SELECT 'concierge_message', COUNT(*) FROM concierge_message WHERE (direction = 'founder' AND by_user_id IN (SELECT id FROM zz_del_users)) OR case_id IN (SELECT id FROM zz_del_ccases);
INSERT INTO zz_del_preview SELECT 'concierge_edit', COUNT(*) FROM concierge_edit WHERE case_id IN (SELECT id FROM zz_del_ccases);
INSERT INTO zz_del_preview SELECT 'concierge_case', COUNT(*) FROM concierge_case WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'compliance_profile', COUNT(*) FROM compliance_profile WHERE venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'compliance_events', COUNT(*) FROM compliance_events WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'coaching_sessions', COUNT(*) FROM coaching_sessions WHERE seat_id IN (SELECT id FROM zz_del_seats);
INSERT INTO zz_del_preview SELECT 'coaching_notes', COUNT(*) FROM coaching_notes WHERE session_id IN (SELECT id FROM zz_del_csess);
INSERT INTO zz_del_preview SELECT 'calibration_runs', COUNT(*) FROM calibration_runs WHERE action_id IN (SELECT id FROM zz_del_actions) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'bio_pages', COUNT(*) FROM bio_pages WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'bio_page_visits', COUNT(*) FROM bio_page_visits WHERE bio_page_id IN (SELECT id FROM zz_del_bio);
INSERT INTO zz_del_preview SELECT 'bio_page_likes', COUNT(*) FROM bio_page_likes WHERE bio_page_id IN (SELECT id FROM zz_del_bio) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'bio_chat_sessions', COUNT(*) FROM bio_chat_sessions WHERE bio_page_id IN (SELECT id FROM zz_del_bio) OR contact_id IN (SELECT id FROM zz_del_contacts) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'bio_chat_messages', COUNT(*) FROM bio_chat_messages WHERE session_id IN (SELECT id FROM zz_del_chatsess);
INSERT INTO zz_del_preview SELECT 'bio_access_rules', COUNT(*) FROM bio_access_rules WHERE owner_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'bio_access_requests', COUNT(*) FROM bio_access_requests WHERE owner_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'bio_access_grants', COUNT(*) FROM bio_access_grants WHERE owner_user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'bayesian_posteriors', COUNT(*) FROM bayesian_posteriors WHERE simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'artifact_units', COUNT(*) FROM artifact_units WHERE artifact_id IN (SELECT id FROM zz_del_actions) OR contact_id IN (SELECT id FROM zz_del_contacts);
INSERT INTO zz_del_preview SELECT 'artifact_actions', COUNT(*) FROM artifact_actions WHERE artifact_id IN (SELECT id FROM zz_del_actions);
INSERT INTO zz_del_preview SELECT 'alignment_response', COUNT(*) FROM alignment_response WHERE member_id IN (SELECT id FROM zz_del_members) OR venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'agent_shares', COUNT(*) FROM agent_shares WHERE owner_user_id IN (SELECT id FROM zz_del_users) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'agent_runs', COUNT(*) FROM agent_runs WHERE action_id IN (SELECT id FROM zz_del_actions) OR simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'agent_run_tools', COUNT(*) FROM agent_run_tools WHERE run_id IN (SELECT id FROM zz_del_runs);
INSERT INTO zz_del_preview SELECT 'agent_recipients', COUNT(*) FROM agent_recipients WHERE action_id IN (SELECT id FROM zz_del_actions) OR contact_id IN (SELECT id FROM zz_del_contacts) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'agent_plans', COUNT(*) FROM agent_plans WHERE action_id IN (SELECT id FROM zz_del_actions) OR simulation_id IN (SELECT id FROM zz_del_sims) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'agent_param_override', COUNT(*) FROM agent_param_override WHERE user_id IN (SELECT id FROM zz_del_users) OR venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'agent_events', COUNT(*) FROM agent_events WHERE run_id IN (SELECT id FROM zz_del_runs);
INSERT INTO zz_del_preview SELECT 'agent_blueprint', COUNT(*) FROM agent_blueprint WHERE finding_id IN (SELECT id FROM zz_del_findings) OR venture_id IN (SELECT id FROM zz_del_ventures);
INSERT INTO zz_del_preview SELECT 'agent_autonomy_config', COUNT(*) FROM agent_autonomy_config WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'agent_artifacts', COUNT(*) FROM agent_artifacts WHERE run_id IN (SELECT id FROM zz_del_runs) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'advisor_flags', COUNT(*) FROM advisor_flags WHERE action_id IN (SELECT id FROM zz_del_actions) OR advisor_access_id IN (SELECT id FROM zz_del_advisor) OR simulation_id IN (SELECT id FROM zz_del_sims);
INSERT INTO zz_del_preview SELECT 'activity_events', COUNT(*) FROM activity_events WHERE user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'action_items', COUNT(*) FROM action_items WHERE simulation_id IN (SELECT id FROM zz_del_sims) OR source_action_id IN (SELECT id FROM zz_del_actions) OR source_contact_id IN (SELECT id FROM zz_del_contacts) OR user_id IN (SELECT id FROM zz_del_users);
INSERT INTO zz_del_preview SELECT 'action_approvals', COUNT(*) FROM action_approvals WHERE (target_type = 'fnd_outreach' AND target_id IN (SELECT id FROM zz_del_voutreach)) OR decided_by IN (SELECT id FROM zz_del_users) OR target_id IN (SELECT id FROM plan_steps WHERE plan_id IN (SELECT id FROM zz_del_plans));
INSERT INTO zz_del_preview SELECT 'account_exclusions', COUNT(*) FROM account_exclusions WHERE account_id IN (SELECT id FROM zz_del_mail);
SELECT * FROM zz_del_preview WHERE rows_to_delete > 0 ORDER BY tbl;

SET FOREIGN_KEY_CHECKS = 0;   -- every child row is deleted explicitly below

-- Founder Track: a co-founder's decision rights in someone else's venture go back to its owner.
UPDATE decision_right SET holder_member_id = COALESCE((SELECT vm.id FROM venture_member vm
    WHERE vm.venture_id = decision_right.venture_id AND vm.role = 'owner'
      AND vm.id NOT IN (SELECT id FROM zz_del_members) LIMIT 1), holder_member_id)
    WHERE holder_member_id IN (SELECT id FROM zz_del_members);
UPDATE venture_plan_step SET owner_member_id = NULL WHERE owner_member_id IN (SELECT id FROM zz_del_members);
-- Founder Track: investors this user added to the directory go; admin-curated ones stay.
UPDATE investor_target SET investor_profile_id = NULL WHERE investor_profile_id IN
    (SELECT id FROM investor_profile WHERE source = 'founder' AND added_by IN (SELECT id FROM zz_del_users));
DELETE FROM investor_profile WHERE source = 'founder' AND added_by IN (SELECT id FROM zz_del_users);

DELETE FROM email_logs WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR contact_id IN (SELECT id FROM zz_del_contacts)
    OR simulation_id IN (SELECT id FROM zz_del_sims)
    OR step_id IN (SELECT id FROM zz_del_steps);
DELETE FROM layer6_outcomes WHERE income_stream_id IN (SELECT id FROM zz_del_streams)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM layer6_execution_log WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR cycle_id IN (SELECT id FROM zz_del_cycles)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM action_steps WHERE agent_action_id IN (SELECT id FROM zz_del_actions)
    OR parent_action_id IN (SELECT id FROM zz_del_queue)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM layer6_share_tokens WHERE cycle_id IN (SELECT id FROM zz_del_cycles)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM layer6_action_queue WHERE agent_action_id IN (SELECT id FROM zz_del_actions)
    OR cycle_id IN (SELECT id FROM zz_del_cycles)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM income_streams WHERE layer_id IN (SELECT id FROM zz_del_layers);
DELETE FROM cycle_posterior_snapshots WHERE cycle_id IN (SELECT id FROM zz_del_cycles)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM collab_activities WHERE collaboration_id IN (SELECT id FROM zz_del_collabs)
    OR collaborator_id IN (SELECT id FROM zz_del_users)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM artifact_versions WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM artifact_dependencies WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR upstream_action_id IN (SELECT id FROM zz_del_actions);
DELETE FROM advisor_notes WHERE advisor_access_id IN (SELECT id FROM zz_del_advisor)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM user_feedback WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM sme_scheduled_meetings WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM simulation_visibility WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM simulation_videos WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM simulation_layers WHERE simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM prefill_corrections WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM layer6_momentum WHERE simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM layer6_cycles WHERE simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM layer6_configs WHERE simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM collaborations WHERE invitee_id IN (SELECT id FROM zz_del_users)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM blog_comment_likes WHERE comment_id IN (SELECT id FROM zz_del_comments)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM artifact_bundles WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM ai_interactions WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM agent_context WHERE simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM agent_actions WHERE simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM advisor_access WHERE partner_id IN (SELECT id FROM zz_del_partner)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM user_profiles WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM sme_recommendations WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM sme_meeting_requests WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM simulations WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM referral_signups WHERE partner_id IN (SELECT id FROM zz_del_partner)
    OR referred_user_id IN (SELECT id FROM zz_del_users);
DELETE FROM corporate_employees WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM blog_likes WHERE post_id IN (SELECT id FROM zz_del_posts)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM blog_comments WHERE post_id IN (SELECT id FROM zz_del_posts)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM user_sessions WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM simi_messages WHERE conversation_id IN (SELECT id FROM zz_del_convos);
DELETE FROM resumes WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM referral_partners WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM profile_inquiries WHERE profile_user_id IN (SELECT id FROM zz_del_users);
DELETE FROM blog_reports WHERE reporter_user_id IN (SELECT id FROM zz_del_users)
    OR target_id IN (SELECT id FROM zz_del_comments)
    OR target_id IN (SELECT id FROM zz_del_posts);
DELETE FROM blog_posts WHERE author_user_id IN (SELECT id FROM zz_del_users);
DELETE FROM venture_suppression WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM venture_step_event WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM venture_plan_step WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM venture_outreach_action WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM venture_member WHERE user_id IN (SELECT id FROM zz_del_users)
    OR user_id IS NULL AND LOWER(invite_email) IN (SELECT LOWER(email) FROM users WHERE id IN (SELECT id FROM zz_del_users))
    OR venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM venture_email_message WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM venture_contact_access WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM venture_contact WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM venture_artifact WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM venture_agent_output WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM user_integrations WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM user_guide_prefs WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM user_feature_overrides WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM user_events WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM user_discounts WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM user_discount_redemptions WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM user_connections WHERE user_a_id IN (SELECT id FROM zz_del_users)
    OR user_b_id IN (SELECT id FROM zz_del_users);
DELETE FROM transition_seats WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM transition_outcomes WHERE seat_id IN (SELECT id FROM zz_del_seats);
DELETE FROM sync_runs WHERE account_id IN (SELECT id FROM zz_del_mail);
DELETE FROM suppression_list WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM suggestion_blends WHERE share_id IN (SELECT id FROM zz_del_shares);
DELETE FROM startup_slug_history WHERE startup_page_id IN (SELECT id FROM zz_del_spages);
DELETE FROM startup_page_visit WHERE startup_page_id IN (SELECT id FROM zz_del_spages);
DELETE FROM startup_page WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM social_post_queue WHERE artifact_id IN (SELECT id FROM zz_del_actions)
    OR simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM sme_turns WHERE session_id IN (SELECT id FROM zz_del_smesess);
DELETE FROM sme_sessions WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM sme_briefings WHERE session_id IN (SELECT id FROM zz_del_smesess);
DELETE FROM sme_access_log WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM skill_suggestions WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM simulation_chat_messages WHERE session_id IN (SELECT id FROM zz_del_chatsess)
    OR simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM simi_conversations WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM signing_documents WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM sender_signals WHERE account_id IN (SELECT id FROM zz_del_mail);
DELETE FROM review_items WHERE account_id IN (SELECT id FROM zz_del_mail)
    OR contact_id IN (SELECT id FROM zz_del_contacts)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM reciprocity_ledger WHERE peer_user_id IN (SELECT id FROM zz_del_users);
DELETE FROM published_pages WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM prospect_research_runs WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM proof_result WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM proof_plan WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM platform_chats WHERE bio_page_id IN (SELECT id FROM zz_del_bio)
    OR chatter_user_id IN (SELECT id FROM zz_del_users)
    OR contact_id IN (SELECT id FROM zz_del_contacts)
    OR owner_user_id IN (SELECT id FROM zz_del_users);
DELETE FROM platform_chat_messages WHERE chat_id IN (SELECT id FROM zz_del_pchats);
DELETE FROM plan_steps WHERE plan_id IN (SELECT id FROM zz_del_plans);
DELETE FROM peer_invites WHERE owner_user_id IN (SELECT id FROM zz_del_users)
    OR peer_user_id IN (SELECT id FROM zz_del_users);
DELETE FROM parameter_suggestions WHERE peer_user_id IN (SELECT id FROM zz_del_users)
    OR share_id IN (SELECT id FROM zz_del_shares);
DELETE FROM page_views WHERE session_id IN (SELECT id FROM zz_del_chatsess)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM outreach_sends WHERE enrollment_id IN (SELECT id FROM zz_del_enroll)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM outreach_enrollments WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM outcome_reports WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM outcome_checkins WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM observability_flags WHERE run_id IN (SELECT id FROM zz_del_runs)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM notifications WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM notification_preferences WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM layer_income_records WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM kajabi_products WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR artifact_id IN (SELECT id FROM zz_del_actions)
    OR simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM investor_update WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM investor_target WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM investor_link WHERE startup_page_id IN (SELECT id FROM zz_del_spages)
    OR venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM investor_access WHERE startup_page_id IN (SELECT id FROM zz_del_spages);
DELETE FROM intro_path WHERE connector_contact_id IN (SELECT id FROM zz_del_contacts)
    OR venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM integration_signals WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM integration_activity_log WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM goal_cards WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM goal_card_agent_changes WHERE goal_card_id IN (SELECT id FROM zz_del_goals);
DELETE FROM founder_venture WHERE owner_user_id IN (SELECT id FROM zz_del_users);
DELETE FROM founder_run_meta WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM founder_eval_cache WHERE artifact_id IN (SELECT id FROM zz_del_vartifacts);
DELETE FROM finding_rating WHERE finding_id IN (SELECT id FROM zz_del_findings)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM execution_runs WHERE obs_run_id IN (SELECT id FROM zz_del_runs)
    OR plan_id IN (SELECT id FROM zz_del_plans)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM evaluation_run WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM evaluation_finding WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM email_campaigns WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM email_accounts WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM decision_right WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM credit_redemptions WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM contacts WHERE source_action_id IN (SELECT id FROM zz_del_actions)
    OR source_cycle_id IN (SELECT id FROM zz_del_cycles)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM contact_invites WHERE contact_id IN (SELECT id FROM zz_del_contacts)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM contact_field_sources WHERE account_id IN (SELECT id FROM zz_del_mail)
    OR contact_id IN (SELECT id FROM zz_del_contacts);
DELETE FROM contact_dnc_flags WHERE contact_id IN (SELECT id FROM zz_del_contacts);
DELETE FROM contact_activities WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR contact_id IN (SELECT id FROM zz_del_contacts)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM contact_account_links WHERE account_id IN (SELECT id FROM zz_del_mail)
    OR contact_id IN (SELECT id FROM zz_del_contacts);
DELETE FROM concierge_message WHERE (direction = 'founder' AND by_user_id IN (SELECT id FROM zz_del_users))
    OR case_id IN (SELECT id FROM zz_del_ccases);
DELETE FROM concierge_edit WHERE case_id IN (SELECT id FROM zz_del_ccases);
DELETE FROM concierge_case WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM compliance_profile WHERE venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM compliance_events WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM coaching_sessions WHERE seat_id IN (SELECT id FROM zz_del_seats);
DELETE FROM coaching_notes WHERE session_id IN (SELECT id FROM zz_del_csess);
DELETE FROM calibration_runs WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM bio_pages WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM bio_page_visits WHERE bio_page_id IN (SELECT id FROM zz_del_bio);
DELETE FROM bio_page_likes WHERE bio_page_id IN (SELECT id FROM zz_del_bio)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM bio_chat_sessions WHERE bio_page_id IN (SELECT id FROM zz_del_bio)
    OR contact_id IN (SELECT id FROM zz_del_contacts)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM bio_chat_messages WHERE session_id IN (SELECT id FROM zz_del_chatsess);
DELETE FROM bio_access_rules WHERE owner_user_id IN (SELECT id FROM zz_del_users);
DELETE FROM bio_access_requests WHERE owner_user_id IN (SELECT id FROM zz_del_users);
DELETE FROM bio_access_grants WHERE owner_user_id IN (SELECT id FROM zz_del_users);
DELETE FROM bayesian_posteriors WHERE simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM artifact_units WHERE artifact_id IN (SELECT id FROM zz_del_actions)
    OR contact_id IN (SELECT id FROM zz_del_contacts);
DELETE FROM artifact_actions WHERE artifact_id IN (SELECT id FROM zz_del_actions);
DELETE FROM alignment_response WHERE member_id IN (SELECT id FROM zz_del_members)
    OR venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM agent_shares WHERE owner_user_id IN (SELECT id FROM zz_del_users)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM agent_runs WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM agent_run_tools WHERE run_id IN (SELECT id FROM zz_del_runs);
DELETE FROM agent_recipients WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR contact_id IN (SELECT id FROM zz_del_contacts)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM agent_plans WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR simulation_id IN (SELECT id FROM zz_del_sims)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM agent_param_override WHERE user_id IN (SELECT id FROM zz_del_users)
    OR venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM agent_events WHERE run_id IN (SELECT id FROM zz_del_runs);
DELETE FROM agent_blueprint WHERE finding_id IN (SELECT id FROM zz_del_findings)
    OR venture_id IN (SELECT id FROM zz_del_ventures);
DELETE FROM agent_autonomy_config WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM agent_artifacts WHERE run_id IN (SELECT id FROM zz_del_runs)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM advisor_flags WHERE action_id IN (SELECT id FROM zz_del_actions)
    OR advisor_access_id IN (SELECT id FROM zz_del_advisor)
    OR simulation_id IN (SELECT id FROM zz_del_sims);
DELETE FROM activity_events WHERE user_id IN (SELECT id FROM zz_del_users);
DELETE FROM action_items WHERE simulation_id IN (SELECT id FROM zz_del_sims)
    OR source_action_id IN (SELECT id FROM zz_del_actions)
    OR source_contact_id IN (SELECT id FROM zz_del_contacts)
    OR user_id IN (SELECT id FROM zz_del_users);
DELETE FROM action_approvals WHERE (target_type = 'fnd_outreach' AND target_id IN (SELECT id FROM zz_del_voutreach))
    OR decided_by IN (SELECT id FROM zz_del_users)
    OR target_id IN (SELECT id FROM plan_steps WHERE plan_id IN (SELECT id FROM zz_del_plans));
DELETE FROM account_exclusions WHERE account_id IN (SELECT id FROM zz_del_mail);

-- Keep other people's rows, clear this user's id from them.
UPDATE action_approvals SET decided_by = NULL WHERE decided_by IN (SELECT id FROM zz_del_users);
UPDATE artifact_actions SET actor_id = NULL WHERE actor_id IN (SELECT id FROM zz_del_users);
UPDATE bio_chat_sessions SET takeover_by = NULL WHERE takeover_by IN (SELECT id FROM zz_del_users);
UPDATE compliance_profile SET recorded_by = NULL WHERE recorded_by IN (SELECT id FROM zz_del_users);
UPDATE concierge_case SET fee_override_by = NULL WHERE fee_override_by IN (SELECT id FROM zz_del_users);
UPDATE concierge_case SET confirmed_by = NULL WHERE confirmed_by IN (SELECT id FROM zz_del_users);
UPDATE concierge_case SET extended_by = NULL WHERE extended_by IN (SELECT id FROM zz_del_users);
UPDATE concierge_case SET accepted_user_id = NULL WHERE accepted_user_id IN (SELECT id FROM zz_del_users);
UPDATE concierge_case SET created_by = NULL WHERE created_by IN (SELECT id FROM zz_del_users);
UPDATE concierge_edit SET by_user_id = NULL WHERE by_user_id IN (SELECT id FROM zz_del_users);
UPDATE concierge_message SET by_user_id = NULL WHERE by_user_id IN (SELECT id FROM zz_del_users);
UPDATE contact_dnc_flags SET set_by = NULL WHERE set_by IN (SELECT id FROM zz_del_users);
UPDATE contact_dnc_flags SET lifted_by = NULL WHERE lifted_by IN (SELECT id FROM zz_del_users);
UPDATE contact_invites SET joined_user_id = NULL WHERE joined_user_id IN (SELECT id FROM zz_del_users);
UPDATE feature_flags SET updated_by = NULL WHERE updated_by IN (SELECT id FROM zz_del_users);
UPDATE founder_run_meta SET approved_by = NULL WHERE approved_by IN (SELECT id FROM zz_del_users);
UPDATE guardrail_policies SET created_by = NULL WHERE created_by IN (SELECT id FROM zz_del_users);
UPDATE guardrail_rules SET created_by = NULL WHERE created_by IN (SELECT id FROM zz_del_users);
UPDATE investor_access SET approved_by = NULL WHERE approved_by IN (SELECT id FROM zz_del_users);
UPDATE investor_link SET created_by = NULL WHERE created_by IN (SELECT id FROM zz_del_users);
UPDATE investor_profile SET added_by = NULL WHERE added_by IN (SELECT id FROM zz_del_users);
UPDATE investor_update SET approved_by = NULL WHERE approved_by IN (SELECT id FROM zz_del_users);
UPDATE layer_income_records SET voided_by_id = NULL WHERE voided_by_id IN (SELECT id FROM zz_del_users);
UPDATE legal_texts SET updated_by = NULL WHERE updated_by IN (SELECT id FROM zz_del_users);
UPDATE outreach_templates SET updated_by = NULL WHERE updated_by IN (SELECT id FROM zz_del_users);
UPDATE startup_page SET publish_approved_by = NULL WHERE publish_approved_by IN (SELECT id FROM zz_del_users);
UPDATE transition_cohorts SET created_by = NULL WHERE created_by IN (SELECT id FROM zz_del_users);
UPDATE user_discounts SET granted_by = NULL WHERE granted_by IN (SELECT id FROM zz_del_users);
UPDATE user_feature_overrides SET set_by = NULL WHERE set_by IN (SELECT id FROM zz_del_users);
UPDATE venture_artifact SET uploaded_by = NULL WHERE uploaded_by IN (SELECT id FROM zz_del_users);
UPDATE venture_contact SET added_by = NULL WHERE added_by IN (SELECT id FROM zz_del_users);
UPDATE venture_contact SET approved_by = NULL WHERE approved_by IN (SELECT id FROM zz_del_users);
UPDATE venture_contact_access SET granted_by = NULL WHERE granted_by IN (SELECT id FROM zz_del_users);
UPDATE venture_email_message SET approved_by = NULL WHERE approved_by IN (SELECT id FROM zz_del_users);
UPDATE venture_email_message SET sender_user_id = NULL WHERE sender_user_id IN (SELECT id FROM zz_del_users);
UPDATE venture_outreach_action SET approved_by = NULL WHERE approved_by IN (SELECT id FROM zz_del_users);
UPDATE venture_step_event SET actor_user_id = NULL WHERE actor_user_id IN (SELECT id FROM zz_del_users);
UPDATE venture_suppression SET added_by = NULL WHERE added_by IN (SELECT id FROM zz_del_users);
UPDATE bundle_type_configs SET updated_by = NULL WHERE updated_by IN (SELECT id FROM zz_del_users);
UPDATE corporate_accounts SET admin_user_id = NULL WHERE admin_user_id IN (SELECT id FROM zz_del_users);
UPDATE platform_settings SET updated_by = NULL WHERE updated_by IN (SELECT id FROM zz_del_users);
UPDATE simi_smes SET auth_user_id = NULL WHERE auth_user_id IN (SELECT id FROM zz_del_users);
UPDATE simulation_discounts SET created_by = NULL WHERE created_by IN (SELECT id FROM zz_del_users);
-- advisor_access.granted_by is NOT NULL: rows naming this user there are left as-is (actor record).
UPDATE agent_actions SET created_by = NULL WHERE created_by IN (SELECT id FROM zz_del_users);
UPDATE collaborations SET created_by = NULL WHERE created_by IN (SELECT id FROM zz_del_users);
UPDATE artifact_versions SET created_by = NULL WHERE created_by IN (SELECT id FROM zz_del_users);
-- layer6_share_tokens.created_by is NOT NULL: rows naming this user there are left as-is (actor record).

DELETE FROM users WHERE id IN (SELECT id FROM zz_del_users);
SET FOREIGN_KEY_CHECKS = 1;

ROLLBACK;   -- <<< change to COMMIT once the preview counts look right

-- Clean up the helper tables (after the transaction ends).
DROP TABLE IF EXISTS zz_del_sims;
DROP TABLE IF EXISTS zz_del_actions;
DROP TABLE IF EXISTS zz_del_contacts;
DROP TABLE IF EXISTS zz_del_bio;
DROP TABLE IF EXISTS zz_del_mail;
DROP TABLE IF EXISTS zz_del_cycles;
DROP TABLE IF EXISTS zz_del_queue;
DROP TABLE IF EXISTS zz_del_steps;
DROP TABLE IF EXISTS zz_del_layers;
DROP TABLE IF EXISTS zz_del_streams;
DROP TABLE IF EXISTS zz_del_runs;
DROP TABLE IF EXISTS zz_del_plans;
DROP TABLE IF EXISTS zz_del_chatsess;
DROP TABLE IF EXISTS zz_del_pchats;
DROP TABLE IF EXISTS zz_del_convos;
DROP TABLE IF EXISTS zz_del_shares;
DROP TABLE IF EXISTS zz_del_advisor;
DROP TABLE IF EXISTS zz_del_collabs;
DROP TABLE IF EXISTS zz_del_posts;
DROP TABLE IF EXISTS zz_del_comments;
DROP TABLE IF EXISTS zz_del_partner;
DROP TABLE IF EXISTS zz_del_enroll;
DROP TABLE IF EXISTS zz_del_resumes;
DROP TABLE IF EXISTS zz_del_seats;
DROP TABLE IF EXISTS zz_del_csess;
DROP TABLE IF EXISTS zz_del_smesess;
DROP TABLE IF EXISTS zz_del_goals;
DROP TABLE IF EXISTS zz_del_ventures;
DROP TABLE IF EXISTS zz_del_ccases;
DROP TABLE IF EXISTS zz_del_spages;
DROP TABLE IF EXISTS zz_del_vartifacts;
DROP TABLE IF EXISTS zz_del_findings;
DROP TABLE IF EXISTS zz_del_members;
DROP TABLE IF EXISTS zz_del_voutreach;
DROP TABLE IF EXISTS zz_del_preview;
DROP TABLE IF EXISTS zz_del_users;
