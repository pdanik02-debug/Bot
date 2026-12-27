-- Synthetic RC12 d79b2db fixture. Contains only staging data.
BEGIN TRANSACTION;
CREATE TABLE action_log(
        id INTEGER PRIMARY KEY, guild INTEGER, event INTEGER, actor INTEGER,
        action TEXT, stamp INTEGER);
CREATE TABLE application_lifecycle(application INTEGER PRIMARY KEY REFERENCES recruitment,
                interview_finished INTEGER, archived INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE attendance(
 event INTEGER REFERENCES events, member INTEGER, confirmed_by INTEGER,
 PRIMARY KEY(event, member)
);
CREATE TABLE attendance_absences(
                event INTEGER REFERENCES events, member INTEGER, confirmed_by INTEGER,
                PRIMARY KEY(event,member));
CREATE TABLE attendance_capture(event INTEGER PRIMARY KEY REFERENCES events, state TEXT NOT NULL);
CREATE TABLE attendance_removals(event INTEGER REFERENCES events,
                member INTEGER, actor INTEGER, stamp INTEGER, reason TEXT NOT NULL DEFAULT '', PRIMARY KEY(event,member));
CREATE TABLE attendance_scope(event INTEGER REFERENCES events,
                member INTEGER NOT NULL, roles TEXT NOT NULL, PRIMARY KEY(event,member));
CREATE TABLE bonus_exports(event INTEGER REFERENCES events,revision INTEGER,
                    actor INTEGER,stamp INTEGER,data TEXT,PRIMARY KEY(event,revision));
CREATE TABLE capt_changes(id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, event INTEGER NOT NULL,
       member INTEGER, actor INTEGER, stamp INTEGER NOT NULL, action TEXT NOT NULL,
       before_value TEXT, after_value TEXT, reason TEXT NOT NULL);
CREATE TABLE capt_kills(event INTEGER REFERENCES capt_results ON DELETE CASCADE,
       member INTEGER NOT NULL, kills INTEGER NOT NULL CHECK(kills BETWEEN 0 AND 1000000),
       locked INTEGER NOT NULL CHECK(locked IN (0,1)), revision INTEGER NOT NULL DEFAULT 1,
       PRIMARY KEY(event,member));
CREATE TABLE capt_results(
       event INTEGER PRIMARY KEY REFERENCES events ON DELETE CASCADE,
       outcome TEXT CHECK(outcome IN ('win','loss')), rate INTEGER NOT NULL CHECK(rate BETWEEN 0 AND 1000000000),
       approved INTEGER, revision INTEGER NOT NULL DEFAULT 0, needs_sync INTEGER NOT NULL DEFAULT 0, individual INTEGER NOT NULL DEFAULT 0, CHECK(approved IS NULL OR outcome IS NOT NULL));
CREATE TABLE capt_sheet_events(sheet INTEGER NOT NULL REFERENCES capt_sheets,
       event INTEGER NOT NULL, reserved INTEGER NOT NULL CHECK(reserved IN (0,1)), PRIMARY KEY(sheet,event));
CREATE TABLE capt_sheets(id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, day TEXT NOT NULL,
       zone TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('draft','approved','exported','paid','cancelled')),
       actor INTEGER NOT NULL, stamp INTEGER NOT NULL, selection TEXT NOT NULL, snapshot TEXT NOT NULL,
       digest TEXT NOT NULL, file_text TEXT NOT NULL);
CREATE TABLE checkins(
        event INTEGER REFERENCES events, member INTEGER, method TEXT, stamp INTEGER,
        PRIMARY KEY(event,member,method));
CREATE TABLE codes(digest TEXT PRIMARY KEY, discord INTEGER UNIQUE, expires INTEGER);
CREATE TABLE completed_lineup(event INTEGER REFERENCES events,
       member INTEGER, PRIMARY KEY(event,member));
CREATE TABLE contract_payouts(event INTEGER PRIMARY KEY REFERENCES events,
                file_text TEXT NOT NULL, actor INTEGER NOT NULL, stamp INTEGER NOT NULL);
