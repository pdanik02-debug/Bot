# Устройство проверенной версии до перехода на 4.2

Этап 1. Здесь описаны существующие зависимости и границы записи на `cf0b29705223a956cba2660a81de183ce3a6621d`. Для этапа 2 подготовлены [целевая архитектура](docs/v42/TARGET_ARCHITECTURE.md) и [план реализации](IMPLEMENTATION_PLAN_V42.md). [Аудит](AUDIT_V42_RU.md) · [Матрица и индекс](FEATURE_MATRIX_V42.md)

## Кто выполняет операцию

```mermaid
flowchart TD
    H[Helper · Qt] -->|локально| L[Store локального профиля]
    H -->|задания| B[BotThread и FamilyBot]
    B --> L
    H -->|удалённо| R[RemoteStore и RemoteActions]
    R -->|HTTPS · протокол 1| S[Server · владелец]
    S --> V[Store на сервере]
    S --> G[FamilyBot на сервере]
    G --> V
    F[Staff · Qt] -->|HTTPS · сессия| A[Staff API]
    A -->|разрешённые операции| V
    A --> G
    A -->|OAuth2| D[Discord]
    B --> D
    G --> D
    M[Manager · Qt] -->|OpenSSH · оператор| P[cramer-manager]
    M -->|отдельный профиль| X[Инвентаризация и обслуживание]
    P --> K[Архивы и версии]
```

**Helper.** run.py → majestic/app.py → GarpiWindow в ui.py. Данные профиля лежат вне EXE. При старте возможен перенос из прежнего каталога. Открытие Store выполняет миграции, поэтому аудит использует только новые временные файлы. Разные источники состояния — SQLite, QSettings, автозапуск Windows, системное хранилище учётных данных, файловые вложения. Успешная запись в один источник ничего не доказывает об остальных.

**Навигация.** rc12_navigation.SECTIONS определяет 15 разделов и 65 маршрутов. Несколько вкладок используют одну страницу, например «Сборы». rc12_ui.open_rc12_route переключает контекст, ui.apply_rc12_page проверяет часть ограничений владельца. WorkArea.active сопоставляет поколение, сервер и текущую вкладку. guarded отбрасывает устаревший ответ. WorkArea.guard регистрирует контроль изменений, но не все формы его вызывают. При уходе rc12_leave_form предлагает сохранить, отменить или остаться только для известных ей изменений. У редактора события и каталога рангов свои проверки.

**Запись.** Прямая локальная операция проходит через Store или store_write. Для удалённой записи store_write запускает Job и после ответа инвалидирует кэш. Для действий Discord используются network, BotThread или RemoteActions. Проверка доступности функции через capabilities не заменяет авторизацию. В режиме отрисовки RemoteStore ставит запрос в пул из двух потоков. При отсутствии свежих данных возвращает кэш или значение пустой БД. Ответ предыдущего поколения отбрасывается. Это важно для различения загрузки, пустой выборки и потерянной связи.

**Владелец.** server.py обслуживает HTTPS, проверяет учётные данные и версию протокола, ограничивает методы через server_api.py. Чтение и запись Store переносятся в поток. Вызовы Discord идут через Server и DiscordDesktopActions. Есть отдельные ограничения на прямое изменение параметров каптов. Совместимость со старым клиентом включает особую обработку capt_blocking_sheets и каталога рангов. Границы совместимости не определяются одним названием версии.

**Discord.** FamilyBot регистрирует команды в bot, control и service_discord. При setup_hook восстанавливаются представления активных событий, итогов каптов, набора, финансов, статистики, дисциплины, отпусков, произвольных панелей, Family Hub и проверки заявок. В on_ready происходит регистрация команд на стороне Discord. В фоне работают очереди, обновления и напоминания. Временные пользовательские меню и постоянные кнопки имеют разный жизненный цикл. Локальный аудит не вызывал login, connect или синхронизацию реальных команд.

