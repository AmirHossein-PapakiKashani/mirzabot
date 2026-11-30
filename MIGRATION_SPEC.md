# Mirza Bot — PHP → async Python migration specification

**Repository audit:** current checkout, branch `arena/c9e71b54-mirzabot`; source tree inspected through 2026-11-29. This is an analysis/specification only: no Python implementation has been created. This is a static code audit, not a claim that every remote service or gateway was integration-tested. Exact request schemas differ by installed panel version, so retain recorded examples/fixtures from production before switching traffic.

## Executive summary

Mirza Bot is a stateful, feature-rich Telegram VPN storefront, not a single webhook handler. The PHP application is a collection of Apache/PHP endpoints sharing a MySQL database and extensive global helper state. `index.php` and `admin.php` implement the customer/admin Telegram update dispatchers; `api/` hosts JSON/admin/mini-app endpoints; `payment/` hosts provider return/webhook endpoints; `sub/` serves subscription links; `cronbot/` is a minute-driven job dispatcher. Bot configuration and much of application configuration are persisted in tables, while deployment secrets are generated into `config.php`.

Recommended target: FastAPI owns webhook, mini-app, payment callback, health and subscription HTTP routes; aiogram 3 owns Telegram update routing and keyboards; SQLAlchemy 2 async models/repositories own persistence; explicit service/use-case modules own purchases, payment settlement and panel operations; APScheduler or a durable task queue replaces cron scripts. Preserve current callback payloads, localized button labels, invoice identifiers and existing database contents during a compatibility period. Money, payment finalization and panel side effects require idempotency/transactions before adopting async concurrency.

---

## 1. Architecture & entrypoints

### Runtime, layout, dependencies

- `composer.json` declares PHP `>=8.2` (platform pin 8.2.0), package `endroid/qr-code ^6.0`; README currently describes PHP 8.4.27+ / newer. Installer dynamically selects PHP and enables PDO MySQL, cURL, mbstring, zip, GD, intl, XML and bcmath. `composer.lock` exists. `vendor/` is **not present in this checkout**, despite `index.php` requiring `vendor/autoload.php`; production installation is expected to run Composer.
- First-party app: `index.php` (large customer update dispatcher), `admin.php` (admin dispatcher), `botapi.php` (Telegram transport/markup helpers), `function.php` (DB, config, payment, cron, panel utilities), `keyboard.php` (keyboard construction), `panels.php` + `panels/{Api,Drivers}`, `jdf.php` (Jalali date support), `config.php` (deployment credentials/database), `db/` (runtime schema bootstrap, definitions and 17 migrations).
- HTTP interfaces: `api/*.php` (JSON endpoints including `miniapp.php`), `payment/*.php` (gateway create/return/webhook), `sub/index.php` (subscription link proxy), `app/` (Telegram Mini App static bundle/PHP host), `panel/` (browser admin panel), root endpoints and `request.php` (cURL wrapper).
- Operational: `cronbot/` scheduler and scripts; `install.sh`, `install/` installer/probes; `vpnbot/Default` and `vpnbot/update` are agent-bot template copies. `ibsng/` contains IBSng client. `lang/{fa,en,ru,zh}.php` contains translation catalogs. `.htaccess` protects source/config-like files and disables indexes; API-specific `.htaccess` files also exist.

### Entrypoints and update flow

1. Telegram webhook is installed by `install.sh`/helper functions against the public bot URL, with `index.php` as the main webhook entry. `index.php` sets timezone `Asia/Tehran`, loads config, Telegram helpers, Jalali dates, functions, keyboard, Composer autoload, panel layer and language catalog. It validates Telegram source IP, webhook secret, handles membership changes and pre-checkout/successful-payment updates, ensures a user row, acquires a MySQL named lock per Telegram user, then dispatches callback/message text through long customer/admin condition chains.
2. `admin.php` is included/routed for admin updates; admin authorization/role filtering precedes its own large command/menu/state branches. `botapi.php` builds `https://api.telegram.org/bot{token}/{method}` requests using cURL and form/multipart payloads.
3. `cronbot/run.php` is the scheduled dispatcher. It locks against overlap, limits host concurrency, loads job schedules and includes due scripts. Installer maintains a once-per-minute crontab entry; local CLI invocation is preferred, with HTTP curl fallback supported.
4. `api/index.php` dispatches REST-style API functionality; individual files under `api/` serve settings, users, products, invoices, payment, discounts, panels, etc. `api/miniapp.php` authenticates with a `Bearer` session token stored in `user.token`.
5. Gateway return endpoints/webhooks in `payment/`; static mini app at `/app/`; customer subscription proxy at `/sub/{invoice_id}`. Web panel is PHP under `/panel/`.

### Configuration, secrets, environment