CREATE TABLE deliveries(
 event INTEGER REFERENCES events, revision INTEGER, slot TEXT, claimed INTEGER,
 PRIMARY KEY(event, revision, slot)
);
CREATE TABLE directory_freshness(guild INTEGER PRIMARY KEY, stamp INTEGER NOT NULL);
CREATE TABLE directory_members(guild INTEGER, member INTEGER,
       name TEXT, rank TEXT, avatar TEXT, caller INTEGER, family INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(guild,member));
CREATE TABLE directory_snapshots(guild INTEGER PRIMARY KEY);
CREATE TABLE discord_profiles(
                guild INTEGER NOT NULL, member INTEGER NOT NULL, nickname TEXT NOT NULL,
                static_id TEXT NOT NULL, real_name TEXT NOT NULL, roles TEXT NOT NULL,
                server_nickname TEXT NOT NULL, avatar TEXT NOT NULL, PRIMARY KEY(guild,member));
CREATE TABLE emergency(guild INTEGER PRIMARY KEY, sent INTEGER);
CREATE TABLE event_member_roles(event INTEGER REFERENCES events,
                member INTEGER, roles TEXT NOT NULL, PRIMARY KEY(event,member));
CREATE TABLE event_moderators(event INTEGER REFERENCES events, member INTEGER,
        PRIMARY KEY(event,member));
CREATE TABLE event_pages(event INTEGER, page INTEGER, message INTEGER,
       PRIMARY KEY(event,page));
CREATE TABLE events(
 id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, channel INTEGER NOT NULL,
 organizer INTEGER NOT NULL, role INTEGER NOT NULL, title TEXT NOT NULL,
 description TEXT NOT NULL, starts INTEGER NOT NULL, place TEXT NOT NULL,
 kind TEXT NOT NULL, mandatory INTEGER NOT NULL, emergency INTEGER NOT NULL,
 state TEXT NOT NULL DEFAULT 'active', message INTEGER, revision INTEGER NOT NULL DEFAULT 0
, event_type TEXT NOT NULL DEFAULT 'regular', completed_at INTEGER);
CREATE TABLE finalized_rosters(event INTEGER PRIMARY KEY REFERENCES events);
CREATE TABLE finance_lineup(event INTEGER REFERENCES events,member INTEGER,nickname TEXT,
                    static_id TEXT,roles TEXT,position INTEGER,PRIMARY KEY(event,member));
CREATE TABLE guild_registry(
       guild INTEGER PRIMARY KEY, name TEXT NOT NULL DEFAULT '', disabled INTEGER NOT NULL DEFAULT 0);
INSERT INTO "guild_registry" VALUES(101,'RC12 synthetic staging',0);
CREATE TABLE hidden_events(event INTEGER PRIMARY KEY REFERENCES events);
CREATE TABLE links(discord INTEGER PRIMARY KEY, telegram INTEGER UNIQUE);
CREATE TABLE manual_payouts(
                id INTEGER PRIMARY KEY,guild INTEGER NOT NULL,actor INTEGER NOT NULL,stamp INTEGER NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('draft','approved','exported','paid','cancelled')),
                operation TEXT NOT NULL, parameters TEXT NOT NULL, digest TEXT NOT NULL, snapshot TEXT NOT NULL,
                UNIQUE(guild,actor,operation));
CREATE TABLE members(
 guild INTEGER, member INTEGER, name TEXT NOT NULL, PRIMARY KEY(guild, member)
);
CREATE TABLE notification_queue(id INTEGER PRIMARY KEY, event INTEGER REFERENCES events,
        member INTEGER, kind TEXT, discord_sent INTEGER DEFAULT 0, telegram_sent INTEGER DEFAULT 0);
CREATE TABLE panels(guild INTEGER PRIMARY KEY, channel INTEGER, message INTEGER);
CREATE TABLE player_notes(
       guild INTEGER, member INTEGER, notes TEXT NOT NULL, PRIMARY KEY(guild,member));
CREATE TABLE profile_overrides(guild INTEGER,member INTEGER,
                nickname TEXT,static_id TEXT,real_name TEXT,PRIMARY KEY(guild,member));