**Staff.** run_staff.py → StaffWindow → QNetworkAccessManager → отдельное приложение staff_server. Вход через браузер, одноразовое состояние и ожидание сессии. Активные попытки и сессии хранятся в памяти сервера. Рестарт требует повторного входа. authorize перепроверяет участника и роль, отдельные методы проверяют полномочия на материалы и решения. Смена сессии и загрузки учитывает generation и load_generation. Видимость кнопки не заменяет эти проверки.

**Manager.** run_manager.py → ManagerWindow → manager_protocol. Профиль оператора использует OpenSSH и фиксированные операции помощника. Страница обслуживания через maintenance использует отдельный профиль. Режим чтения плана помощника не тождествен плану переключения приложения. Резервный архив данных, .cramer-manager.previous и возврат версии приложения имеют разные назначения. На этапе аудита задания выполнялись только на тестовых подстановках и временных файлах. Не проводились установка помощника, переключение релиза или вызовы рабочего SSH.

## Данные и совместимость

Store.db открывает отдельное соединение с тайм-аутом 10 секунд, включает внешние ключи, завершает транзакцию через контекст и закрывает соединение. WAL фиксируется в Store.__init__. BEGIN IMMEDIATE сериализует запись, но не определяет, насколько свежа давно открытая форма. Примеры различия — revision у решения по отпуску и его отсутствие у политики отпусков.

Порядок инициализации в store.py:126–146 — migrate, базовая схема, workspace, capt, payouts, rc3, rc4, rc5_statistics, rc6, rc7, personnel, leave, voice_audit, custom_panels, publications, rank_catalog, заполнение недостающих отметок. Номер user_version 19 не описывает все поздние таблицы. Проверка одной цифры недостаточна. Тестовая БД содержала 114 прикладных таблиц и sqlite_sequence, 77 индексов с учётом служебных, 4 представления, 2 триггера и 50 строк описания внешних ключей. Значения данных и секреты в инвентаризацию не включены.

|Контур|Что определяет целостность|
|---|---|
|Состав и рекрутинг|guild, member и локальный ID записи. Ник и Static ID могут меняться. Архивная анкета не должна зависеть от текущего набора вопросов.|
|Ранги и повышения|Стабильные ID, версия настроек, снимок требований и доказательства. Результат SQLite и фактическая выдача ролей происходят раздельно.|
|Отпуска|Политика отдельно от заявок. Конец периода исключающий, календарные границы рассчитываются в зоне сервера. История и очередь уведомлений независимы.|
|События|Состав, запись, резерв, готовность, явка и окончательный состав хранят разные факты. Связь с публикацией не определяет факт проведения.|
|Финансы|Источники выплат различаются. Для ручного расчёта проверяются operation, digest и переход состояния. Выгрузка TXT не подтверждает фактическое перечисление.|
|Панели|Пара guild и id, revision, active, message и JSON конфигурации. Для повторной публикации используется стабильный ID и маркер. Запись Discord и фиксация SQLite не образуют общую транзакцию.|
|Аудит|Служебные логи, рабочая история и история решений имеют разную видимость. Не являются интерактивной Discord-панелью.|

Ниже приведены фактические контракты из исходников. Наличие метода в списке подтверждено разрешением имени на классе. Это не проверка всех значений аргументов и ролей.

## HTTP-маршруты

