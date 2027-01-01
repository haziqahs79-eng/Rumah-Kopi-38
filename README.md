# NOVA · Rumah Kopi 38 | V6.1 Cloud
Streamlit self-ordering prototype for the NOVA ICC project at Rumah Kopi 38. Customers can tick a tabletop, confirm a 10-minute hold, browse 134 priced variants, and request counter payment. Takeaway skips seating. Staff manage availability, orders, QR codes and ICC exports. The café handles payment separately.

## V6.1 performance update

If you already run V6, upload the extracted contents to the existing repository. The runtime changes are app.py, store.py, service.py, the static folder and .streamlit/config.toml. Keep your current café data, Secrets, URL and QR links. The new partial index is created automatically on startup. If your repository contains custom code, merge the changes instead of overwriting that code.

Include **static/** at the repository root. It contains nine public WebP assets. Keep credentials and private files outside this folder. Verify that the existing [server] section in .streamlit/config.toml includes enableStaticServing = true. Without this setting the app falls back to embedded images and loses some speed gains. Do not add a duplicate [server] header.

Customer tracking, tables, kitchen and staff orders have 2-second refresh targets while viewed. Browser throttling, network latency, database wake-up and cloud restarts can add delay. The hold countdown ticks once per second. Analytics still refreshes on demand. Active pages continue using database compute. Close unused tabs.

The app combines table and queue reads, batches catalog sync and order lookups, and avoids loading historical order details during live staff updates. PostgreSQL snapshots are shared for up to 0.45 seconds and menu reads for up to 1.5 seconds per process. Local writes invalidate shared reads. Booking and checkout still use database transactions.

After deployment, open the menu and check the pictures. With two browser sessions open Tables, confirm one table in session A and verify it becomes unavailable in session B. Release it in A. For speed troubleshooting record whether the delay occurs at first load only, when adding an item, or during live updates.

## Updating the existing V5 site

1. Keep the same GitHub repository, main branch, app.py entry point, Streamlit URL and Neon connection. Existing QR links use that URL. Check any local menu, price or layout edits against cafe.json before committing. The startup sync updates product descriptions, prices and table capacities from this file.
2. Back up or branch the existing database. Deploy between services after active sessions finish. Browsers may lose carts, order tracking and queue positions on a restart.
3. Extract the ZIP. Upload the contents at repository root in one commit, preserving assets/dishes, assets/menu, .streamlit and tests. Include requirements.txt, service.py, icc.py, assets/sign.webp and the blank NOVA_Field_Sheet.xlsx. Keep filled workbooks, live credentials and databases out of GitHub.
4. Keep existing Streamlit Secrets. Use DEMO_MODE = false only with the intended pilot database. Add a private OWNER_PASSWORD if you want the extra owner check. The existing PostgreSQL role must be able to create new tables. The application adds nova_queue, nova_feedback and nova_stations on startup. No order history is deleted. Verify Shared PostgreSQL storage on the sidebar.
5. Use an isolated test database for practice. Test with two phones and a staff session. Verify a table can only be held once, mixed orders require both stations, feedback appears once and the PDF downloads. Keep test transactions out of research evidence.

### V6 service guide

- **Menu book → Photo edition** shows 74 AI illustrations for 134 priced variants. The same images appear in ordering. Verify serving sizes, garnishes, ingredients and options with café staff. Original scans remain in Menu book. Cart customisation sends requests to staff for all units of that variant. Requests do not change prices.
- **Tables** offers an anonymous queue for parties of 1–6 when no remaining table fits. Waiting tickets expire after 60 minutes. Keep the same browser tab on Tables. Table refreshes and booking attempts allocate the smallest suitable table in arrival order, allowing a smaller party to use a smaller table. The automatic hold lasts 10 minutes by default. Switching to takeaway leaves the queue. Staff can remove absent parties from Tables.
- **Staff console → Live orders** confirms counter payment and accepts the ticket. **Kitchen** shows separate food and drink stations. Start prep and complete each station. A mixed order becomes ready only after both stations finish. Serve or collect from Live orders. Staff still update cleaning and availability manually.
- **Sound alerts** in the sidebar are optional. Use Test sound to check audio permissions. Keep the relevant page open. Alerts use browser audio on refresh for new orders, kitchen tickets, allocated tables and ready orders. There are no background push notifications.
- **My order** offers optional feedback after service. One response per order covers overall stars, ease, speed and an optional comment. Avoid personal information. Owner analytics adds feedback, preparation times, previous period comparison and a two-page PDF. Comments stay out of the PDF.
- **ICC analytics** accepts the original NOVA field sheet. Use the first 200 Order Log rows and 60 Window Log rows starting at row 5. Use Excel date and time cells, match shifts manually, and check counts before upload. The app computes separate medians for valid pairs and compares all baseline and pilot rows. Uploaded observations are session-only. It does not infer arrivals or abandonments from QR orders. Keep the completed workbook privately.

## 1. Upload to GitHub
1. Extract the entire ZIP into a new folder. Find the folder containing app.py.
2. At [GitHub](https://github.com/new), create an empty repository such as nova-kopi38. A private repository limits access to the project files. Choose app visibility separately in Streamlit.
3. Use **uploading an existing file** or **Add file → Upload files**. Drag the extracted contents together, keeping folder structure. Commit to main. Keep the ZIP itself off the repository.
4. Check that app.py, store.py, floor.py, cafe.json, requirements.txt and assets/ are at the root. Confirm assets/menu/ has 15 images. Include tests/, .streamlit/config.toml, .streamlit/secrets.toml.example and .gitignore. If hidden files were skipped, use GitHub Desktop to commit the extracted folder or create each missing file using **Add file → Create new file** and type its exact path. Never upload secrets.toml, .env, a database or a real password.

## 2. Deploy on Streamlit Community Cloud
Sign in at [Streamlit](https://share.streamlit.io/) with GitHub access. Select **Create app**, choose deployment from GitHub and use the values below. GitHub Pages alone cannot run this Python app.

| Field | Value |
| --- | --- |
| Repository | your GitHub account / nova-kopi38 |
| Branch | main or your actual branch |
| Main file path | app.py |
| Python in Advanced settings | 3.11 |

### Quick demo
In **Advanced settings → Secrets**, enter the following TOML. Replace CHANGE_ME with a unique private password of at least 12 characters before deploying. The placeholder disables staff access. No database account is needed for this demo.

```toml
STAFF_PASSWORD = "CHANGE_ME"
DEMO_MODE = true
```

Select **Deploy**. Copy the HTTPS URL Streamlit assigns. Test it on a second device. SQLite demo data can disappear when the instance is replaced. Do not use this mode to collect ICC evidence. Demo mode still records orders and changes tables in the selected database.

### Persistent pilot
Use a dedicated, empty managed PostgreSQL database for the pilot. Keep its data separate from test orders. Use a provider connection string reachable from the cloud app with TLS enabled. The database user needs permission to create and update tables and indexes in its own schema. The app initializes cafe_tables, menu and orders automatically. No SQL import is required.

Replace the demo settings in **App settings → Secrets** with the following, substituting your own private values and actual deployed URL. Copy the complete PostgreSQL URI from the database provider. Preserve any required connection parameters.

```toml
STAFF_PASSWORD = "CHANGE_ME"
DEMO_MODE = false
DATABASE_URL = "postgresql://USER:PASSWORD@HOST:5432/DBNAME?sslmode=require"
PUBLIC_APP_URL = "https://your-subdomain.streamlit.app"
```

Save and reopen the app. Pilot mode stops if the staff password or database URL is missing. Confirm the sidebar shows **Shared PostgreSQL storage**. Use a separate test database to check persistence before collecting actual observations. Orders and seating persist in PostgreSQL. Carts, staff sign-in and customer tracking belong to the current browser session.

## 3. Open the dashboard
- **Customer** — open the assigned app URL. Check access in a signed-out browser before printing QR codes. A private app requires viewer access.
- **Staff** — append `/?view=staff` to the app domain, then sign in with STAFF_PASSWORD. Use QR studio to generate a general or table-specific code. Set PUBLIC_APP_URL to the base customer URL or enter it in QR studio.
- **Before a café trial** — verify menu prices, capacity, physical seating and hold duration with staff. Select a supervised trial audience. Anyone with customer access can submit requests and reserve seats remotely. The app has no proximity check or integrated payment gateway. Keep names, payment details and phone numbers out of notes.

## 4. Verify the customer journey

1. Staff: sign in, open QR studio, enter your actual reachable app URL, and create General or table-specific QR PNG.
2. Customer: scan the QR, then select **Takeaway** or **Dine-in**.
3. Dine-in: tap a green table on the floor plan or switch to Table cards. No table dropdown or party-size entry is needed; choose sufficient seats yourself. Tap once to tick a table, again to clear or another to change. Only Confirm & open menu starts a hold. If another guest confirms first, choose a different table. An on-site hold lasts 10 minutes by default and prevents another browser from booking that same table. A new order checkout converts it to Occupied. If the hold expires or staff overrides it, the cart remains intact while another table is selected. Release the hold from Tables or by changing to takeaway. This is a temporary, on-site hold, not a future reservation.
4. Both modes: browse/search the actual supplied menu, select options, quantities and review cart.
5. Checkout creates an order reference. The customer must pay at the counter. **Staff must confirm the payment externally before processing; the app does not process payments.** Prototype mode can demonstrate the confirmation button, but no real payment claim should be made from testing.
6. Staff: Open Live orders → Confirm counter payment → Accepted → Preparing → Ready → Served (Dine-in) or Collected (Takeaway). Timestamp first drink served when applicable.
7. Customer: My order tracks live progress and shows **Ready to serve** (dine-in) or **Ready for pickup** (takeaway). Order tracking stays in the browser session.
8. Staff: when dine-in customers leave, set Cleaning then Available; the system does not impose a dining-time limit or free a table automatically after an order is served or cancelled. Staff can override holds and must handle cancellations and any refunds manually.
9. Staff: use ICC analytics for recorded timings and CSV export.
## 5. Confirm café details before pilot
The supplied drawing has no table IDs. Check these provisional groups with staff before printing QR codes. T01–02 are near the rear wall, T03 joins two round tables, T04 and T07 are sofa groups, T05–06 are central pairs, T08 is the long table, T09–10 are three-stool ledges, T11–13 are entrance seats and T14–17 are outside. T13 shows one chair. Edit capacity, label and x/y in cafe.json on a 400 × 720 canvas. Restart after edits.

Map symbols show availability (□), selected (✓), occupied (×), cleaning (C), reserved (R) and your hold (★). A dashed ring marks a scanned table. Customer and staff maps refresh every three seconds. Menu and checkout show remaining hold time, checked against the server. Switch tables by ticking another free one and confirming. Staff overrides cancel active holds. The staff map is read-only with controls underneath. Staff must confirm physical occupancy and update status after guests leave. Confirm hold_minutes (1–30) with staff. Each hold supports one checkout.

Menu: 74 product groups, 134 priced SKUs from the Dec 30 material; the original pages are available in Menu book. Buttercream Matcha RM16 and Lemon Tea RM8 use readable handwritten corrections; Peach Tea and cropped Oat Milk, Whipped Cream, Sauce Drizzle prices need confirmation. Both crossed-out Kinder Bueno choices are excluded. Other menu options remain as in V2. Staff toggle variant availability. All prices in cafe.json use integer sen.

## 6. ICC validation
The app records first item added, QR submission, payment confirmation, staff acceptance, preparing, ready, served/collected/cancelled and first drink timestamps; CSV includes service type and payment confirmation. Dates appear in MYT. The first item time is not café arrival. Observe arrival, counter orders, walkaways, queue waits and seating delays manually using the group field sheet. Never mix demonstration orders with real ICC observations. No customer personal details or payment credentials are collected.

## 7. Limitations and security
This is a student prototype, not a certified POS or reservation platform. The temporary hold protects against simultaneous booking within its shared database; it does not verify that a customer is physically at the café. No payment gateway, actual charges, refunds, remote future reservations, or dining time limits are included. Customer tracking is session-only. Use proper authentication, rate limiting, authorization, backups, audit logging, and approved payment provider integration before commercial deployment. For public access, use a private staff password, HTTPS, and separate production data. Staff must check occupancy and actual payment independently.

## 8. Automated tests
```bash
python -m unittest discover -s tests -v
```
Tests use temporary SQLite files; no real customer data is seeded.

Prepared for **Group NOVA — Innovative and Creative Circles (ICC)**.

## 9. Local setup and troubleshooting
On Windows with Python 3.11 installed, double-click RUN_NOVA.bat and visit http://localhost:8501. On Linux or macOS use bash run.sh. To enable local staff login, copy .streamlit/secrets.toml.example to .streamlit/secrets.toml locally and set a private password. Local scripts bind to this computer only.

| Symptom | Check |
| --- | --- |
| Entry file missing | app.py must be at the repository root or the main file path must include its folder. |
| Missing logo, CSS or menu | Restore the assets folder with original names and capitalization. |
| Staff console disabled | Check the top-level STAFF_PASSWORD in Streamlit Secrets and restart the app. |
| Database connection failed | Check the provider URL, TLS, database permissions and network access. Keep connection details private. |
| QR opens the wrong screen | Enter the deployed customer URL in QR studio, regenerate the PNG and scan it from a phone. |

## Verification
The Python 3.11 suite covers 32 tests, including simultaneous taps, switching selections, expiry, stock, checkout, staff access and order tracking. A separate local PostgreSQL 16 check verified one successful hold out of four simultaneous attempts, payment confirmation, order completion and persistence after reconnection. Live cloud credentials and hosting remain to be configured.

[Streamlit deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [Cloud secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)

## V5.0 · Owner analytics
Update the full repository including insights.py, assets/sign.webp, assets/style.css and requirements.txt. The homepage uses an AI-enhanced version of the supplied storefront photo. Keep existing database settings. No live orders or credentials are bundled.

Open Staff console → Owner analytics. By default any signed-in staff member can open this view. To require a second password set OWNER_PASSWORD in Streamlit Secrets to a separate private value of at least 12 characters. This protects the new analytics screen only. Staff still need operational order details and have the original ICC export. Lock the owner screen after use.

Select Day, Week (Monday to Sunday), or Month, then a date in that period. Refresh reloads data. Hover or focus a sales bar for exact amounts and submitted orders. Download the PDF for the current snapshot. The report is a native, Power BI-style PDF generated by ReportLab. No Microsoft account is needed.

All periods use submission time in Malaysia, including orders paid on a later date. Sales include staff-confirmed payments except cancellations. Average order value and item counts use that same set. Service and status counts include every submission. Peak activity is the earliest busiest bucket by submissions. Timings use non-cancelled accepted orders. The software cannot reconcile actual refunds or verify cash. Separate demo and pilot databases.