CREATE TABLE profiles(guild INTEGER, member INTEGER, nickname TEXT, static_id TEXT,
        PRIMARY KEY(guild,member));
CREATE TABLE purged_events(
       event INTEGER PRIMARY KEY, guild INTEGER NOT NULL, removed INTEGER NOT NULL);
CREATE TABLE rc11_audit(
    id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, area TEXT NOT NULL, actor INTEGER,
    member INTEGER, action TEXT NOT NULL, detail TEXT NOT NULL, stamp INTEGER NOT NULL,
    channel INTEGER NOT NULL DEFAULT 0, delivery INTEGER);
CREATE TABLE rc11_card_updates(
    event INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE, version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE rc11_claims(
    id INTEGER PRIMARY KEY, sanction INTEGER NOT NULL REFERENCES rc11_sanctions(id),
    kind TEXT NOT NULL, amount INTEGER NOT NULL, note TEXT NOT NULL, stamp INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending', reviewer INTEGER, decision TEXT NOT NULL DEFAULT '', changed INTEGER);
CREATE TABLE rc11_event_reminders(
    event INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE, member INTEGER NOT NULL, stamp INTEGER NOT NULL,
    PRIMARY KEY(event,member));
CREATE TABLE rc11_promotions(
    id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, member INTEGER NOT NULL, rank INTEGER NOT NULL,
    direction TEXT NOT NULL, reason TEXT NOT NULL, stamp INTEGER NOT NULL, revision INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending', reviewer INTEGER, decision TEXT NOT NULL DEFAULT '',
    recommended INTEGER, plan TEXT, channel INTEGER, message INTEGER, changed INTEGER);
CREATE TABLE rc11_publication_changes(
    publication INTEGER NOT NULL REFERENCES rc11_publications(id), revision INTEGER NOT NULL,
    actor INTEGER NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL, stamp INTEGER NOT NULL,
    PRIMARY KEY(publication,revision));
CREATE TABLE rc11_publications(
    id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, actor INTEGER NOT NULL, channel INTEGER NOT NULL,
    nonce TEXT NOT NULL UNIQUE, content TEXT NOT NULL, media BLOB, stamp INTEGER NOT NULL,
    state TEXT NOT NULL DEFAULT 'draft', message INTEGER, sent INTEGER, revision INTEGER NOT NULL DEFAULT 0);
CREATE TABLE rc11_qualification(
    guild INTEGER NOT NULL, event INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE, member INTEGER NOT NULL,
    stamp INTEGER NOT NULL, PRIMARY KEY(guild,event,member));
CREATE TABLE rc11_sanction_receipts(
    guild INTEGER NOT NULL, actor INTEGER NOT NULL, operation TEXT NOT NULL,
    sanction INTEGER NOT NULL REFERENCES rc11_sanctions(id), PRIMARY KEY(guild,actor,operation));
CREATE TABLE rc11_sanctions(
    id INTEGER PRIMARY KEY, guild INTEGER NOT NULL, member INTEGER NOT NULL, actor INTEGER NOT NULL,
    reason TEXT NOT NULL, stamp INTEGER NOT NULL, ends INTEGER, terms TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'active', confirmed INTEGER NOT NULL DEFAULT 0,
    closed_by INTEGER, closed_at INTEGER, decision TEXT NOT NULL DEFAULT '');
CREATE TABLE rc11_seniority(
    guild INTEGER NOT NULL, member INTEGER NOT NULL, rank INTEGER NOT NULL, role INTEGER NOT NULL,
    since INTEGER NOT NULL, PRIMARY KEY(guild,member));
CREATE TABLE rc11_settings(
    guild INTEGER NOT NULL, area TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY(guild,area));
CREATE TABLE rc12_promotion_snapshots(
    promotion INTEGER PRIMARY KEY REFERENCES rc11_promotions(id) ON DELETE CASCADE,
    current_rank INTEGER, target_rank INTEGER NOT NULL, catalog_revision INTEGER NOT NULL,
    requirements TEXT, evidence TEXT);
CREATE TABLE rc12_publication_keys(
    guild INTEGER NOT NULL, actor INTEGER NOT NULL, key TEXT NOT NULL,
    publication INTEGER NOT NULL REFERENCES rc11_publications(id) ON DELETE CASCADE,
    PRIMARY KEY(guild,actor,key));
CREATE TABLE rc12_rank_catalog(
    guild INTEGER PRIMARY KEY, revision INTEGER NOT NULL, data TEXT NOT NULL);
CREATE TABLE rc12_rank_operations(
    guild INTEGER NOT NULL, operation TEXT NOT NULL, actor INTEGER NOT NULL, revision INTEGER NOT NULL,
    data TEXT NOT NULL, players TEXT NOT NULL, status TEXT NOT NULL, stamp INTEGER NOT NULL,
    PRIMARY KEY(guild,operation));
CREATE TABLE rc3_capt_damage(event INTEGER, member INTEGER,
        damage INTEGER NOT NULL CHECK(damage BETWEEN 0 AND 1000000000), PRIMARY KEY(event, member),
        FOREIGN KEY(event,member) REFERENCES capt_kills(event,member) ON DELETE CASCADE);
CREATE TABLE rc3_capt_policy(event INTEGER PRIMARY KEY REFERENCES events ON DELETE CASCADE,
        damage_rate INTEGER NOT NULL CHECK(damage_rate BETWEEN 0 AND 1000000000));
CREATE TABLE rc3_event_preferences(guild INTEGER, member INTEGER, kind TEXT, data TEXT,
        PRIMARY KEY(guild,member,kind));
CREATE TABLE rc3_event_requests(guild INTEGER, member INTEGER, request TEXT,
        event INTEGER NOT NULL, PRIMARY KEY(guild,member,request));
CREATE TABLE rc3_recruitment_photo(guild INTEGER, member INTEGER, photo BLOB NOT NULL,
        filename TEXT NOT NULL, PRIMARY KEY(guild,member),
        FOREIGN KEY(guild,member) REFERENCES recruitment_drafts(guild,member) ON DELETE CASCADE);
CREATE TABLE rc4_capt_review(event INTEGER PRIMARY KEY REFERENCES events ON DELETE CASCADE,
        closed INTEGER);
CREATE TABLE rc4_drafts(guild INTEGER, actor INTEGER, kind TEXT, token TEXT NOT NULL,
        revision INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY(guild,actor,kind));
CREATE TABLE rc4_periods(guild INTEGER NOT NULL, stamp INTEGER NOT NULL,
        actor INTEGER NOT NULL, PRIMARY KEY(guild,stamp));
CREATE TABLE rc4_settlements(id INTEGER PRIMARY KEY,guild INTEGER NOT NULL,
        event INTEGER NOT NULL, actor INTEGER NOT NULL, stamp INTEGER NOT NULL, mode TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('exported','paid','cancelled')), operation TEXT NOT NULL,
        snapshot TEXT NOT NULL, UNIQUE(guild,actor,operation));
CREATE TABLE rc4_static_pins(guild INTEGER,member INTEGER,static TEXT NOT NULL,
        PRIMARY KEY(guild,member));
CREATE TABLE rc4_test_finance_archive(guild INTEGER NOT NULL, source TEXT NOT NULL,
        number INTEGER NOT NULL, stamp INTEGER NOT NULL, actor INTEGER NOT NULL,
        PRIMARY KEY(guild,source,number));
CREATE TABLE rc5_stat_exclusions(
                guild INTEGER NOT NULL, category TEXT NOT NULL, subject INTEGER NOT NULL, member INTEGER NOT NULL,
                PRIMARY KEY(guild,category,subject,member)) WITHOUT ROWID;
CREATE TABLE rc5_stat_periods(
                id INTEGER PRIMARY KEY,guild INTEGER NOT NULL,stamp INTEGER NOT NULL,summary TEXT NOT NULL);
CREATE TABLE rc5_stat_resets(
                guild INTEGER NOT NULL, actor INTEGER NOT NULL, receipt TEXT NOT NULL, digest TEXT NOT NULL,
                stamp INTEGER NOT NULL, result TEXT NOT NULL, PRIMARY KEY(guild,actor,receipt)) WITHOUT ROWID;
CREATE TABLE rc6_archived_applications(
                guild INTEGER NOT NULL,application INTEGER NOT NULL,receipt TEXT NOT NULL,
                PRIMARY KEY(guild,application)) WITHOUT ROWID;
CREATE TABLE rc6_archived_events(
                guild INTEGER NOT NULL,event INTEGER NOT NULL,receipt TEXT NOT NULL,
                PRIMARY KEY(guild,event)) WITHOUT ROWID;
CREATE TABLE rc6_reset_preparations(
                guild INTEGER NOT NULL,actor INTEGER NOT NULL,receipt TEXT NOT NULL,digest TEXT NOT NULL,
                backup TEXT NOT NULL,checksum TEXT NOT NULL,expires INTEGER NOT NULL,
                PRIMARY KEY(guild,actor,receipt)) WITHOUT ROWID;
CREATE TABLE rc6_reset_revisions(guild INTEGER PRIMARY KEY, revision INTEGER NOT NULL);
CREATE TABLE rc6_reset_sync(
                guild INTEGER NOT NULL,kind TEXT NOT NULL,channel INTEGER NOT NULL,message INTEGER NOT NULL,
                attempt INTEGER NOT NULL DEFAULT 0,due INTEGER NOT NULL DEFAULT 0,revision INTEGER NOT NULL,
                PRIMARY KEY(guild,kind,channel,message)) WITHOUT ROWID;
CREATE TABLE rc7_application_state(
                application INTEGER PRIMARY KEY REFERENCES recruitment(id), voice TEXT, decision TEXT,
                roles TEXT NOT NULL DEFAULT '[]', invited_by INTEGER, invited_at INTEGER);
CREATE TABLE rc7_delivery(
                guild INTEGER, key TEXT, kind TEXT NOT NULL, payload TEXT NOT NULL, stamp INTEGER NOT NULL,
                channel INTEGER NOT NULL DEFAULT 0, message INTEGER NOT NULL DEFAULT 0,
                done INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(guild,key)) WITHOUT ROWID;
CREATE TABLE rc7_finance_hidden(
                guild INTEGER, source TEXT, number INTEGER, receipt TEXT NOT NULL,
                PRIMARY KEY(guild,source,number)) WITHOUT ROWID;
CREATE TABLE rc7_finance_operations(
                guild INTEGER,actor INTEGER,receipt TEXT,digest TEXT NOT NULL,backup TEXT NOT NULL,
                checksum TEXT NOT NULL,expires INTEGER NOT NULL,result TEXT,
                PRIMARY KEY(guild,actor,receipt)) WITHOUT ROWID;
CREATE TABLE rc7_membership(
                guild INTEGER, member INTEGER, joined INTEGER, present INTEGER NOT NULL,
                PRIMARY KEY(guild,member)) WITHOUT ROWID;
CREATE TABLE rc7_routes(
                guild INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE rc8_legacy_draft_attachments(
                guild INTEGER, member INTEGER, draft_key TEXT, photo BLOB NOT NULL, filename TEXT NOT NULL,
                PRIMARY KEY(guild,member,draft_key)) WITHOUT ROWID;
CREATE TABLE recruitment(id INTEGER PRIMARY KEY,guild INTEGER,member INTEGER,static TEXT,
                    nick TEXT,questions TEXT,answers TEXT,photo BLOB,filename TEXT,status TEXT,created INTEGER,
                    channel INTEGER,message INTEGER,actor INTEGER,decided INTEGER,reason TEXT DEFAULT '',
                    interviewer INTEGER,interview_at INTEGER,needs_sync INTEGER NOT NULL DEFAULT 1);
CREATE TABLE recruitment_departed(guild INTEGER,member INTEGER,PRIMARY KEY(guild,member));
CREATE TABLE recruitment_drafts(guild INTEGER,member INTEGER,questions TEXT,answers TEXT, draft_key TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(guild,member));
CREATE TABLE registration_config(
        event INTEGER PRIMARY KEY REFERENCES events, capacity INTEGER NOT NULL DEFAULT 30,
        closes INTEGER, closed INTEGER NOT NULL DEFAULT 0, roles TEXT NOT NULL DEFAULT '[]',
        priority_roles TEXT NOT NULL DEFAULT '[]', priority_slots INTEGER NOT NULL DEFAULT 0,
        voice INTEGER NOT NULL DEFAULT 0, check_before INTEGER NOT NULL DEFAULT 15,
        check_after INTEGER NOT NULL DEFAULT 60, voice_minutes INTEGER NOT NULL DEFAULT 0);
CREATE TABLE registration_extras(event INTEGER PRIMARY KEY REFERENCES events,
       options TEXT NOT NULL);
CREATE TABLE replacement_offers(event INTEGER REFERENCES events,
                member INTEGER NOT NULL, expires INTEGER NOT NULL, state TEXT NOT NULL, PRIMARY KEY(event,member));
CREATE TABLE replacement_runs(event INTEGER PRIMARY KEY REFERENCES events,
                stamp INTEGER NOT NULL);
CREATE TABLE replies(
 event INTEGER REFERENCES events, member INTEGER, status TEXT NOT NULL,
 reason TEXT NOT NULL, PRIMARY KEY(event, member)
);
CREATE TABLE reply_history(
 event INTEGER REFERENCES events, member INTEGER, status TEXT, reason TEXT, recorded INTEGER
);
CREATE TABLE roster(
 event INTEGER REFERENCES events, member INTEGER, PRIMARY KEY(event, member)
);
CREATE TABLE service_panels(guild INTEGER,kind TEXT,channel INTEGER,message INTEGER,
                    PRIMARY KEY(guild,kind));
CREATE TABLE settings(guild INTEGER PRIMARY KEY, data TEXT NOT NULL);
INSERT INTO "settings" VALUES(101,'{"zone": "UTC", "channels": {"public": 654}}');
CREATE TABLE signups(
        id INTEGER PRIMARY KEY AUTOINCREMENT, event INTEGER NOT NULL REFERENCES events,
        member INTEGER NOT NULL, reserved INTEGER NOT NULL, priority INTEGER NOT NULL, role_ids TEXT NOT NULL DEFAULT '[]', registered_at INTEGER,
        UNIQUE(event,member));
CREATE TABLE statistics_reset(event INTEGER PRIMARY KEY REFERENCES events);
CREATE TABLE system_owner(
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), member INTEGER NOT NULL);
CREATE TABLE telegram_cards(event INTEGER REFERENCES events, chat INTEGER, message INTEGER,
        PRIMARY KEY(event,chat));
CREATE TABLE template_tombstones(guild INTEGER, name TEXT,
       PRIMARY KEY(guild,name));
CREATE TABLE templates(guild INTEGER, name TEXT, data TEXT, PRIMARY KEY(guild,name));
CREATE TABLE trash_details(event INTEGER PRIMARY KEY, removed INTEGER, actor INTEGER);
CREATE TABLE weekly_reports(guild INTEGER, week TEXT, PRIMARY KEY(guild,week));
CREATE VIEW participation AS
                SELECT r.event,r.member,
                    EXISTS(SELECT 1 FROM completed_lineup f WHERE f.event=r.event AND f.member=r.member)
                    AND EXISTS(SELECT 1 FROM checkins c WHERE c.event=r.event AND c.member=r.member
                           AND c.method='attendance')
                    AND NOT EXISTS(SELECT 1 FROM attendance_removals x WHERE x.event=r.event AND x.member=r.member)
                    AS present
                FROM roster r JOIN finalized_rosters n ON n.event=r.event
                WHERE NOT EXISTS(SELECT 1 FROM statistics_reset x WHERE x.event=r.event);
CREATE VIEW family_participation AS
                SELECT p.* FROM participation p JOIN events e ON e.id=p.event
                LEFT JOIN settings s ON s.guild=e.guild
                LEFT JOIN event_member_roles m ON m.event=p.event AND m.member=p.member
                WHERE (m.event IS NULL OR json_array_length(m.roles)=0 OR EXISTS(SELECT 1 FROM json_each(s.data,'$.family_roles') family
                    JOIN json_each(m.roles) actual ON actual.value=family.value
                    WHERE family.value<>e.guild))
                AND (COALESCE(json_array_length(s.data,'$.statistics_roles'),0)=0 OR EXISTS(
                    SELECT 1 FROM json_each(s.data,'$.statistics_roles') wanted
                    JOIN json_each(m.roles) actual ON actual.value=wanted.value AND wanted.value<>e.guild));
CREATE UNIQUE INDEX one_replacement_offer
                ON replacement_offers(event) WHERE state='pending';
CREATE INDEX recruitment_lookup ON recruitment(guild,member,static,status);
CREATE UNIQUE INDEX capt_event_once ON capt_sheet_events(event) WHERE reserved=1;
CREATE INDEX capt_sheet_guild_day ON capt_sheets(guild,day);
CREATE INDEX manual_payout_history ON manual_payouts(guild,id DESC);
CREATE UNIQUE INDEX rc4_open_settlement ON rc4_settlements(event)
        WHERE state IN ('exported','paid');
CREATE VIEW rc6_visible_events AS SELECT e.* FROM events e WHERE NOT EXISTS(
                SELECT 1 FROM rc6_archived_events a WHERE a.guild=e.guild AND a.event=e.id);
CREATE VIEW rc6_visible_recruitment AS SELECT r.* FROM recruitment r WHERE NOT EXISTS(
                SELECT 1 FROM rc6_archived_applications a WHERE a.guild=r.guild AND a.application=r.id);
CREATE INDEX rc7_delivery_pending ON rc7_delivery(done,due,stamp);
CREATE TRIGGER rc11_closed_card AFTER UPDATE OF closed ON registration_config
WHEN OLD.closed<>NEW.closed AND EXISTS(SELECT 1 FROM events e JOIN registration_extras x ON e.id=x.event
    WHERE e.id=NEW.event AND e.event_type='regular' AND json_extract(x.options,'$.rc4_finish_minutes') IN (5,10))
BEGIN
    INSERT INTO rc11_card_updates(event) VALUES(NEW.event)
    ON CONFLICT(event) DO UPDATE SET version=version+1;
END;
CREATE TRIGGER rc11_final_card AFTER UPDATE OF state ON events
WHEN OLD.state<>NEW.state AND NEW.event_type='regular' AND EXISTS(SELECT 1 FROM registration_extras x
    WHERE x.event=NEW.id AND json_extract(x.options,'$.rc4_finish_minutes') IN (5,10))
BEGIN
    INSERT INTO rc11_card_updates(event) VALUES(NEW.id)
    ON CONFLICT(event) DO UPDATE SET version=version+1;
END;
CREATE INDEX rc11_qualification_member ON rc11_qualification(guild,member,stamp);
CREATE UNIQUE INDEX rc11_one_promotion ON rc11_promotions(guild,member)
    WHERE state IN ('pending','sync');
CREATE INDEX rc11_promotions_queue ON rc11_promotions(guild,state,id);
CREATE INDEX rc11_sanctions_member ON rc11_sanctions(guild,member,state,ends);
CREATE UNIQUE INDEX rc11_one_appeal ON rc11_claims(sanction)
    WHERE kind='appeal' AND state='pending';
CREATE INDEX rc11_claims_sanction ON rc11_claims(sanction,state);
CREATE INDEX rc11_audit_queue ON rc11_audit(guild,delivery,id) WHERE channel<>0;
CREATE UNIQUE INDEX rc11_publication_message ON rc11_publications(guild,channel,message)
    WHERE message IS NOT NULL;
CREATE INDEX rc11_publication_history ON rc11_publications(guild,state,id);
CREATE UNIQUE INDEX rc12_one_rank_operation ON rc12_rank_operations(guild) WHERE status='sync';
DELETE FROM "sqlite_sequence";
COMMIT;
PRAGMA user_version=19;