|Метод|Путь|Обработчик|Регистрация|
|---|---|---|---|
|GET|`/v1/health`|self.health|majestic/server.py:67|
|GET|`/v1/probe`|self.probe|majestic/server.py:68|
|POST|`/v1/rpc`|self.rpc|majestic/server.py:69|
|POST|`/v1/staff/revoke`|staff.revoke_all|majestic/server.py:71|
|POST|`/staff/login`|self.login|majestic/staff_server.py:49|
|GET|`/staff/callback`|self.callback|majestic/staff_server.py:50|
|POST|`/staff/session`|self.session|majestic/staff_server.py:51|
|POST|`/staff/logout`|self.logout|majestic/staff_server.py:52|
|GET|`/staff/guilds`|self.guilds|majestic/staff_server.py:53|
|GET|`/staff/guilds/{guild}/directory`|self.directory|majestic/staff_server.py:54|
|GET|`/staff/guilds/{guild}/overview`|self.overview|majestic/staff_server.py:55|
|GET|`/staff/guilds/{guild}/claims`|self.claims|majestic/staff_server.py:56|
|GET|`/staff/guilds/{guild}/claims/{claim}/evidence`|self.evidence|majestic/staff_server.py:57|
|POST|`/staff/guilds/{guild}/claims/{claim}/decision`|self.decide|majestic/staff_server.py:58|
|GET|`/staff/guilds/{guild}/leave`|self.leave_list|majestic/staff_server.py:59|
|POST|`/staff/guilds/{guild}/leave/{leave}/decision`|self.leave_decide|majestic/staff_server.py:60|
|GET|`/staff/guilds/{guild}/events/{kind}`|self.events|majestic/staff_server.py:61|
|GET|`/staff/guilds/{guild}/voice`|self.voice|majestic/staff_server.py:62|
|GET|`/staff/guilds/{guild}/promotions/{record}/evidence`|self.promotion_evidence|majestic/staff_server.py:63|
|GET|`/staff/guilds/{guild}/promotions/{record}/evidence/{index}`|self.promotion_evidence|majestic/staff_server.py:65|
|GET|`/staff/guilds/{guild}/work/{section}`|self.work|majestic/staff_server.py:67|
|POST|`/staff/guilds/{guild}/work/{section}/{record}`|self.work_action|majestic/staff_server.py:68|

## Разрешённые вызовы RPC

Здесь указаны методы Python. До вызова сервер проверяет тип операции, а для ряда методов применяет дополнительные преобразования в Server.read_value и rpc.