- `config.php` holds `$dbhost`, `$dbname`, `$usernamedb`, `$passworddb`, `$APIKEY` (Telegram bot token), `$adminnumber`, `$domainhosts`, `$usernamebot`; repository file has install-time placeholders, not usable live credentials. It sets PDO options (exception mode, associative fetch, native prepares), UTF-8 MB4 connection and configurable `$request_exec_timeout` (default null).
- Application settings are DB-backed in `config(scope,name,value)` and include `setting`, `pay`, `topic` namespaces. Panel URL/username/password/API secret/login token/cache and protocol settings are in `marzban_panel`. Agent bot tokens/admin IDs/webhook secrets are in `botsaz`. User Mini App tokens are in `user.token`. These database values are secrets and should be encrypted at rest or moved to secret storage as appropriate.
- `install.sh` accepts CLI flags `--token`, `--admin`, `--domain`, `--db-user`, `--db-pass`, `--version`, `--channel`; it persists answers in installer state/config, generates DB credentials and installs webhook/cron. Do not pass credentials on a shell command line in the new deployment interface.
- PHP code has no general `.env` loading or conventional application env contract; uses `getenv('PATH')` / `getenv('HOME')` only for system utilities. Installer shell state/config values are not runtime env vars. Proposed Python env/secrets: `DATABASE_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `PUBLIC_BASE_URL`, `APP_TIMEZONE`, `LOG_LEVEL`; gateway/panel credentials should be secret-manager-backed and not committed.
- No live hardcoded bot/database credentials found in tracked `config.php`; source contains public service URLs, default/admin labels, sample URLs and generated secrets. Still treat current DB/config dump and `storage/`, logs, agent-bot config files as sensitive.

---

## 2. Database schema & state extraction

### Database and SQL behavior

MySQL/MariaDB, InnoDB, `utf8mb4_unicode_ci` by default. `db/bootstrap.php` includes `Schema.php`, renames legacy table names, creates/extends definitions in `db/tables/*.php`, runs sorted migrations `001`–`017`, and applies indexes. Tables may be created/altered at application startup; some helper updates even add unknown columns dynamically. Use a deliberate Alembic migration chain instead; never reproduce request-time DDL.

**Foreign keys:** the active table definitions declare none, but migration `013_id_payment_link.php` conditionally adds `invoice.id_payment → payment_report.id_order` and `service_other.id_payment → payment_report.id_order` with `ON DELETE SET NULL ON UPDATE CASCADE` (after orphan cleanup and only when key/collation checks permit). Other relationships are implicit string/id links. Inspect `information_schema` on the real database before assuming those two constraints exist. Primary keys and unique constraints are noted below. Column names/casing intentionally match legacy names; normalize in Python ORM attributes while preserving DB names for in-place migration.

**Raw SQL patterns:** generic `select()` constructs `SELECT field|COUNT(*) FROM table [WHERE field = :whereValue] [LIMIT 1]`; `update()` creates `UPDATE table SET field=? [WHERE whereField=?]`, normalizing arrays to JSON; `rowExists()` is a parameterized existence query. CRUD wrappers validate identifiers and parameterize values, but callers also issue many inline prepared queries, joins, aggregates, correlated subqueries, `INSERT IGNORE`, `ON DUPLICATE KEY UPDATE`, `GET_LOCK`, `CAST(... AS UNSIGNED)`, `ORDER BY RAND()`, `information_schema` DDL, `RENAME TABLE`, and dynamic column/table operations. Audit every interpolated identifier and remaining concatenated condition during port. Keep SQL parameterized and use SQLAlchemy expressions; use explicit row locking/unique constraints instead of MySQL GET_LOCK.

### Active schema inventory

Column lists and types below are from `db/tables/*.php` creation definitions. Additional compatibility columns are applied by each definition/migrations; listed immediately afterward where material. No active schema FKs.

| Table | Columns (PK **bold**) / constraints |
|---|---|
| `user` | **id** VARCHAR(500) PK; limit_usertest INT; roll_Status BOOL; username VARCHAR(500); Processing_value, Processing_value_one, Processing_value_tow, Processing_value_four TEXT; step VARCHAR(500); description_blocking TEXT NULL; number VARCHAR(300); Balance INT; User_Status VARCHAR(500); pagenumber INT; message_count, last_message_time VARCHAR(100); agent VARCHAR(100); affiliatescount, affiliates VARCHAR(100); namecustom, number_username VARCHAR(300); register, verify, cardpayment VARCHAR(100); codeInvitation VARCHAR(100) NULL; pricediscount VARCHAR(100) default '0'; hide_mini_app_instruction VARCHAR(20) default '0'; maxbuyagent, joinchannel VARCHAR(100); checkstatus VARCHAR(50); bottype TEXT; score INT; limitchangeloc VARCHAR(50); status_cron VARCHAR(20); expire, token VARCHAR(100); lang VARCHAR(5) default fa. Added: `low_balance_alert_sent` TINYINT(1). |
| `admin` | **id_admin** VARCHAR(500) PK; username VARCHAR(1000); password VARCHAR(1000); rule VARCHAR(500). Runtime-added lengths/defaults can be narrower VARCHAR(200). |
| `config` | **(scope,name)** composite PK; scope VARCHAR(20); name VARCHAR(191); value MEDIUMTEXT NULL. |
| `marzban_panel` | **id** INT UNSIGNED AUTO_INCREMENT; code_panel VARCHAR(200); name_panel VARCHAR(2000); status VARCHAR(500); url_panel VARCHAR(2000); username_panel VARCHAR(200); password_panel TEXT; agent VARCHAR(200); sublink/config VARCHAR(500); MethodUsername VARCHAR(700); TestAccount, limit_panel, namecustom, Methodextend, conecton, inboundid, type, inboundstatus, inbound_deactive, time_usertest, val_usertest VARCHAR(100); linksubx VARCHAR(1000); secret_code VARCHAR(200); priceChangeloc VARCHAR(200); priceextravolume, pricecustomvolume, pricecustomtime, priceextratime, mainvolume, maxvolume, maintime, maxtime VARCHAR(500); status_extend VARCHAR(100); datelogin, proxies, inbounds TEXT; subvip/changeloc/on_hold_test/version_panel VARCHAR(60); customvolume, hide_user TEXT; display_order INT. `code_panel` / `name_panel` have non-unique indexes. |
| `product` | **id** INT UNSIGNED AUTO_INCREMENT; code_product VARCHAR(200); name_product VARCHAR(2000); price_product, Volume_constraint VARCHAR(2000); Location VARCHAR(200); Service_time VARCHAR(200); agent VARCHAR(100); note TEXT; data_limit_reset VARCHAR(200); one_buy_status VARCHAR(20); inbounds, proxies TEXT; category VARCHAR(400); hide_panel TEXT; status_product VARCHAR(20) default active; display_order INT. Added `limit_ip` INT default 0. |
| `invoice` | **id_invoice** VARCHAR(200) PK; id_user VARCHAR(200); username VARCHAR(300); Service_location VARCHAR(300); time_sell VARCHAR(200); name_product VARCHAR(200); price_product, Volume, Service_time VARCHAR(200); uuid TEXT; note VARCHAR(500); user_info TEXT; bottype VARCHAR(200); refral VARCHAR(100); time_cron VARCHAR(100); notifctions TEXT NOT NULL; Status VARCHAR(200); id_payment VARCHAR(20); payable_amount VARCHAR(20); discount_code VARCHAR(200). |
| `payment_report` | **id** INT UNSIGNED AUTO_INCREMENT; id_user VARCHAR(200); id_order VARCHAR(80); time, at_updated, price VARCHAR(200); dec_not_confirmed TEXT; Payment_Method VARCHAR(400); payment_Status VARCHAR(100); bottype VARCHAR(300); message_id INT; id_invoice VARCHAR(1000). No unique order constraint in definition; indexed by order/status/user. |
| `service_other` | **id** INT UNSIGNED AUTO_INCREMENT; id_user VARCHAR(500); username VARCHAR(1000); value VARCHAR(1000); time, price VARCHAR(200); type VARCHAR(1000); status VARCHAR(200); output TEXT; payable_amount, id_payment VARCHAR(20). |
| `discount` | **id** INT UNSIGNED AUTO_INCREMENT; code VARCHAR(2000); price, limituse, limitused VARCHAR(200). |
| `discountsell` | **id** INT UNSIGNED AUTO_INCREMENT; codeDiscount VARCHAR(1000); price VARCHAR(200); limitDiscount VARCHAR(500); agent VARCHAR(500); usefirst, useuser, code_product, code_panel, time, type VARCHAR(100); usedDiscount VARCHAR(500). |
| `giftcodeconsumed` | **id** INT UNSIGNED AUTO_INCREMENT; code VARCHAR(2000); id_user VARCHAR(200). |
| `affiliates` | description TEXT; status_commission, Discount, price_Discount VARCHAR(200); porsant_one_buy VARCHAR(100); id_media VARCHAR(300). No PK declared. |
| `cancel_service` | **id** INT UNSIGNED AUTO_INCREMENT; id_user VARCHAR(500); username VARCHAR(1000); description TEXT; status VARCHAR(1000). |
| `card_number` | **cardnumber** VARCHAR(500) PK; namecard VARCHAR(1000). |
| `channels` | remark VARCHAR(200); linkjoin VARCHAR(200); link VARCHAR(200). No PK declared. |
| `help` | **id** INT UNSIGNED AUTO_INCREMENT; name_os VARCHAR(500); Media_os VARCHAR(5000); type_Media_os VARCHAR(500); category TEXT; Description_os TEXT. |
| `departman` | **id** INT UNSIGNED AUTO_INCREMENT; idsupport VARCHAR(200); name_departman VARCHAR(600); unique index on `(idsupport(100), name_departman(150))`. |
| `support_message` | **id** INT UNSIGNED AUTO_INCREMENT; Tracking, idsupport, iduser VARCHAR(100); name_departman VARCHAR(600); text/result TEXT; time VARCHAR(200); status ENUM('Answered','Pending','Unseen','Customerresponse','close'). |
| `manualsell` | **id** INT UNSIGNED AUTO_INCREMENT; codepanel, codeproduct VARCHAR(100); namerecord VARCHAR(200); username VARCHAR(500) NULL; contentrecord TEXT; status VARCHAR(200). |
| `requestagent` | **id** VARCHAR(500) PK; username, time, Description, status, type VARCHAR(500); price VARCHAR(100) NULL. |
| `reagent_report` | **id** INT UNSIGNED AUTO_INCREMENT; user_id BIGINT UNIQUE; get_gift BOOL; time VARCHAR(50); reagent VARCHAR(30). |
| `wheel_list` | **id** INT UNSIGNED AUTO_INCREMENT; id_user, time, first_name, wheel_code, price VARCHAR(200). |
| `app` | **id** INT UNSIGNED AUTO_INCREMENT; name VARCHAR(200); link VARCHAR(200). |
| `logs_api` | **id** INT UNSIGNED AUTO_INCREMENT; header/data JSON NULL; ip, time, actions VARCHAR(200). |
| `botsaz` | **id** INT UNSIGNED AUTO_INCREMENT; id_user, bot_token VARCHAR(200); admin_ids TEXT; username VARCHAR(200); setting TEXT NULL; hide_panel JSON NOT NULL; webhook_secret VARCHAR(200) default ''; time VARCHAR(200). |

Schema caveat: `db/tables.php` lists 26 active tables above, but runtime migration history renames legacy tables and can leave historical/installation-specific tables. `paysetting` and `shopsetting` were renamed to lower case in old migrations, then configuration was consolidated into `config`; do not assume they are part of the current table inventory. `db/migrations/017_config_import.php` is key for importing legacy config records.

### State machine (persisted `user.step`)

- `step` is a free-form string, not a constrained enum and not aiogram FSM state. `step($value,user_id)` writes one state directly. State payload is spread across `Processing_value`, `_one`, `_tow`, `_four`, plus `pagenumber`, user settings and sometimes temporary `storage` files. State is global per user, updated by callbacks/text branches across both `index.php` and `admin.php`.
- On first observed user update, user row is `step='none'` (other defaults include active status, `Balance=0`, page 1). `/start`, home/back/cancel branches and successful payment often reset to `home` or `none`. Callback navigation sets context and moves to a named state; the next Telegram message is interpreted as the requested value. A matching handler validates or directly stores it, advances to next step or `home`/`none`, or repeats current state after an error. Most branches are hand-coded; the DB does not encode allowed transitions. The bot-level MySQL named lock currently prevents concurrent same-user updates; replacement needs durable user-level serialization / optimistic versioning.
- User-facing/customer state families include purchase/product/region/username and custom-username selection; free test; service lookup/renewal, extra time/volume, location change and cancellation; wallet/deposit and payment gateway config; gift/discount/referral/wheel; support ticket and attachments; verification/phone; help content; Mini App support and admin workflows. Admin state families include panel add/edit/test credentials, product/category/inbound/protocol/price management, payment and gateway settings, channel/card/help/app settings, roles/admin/user moderation and balance, bulk messaging, reports/cron settings, referral/reseller and bot-builder settings. **Input expectations are field-specific**: callback selects an entity; text message is free text, numeric amount/day/GB/percent, username, URL/credential, comma/list/json-like value, or confirmation token; photos/documents are receipt or help media. Do not infer a numeric type from the field name because values are persisted as VARCHAR/TEXT.
- Payment-specific states include `get_step_payment_buy` and `get_step_payment_service`, where payment order ID is linked to an `invoice` or `service_other` row and state reset to home. Panel/admin forms commonly use sequential `add_name_panel` → `add_link_panel` → `add_username_panel` → `add_password_panel`, plus other `get*` and `change_*` states; saving a field often routes back to panel/product edit menu. Refund/receipt states require admin decision and payment-status guards.
- **Static state census:** below is the full literal state-value census extracted from `step('literal', ...)` calls and literal `$user['step']` comparisons in tracked PHP. It is intentionally a source inventory, not a promise every value is reachable; duplicate copies in `vpnbot/` templates and dead/legacy branches exist. A small set of states is dynamically supplied to `step()` and thus cannot be inferred from literals alone. Use this list as compatibility test input, then produce a transition matrix from reachable handler branches before implementation. For each state, extraction should record `(entry callback/button/command, payload slots, accepted message kind + validation, success next state, error retry, cancel/back route, role guard)` from `index.php`/`admin.php`.

#### Complete static state-value manifest

The full literal census is attached after this specification as a line-oriented appendix. Names are retained exactly, including historical misspellings, since persistent DB values and callbacks can reference them.

---

## 3. Telegram command & callback inventory

### Slash commands observed

Customer: `/start` (also `/start <payload>` referral/deep-link), `/services`, `/free`, `/help`, `/support`, `/wallet`, `/buy`, `/privacy`, `/gift`, `/tron`, `/usd`. Admin/operator and message-mode commands: `/all`, `/config <...>`, `/extend <...>`, `/id [..]`, `/link <...>`, `/links`, `/panel`, `/sub <...>`, `/user [..]`, `/end`, `/finish`, `/remove`, `/end_hide`. Some are contextual text commands rather than BotFather command-menu entries. The implementation should preserve both exact text and parsing order; `/start payload` parsing currently uses string matching and can collide with ordinary text.

### Reply keyboard

Main keyboard is DB-configurable JSON (`config.setting.keyboardmain`) with canonical key labels translated for fa/en/ru/zh. Main slots: sell, extend, user test, wheel/luck, purchased services, account wallet, affiliates, tariff list, support, help, agent panel and request-agent. Additional context keyboards cover home/back/cancel, service list/pagination, payment methods, receipt/card selection, support categories, admin navigation, and confirmation. Labels are not stable literals in `keyboard.php`: they are localized through `lang/*.php` and may be customized. Migration must ingest stored keyboard JSON and language maps; do not replace callbacks with English text matching.

### Inline callback protocol

Payloads are assembled through `json_encode` keyboard structures in `index.php`, `admin.php`, `keyboard.php` and `api` handlers. Existing namespace/prefix patterns include (the suffix after separator is generally a DB ID, code, location, enum or user ID):

- Customer navigation/actions: `start`, `buy`, `buyback`, `buybacktow`, `usertestbtn`, `locationtest_{...}`, `helpbtn`, `helpbtns`, `supportbtns`, `account`, `backorder`, `back`, `home`, `cancel`, service/config/product/location selection, `paygwback`, and callbacks for `wheel_luck` / help/tutorial categories.
- User/admin management: `manageuser_{id}`, `updateinfouser_{id}`, `addbalanceuser_{id}`, `lowbalanceuser_{id}`, `banuserlist_{id}`, `unbanuserr_{id}`, `addagent_{id}`, `removeagent_{id}`, `confirmnumber_{id}`, `Percentlow_{id}`, `sendmessageuser_{id}`, `vieworderuser_{id}`, `affiliates-{id}`, `removeaffiliate-{id}`, `removeaffiliateuser-{id}`, `showcarduser-{id}`, `verify_{id}`, `unverify-{id}`, `carduserhide-{id}`, `addordermanualـ{id}` (Persian separator), `limitusertest_{id}`, `viewpaymentuser_{id}`, `transferaccount_{id}`, `disableconfig-{id}`, `activeconfig-{id}`, `confirmchannel-{id}`, `zerobalance-{id}`, `statuscronuser-{id}`, `maxbuyagent_{id}`, `createbot_{id}`, `removebotsell_{id}`, `setvolumesrc_{id}`, `settimepricesrc_{id}`, `hidepanel_{id}`, `removehide_{id}`, `expireset_{id}`, `changeloclimitbyuser_{id}`.
- List/search/paging: `next_pageuser`, `previous_pageuser`, `next_pageuseragent_{type}`, `previous_pageuseragent_{type}`, `next_pageuserbalance`, `previous_pageuserbalance`, `next_pageuserrefral`, `previous_pageuserrefral`, `backlistuser`, `searchorder`, `searchuser`, `balanceuserlist`, `cartuserlist`, `alllistusers`, `agentlistusers`, `listrefral`, `viewpaymentuser_*`.
- Admin entities: `productedit_{id}`, `locationedit_{...}`, `remove-product`, `removecategory`, `removechannel`, `remove_help`, `giftcode_delete_{code}`, `giftcode_list`, `admin`, `adminlist`, `addnewadmin`, `removeadmin_{id}`, `confirmpaid`, `confirmaddorder`, `confirmremovepanel`, `backuser`, `action`, `username`, `iduser`, `typeagent-*`, `typeagenteditproduct_*`, `typecustomer_*`, `typebalanceall_*`, `typeusermessage-*`, `typepinmessage-*`, `typeservice-*`, `btntypemessage-*`, `locationmessage_{code}` / `locationmessage_all`, `cancel_sendmessage`, `Responseuser`, `startaction`, `systemsms`, `hide_mini_app_instruction`.

The callback census is broad but not exhaustive for computed concatenations; numerous values are built in keyboard helpers and panel/product handlers. aiogram migration should initially implement a single legacy callback dispatcher with exact prefix parsing, validate callback data against Telegram's 64-byte limit, acknowledge every callback promptly, and only then migrate to typed callback factories while dual-reading old payloads. Never trust callback IDs without ownership/admin authorization checks.

### Telegram Bot API method inventory

Confirmed literal method names passed to `telegram()` include `answerCallbackQuery`, `answerInlineQuery`, `answerPreCheckoutQuery`, `createForumTopic`, `createInvoiceLink`, `deleteMessage` (case variants `deletemessage`), `editForumTopic`, `editMessageText` (case variant `editmessagetext`), `forwardMessage`, `getChat`, `getChatMember`, `getFile`, `pinChatMessage`, `sendAudio`, `sendDice`, `sendDocument` (case variant `senddocument`), `sendMessage` (case variant `sendmessage`), `sendPhoto` (case variant `sendphoto`), `sendVideo` (case variant `sendvideo`), `setMyCommands`, `setWebhook`, and `unpinAllChatMessages`. Several Telegram method names are case-insensitive only by convention, so normalize method casing. `getChatMember` is used for forced-join checks. QR codes are generated via endroid/qr-code or helper and sent as photo/document (not a first-class Telegram API method). Support and bulk messaging also use forwarding/copy; the method census should be checked against runtime logs before removing the generic client.

---

## 4. VPN panel & payment gateway contracts

### Panel contract and adapter table

Legacy common contract is `BasePanelDriver` (`create/read/revokeSub/remove/modify/changeStatus/resetUsage/extendService/extraVolume/extraTime`); `PanelRegistry` selects driver by `marzban_panel.type`. Results are normalized loosely to `status/msg/data`, with panel-native JSON retained in `invoice.user_info`. Subscription links are sometimes rewritten as `https://{domain}/sub/{invoice_id}`. A Python `PanelClient` protocol should define typed service create/read/update/disable/reset/delete responses, timeouts/retries, exception taxonomy, response validation, redacted logging and idempotency where remote APIs support it.

| Adapter | Authentication | Observed endpoints / behavior |
|---|---|---|
| Marzban | POST form username/password → JWT `access_token`, cache in `marzban_panel.datelogin` roughly 1h; subsequent `Authorization: Bearer`. | `/api/admin/token`; GET `/api/user/{username}`, `/api/users?status=...`, `/api/nodes`, `/api/nodes/usage`, `/api/node/{id}`, `/api/inbounds`, `/api/system`; POST `/api/user` create, `/api/user/{username}/reset`, `/revoke_sub`; PUT `/api/user/{username}`, PUT `/api/node/{id}`, POST `/api/node/{id}/reconnect`; DELETE `/api/user/{username}`. Create payload includes `username`, `proxies`, `inbounds`, `data_limit` (bytes), `expire` or expiry strategy, `note`, `data_limit_reset_strategy`, optional IP limit; code reads `access_token`, user fields such as `username`, `status`, `used_traffic`, `data_limit`, `expire`, `subscription_url`, `proxies`, `links` and node usage/status. Exact create payload branches by product/panel config and require fixtures. |
| Marzneshin | POST form credentials to `/api/admins/token`, Bearer JWT cached similarly. | `/api/users` create; `/api/users/{username}` GET/PUT/DELETE; `/api/users/{username}/reset`, `/revoke_sub`, `/enable`, `/disable`; `/api/system/stats/users`. Payload uses `service_ids`, `data_limit`, `username`, `note`, reset strategy; expiry: `expire_date` + `fixed_date`, never/null, or `start_on_first_use` + `usage_duration`; reads `access_token`, user status/traffic/expiry/subscription details. |
| Hiddify | Basic auth header `Authorization: Basic base64(secret_code:)`. | `/api/v2/admin/user/` GET/POST; `/api/v2/admin/user/{uuid}/` update/delete; `/api/v2/admin/server_status/`. JSON user payload is assembled in driver with usage/expiry/name fields; reads UUID, username, status, usage, subscription links. |
| 3x-ui/Sanaei single | `password_panel` is passed as Bearer token by this repo (not an explicit PHP session-cookie login in this adapter). | `/panel/api/clients/get/{username}`, `/add`, `/update/{uuid}`, `/del/{username}`, `/resetTraffic/{username}`, `/traffic/{username}`, `/server/status`, `/{username}/attach`. Creation/update uses client email, UUID/subId, expiry milliseconds, total GB bytes, inbound IDs, IP limit; parses `obj.client`, `obj`/client counters, `subId`, links and usage. Confirm the deployed 3x-ui fork's auth expectations—other installations may require cookie login. |
| WGDashboard | custom `wg-dashboard-apikey: password_panel` header. | GET `/api/getWireguardConfigurationInfo?configurationName={inboundid}`, `/api/getAvailableIPs/{inboundid}`, `/api/downloadPeer/{inboundid}?id={publickey}`; POST `/api/addPeers/{inboundid}`, `/api/savePeerScheduleJob`, `/api/updatePeerSettings/{inboundid}`, `/api/deletePeerScheduleJob`, `/api/resetPeerData/{inboundid}`, `/api/deletePeers/{inboundid}`, `/api/allowAccessPeers/{inboundid}`. Parses peer `name`, public/private keys, allowed IP and transfer/usage; config generation/download is part of contract. |
| WG-Mate | `X-API-Key: password_panel`. | Base `/api`; `/users` list/create/read/update/delete; `/users/{id}/links`, `/users/{id}/subscription`; actions `/disable`, `/enable`, `/reset`, `/revoke`; plus status and link/config access. JSON `data` envelope, user `status`, `expiresAt`, `disableReason`, `subToken`, returned config `shareUri`. |
| Nexora | Bearer `password_panel`, base `/api/v1`. | GET `/users?limit=1000&q={username}`; POST `/users` creates `{name,desc,enable,volume,expiry,duration,templateIds,allTemplates,group,ipLimit?}`; PUT `/users/{id}` (existing user merged with patch); DELETE `/users/{id}`; POST `/users/bulk/reset-traffic` with `{ids:[id]}`. Revoke rotates `subId` through update. Reads `items[]` and compares `name` case-insensitively; user properties include `enable`, `duration`, `activatedAt`, `expiry`, `volume`, `up`, `down`, `id`, `subUrl`. |
| Rebecca/Rebeca | Bearer `password_panel`. | Marzban-like `/api/user`, `/api/user/{username}`, `/api/user/{username}/reset`, `/revoke_sub`, `/api/system`; JSON user creation from product protocols/service IDs; parse `username`, `status`, `expire`, traffic and subscription fields. |
| IBSng | Legacy IBSng web form/session flow via bundled `ibsng/Modules/IBSng.php`; credentials, login form/hidden session and HTML parsing (no standardized JSON contract). | Login then add/get/delete users and group/profile, credit/expiry; `IBSng.php` posts form data to configured host and parses HTML fields including user ID/password/credit. Replace with isolated sync adapter or threadpool until tested. |
| MikroTik | RouterOS REST basic auth credentials (URL/username/password) over `/rest`; cURL JSON. | `/rest/user-manager/user/add`, `/rest/user-manager/user-profile/add`, `/rest/user-manager/user?name=...`, `/rest/user-manager/user/monitor`, `/rest/user-manager/user/remove`; login/status endpoint. Payload is RouterOS user/profile fields; response arrays contain `.id`, profile/status/monitor counters. |
| Mirza Agent | Bearer panel `password_panel`. | Configured endpoint URL is used directly. GET `?actions=list_panel`; GET `?actions=get_user_data&username={username}`; POST `{actions:'user_create',username,data_limit_gb,expire_days,panel_id}`; PUT `{actions:'add_time_service',username,time_day}`, `{actions:'add_volume_service',username,data_limit_gb}`, or `{actions:'extend_service',username,data_limit_gb,time_day}`; DELETE `{actions:'user_delete',username}`; PUT `{actions:'change_link',username}` revokes subscription link. Accept is JSON; request wrapper posts/puts encoded JSON string. |
| Manual sale | no external API | Staff-supplied content/config, stored in `manualsell`; creates manual invoice/service record and reports status. |

**Transport risks:** `request.php` disables TLS peer verification globally, applies form encoding to arrays, has shared timeout, and can return null body; some raw cURL calls diverge. Python must verify TLS, differentiate JSON/form/multipart, set connect/read/write/pool timeouts, quote path params, bound retries to idempotent methods and redact all credentials. Some response handling uses loose `status == false` and `empty()` checks.

### Payment flows and ledger rules

Primary records are `payment_report` (pending gateway intent/status/method/amount/order) linked by `id_order` to `invoice.id_payment` or `service_other.id_payment`. Status strings are inconsistent in case: payment rows use `Unpaid`, `waiting`, `paid`, `expire` and other legacy terminal/error values; invoice service states use lowercase variants such as `unpaid`, `active`, `paid`, `Unsuccessful`. Normalize in a domain enum at the boundary, but retain legacy values while migrating. `claimPaymentPaid()` uses conditional update to avoid duplicate settlement; call `DirectPayment()` after claim. All settlement paths must be transactionally idempotent: settle status + order fulfillment/wallet/referral/cashback once, with provider event uniqueness and outbox for Telegram notifications.

- **Wallet/direct balance:** balance is `user.Balance` (integer, nominal local currency unit); additions use atomic `Balance = Balance + ?`, deductions conditional and can permit negative for reseller `agent='n2'` using `maxbuyagent`. Do not use floats; use integer minor units and explicit currency/exponent. Purchase price may be discounted and rounded to integer.
- **Purchase discount:** product base price is `product.price_product`; owner-specific `user.pricediscount` percentage is applied by `admin_order_price` (float arithmetic then round); discount codes/reseller/product/time/location overrides and first-buy flags are applied in the purchase/admin handlers. `discountsell.usedDiscount` increments atomically only under usage limit; consumed codes are recorded in `giftcodeconsumed`; release occurs for stale/cancelled pending orders. Discounts may attach to service extension too. Make reservation/consumption part of one DB transaction.
- **Referrals/cashback:** `user.affiliates` identifies inviter; `affiliates` stores commission settings (`status_commission`, discount, percentage fields); `user.affiliatescount`, `reagent_report`, invoice `refral` and payment `bottype` are involved. Percentages/cashback are configured in `config` (`pay` and other scopes); Telegram Stars cashback `chashbackstar`, NOWPayments cashback and gateway-specific cashback are separately applied. Check `DirectPayment()` and each webhook for distinct commission timing; migration must reproduce per gateway semantics with an explicit ledger table, not infer from current denormalized fields.
- **Card-to-card manual receipt:** user selects card from `card_number`, creates `payment_report` (manual method/status) and sends image/document; admins receive a forward/copy/report and approve/reject via callbacks (`confirmpaid`, etc.) / `croncard.php` can process automated receipt OCR/provider. Approval invokes `claimPaymentPaid()`/`DirectPayment()`. Preserve receipt file_id, message_id, reviewer, timestamps and rejection reason.
- **Variza:** create helper uses Variza API (`createPayVariza`); user redirected to provider URL; `payment/variza_webhook.php` expects JSON event `payment.paid`, authenticates webhook using configured `variza_webhook_secret` (verify signature/secret comparison in handler), finds payment by `dec_not_confirmed`/invoice slug and checks amount/status, then credits cashback and fulfills. Return handler `payment/variza.php`; credentials `variza_api_token`, webhook secret, min/max/help config.
- **AbanGateway:** `payment/iranpay4.php` callback verifies order with configured API key/Bearer (endpoint URL/payload constructed in file), validates amount/order/payment, then claim/settlement and cashback. `api/v2` payment verify path is provider-specific; confirm current panel URL from source/config before cutover.
- **Zarinpal:** request creation/verify uses `https://api.zarinpal.com/pg/v4/payment/verify.json` and merchant ID; callback authority stored in `payment_report.dec_not_confirmed`. Result code/authority/amount parsed; return page `payment/zarinpal.php`.
- **Aqayepardakht:** create `POST https://panel.aqayepardakht.ir/api/v2/create` JSON `{pin: merchant_id, amount, callback, invoice_id}`; verify `POST https://panel.aqayepardakht.ir/api/v2/verify` with provider transaction data; configured merchant ID; parses provider success/transid, amount and status.
- **IranPay variants:** `iranpay1` verifies `https://tetra98.com/api/verify`; `iranpay2` is CubePay/Rial (`https://cubevps.ir/smspay/api/verify-payment.php`, Bearer token `apiternado`, JSON `authority`, response success/http 200 or 409 plus reference); `iranpay4` AbanGateway. `iranpay3`/older compatibility is configured in bot admin although current active callback set varies. Methods include wallet address/merchant/api/fee/min/max/help settings.
- **NOWPayments crypto:** invoice creation/status helper functions in `function.php`; callback `payment/nowpayment.php` accepts webhook JSON, queries `StatusPayment(payment_id)` against NOWPayments API, requires `payment_status=finished`, matches provider `order_id`, payment method and stored invoice ID, then settles. Config includes API key and IPN secret; signature validation must be verified/preserved before accepting public callbacks. Cron also checks incomplete payments.
- **Plisio:** API key, `https://api.plisio.net/api/v1/operations` queried by cron; invoices created through helper; cron reconciles operation/invoice `tx_url`, `invoice_url`, `invoice_total_sum`, payment state, expires/settles.
- **Telegram Stars:** Telegram `sendInvoice` with XTR and `answerPreCheckoutQuery`; callback checks `payment_report` status/user then successful_payment payload, claims once, invokes fulfillment, applies `chashbackstar`; payload/order id validated against price/user.
- **Offline crypto / card:** manual proof + admin approval, analogous to manual card-to-card but method-specific validation.
- Payment records also created for service operations (renew/change-location/extra time/volume), not only wallet top-up. `DirectPayment` differentiates invoice/service/top-up, marks paid order or adds wallet balance if linked order already fulfilled; investigate all branches before reimplementing.

---

## 5. Cron jobs & background tasks

The exact current schedule registry is `cronbot/jobs.php`. A once-per-minute cron invocation runs `cronbot/run.php`; dispatcher enforces single instance, host concurrency (3 slots), Asia/Tehran schedule evaluation and one run per job per minute. It records last timestamp/error in `storage/cron_status.json`. Lottery is gated by `setting.scorestatus`. Existing schedule table:

| Script | Schedule | Function |
|---|---:|---|
| `croncard.php` | every 1 min | automatic card-to-card receipt/payment check/approval |
| `NoticationsService.php` | every 1 min | queued service notifications and expiry reminders |
| `sendmessage.php` | every 1 min | broadcast/message queue; can delete users after Telegram blocked response |
| `activeconfig.php` | every 1 min | activate/fulfill paid service orders |
| `disableconfig.php` | every 1 min | disable expired/over-quota configs |
| `iranpay1.php` | every 1 min | poll pending IranPay transactions |
| `gift.php` | every 2 min | gift-code processing |
| `configtest.php` | every 2 min | trial/test services cleanup/management |
| `plisio.php` | every 3 min | poll crypto payments |
| `payment_expire.php` | every 5 min | mark unpaid payment reports older than 24h expired |
| `alert_balance.php` | every 2 min | low wallet balance alerts (dedupe column `low_balance_alert_sent`) |
| `optimize_order.php` | every 30 min | delete stale unpaid invoice/service rows after 24h and old API logs after 7d, release reserved discounts |
| `statusday.php` | every 15 min | daily sales/extension/user/test aggregates and admin report |
| `on_hold.php` | every 15 min | remind/handle on-hold service activation after configured delay |
| `uptime_node.php` | every 15 min | panel node uptime monitor, gated by `cron_status.uptime_node` |
| `uptime_panel.php` | every 15 min | panel uptime monitor, gated by `cron_status.uptime_panel` |
| `expireagent.php` | every 30 min | reseller/agent expiry |
| `backupbot.php` | every 5 hours at minute 0 | backup agent-bot data/config |
| `lottery.php` | every 1 min (gated) | lottery winner/score and daily prize processing; daily file guard at 00:00 |

Other scheduled/async work: backup database via CLI `mirza backup`/installer (not part of `jobs.php` schedule); cron status and lock files in storage/cronbot; payment callbacks and notification queue. In Python use a durable scheduler/task queue (e.g. APScheduler only for single node; Celery/Arq/RQ plus DB/Redis for multi-worker) with distributed locks, retries, job-level idempotency, explicit Tehran-vs-UTC policy and observability. Do not run long remote panel requests inside the webhook request.

---

## 6. PHP-to-Python risk register & migration order

### Risk register

| Risk | Current evidence / likely breakage | Required mitigation |
|---|---|---|
| Loose typing/comparisons | Many `==`, `!=`, `empty()`, `intval`, `floatval`; IDs and amounts are varchar/text. PHP 8 comparison semantics differ from older runtime and Python is strict. | Typed boundary parsing; enums for states/statuses; explicit nullable/empty/zero rules; contract tests using `'0'`, `0`, `false`, `null`, empty arrays and numeric strings. |
| Globals and request lifetime | `$pdo`, `$user`, `$setting`, `$textbotlang`, `$ManagePanel`, `$from_id`, `$message_id` shared in include/global scope. | FastAPI dependency injection + typed request/update context; no module-level mutable user/config cache; scoped async session and task context. |
| Persistent pseudo-FSM | `user.step` + four scratch text fields; arbitrary states, concurrent multi-update races; no transition constraints. | Extract tested state/transition matrix; aiogram `StatesGroup` only for new flow; persist business workflow state in DB to survive restarts; version and migrate legacy state strings; clear stale state/expiry explicitly. |
| JSON empty shape | `json_encode([])` yields `[]`, associative empty structures may become `[]` instead of `{}`; schemas include JSON columns (`botsaz.hide_panel`, `logs_api`). | Pydantic models + explicit dict/list types and JSON serializer; preserve object-vs-array shape in webhook/API/panel fixtures. |
| Timezone and timestamps | Webhook + cron set Asia/Tehran; tables mix Unix epoch strings, Jalali strings, slash-formatted local datetime and SQL date strings; code subtracts `time()`/`strtotime()`, DST and malformed values possible. | Store UTC `datetime`/epoch with timezone-aware policy; preserve Jalali only at presentation; migrate/parsing by field contract; freeze clock in tests. |
| Unescaped SQL/identifier interpolation | Helpers validate identifiers, but dynamic SQL, raw WHERE fragments, legacy scripts and LIKE/search paths coexist. | SQLAlchemy bound params, allowlisted identifiers, review every interpolated fragment; least-privilege DB user. |
| Settlement races / wallet precision | Multiple webhook and cron paths; payment status strings vary; integer balance but percentage calculations float/round; balance and fulfillment can diverge. | Ledger + unique provider event/order keys; transaction with conditional claim and balance/order update; integer minor units/Decimal; outbox notification; reconciliation job. |
| Remote panel calls and TLS | cURL helper disables SSL verification; timeout sometimes unset/10 sec; inconsistent HTTP/form/JSON parsing, some unescaped path args. | TLS verification on; per-panel timeout and retry policy; async httpx client pooling; URL quoting; circuits/metrics; fixture-backed adapters; no retry on non-idempotent create without idempotency key. |
| SQL data shape / integrity | No FKs, few unique constraints, primary key absent on several tables; varchar numeric values and JSON-in-text; dynamic DDL at runtime. | Baseline migration against production dump, backfill/validate before constraints; add FK/unique after orphan audit; normalized transaction/order/ledger models; dual-read/write migration. |
| Telegram delivery semantics | Generic `telegram()` wrapper silently ignores some errors, retries premium emoji fallback, multipart form; callback query handling. | aiogram API exception mapping/retry policy; acknowledge callbacks quickly; preserve parse modes/custom emoji fallback; prevent duplicate notifications with outbox. |
| HTTP/webhook security | Telegram source IP allowlist + webhook secret; Mini App bearer token; gateway webhook validation differs; panel admin endpoints. | Verify Telegram secret header and Mini App `initData` HMAC (do not trust stored bearer alone); signature/timestamp/amount checks for every gateway; rate-limit; CSRF/session/CORS; audit log redaction. |
| Long-running PHP behavior | Full request dispatch plus synchronous remote calls, mass-send loops, output-driven web endpoints. | Async concurrency limits and queue; cancellation-safe transaction scopes; request deadlines; background task processing. |
| Arabic/Persian/Unicode | Jalali utility; fa RTL/emoji; database collations; keyboard text and Persian separator in callback payload. | UTF-8 end-to-end; preserve locale catalogs/RTL; never normalize callback bytes without compatibility; Unicode tests for length limits. |
| Installation and deployment assumptions | `.htaccess`, Apache/PHP CLI, shared config, filesystem backups, crontab ownership, installer edits config. | Container/systemd deployment plan, proxy/webhook URL, secrets injection, persistent storage and backup/restore; migration runbook and rollback. |

### Strict module-by-module migration sequence

1. **Inventory/baseline before code:** freeze PHP version/commit; get sanitized production schema+data, config key list, live webhook update samples, callback payload samples, gateway/panel versions and cron report. Export per-table counts, checksums, state census, payment/status distribution and orphan reports. Resolve state transition graph and untracked deploy config.
2. **Contracts and shared foundations:** establish settings/secrets, timezone/currency semantics, structured logging/redaction, webhook security, error taxonomy, async SQLAlchemy engine/session and health endpoints. Build DB models/repositories matching existing names; Alembic baseline must inspect/adopt existing DB without destructive recreate. Never enable dual writers before idempotency plan.
3. **Read-only domain repositories and config migration:** users, panels, products, invoices, payment reports, service ops, discounts/referrals, support/admin. Implement import/backfill validation and legacy status coercion. Keep PHP authoritative; test reads against snapshot.
4. **Telegram transport + routing shell:** aiogram Bot, webhook FastAPI endpoint, typed update context, Telegram method coverage, localized keyboards and old callback parser. Support `/start`, home/back/cancel, forced join, all callback acknowledgements; shadow-process updates without sending to users first.
5. **Panel adapters individually:** start Marzban and Marzneshin, then Hiddify/Rebecca, 3x-ui, WGDashboard/WG-Mate, Nexora, Mirza Agent, MikroTik, IBSng and manual sale. Contract tests per adapter and response fixtures; test create/read/modify/status/reset/delete/renew flows against non-production panels. Maintain legacy driver fallback until verified.
6. **Commerce and state machine:** implement customer browse, selection, username, trial, invoice reservation, purchase, renew/volume/time/location, cancellation and manual configs. Convert state families to explicit persisted workflow records; maintain compatibility mapping for every legacy `user.step`; enforce transaction + user lock, inventory/panel failure compensation and discount reservation/release.
7. **Payment ledger and gateways:** implement one internal payment intent/ledger model and provider adapter interface. First manual wallet/card/Telegram Stars in test mode; then gateway one by one (Zarinpal, Aqayepardakht, IranPay/CubePay, AbanGateway, Variza, NOWPayments, Plisio, offline crypto). Add signed webhook/idempotency, expiry/reconciliation, cashback/referral exactly-once tests before enabling real collection.
8. **Admin/support/Mini App/API:** port administration under role authorization, panel/product/catalog editing, support, broadcast queue, web API and Mini App. Verify `initData`, replace ad-hoc bearer tokens, add pagination/rate limits and audit events. Preserve four languages and stored custom keyboards/texts.
9. **Jobs/operational cutover:** port each cron job with dedupe keys and schedule tests; run dry-run shadow comparisons for at least multiple expiry/payment cycles. Implement backup/restore, metrics, alerts and operator controls. Ensure only one PHP or Python scheduler mutates production at a time.
10. **Canary/cutover/decommission:** drain webhook to Python for test cohort, monitor error/fulfillment/payment drift; expand progressively. Keep rollback route to PHP, avoid dual settlement, reconcile pending orders, cut over cron and callbacks, then remove PHP only after data/reconciliation and backup restore drill.

### Acceptance gates

- Exact schema/row-count reconciliation and all legacy state values either migrated or handled by an explicit compatibility route.
- Telegram callback / localized keyboard regression snapshots; deep link referral and forced-channel-join tests.
- Exactly-once payment settlement and wallet ledger under duplicate/out-of-order webhook delivery; stale payment and discount reservation release tests.
- Panel contract tests for create/read/extend/revoke/disable/reset/delete with failures/timeouts and escaped usernames.
- Cron dry-run vs PHP output equivalence; UTC/Tehran boundaries, expiry, reminders, stale order cleanup.
- Security review: no logged secrets, valid Telegram webhook secret/header, Mini App HMAC, payment signatures, SQL parameterization, TLS verification, admin authorization.

---

## Audit limitations / next artifacts to generate

The step manifest below is a literal source census. A truly exhaustive **per-state transition table** needs an AST/control-flow pass and reachable-update fixtures because states are assigned dynamically, several handlers share state values, large PHP branches use implicit fallthrough, and agent-bot copies duplicate older code. Likewise, panel payload fields and payment signatures vary by deployed API version. Before implementation, generate (a) callback-data full literal+dynamic producer/consumer cross-reference, (b) state transition matrix with expected input validators, (c) sanitized request/response fixtures for each installed gateway/panel, and (d) DB migration/orphan report. This avoids asserting unsupported payload or transition details from static string matching alone.

### Appendix A — literal `user.step` census

Source-extracted distinct values assigned by literal `step(...)` calls. Trailing quote characters from source syntax removed; case and misspellings preserved. Directly compared values and dynamically computed state names can add further values, as noted above.

```text
CartDirect
GetLocationEdit
GetNameNew
GetPriceExtra
GetPriceExtratime
GetPricecustomvo
GetPricetimeextra
GetmaineExtra
Getmaintime
GetmaxeExtra
Getmaxtime
GetpaawordNew
GeturlNew
GeturlNewx
GetusernameNew
GetusernameconfigAndOrdedrs
add_Balance_all
add_dec
add_link_panel
add_name_help
add_name_panel
add_password_panel
add_username_panel
addadmin
addbalancemanual
addbalanceuser
addbalanceusercurrent
addchannel
addchannelid
adddecriptionblock
apiiranpay
apiiranpay4
apinowpayment
apiternado
cart_to_cart_user
change_categroy
change_loc_data
change_name
change_note
change_price
change_reset_data
change_time
change_type_agent
change_val
changecard
changecategoryhelp
changedeshelp
changemedia
changenamehelp
chashbackstar
confirmaddorder
confirmremovepanel
createusertest
descriptionsrequsts
edit_app
editcategory_name
endpointiranpay4
endstep
endstepuser
endstepuserom
endstepusers
endstepuserscustom
endstepusersom
getInbounddisable
get_agent
get_channel_id
get_code
get_code_user
get_codesell
get_limit
get_location
get_name_new_category
get_new_lin_app
get_new_name
get_new_text
get_number
get_number_limit
get_price
get_price_code
get_price_codesell
get_product_for_edit_name
get_step_payment
get_step_payment_buy
get_step_payment_service
get_time
get_time_end
get_time_start
getaddpricepeoduct
getaddpricepeoductloc
getadminidbot
getagent
getagentaddpriceproduct
getagentbalancemax
getagentbalancemin
getagentpanel
getagentrequest
getcardremove
getcartinfo
getcashahaypar
getcashcart
getcashiranpay1
getcashiranpay2
getcashiranpay3
getcashiranpay4
getcashnowpayment
getcashplisio
getcashvariza
getcashzarinpal
getcategory
getcatgoryhelp
getcodesellDiscount
getcodesellDiscountextend
getconfigtext
getcontentedit
getcountconfig
getcountcreate
getcronvolumere
getdailyiranpay4
getdata
getdatainboundproduct
getdaycron
getdaywarn
getdeparteman
getdesdisorder
getdisdeleteconfig
getextsupport
getextuserfors
getfeeiranpay2
getfirstdiscount
gethelpcart
gethelpiranpay1
gethelpnowpayment
gethelpplisio
gethelpstar
getidExceptio
getidExceptioremove
getidadmindep
getidfortransfer
getidfortransfers
getimagebackgroundqr
getinboundiid
getipnodeset
getkampricepeoduct
getkampricepeoductloc
getlimitchangenewbyuser
getlimitcode
getlimitcodedis
getlimitnew
getlinkjoin
getlistidcart
getlistpanel
getlocdiscount
getlotteryprize
getlowbalancealert
getlowpricepeoductloc
getmaaxaqayepardakht
getmaaxiranpay1
getmaaxiranpay2
getmaaxiranpay4
getmaaxvariza
getmaaxzarinpal
getmainaqayepardakht
getmainaqnowpayment
getmainaqstar
getmainaqzarinpal
getmaincart
getmaindigitaltron
getmainiranpay1
getmainiranpay2
getmainiranpay4
getmainplisio
getmainvariza
getmaxbuyagent
getmaxcart
getmaxdigitaltron
getmaxplisio
getmeesagestatus
getmessageAsAdmin
getmessageAsuser
getnameappforremove
getnamebtnapp
getnamecard
getnamecustom
getnameedit
getnameforedite
getnamenode
getnamepanelconfig
getnameproduct
getnameremove
getnote
getnotedit
getpanelgift
getpanelhidebotsaz
getpercentuser
getprice
getpricebackremove
getpricecashback
getpricef
getpriceftime
getpriceproduct
getpricereqagent
getpricetimesrc
getpricevolumesrc
getpricewheel
getpricnn
getpricnn2
getpricnn2time
getpricnntime
getpricvolumeadmin
getpricvtimeadmin
getproductdiscount
getprotocoldisable
getremark
getremarkcategory
getremovedep
getremovehidepanel
getresidcart
getresidcurrency
getrule
getservceid
gettextSystemMessage
gettext_add_balance
gettext_buy
gettext_my_service
gettext_support
gettext_test
gettext_wallet
gettextday
gettextgift
gettextticket
gettime_expire_agent
gettimeaccount
gettimeauto
gettimecustomextend
gettimecustomvol
gettimecustomvolextend
gettimecustomvolom
gettimecustomvolomforextend
gettimecustomvolomforextendadmin
gettimediscount
gettimeextra
gettimereset
gettokenbot
gettypeagentoflist
gettypecodeagent
gettypeextra
gettypeextracustom
gettypeextramain
gettypeextramaintime
gettypeextramax
gettypeextramaxtime
gettypeextratime
gettypeextratimecustom
geturlbtnapp
getusage_coefficient
getuseragnetservice
getuserhide
getuserhideforremove
getusernameconfig
getusernameconfigcr
getusernameinfo
getusernamesupport
getuseuser
getuuidadmin
getvaluegift
getvolumecustomuser
getvolumecustomuserforextend
getvolumecustomuserforextendadmin
getvolumecustomusername
getvolumecustomusernameom
getvolumecustomuserom
getvolumeextra
getvolumeextras
getvolumesconfig
getvolumewarn
getvoocherx
helpaqayepardakht
helpiranpay2
helpiranpay3
helpiranpay4
helpofflinearze
helpvariza
helpzarinpal
home
idsupportset
limit_usertest_allusers
limitchangeall
limitfreechangefree
marchent_floypay
marchent_tronseller
maxbalance
maxbalanceiranpay
maxbalancenowpayment
maxbalancestar
merchant_id_aqayepardakht
merchant_zarinpal
minbalance
minbalancebulk
minbalanceiranpay
on_hold_day
payment
payments
reject-dec
remove-product
remove_help
removecategory
removechannel
selectloc
selectproductprice
selectusernamecustom
sendmessagetext
sendmessagetid
setinboundandprotocol
setpricechangelocation
show_info
showcardallusers
statusnamecustom
stependforaddorder
updateextendmethod
updatemethodusername
updatetime
val_usertest
variza_api_token
variza_webhook_secret
walletaddresssiranpay
```