|Вид|Операция|Определение|
|---|---|---|
|read|activity_by_actor|majestic/workspace.py:262|
|read|analytics|majestic/registration.py:615|
|read|attendance_summary|majestic/workspace.py:235|
|read|audit_details|majestic/workspace.py:266|
|read|capt_blocking_sheets|majestic/capt_results.py:461|
|read|capt_day|majestic/capt_results.py:367|
|read|capt_detail|majestic/capt_results.py:254|
|read|capt_finish_preview|majestic/capt_results.py:97|
|read|capt_preview|majestic/capt_results.py:455|
|read|capt_rate_preview|majestic/payouts.py:255|
|read|capt_sheet|majestic/capt_results.py:467|
|read|capt_statistics|majestic/capt_results.py:541|
|read|combined_log_routes|majestic/personnel.py:264|
|read|directory|majestic/workspace.py:332|
|read|event|majestic/store.py:271|
|read|event_cards|majestic/workspace.py:402|
|read|event_detail|majestic/workspace.py:441|
|read|event_scope|majestic/workspace.py:279|
|read|family_history|majestic/workspace.py:466|
|read|family_rating|majestic/rc4_data.py:276|
|read|finance_defaults|majestic/family_features.py:142|
|read|finance_events|majestic/family_features.py:104|
|read|finance_history|majestic/payouts.py:45|
|read|finance_overview|majestic/finance_admin.py:29|
|read|guild_enabled|majestic/multiguild.py:26|
|read|guild_ids|majestic/workspace.py:395|
|read|guild_info|majestic/multiguild.py:22|
|read|legacy_finance_file|majestic/payouts.py:71|
|read|lineup|majestic/registration.py:71|
|read|owner_id|majestic/workspace.py:549|
|read|payout_candidates|majestic/family_features.py:91|
|read|payout_history|majestic/payouts.py:152|
|read|payout_preview|majestic/payouts.py:137|
|read|payout_record|majestic/payouts.py:148|
|read|people_config|majestic/personnel.py:231|
|read|personal_paid|majestic/family_hub_data.py:15|
|read|recruitment_report|majestic/family_features.py:480|
|read|recruitment_row|majestic/family_features.py:365|
|read|recruitment_rows|majestic/family_features.py:380|
|read|registration|majestic/registration.py:64|
|read|report|majestic/store.py:377|
|read|settings|majestic/store.py:166|
|read|settlement|majestic/rc4_data.py:204|
|read|settlement_events|majestic/rc4_data.py:153|
|read|settlement_players|majestic/rc4_data.py:192|
|read|statistics_period|majestic/rc4_data.py:73|
|read|statistics_periods|majestic/statistics_admin.py:36|
|read|templates|majestic/workspace.py:540|
|write|edit_template|majestic/workspace.py:560|
|write|update_settings|majestic/store.py:189|
|discord|add_late_member|majestic/desktop_actions.py:755|
|discord|archive_test_rows|majestic/desktop_actions.py:635|
|discord|attendance_admin|majestic/desktop_actions.py:715|
|discord|change_caller|majestic/desktop_actions.py:106|
|discord|change_family_roles|majestic/desktop_actions.py:156|
|discord|check_log_routes|majestic/desktop_actions.py:346|
|discord|check_routes|majestic/desktop_actions.py:288|
|discord|check_service|majestic/desktop_actions.py:665|
|discord|combined_logs|majestic/desktop_actions.py:381|
|discord|configure_service|majestic/desktop_actions.py:461|
|discord|desktop_action|majestic/desktop_actions.py:879|
|discord|desktop_bonus|majestic/desktop_actions.py:772|
|discord|desktop_capt|majestic/desktop_actions.py:924|
|discord|desktop_capt_sheet|majestic/desktop_actions.py:949|
|discord|desktop_custom_panels|majestic/desktop_actions.py:507|
|discord|desktop_event|majestic/desktop_actions.py:791|
|discord|desktop_finance_cleanup|majestic/desktop_actions.py:621|
|discord|desktop_leave_action|majestic/desktop_actions.py:549|
|discord|desktop_leave_policy|majestic/desktop_actions.py:532|
|discord|desktop_leave_rows|majestic/desktop_actions.py:544|
|discord|desktop_payout|majestic/desktop_actions.py:919|
|discord|desktop_publish_leave|majestic/desktop_actions.py:571|
|discord|desktop_settlement|majestic/desktop_actions.py:912|
|discord|desktop_voice_audit|majestic/desktop_actions.py:555|
|discord|desktop_work_journal|majestic/desktop_actions.py:495|
|discord|diagnose_discord|majestic/desktop_actions.py:643|
|discord|edit_family_identity|majestic/desktop_actions.py:216|
|discord|edit_recruitment_identity|majestic/desktop_actions.py:150|
|discord|edit_recruitment_static|majestic/desktop_actions.py:145|
|discord|export_contract|majestic/desktop_actions.py:783|
|discord|inventory|majestic/discord_desktop.py:30|
|discord|invitation|majestic/desktop_actions.py:99|
|discord|manage_trash|majestic/desktop_actions.py:92|
|discord|personnel_baseline|majestic/desktop_actions.py:402|
|discord|personnel_settings|majestic/desktop_actions.py:359|
|discord|publish_control|majestic/desktop_actions.py:693|
|discord|publish_family_hub|majestic/desktop_actions.py:584|
|discord|publish_service|majestic/desktop_actions.py:482|
|discord|publish_statistics|majestic/desktop_actions.py:577|
|discord|rc12_hub_preview|majestic/rc12_discord.py:265|
|discord|rc12_personnel|majestic/rc12_discord.py:194|
|discord|rc12_publication|majestic/rc12_discord.py:221|
|discord|rc12_publication_targets|majestic/rc12_discord.py:211|
|discord|rc12_rank_catalog|majestic/rc12_discord.py:146|
|discord|rc12_rank_resume|majestic/rc12_discord.py:179|
|discord|rc12_rank_save|majestic/rc12_discord.py:158|
|discord|refresh_members|majestic/desktop_actions.py:221|
|discord|reset_statistics_period|majestic/desktop_actions.py:630|
|discord|review_recruitment|majestic/desktop_actions.py:131|
|discord|save_capt_settings|majestic/desktop_actions.py:903|
|discord|save_log_routes|majestic/desktop_actions.py:351|
|discord|save_rank_priorities|majestic/desktop_actions.py:416|
|discord|save_routes|majestic/desktop_actions.py:235|
|discord|service_roles|majestic/desktop_actions.py:424|
|discord|set_system_owner|majestic/desktop_actions.py:72|
|discord|statistics_reset|majestic/desktop_actions.py:592|
|discord|test_embed|majestic/desktop_actions.py:703|
|discord|toggle_guild|majestic/desktop_actions.py:83|
|discord|update_bot_identity|majestic/desktop_actions.py:731|

## Фактическая схема SQLite

Снимок пустого профиля после всех миграций. Для поиска следов сохранения рядом с названием таблицы приведены имена полей, включая JSON-контейнеры. Метаданные самой SQLite исключены.

|Таблица|Поля|
|---|---|
|action_log|id, guild, event, actor, action, stamp|
|application_lifecycle|application, interview_finished, archived, deleted|
|attendance|event, member, confirmed_by|
|attendance_absences|event, member, confirmed_by|
|attendance_capture|event, state|
|attendance_removals|event, member, actor, stamp, reason|
|attendance_scope|event, member, roles|
|bonus_exports|event, revision, actor, stamp, data|
|capt_changes|id, guild, event, member, actor, stamp, action, before_value, after_value, reason|
|capt_kills|event, member, kills, locked, revision|
|capt_results|event, outcome, rate, approved, revision, needs_sync, individual|
|capt_sheet_events|sheet, event, reserved|
|capt_sheets|id, guild, day, zone, state, actor, stamp, selection, snapshot, digest, file_text|
|checkins|event, member, method, stamp|
|codes|digest, discord, expires|
|completed_lineup|event, member|
|contract_payouts|event, file_text, actor, stamp|
|deliveries|event, revision, slot, claimed|
|directory_freshness|guild, stamp|
|directory_members|guild, member, name, rank, avatar, caller, family|
|directory_snapshots|guild|
|discord_profiles|guild, member, nickname, static_id, real_name, roles, server_nickname, avatar|
|emergency|guild, sent|
|event_member_roles|event, member, roles|
|event_moderators|event, member|
|event_pages|event, page, message|
|events|id, guild, channel, organizer, role, title, description, starts, place, kind, mandatory, emergency, state, message, revision, event_type, completed_at|
|finalized_rosters|event|
|finance_lineup|event, member, nickname, static_id, roles, position|
|guild_registry|guild, name, disabled|
|hidden_events|event|
|links|discord, telegram|
|manual_payouts|id, guild, actor, stamp, state, operation, parameters, digest, snapshot|
|members|guild, member, name|
|notification_queue|id, event, member, kind, discord_sent, telegram_sent|
|panels|guild, channel, message|
|player_notes|guild, member, notes|
|profile_overrides|guild, member, nickname, static_id, real_name|
|profiles|guild, member, nickname, static_id|
|purged_events|event, guild, removed|
|rc11_audit|id, guild, area, actor, member, action, detail, stamp, channel, delivery|
|rc11_card_updates|event, version|
|rc11_claims|id, sanction, kind, amount, note, stamp, state, reviewer, decision, changed|
|rc11_event_reminders|event, member, stamp|
|rc11_promotions|id, guild, member, rank, direction, reason, stamp, revision, state, reviewer, decision, recommended, plan, channel, message, changed|
|rc11_publication_changes|publication, revision, actor, kind, content, stamp|
|rc11_publications|id, guild, actor, channel, nonce, content, media, stamp, state, message, sent, revision|
|rc11_qualification|guild, event, member, stamp|
|rc11_sanction_receipts|guild, actor, operation, sanction|
|rc11_sanctions|id, guild, member, actor, reason, stamp, ends, terms, state, confirmed, closed_by, closed_at, decision|
|rc11_seniority|guild, member, rank, role, since|
|rc11_settings|guild, area, revision, data|
|rc12_promotion_snapshots|promotion, current_rank, target_rank, catalog_revision, requirements, evidence|
|rc12_publication_keys|guild, actor, key, publication|
|rc12_rank_catalog|guild, revision, data|
|rc12_rank_operations|guild, operation, actor, revision, data, players, status, stamp|
|rc13_custom_panels|guild, id, revision, active, config, message|
|rc13_discipline_dm|sanction, state, message|
|rc13_discipline_evidence|claim, image|
|rc13_leave|id, guild, member, starts, ends, days, reason, state, revision, pause, excuse, decision, created|
|rc13_leave_dm|event, state, message|
|rc13_leave_history|id, request, actor, stamp, action, detail|
|rc13_leave_roles|guild, member, role|
|rc13_leave_settings|guild, data|
|rc13_promotion_proof|promotion, position, image|
|rc13_voice_log|id, guild, member, previous, channel, stamp, duration, destination, delivery|
|rc13_voice_open|guild, member, channel, started|
|rc13_voice_route|guild, channel|
|rc3_capt_damage|event, member, damage|
|rc3_capt_policy|event, damage_rate|
|rc3_event_preferences|guild, member, kind, data|
|rc3_event_requests|guild, member, request, event|
|rc3_recruitment_photo|guild, member, photo, filename|
|rc4_capt_review|event, closed|
|rc4_drafts|guild, actor, kind, token, revision, data|
|rc4_periods|guild, stamp, actor|
|rc4_settlements|id, guild, event, actor, stamp, mode, state, operation, snapshot|
|rc4_static_pins|guild, member, static|
|rc4_test_finance_archive|guild, source, number, stamp, actor|
|rc5_stat_exclusions|guild, category, subject, member|
|rc5_stat_periods|id, guild, stamp, summary|
|rc5_stat_resets|guild, actor, receipt, digest, stamp, result|
|rc6_archived_applications|guild, application, receipt|
|rc6_archived_events|guild, event, receipt|
|rc6_reset_preparations|guild, actor, receipt, digest, backup, checksum, expires|
|rc6_reset_revisions|guild, revision|
|rc6_reset_sync|guild, kind, channel, message, attempt, due, revision|
|rc7_application_state|application, voice, decision, roles, invited_by, invited_at|
|rc7_delivery|guild, key, kind, payload, stamp, channel, message, done, due, attempts|
|rc7_finance_hidden|guild, source, number, receipt|
|rc7_finance_operations|guild, actor, receipt, digest, backup, checksum, expires, result|
|rc7_membership|guild, member, joined, present|
|rc7_routes|guild, data|
|rc8_legacy_draft_attachments|guild, member, draft_key, photo, filename|
|recruitment|id, guild, member, static, nick, questions, answers, photo, filename, status, created, channel, message, actor, decided, reason, interviewer, interview_at, needs_sync|
|recruitment_departed|guild, member|
|recruitment_drafts|guild, member, questions, answers, draft_key, revision|
|registration_config|event, capacity, closes, closed, roles, priority_roles, priority_slots, voice, check_before, check_after, voice_minutes|
|registration_extras|event, options|
|replacement_offers|event, member, expires, state|
|replacement_runs|event, stamp|
|replies|event, member, status, reason|
|reply_history|event, member, status, reason, recorded|
|roster|event, member|
|service_panels|guild, kind, channel, message|
|settings|guild, data|
|signups|id, event, member, reserved, priority, role_ids, registered_at|
|statistics_reset|event|
|system_owner|singleton, member|
|telegram_cards|event, chat, message|
|template_tombstones|guild, name|
|templates|guild, name, data|
|trash_details|event, removed, actor|
|weekly_reports|guild, week|
