# Local development

1. Install: Docker, `uv`, Node 20, AWS CLI v2.
2. Cognito comes from the **dev user pool** (`PpAuth-dev`), which has a second app client, `LocalClient`, whose callback
   is `http://localhost:5173/api/v1/auth/callback`. Its outputs (`UserPoolId`, `LocalClientId`, `DomainUrl`) give the three
   Cognito values. The pool allows self sign-up (applicants create their own accounts). There is no separate local-dev pool
   stack any more. **That pool is shared with the deployed dev site**: use throwaway email addresses for local testing, and
   never delete or disable a user who is also used on the deployed dev site (deleting one orphans their dev login).
3. `cp backend/.env.example backend/.env` and fill in the three Cognito values (use `LocalClientId` as the client id).
   `PP_TRUSTED_PROXY_HOPS=0` is correct locally (no proxy in front); it is 2 behind CloudFront + ALB in AWS.
   The photo settings in the example file (`PP_S3_ENDPOINT_URL=http://localhost:5050`, `PP_MEDIA_BUCKET=pp-local-media`,
   `PP_MEDIA_PUBLIC_BASE_URL=http://localhost:5050/pp-local-media/public`) are for running the API outside Docker.
   Under Docker Compose the `api` service overrides them with `PP_S3_ENDPOINT_URL=http://moto:5050`,
   `PP_MEDIA_BUCKET=pp-local-media` and `PP_MEDIA_PUBLIC_BASE_URL=http://moto:5050/pp-local-media/public`
   (`docker-compose.yml`). Never set `PP_S3_ENDPOINT_URL` in AWS; the settings refuse it outside `PP_ENV=local`.
4. Photos are stored in a local fake S3 (the `moto` service, `motoserver/moto:5.2.7` on port 5050), not in AWS. The
   browser uploads to, and loads photos from, the addresses the API signs, `http://moto:5050/...`, so your machine must
   resolve `moto` to itself. Add this line to `/etc/hosts` once:
   ```
   127.0.0.1 moto
   ```
5. `docker compose up --build` - Postgres, Redis, moto, migrations, API on :8000. When `PP_ENV=local` and an S3 endpoint
   is set, the API creates the `pp-local-media` bucket in moto at startup if it is missing, with a CORS rule for
   `PP_APP_BASE_URL` (default `http://localhost:5173`), so there is no manual bucket or CORS step. moto keeps nothing when its container is removed; photos uploaded before that are gone and their listings show
   broken images.
6. Seed yourself as the first admin:
   `docker compose run --rm migrate python -m app.cli seed-agency --name "Demo Agency" --admin-email you@example.com --admin-name "Your Name"`
   It needs AWS credentials for the dev account exported as environment variables in
   the same shell (compose forwards `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`,
   `AWS_SESSION_TOKEN`, `AWS_REGION`), for example
   `eval "$(aws configure export-credentials --profile <profile> --format env)"; export AWS_REGION=eu-west-2`.
   Named profiles are not forwarded (`~/.aws` is not mounted). Cognito emails a temporary password.
   Locally this is a shortcut. To try the real sign-up, follow "Trying agency sign-up, People and the operator console
   locally" below. The command runs only on a local stack (`PP_ENV=local`): anywhere else it prints
   `seed-agency is a local development seed: it runs only with PP_ENV=local` and stops. An agency made by it can
   advertise at once, with no review; an agency made by the real sign-up waits for an operator.
7. Frontend: `cd frontend && npm ci && npm run dev` (Vite on :5173 proxies `/api` to :8000).
8. Open http://localhost:5173 and log in.

## Trying the apply flow locally

1. As the admin, add a property, open its listing page, create a draft listing, add a photo and publish it.
2. Copy the apply link (`http://localhost:5173/apply/<12 characters>`) and open it in a private window.
3. Choose **Sign in to apply**, then **Sign up** on the Cognito page. Use a real inbox: Cognito
   emails the verification code. You return to the form after signing in.
4. Published photos load from `http://moto:5050/pp-local-media/public/...`; in AWS the same files are served from
   `https://dev.<domain>/media/...` through CloudFront.

## Trying the self-managed flow locally

1. Open http://localhost:5173 in a private window, choose **Log in**, then **Sign up** on the Cognito page with a real
   inbox (Cognito emails the verification code). After signing in you see "Welcome to Property Platform".
2. Choose **Manage my own properties**, keep or change the two names, and choose **Create workspace**. You land on the
   owner dashboard straight away.
3. As the owner, add a property: there is no landlord or "who decides" step. Create a listing with a photo. Publishing is
   refused until an operator opens **Agencies**, then **Waiting to advertise**, and approves the workspace (see "Trying
   agency sign-up, People and the operator console locally" for the first operator). Then publish as in the apply flow above; the apply page shows `Private landlord` (or the name you chose) instead of an agency.
4. A user can own one workspace. To try again from scratch, delete only a throwaway test user you created in the dev pool
   (never one used on the deployed dev site) and reset the
   database (`docker compose down -v`, then `docker compose up --build`), which also removes every other local record.

## Trying the landlord flow locally

A landlord in an agency adds and lets their own properties (`properties.manage_own` and `listings.manage_own`,
migration 0012). This is the live check for that change; agents do not run it.

1. As the agency admin, open **People**, choose **Invite**, pick the role **Landlord** and invite a throwaway address on
   a real inbox that has never signed in. Cognito emails a temporary password. Sign in as the landlord in a private
   window.
2. As the landlord, open **My properties** and choose **Add property**. There is no landlord or "who decides" step;
   the form says "You will be this property's landlord and decide its applications." Add the property.
3. On the new property's page, **Edit** is shown; **Archive** and the landlord controls are not. Choose
   **Create listing**, fill it in, add a photo and publish it. It goes live straight away, with no approval step, and
   **Listings** in the sidebar shows it.
4. As the agency admin, open **Properties**: the landlord's property and its listing are there, and the admin can edit
   the property and close the listing.
5. Invite a second landlord the same way: they see neither the first landlord's property nor its listing.

## Trying the public marketplace locally

The public site (`public-site/`, Next.js) runs as the `public-site` service on http://localhost:3000. It has no database
access: it calls the API on the compose network. This is the live check for sub-project 5a; agents do not run it.

1. `docker compose up --build` starts it with the rest of the stack. Search pages are `/to-rent`,
   `/to-rent/<town>` and `/to-rent/<town>/<district>`; a listing is `/property/<slug>`.
2. Load the small sample of postcode data (sectors in LS6, LS1, E14, CF10 and EH1; real data is the ONS Postcode
   Directory, loaded the same way):
   `docker compose run --rm -v "$PWD/backend/tests/fixtures:/data:ro" migrate python -m app.cli import-postcodes /data/onspd_sample.csv --names /data/onspd_names.csv`
3. Copy listings published before this release into the marketplace (safe to repeat; it prints rows added, updated and
   removed): `docker compose run --rm api python -m app.cli rebuild-marketplace`.
4. Make a platform operator: sign in once at http://localhost:5173 with a throwaway address on a real inbox (you see the
   "no access" page), then
   `docker compose run --rm migrate python -m app.cli grant-operator <that address> --by "<your name>"`.
   `python -m app.cli list-operators` lists operators; `revoke-operator <address>` removes one (it refuses to remove
   the last one). The command is needed once, for the first operator: later operators are added and removed on the
   console's **Operators** page.
5. As the agency admin, publish a listing for a property with postcode `E14 5AB` and a deposit. Open
   http://localhost:3000/to-rent: this is now the home page, and the listing is under **Newest homes**. Choose
   **Search near a postcode instead**, type `E14 5AB` under **Near a postcode or place**, pick **Within** 1 mile and
   choose **Show homes**: the listing shows "about 0.5 miles". Open it: rent, deposit, photos and
   **Apply for this home** (back to the app) are shown.
6. Choose **Report this listing**, pick a reason and send it. The page thanks you.
7. Sign in as the operator in a private window: you land on **Overview**, and **Listings with open reports** counts
   one. Choose **Reports** in the menu: the listing is there. Open it, choose **Take down**,
   pick a reason, write a note and confirm. Reload the listing on :3000: "This property is no longer available" (410),
   and the search no longer shows it. As the admin, the listing's page in the app shows the banner
   "Removed from the marketplace by the platform: ... Contact support to appeal."
8. As the operator choose **Restore** with a note: the listing is back in search and its page loads again.

## Trying viewings locally

A signed-in person asks to view a listing; the agency (or the owner of a workspace) books a time, the person confirms,
and the agency records whether they came. This is the live check for sub-project 5b; agents do not run it.

1. As the agency admin, publish a listing as in the apply flow above (with the marketplace set up as in the section
   above so it appears on http://localhost:3000/to-rent).
2. In a private window open http://localhost:3000/to-rent, open the listing and choose **Request a viewing**. You land
   on the app's apply page at the **Request a viewing** card. Choose **Sign in to request a viewing**, then **Sign up**
   on the Cognito page with a throwaway address on a real inbox. Back on the apply page, choose **Request a viewing**,
   pick one to three preferred times, optionally a phone number, and choose **Request viewing**. The card says
   "Viewing requested."
3. As the agency admin, the sidebar shows **Viewings** with a count. Open the request: the preferred times, message,
   email and phone are shown. Choose **Offer a time**, pick today and a start time about five minutes from now, length
   15 minutes, add arrival instructions and choose **Book viewing**. The toast says "Viewing booked".
4. As the applicant, open **My viewings** (switch to the agency's membership from the no-access page or Profile if
   asked). The booking shows the full address, the time and the instructions. Choose **Confirm I can attend**.
5. Once the start time has passed, as the admin open the viewing: it shows **Outcome needed**. Choose
   **Record outcome**, pick **Attended** and save.
6. As the applicant, apply for the same listing from its apply page. As the admin, open the application: the
   **Viewing** row reads "<date>, <time> - Attended".
7. Optional: request a viewing of another listing, then close that listing as the admin. The applicant's viewing shows
   "The listing has closed".

Running the retention purge by hand: `docker compose run --rm api python -m app.cli purge-applications` (it also clears
reporters' IP hashes after 30 days, deletes resolved reports 12 months after resolution, and blanks the message and
internal note of viewings that ended more than `PP_APPLICATION_RETENTION_DAYS` days ago; its output has
`viewings_purged`). The same job ends tenancies whose scheduled last day has passed (`tenancies_ended`).

## Trying agreements locally

The agency uploads the agreement it chose for a draft tenancy; the tenant downloads it, signs it and uploads the signed
copy; the agency reviews and completes it, and only then can the tenancy be activated. This is the live check for
sub-project 4; agents do not run it. Locally, documents go to the moto bucket `pp-local-documents`, the fake scanner
marks every file clean straight away (a file containing the EICAR test string is marked infected), and emails are only
written to the API log as `email not sent (log sender)` with their type.

1. As the agency admin, open a property whose **Approval** is "Landlord decides applications" and that has a landlord
   with an account. Create a draft tenancy with one tenant who has an account (an applicant who applied for a listing
   of this agency, for example) and save it. The tenancy page shows the **Agreement** card: "Awaiting agency upload".
2. Choose **Upload agreement**, pick a PDF or DOCX of 20 MB or less, fill in the title, keep the jurisdiction, tick
   "I confirm we are responsible for choosing a suitable agreement for this tenancy" and choose **Upload**. The card
   shows "Waiting for landlord approval"; the API log shows an `agreement.approval_needed` email for the landlord.
3. Sign in as the landlord (switch membership from Profile if needed), open the tenancy from the property page,
   download the agreement and choose **Approve agreement**.
4. As the admin, choose **Send for signature**, optionally tick the landlord as a signer, and send. The tenant's
   `agreement.released` email appears in the API log.
5. As the tenant (the applicant membership), open **Agreement** in the menu: "Ready to sign". Download it, then choose
   **Upload signed copy** with a PDF, JPEG or PNG. The section says the copy was received and will be checked.
6. As the admin, choose **Start review**, then **Accept** the tenant's copy (try **Ask for a correction** first if you
   like: the tenant sees the reason and uploads again; both uploads stay in **Versions and copies**). When every
   signer is accepted, choose **Mark completed** and pick the executed copy.
7. **Activate tenancy** is now enabled. Activate it: the tenant gets the tenant role and **My tenancy** shows **Your
   agreement** with the final signed copy.
8. Optional: on another draft, upload a file whose content includes the EICAR test string
   `X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*`: the file shows "This file could not be
   accepted" and cannot be downloaded or released. Then choose **Delete draft** on a draft whose agreement has an
   upload: it reads **Cancel draft** and the draft is kept as "Cancelled".

The Home **Action needed** card is fed by `GET /agreements?action_needed=true`, which lists only the agreements waiting
on the signed-in person.

The browser uploads straight to moto, so the `127.0.0.1 moto` line in `/etc/hosts` (as for photos) is needed. Running
the retention purge by hand also purges agreement files that are past their retention (output `agreements_purged`).

## Trying messages locally

A tenant messages the agency about their tenancy with a file attached, the agency replies, and each side sees unread
counts, notifications and delivery status. This is the live check for sub-project 7a; agents do not run it. Locally,
attachments go to the moto bucket `pp-local-documents`, the fake scanner marks every file clean straight away (a file
containing the EICAR test string is marked infected), and emails are only written to the API log as
`email not sent (log sender)` with their type.

1. Have an active tenancy whose tenant has an account (see "Trying agreements locally", or activate a draft), and an
   agency staff member besides the admin. (An applicant on a draft tenancy can read and reply but cannot start a
   conversation; the API returns 403.)
2. As the tenant, open **My tenancy**: the **Messages** card reads "No conversations yet". Choose
   **Start a conversation**, enter a subject and a message and choose **Send**. The thread opens.
3. In the composer choose **Attach files** and pick a PDF of 10 MB or less: it shows "Uploading", then "Ready". Write
   a short message and choose **Send**.
4. As the agency admin, the header bell and the **Messages** menu entry show a count. Open **Messages**: the
   conversation shows "2 unread" and "Tenant" as the last sender. No message email went to the admin or the other staff
   member (staff are emailed only about conversations they started or wrote in). Open it, download the PDF, and reply.
5. The API log shows one `message.received` email for the tenant. Under your reply choose **Delivery**: it reads
   "Tenant, <name>: emailed". Send a second reply straight away: its delivery line reads "in the app only", because the
   conversation is still unread for the tenant.
6. As the tenant, open **Profile**: **Recent emails** lists "New message - Emailed". Untick
   **Email me about messages**. Open the bell: the reply is listed; open it, which marks it read.
7. As the admin, reply again. As the tenant there is a new in-app notification and no new email in the API log; under
   the admin's reply, **Delivery** reads "Tenant, <name>: email off" (logged as `suppressed`).
8. Optional: attach a file whose content includes the EICAR test string: it shows "This file could not be accepted"
   and cannot be sent or downloaded. End the tenancy: the thread reads "This conversation is closed" and has no
   composer; the landlord of the property never sees the conversation.

Running the retention purge by hand also blanks conversations that are past their retention, removes attachments that
were never sent after 24 hours, and deletes notifications and delivery rows older than
`PP_NOTIFICATION_RETENTION_DAYS` (output `conversations_purged`, `unsent_attachments_purged`, `notifications_deleted`,
`deliveries_deleted`).

## Trying issues and complaints locally

A tenant reports an issue with a phone photo, the agency works it through to Resolved, the tenant reopens it, and a
complaint goes from submission to an outcome while the landlord sees only its summary. This is the live check for
sub-project 8a (spec section 14); agents do not run it. Locally, files go to the moto bucket `pp-local-documents`, the
fake scanner marks every file clean straight away (a PDF containing the EICAR test string is marked infected), and
emails are only written to the API log as `email not sent (log sender)` with their type.

1. Have an active tenancy whose tenant has an account (see "Trying agreements locally"), with a property that has a
   landlord with an account, and sign in as the tenant on a phone (or a narrow browser window). Staff can also record
   a complaint on a tenancy that has ended.
2. Open **Issues** and choose **Report an issue**. Pick a category, write a short summary and what the problem is,
   choose **Add photos or files** and take a photo with the camera. It shows "Uploading", then "Checking file" or
   "Ready". Choose **Submit issue**: the page reads "Issue ISS-00001 received" and "We have let your agent know".
3. As the agency admin, the bell shows "New issue ISS-00001 at <address>" and the API log shows one `issue.reported`
   email. Open the issue and download the photo: check it has no location or camera data (for example with
   `exiftool <file>`, which lists no GPS or Make/Model tags).
4. Under **Add an update**, set **Change status to** "In progress", write a note and choose **Post update**. Then set
   it to "Resolved": the note is now labelled "What was done to resolve it?" and is required. Attach a photo and post.
5. As the tenant, open the issue: the timeline lists the report, "<name> changed the status to In progress" and the
   resolution with its photo. Choose **Report that this is not fixed**, say what is still wrong and choose
   **Reopen issue**: the status reads "Reopened" and the agency is notified.
6. As the tenant, open **Complaints** and choose **Make a complaint**. Pick a category, write a summary and the
   complaint and choose **Submit complaint**: the page reads "Complaint CMP-00001 received".
7. As the admin, open the complaint. Add an **Internal note** (shown on a tinted background as "Internal note: not
   visible to the tenant"), then a **Response to the tenant**, which asks you to confirm "The tenant will see this
   response." Choose **Close complaint**, pick an outcome and write the final response.
8. As the tenant, the complaint shows the outcome and the final response at the top and no internal note; the
   managing side's entries are labelled "Agent" or "Owner", never a staff name. As the landlord, **Complaints** lists
   CMP-00001 without its summary or a last-activity time (internal notes and handler changes do not move a
   complaint's last activity), and opening it shows only the summary card with "Complaint details are kept
   confidential between the tenant and the agency."
9. Optional: on **Profile**, untick **Email me about issues**; the next issue update reaches the tenant in the app only
   (logged as `suppressed`). Attach a PDF containing the EICAR test string: it shows "This file could not be accepted"
   and sending is blocked until you remove the file; it cannot be downloaded.

Running the retention purge by hand also blanks issues and complaints past their retention and removes evidence that
was never linked after 24 hours (output `cases_purged`, `complaints_purged`, `staged_evidence_purged`).

## Trying inspections locally

A landlord asks for an inspection and the agent schedules it; the agent then proposes a visit on the tenancy, the
tenant asks for another time, and the agent moves the visit, records the report from a phone, and the tenant and
landlord read and acknowledge it. This is the live check for sub-project 8b-1 (spec section 15); agents do not run it.
Locally, photos go to the moto bucket `pp-local-documents`, the fake scanner marks every file clean straight away, and
emails are only written to the API log as `email not sent (log sender)` with their type. The references below assume a
workspace with no earlier inspections.

A landlord's request is for the property's active tenancy unless the landlord chooses "No tenancy" (the form then
says "Tenants will not be told about this visit"). Tenants never see the request itself, only the visit once it is
scheduled. The later tenant steps use a second inspection, scheduled from the tenancy.

1. Have an active tenancy whose tenant has an account (see "Trying agreements locally"), on a property with a landlord
   who has an account. On the property page, find the **Inspections** card as the agency admin, choose **Change**,
   pick "Every 6 months" and a first due date in the past, and save: the card shows the next due date. Open
   **Inspections**, **Overdue**: the property is listed under "Properties due an inspection".
2. As the landlord, open **Inspections** and choose **Request an inspection**. Pick the property: its active tenancy
   is chosen under **Tenancy (optional)**. Pick a purpose and an optional preferred date and choose **Send request**:
   the page reads "Request INS-00001 sent" and "Your agent will arrange the visit and contact the tenants."
3. As the admin, the bell shows the request. Open it, choose **Schedule**, pick a date and choose **Propose visit**. The
   API log shows `inspection.proposed` emails for the tenant and the landlord. (Had the landlord chosen "No tenancy",
   only the landlord would be emailed and the tenant would see nothing.)
4. As the admin, open the tenancy and choose **Schedule an inspection** on its **Inspections** card. Pick a date after
   today, an optional time window and a message to the tenants, tick **Allow tenants to comment on reports** and choose
   **Propose visit** (INS-00002). The API log shows `inspection.proposed` emails for the tenant and the landlord. As the
   tenant on a phone, open the inspection: it reads "Your agent has proposed an inspection visit on ..." ("The owner
   has ..." in a self-managed workspace) with the message, and the note that the app does not decide whether a visit can
   go ahead. Choose **Ask for another time**, say which times suit you better and choose **Send reply**.
5. As the admin, the reply appears under **Tenant replies**. Choose **Change date**, pick today (so that you can carry
   on) and choose **Save new date**: the tenant is told the visit moved and is asked to reply again.
6. As the admin on a phone, open INS-00002 and choose **Write report**. Six starter rooms are there (from "Entrance and
   hallway" to "Outside areas"); add a room with **Add room**, set a condition for every room ("Not inspected" counts),
   take photos with the camera, add an observation with severity "Needs attention" and tick **Needs follow-up**, add an
   electricity meter with its reading and choose **Save draft**. Each photo shows "Added <date and time>", and "Taken
   <date and time> (device time, not verified)" if the camera recorded it.
7. Check that a stored photo has no location data. There is no download button, so copy one out of moto (from the
   repository root) and inspect it:

   ```bash
   docker compose exec -T api python - > photo.jpg <<'PY'
   import sys

   import boto3

   s3 = boto3.client("s3", endpoint_url="http://moto:5050", region_name="us-east-1",
                     aws_access_key_id="test", aws_secret_access_key="test")
   found = s3.list_objects_v2(Bucket="pp-local-documents", Prefix="evidence/")["Contents"]
   keys = [o["Key"] for o in found if "/inspection/" in o["Key"] and not o["Key"].endswith(".thumb")]
   sys.stdout.buffer.write(s3.get_object(Bucket="pp-local-documents", Key=keys[0])["Body"].read())
   PY
   exiftool photo.jpg
   ```

   On the dev environment use `aws s3 cp "s3://$DOCS/evidence/<agency>/inspection/<file>" photo.jpg` instead.
   `exiftool` lists no GPS or Make/Model tags. Delete `photo.jpg` afterwards.
8. Choose **Publish**: the dialog reads "Publish version 1?" with **Share with the tenants** (ticked already for
   check-in and check-out only); tick it and choose **Publish version 1**. The inspection is now Completed, the
   follow-up appears under **Follow-ups**, and the landlord and tenant are notified.
9. As the tenant, open the report with **Read report**: it shows the rooms, photos, observations and meter readings.
   Choose **Acknowledge** (the page explains that this does not mean agreeing) and add a comment. As the landlord,
   acknowledge too; the landlord's comments are never shown to tenants.
10. As the admin, choose **Publish a correction**, change something, choose **Publish**, say what changed, tick **Share
    with the tenants** and publish version 2: version 1 now reads "A newer version of this report exists", and the
    landlord is asked to acknowledge again. Mark the follow-up as done with a note.
11. Optional: on **Profile**, untick **Email me about inspections**; the next inspection email to that person is not
    sent (recorded as `suppressed`). On INS-00001 use **Cancel visit**, or **Did not go ahead** from its visit day.

Running the retention purge by hand also blanks inspections past their retention and removes inspection photos not used in
any draft or version 7 days after upload (output `inspections_purged`, `unused_inspection_files_purged`).

## Trying rent tracking locally

The agency sets up rent tracking on a tenancy, records a part payment, reverses a payment recorded in error, and the
tenant reads the ledger and a receipt. This is the live check for sub-project 6a; agents do not run it. Nothing is
emailed in 6a. The receipt numbers below assume a workspace with no earlier receipts.

1. Have an active tenancy with monthly rent, a start date at least a month ago, no end date passed, and a tenant who
   has an account (see "Trying agreements locally"). As the agency admin, open the tenancy: the **Rent** card reads
   "Rent not tracked". Choose **Set up rent tracking**.
2. Pick a **First due date** a month ago, choose "An amount is owed" under **Before tracking starts**, enter `250` and
   choose **Start tracking**. The **Summary** shows the arrears (£250 plus last month's rent) and the next due date; the
   **Ledger**, newest first, lists "Owed before tracking" and the "Rent due" charges up to 35 days ahead, the charges
   recorded by "System". Choose **Change setup**, then **Save changes** without changing anything: the ledger stays the
   same.
3. Choose **Record a payment**, enter half a month's rent, keep today's date, choose "Bank transfer", type a reference
   and choose **Record payment**. The message names receipt `RCT-00001`. The payment clears the oldest amount first
   ("Owed before tracking", then the first charge): each shows **Paid**, or **Overdue** with what is left.
   **Change setup** is no longer offered.
4. Record a second payment of `1`, then choose **Reverse** on it, give a reason and confirm. It stays in the ledger,
   struck through, and its receipt (`RCT-00002`) reads "Cancelled".
5. Choose **Add an adjustment**, pick "Credit (reduces what is owed)", enter an amount and a reason and choose
   **Add adjustment**: the balance goes down.
6. Open **Rent** in the menu: the tenancy is listed with its balance, and a badge with any arrears; the **In arrears**
   and **Not tracked** tabs filter the list. Home shows **Rent this month** with the **Expected**, **Received** and
   **In arrears** totals (these include tracked tenancies that have ended), how many active tenancies are tracked and,
   if any, how many are not.
7. As the tenant, open **My tenancy**: the **Rent** card shows the balance, arrears and next due date. Choose
   **Open the rent ledger**, then a receipt, and **Print** it. The tenant sees "Agent" (or "Owner") as who recorded or
   reversed entries, and "System" on the charges.
8. As the admin, on the tenancy page choose **End tenancy**, with today as **Last day of the tenancy** and a reason:
   charges due after today are reversed with "The tenancy ended".

Running the retention purge by hand also creates the day's rent charges and blanks rent records past their retention
(output `rent_charges_created`, `rent_accounts_purged`).

## Trying rent reminders locally

The agency turns reminders on, the tenant gets one, the agency pauses them. This is the live check for sub-project 6b;
agents do not run it. Locally no email leaves your machine (`PP_EMAIL_SENDER=log`), though the delivery is still recorded
as sent. On dev emails go through SES, and the purge is run by hand as in section 10.3 of `docs/runbooks/dev-setup.md`.

1. Have an active tenancy tracked as in "Trying rent tracking locally", with a tenant who has an account, and a
   **First due date** 3 days from today (**Change setup** can move it
   while no payment is recorded; otherwise use another tenancy).
2. As the agency admin, open **Rent**. **Rent reminders** reads "Reminders are off". Choose **Change reminders**,
   tick **Send rent reminders to tenants**, keep 3, 3 and 14 days and choose **Save reminders**: it reads "On since"
   today.
3. Run the retention purge by hand (`docker compose run --rm api python -m app.cli purge-applications`). The output
   (the JSON object on stdout; log lines go to stderr) shows `rent_reminders_sent` of at least 1 and
   `rent_reminder_emails_failed` of 0. Run it again: nothing more is sent for that charge.
4. As the tenant, open the bell: "Rent is due soon for <address>" links to the rent page. On dev the email has the
   same sentence and the link, with no amount and no date. Under **Profile**, **Recent emails** shows it as
   "Emailed" ("Email failed" if SES refused it: see **SES** in section 19 of the dev runbook), and "Email me about
   rent" switches the emails off.
5. As the admin, on the tenancy's rent page choose **Pause reminders**, type a note and choose **Pause reminders** in
   the dialog: the **Summary** reads "Reminders: Paused: <note>". The tenant does not see the pause. Choose
   **Resume reminders** to undo it.
6. Optional, over the following days: record nothing and run the purge 3 days after the due date (on dev the daily
   run does it): the tenant gets "We have not recorded a rent payment for <address>" and the admin who set up tracking
   one in-app alert. Then record a payment for the whole charge: no last reminder follows on day 14.

## Trying deposits, statements and exports locally

The agency records a deposit, the tenant and the landlord read it, the agency adds a deduction, and the landlord opens
and downloads their statement. This is the live check for sub-project 6c; agents do not run it.

1. Have an active tenancy tracked as in "Trying rent tracking locally", with a tenant and a landlord who have
   accounts, and at least one payment recorded this month.
2. As the agency admin, open the tenancy. The **Deposit** card reads "No deposit recorded". Choose **Record the
   deposit**, enter an amount, keep today's date, choose "A deposit protection scheme", type a scheme name and a
   reference, optionally set **Deposit information given on** (not in the future, not before the date received),
   leave **Protected on** empty and choose **Save**: the card shows the record, "Information given on" if you set it,
   and "Not recorded as protected".
3. Under **Add certificate files** pick a PDF, wait for it to be checked, then choose **Add to the deposit**: it is
   listed under the certificate files and opens.
4. As the tenant, open **My tenancy**: the deposit shows with "Protected on: Not recorded" and the certificate, with
   no **Edit**. As the landlord, the tenancy page shows the same.
5. As the admin, open **Rent**, follow **Landlord statements and exports**, choose the landlord: the statement lists
   the payment with its receipt number, "This statement is a record. It does not mean money has been sent." and the
   time it was produced. Choose **Add a deduction**, pick "Management fee", enter an amount and a description and
   choose **Add deduction**: the net goes down. Reverse it with a reason: it stays, marked "Reversed", and the net
   goes back.
6. Under **Exports**, download the payments for this month and open the file in a spreadsheet: the payment is there,
   amounts in pounds. Record a payment whose reference starts with `=` first if you want to see it kept as text.
7. As the landlord, open **Finance**: only their own statement shows, with no **Add a deduction**; **Download as CSV**
   saves it, and **Print** opens the browser's print dialog.
8. The audit log is not shown in the app yet (Activity says "Coming soon"), so check it in the database:
   `docker compose exec postgres psql -U app_migrator pp -c "select action, outcome, metadata from audit_log where action like 'rent.%' order by id desc limit 20"`.
   The actions `rent.deposit`, `rent.deposit_files`, `rent.deduction`, `rent.deduction_reverse` and `rent.export` are
   listed, none of them with a reference, a note or a description in `metadata`.

## Trying renewals and move-out locally

The agency starts a renewal, records a notice on another tenancy, the tenant gives a forwarding address, the agency
records the move-out and a deduction, and archives the tenancy. This is the live check for sub-project 9; agents do
not run it.

1. Have two active tenancies with tenants and a landlord who have accounts, one with a fixed end date within 60 days
   and a deposit recorded (as in "Trying deposits, statements and exports locally").
2. Run the daily job (`python -m app.cli purge-applications`): `renewal_reminders_sent` is 1. The admin, the landlord
   and the tenant each have one notification: "The fixed term of the tenancy at {address} ends soon", or for the
   tenant "Your fixed term at {address} ends soon". Run it again: 0. On **Profile**, the email switch "Email me about tenancy renewals and move-out" is listed.
3. As the admin, open the first tenancy. The **Renewal** card reads "Fixed term ends {date}" and "No decision
   recorded". Choose **Start a renewal**, keep the dates, change the rent and choose **Create the renewal draft**: the
   new draft opens with the same tenant and "Renews an earlier tenancy." Upload and complete its agreement, then
   activate it: the old tenancy shows "Ends on" the day before with the reason "Renewed", its Scheduled end card has no
   buttons, and the new one has the deposit record.
4. Open the second tenancy. In the **Move-out** card choose **Record notice**, choose "The tenant", keep today, pick a
   last day next month and save: the tenancy shows "Ends on" that day and the card shows the notice with "The app does
   not check whether a notice meets any requirement." The tenant and the landlord are notified.
5. As the tenant, open **My tenancy** and choose **Give a forwarding address**: the dialog says until when it is kept.
   As the landlord, the Move-out card shows the notice but no forwarding address.
6. As the admin, choose **Edit move-out details**, record the keys and the meter readings and save. In **Deposit
   return** choose **Add deduction** for cleaning, check the balance, reverse it with a reason, add it again, then in
   **Edit move-out details** record the tenant's response and a return date: **Add deduction** disappears and "Clear
   the return date to change deductions." shows. The tenant gets "The deposit for {address} is recorded as returned".
7. Use **Change the last day** to end the second tenancy today (or wait for its last day), then choose **Archive
   tenancy** and **Archive**: the page shows "Archived" and "Archived on {date}. This tenancy is read-only." with no
   change buttons; the tenant no longer sees the tenancy if they have no other one. The Tenancies list shows it under
   **Show: Archived**.
8. The audit log is not shown in the app yet, so check it in the database:
   `docker compose exec postgres psql -U app_migrator pp -c "select action, outcome, metadata from audit_log where action like 'tenancy.%' or action like 'move_out.%' order by id desc limit 20"`.
   The actions `tenancy.renewal_start`, `tenancy.renewed`, `move_out.notice`, `move_out.forwarding`, `move_out.save`,
   `move_out.deduction`, `move_out.deduction_reverse` and `tenancy.archive` are listed, none with an address, a note
   or a description in `metadata`.

## Trying activity timelines locally

The feed is read-only and built from records that already exist (no migration, no job). Use the world from "Trying
renewals and move-out locally": two tenancies, a landlord, tenants, a deposit, a notice, a move-out record, an issue
and an inspection.

1. As the admin, open **Home**: **Recent activity** lists the latest five lines, newest first, each with a UK date, the
   property's first address line and **Open**. **See all activity** opens **Activity**.
2. On **Activity**, choose **Type: Issues**: only "Issue ISS-..." lines stay. Set **From** to tomorrow: "Nothing
   matches these filters." Set **From** after **To**: "The start date must be on or before the end date". Clear the
   filters and use **Load more** until it disappears.
3. Open a property: its **Activity** card lists only that property. Open a tenancy: its card lists only that tenancy.
   No line names a person, quotes a note, a forwarding address, an issue title or a reason.
4. As the landlord, **Home** and **Activity** list only their properties, including "Inspection INS-... requested".
5. As the tenant, **Home** has no Recent activity; **My tenancy** has an **Activity** card for their tenancy only, with
   no "requested" inspection lines. **Open** on a payment goes to **Payments**, on a tenancy or deposit line to **My tenancy**.
6. Signed out, `curl -i localhost:8000/api/v1/activity` answers 401. As the tenant, adding
   `?property_id=<their property>` answers 404.

Push and SMS are not part of this (they wait for open questions 12.3 and 12.4 of the messages spec).

## Trying agency sign-up, People and the operator console locally

An agency now signs itself up in the app, its admin invites people from **People**, and a platform operator decides in
the operator console who may advertise. The walk below takes about 40 minutes and touches every part once. This is the
live check for sub-project 12; agents do not run it.

### Before you start

- The stack is running (`docker compose up --build`) and so is the app (`cd frontend && npm run dev`). The app is at
  http://localhost:5173 and the public site at http://localhost:3000.
- You need three email addresses with inboxes you can read, none of them used on this local stack before. The steps
  call them **A** (starts an agency), **B** (becomes the operator) and **C** (joins the agency). They become real
  accounts in the dev sign-in pool, which the deployed dev site shares, so use throwaway addresses.
- Keep each person in their own browser or browser profile. In most browsers every private window shares one sign-in,
  so two private windows are not enough for three people.
- **Emails are not sent locally.** Each of the platform's own emails is written to the API's log instead, as one line
  that says `email not sent (log sender)` and the email's type, for example `access.invite`. The line never shows the
  address or the words. Keep a second terminal open on `docker compose logs -f api` and look for these lines when a
  step says so. Only the sign-in service's own emails are real: the code when somebody signs up, and a temporary
  password when somebody who has never signed in is invited (that one also needs the AWS credentials of first-run
  step 6). This walk invites only people who have already signed in, so it needs no AWS credentials.
- **How to see an invite when its email is only logged.** The invite email holds no secret: its link is always
  http://localhost:5173/join. The invited person opens that address (or just reloads the app) while signed in with
  the invited address, and the invite is there with an **Accept** button.
- **An older local database.** Migration `0024` was changed several times while this was built, always under the same
  number, and nothing notices an old copy by itself: pages fail and the API log names a missing column or function.
  If this local database was first made while the sub-project was still being built, make it new before you start:
  `docker compose down -v`, then `docker compose up --build`. That removes every local record.

### Part 1: an agency signs itself up (person A)

1. In A's browser open http://localhost:3000/for-letting-agents. You see the heading "Advertise a home. Run the whole
   let from one place."
2. Choose **Create your agency account**. The browser moves to the app and shows the sign-in page.
3. Choose **Sign up**, enter A's address and a password, then the code that arrives in A's inbox. You come back to the
   form **Set up your letting agency**.
4. Fill in **Agency name** (for example `Hartley Lettings`), **Name shown on listings** (the same), **Contact email**,
   **Contact phone** (for example `0113 496 0000`) and **Office postcode** (for example `LS6 2AB`). Leave the rest
   empty.
5. Choose **Create agency** without ticking the box. You see "You must agree to the terms to continue" and nothing is
   created.
6. Open http://localhost:3000/terms in a new tab. You see **Terms of use**, "Version 2026-12-draft" and the notice
   "This is a draft. The final terms will replace it before the service opens to agencies." (The **terms of use** link
   beside the box opens `/terms` on the app's own address. In AWS that is the same page. Locally the app and the site
   are on different ports, so the link shows the app's welcome screen instead.)
7. Back on the form, tick **I agree to the terms of use** and choose **Create agency**. You see "Your agency is ready"
   and land on **Dashboard**. The API log shows `agency.welcome`.
8. On **Dashboard** you see the notice "**Waiting for review.** Your agency can be used now. Listings can be published
   once we have looked at your agency. We will email you." and the card **Get started** with "0 of 6 done".
9. Open **Agency settings**. Choose a **Redress scheme** and type a **Membership number** (for example `T01234`), set
   **Client money protection** to **We do not hold client money**, type a **Link to your fees** (for example
   `https://example.com/fees`) and choose **Save changes**. You see "Saved". **Get started** now shows "1 of 6 done",
   with "Complete your agency details" marked **Done**.

### Part 2: People and invites (persons A and C)

10. In C's browser open http://localhost:5173, choose **Log in**, then **Sign up**, and finish with the emailed code.
    C sees "Welcome to Property Platform" and "You don't have access to any properties yet". Leave the window open.
11. As A, open **People**. You see the tabs **Team**, **Landlords** and **Tenants**; **Team** lists A as
    "Agency admin".
12. Choose **Invite**. In **Invite someone** pick the role **Staff**, type C's name and C's address, and choose
    **Send invite**. You see "Invite sent to" and the address. C's row on **Team** says "Invited" with today's date
    and the date the invite runs out, and offers **Resend invite** and **Cancel invite**. The API log shows
    `access.invite`.
13. As C, reload the page. A card **You have been invited** names the agency, the role "Agency staff" and the date,
    with an **Accept** button. Opening http://localhost:5173/join shows the same invite. (C must press a button because
    C has signed in before. Only a person's very first sign-in, with exactly one invite waiting, accepts it for them.)
14. As C, choose **Accept**. You see "Invite accepted" and C lands on the agency's **Dashboard**. C's menu has
    **People** but not **Agency settings** or **Get started**: those are for admins.
15. As A, reload **People**. C's row now says "Active since" with today's date. Open the row: the person page has the
    cards **Access** and **Access history**, and the history lists "Invited" and "Joined".
16. As A, on **People** choose **Invite** again, pick **Landlord**, type `Lena Landlord` and a made-up address such as
    `lena@example.com`, untick **Send the invite now** and choose **Add landlord**. You see "Lena Landlord added. They
    have not been invited." The **Landlords** tab shows her as "Added" with today's date, "not invited", with a
    **Send invite** button. Do not press **Send invite** for a made-up address: it would create a real sign-in
    account for it in the dev pool.
17. Open the **Tenants** tab. It says "Tenants are invited when their tenancy is made active." with **Go to
    tenancies**. There is no way to invite a tenant from here.

### Part 3: a listing cannot go live before the review (person A)

18. As A, open **Properties** and choose **Add property**. Fill in the address with postcode `E14 5AB`, keep
    **Choose an existing landlord**, pick Lena Landlord and choose **Add property**.
19. On the property's page choose **Create listing**, fill in the form and choose **Create draft listing**. Add one
    photo (photos need the `moto` line in `/etc/hosts`, first-run step 4).
20. Choose **Publish listing**. It is refused with "Your agency is waiting for review before it can advertise. Your
    listing is saved as a draft." http://localhost:3000/to-rent does not show the home.

### Part 4: the first operator (person B)

21. In B's browser open http://localhost:5173, choose **Log in**, then **Sign up**, and finish with the emailed code.
    B sees "Welcome to Property Platform".
22. In a terminal, from the project folder, run
    `docker compose run --rm migrate python -m app.cli grant-operator <B's address> --by "<your name>"`.
    It prints `{"user_id": "...", "operator": true}`. This command is for the first operator only.
23. As B, reload the page. B lands on **Overview**. Under **Waiting for an operator**, **Waiting to advertise** counts
    one (more if other local workspaces are waiting). The menu holds **Overview**, **Agencies**, **Reports**,
    **Listings**, **Accounts**, **Activity** and **Operators**.
24. As A, open http://localhost:5173/operator. You see "Page not found": the console does not exist for anyone who is
    not an operator.

### Part 5: the operator decides (persons B and A)

25. As B, choose **Waiting to advertise**. The page **Agencies and landlords** opens on the tab
    **Waiting to advertise (1)** and lists Hartley Lettings with the words "Agency", "Active" and "Waiting".
26. Open Hartley Lettings. You see **Decisions**, then **Details** (with "Terms accepted" and a date),
    **As stated by the agent** (the scheme and fees details from step 9, under "The platform has not checked these."),
    **People who run it**, **Counts**, **Public listings** and **History**.
27. Choose **Refuse**. Type a **Reason** of at least 10 characters, for example `Please add your office address.`, and
    choose **Refuse**. A message starting "Done." says how many emails were sent. The API log shows
    `advertising.refused`.
28. As A, reload **Dashboard**. The notice now says "**Your agency cannot advertise yet.**" with "Reason:" and the
    words B typed, and the buttons **Ask for another review** and **Open agency settings**.
29. As A, choose **Ask for another review**. You see "Review requested" and the notice goes back to
    "Waiting for review".
30. As B, reload the workspace page and choose **Approve advertising**. The dialog shows "Name shown on listings:"
    and the name. Type a reason and choose **Approve**. The Advertising row now says "Can advertise". The API log shows
    `advertising.approved`.
31. As A, reload **Dashboard**: the notice has gone. On the property's page choose **Manage listing**, then
    **Publish listing**. You see "Listing published".
32. Open http://localhost:3000/to-rent. The home is under **Newest homes**. Open it: the block
    **Who is letting this home** shows the agency's name, "Letting agent", "As stated by the agent.", the redress
    scheme and number from step 9 and "The agent states that it does not hold client money".
33. As B, choose **Withdraw approval**, give a reason and choose **Refuse**. Reload the home's page on port 3000 (allow
    up to a minute, pages are kept for 60 seconds): "This property is no longer available". Then choose
    **Approve advertising** again, and the page comes back.
34. As B, choose **Suspend**, give a reason and choose **Suspend**. The API log shows `workspace.suspended`.
35. As A, reload. Every page carries "**This workspace is suspended.** You can read your records but cannot change
    anything.", the reason B typed and "Contact support." Try to add a property: it is refused with the same
    sentence. The home has gone from port 3000 again.
36. As B, choose **Reinstate**, give a reason and choose **Reinstate**. As A, reload: the banner has gone, and the
    home is back on port 3000 within a minute. The API log shows `workspace.reinstated`.
37. As A, open **Agency settings**, change **Name shown on listings** and choose **Save changes**. The dialog
    **Change the name on your listings?** warns "Your listings will come off the public site until we have looked at
    the new name." Choose **Change name**. The **Advertising** card says "Waiting for review" and the home has gone
    from port 3000.
38. As B, open **Overview**: **Waiting to advertise** counts 1 again. Open the workspace and approve it as in step 30.

### Part 6: the rest of the console (person B)

39. As B, open Hartley Lettings again and, under **People who run it**, choose **Invite an admin**. Type C's name,
    C's address and a reason, and choose **Invite admin**. You see that C "was already on the team and is now an
    admin". The API log shows `workspace.made_admin` and `workspace.admin_invited` (the note to the other admin).
40. Choose **Invite an admin** again with B's own name and address. It is refused with "A platform operator cannot be
    made an admin of an agency from the console. The agency's own admin can invite them."
41. Open **Agencies** and choose **Create an agency**. Type `Second Lettings` in **Agency name** and
    **Name shown on listings**, A's name in **Admin's full name**, A's address in **Admin's email** and a reason, and
    choose **Create agency**. The new agency's page opens: it is "Waiting", like any other, and **History** lists
    "Agency created". The API log shows `access.invite`.
42. As A, reload **Dashboard**. The card **You have been invited** lists Second Lettings with the role
    "Agency admin" and its own **Accept**. Choose **Accept**: you see "Invite accepted".
43. As A, open **Profile**. **Your workspaces** lists both agencies, with "Current" on one and **Switch** on the
    other.
44. As B, open **Accounts**, type C's address under **Email** and choose **Look up**. You see "Account found", C's
    name, "Last signed in" and the workspaces C belongs to. Look up `nobody@example.com`: "No account uses this
    email."
45. Open **Operators**. B is listed as granted "by command line", marked "You", with no **Remove** button. Choose
    **Add an operator**, type C's address and a reason, and choose **Add operator**. You see "Operator added" and the
    API log shows `operator.granted`.
46. As C, reload and open **Profile**. A card **Platform** has the row **Operator console**.
47. As B, on **Operators** choose **Remove** on C's row, give a reason and choose **Remove operator**. You see
    "Operator removed" and the API log shows `operator.revoked`.
48. Open **Activity**. Everything B did is there, newest first, including "Account looked up", "Operator added" and
    "Operator removed". Pick **Advertising approved** under **Action**: only the approvals stay.

### Part 7: leaving (person C)

49. As C, open **Profile**. On the row of Hartley Lettings choose **Leave**, then **Leave** in the dialog
    "Leave Hartley Lettings?". You see "You have left Hartley Lettings" and C is back on the welcome screen.
50. As A, open **People** and set **State** to **Access removed** (the list leaves removed people out until you ask
    for them). C's row says "Access removed" with today's date and offers **Restore access**.

### Other things worth trying

- **Names that are refused.** In **Agency settings** try `Property Platform Lettings` as a name: "A name cannot
  include the platform's name". Try `www.hartley.co.uk`: "A name cannot be a web address."
- **The last admin.** With one admin left, **Leave** and **Make staff** on that admin are refused with "An agency must
  keep at least one active admin."
- **A person who has never signed in.** Export AWS credentials as in first-run step 6, restart the stack, and invite
  an address that has never been used. The sign-in service sends a real email with a temporary password, good for 7
  days. That person's first sign-in accepts the invite without a button, because it is their first sign-in and only
  one invite is waiting.
- **Hide the checklist.** On **Dashboard** choose **Hide this** on the **Get started** card, then **Hide this** in
  the dialog. The card goes for every admin; **Get started** in the menu still opens the list.

To start again from nothing, `docker compose down -v` and `docker compose up --build` remove every local record. The
three sign-in accounts stay in the dev pool; delete them there only if they are throwaway and never used on the
deployed dev site.

## Using the dev S3 bucket from your laptop

Optional. Both modes use the **dev Cognito pool** (client `LocalClient`, values in `backend/.env`, see step 2 above), and it
is shared with the deployed dev site. This override only switches photos from moto to the dev environment's **media S3
bucket**. Everything stays in eu-west-2. The **database stays local**: the dev RDS database remains private and is never
reachable from your laptop, and migrations reach dev only through the deploy pipeline (`Deploy dev`), never from here.
Sessions are throwaway (local Redis).

Because the pool is the dev one, anything the local API does to identities is real: `seed-agency`, and any invite to an
address that has never signed in, creates a real dev-pool user and sends a real invitation email, and a local erasure
or `purge-applications` disables real dev-pool users. Use throwaway addresses.

1. Make sure `PpAuth-dev` and `PpData-dev` are deployed with `LocalClient` and the local CORS origin (operator only; agents
   and CI do not run this): `npx cdk deploy PpData-dev PpAuth-dev --require-approval broadening` from `infra/`. The
   origin defaults to `http://localhost:5173`; to use another one set `PP_LOCAL_APP_ORIGIN` (must be
   `http://localhost:<port>` or `http://127.0.0.1:<port>`, dev only) before deploying, set `PP_APP_BASE_URL` in
   `backend/.env` to the same origin, and open the app at that origin (the Cognito redirect, S3 CORS and the session
   cookie all depend on it). Note the outputs `PpAuth-dev.UserPoolId`, `PpAuth-dev.LocalClientId`,
   `PpAuth-dev.DomainUrl` and `PpData-dev.MediaBucketName`.
2. Check `backend/.env` holds the Cognito values from those outputs (step 3 above).
   `cp backend/.env.dev-aws.example backend/.env.dev-aws` (git-ignored) and fill in the bucket name and the dev CloudFront
   media URL `https://dev.<domain>/media`. Leave `PP_S3_ENDPOINT_URL` empty so the API uses real S3 and never creates a
   bucket. Keep `PP_ENV=local` (in `backend/.env`) so the cookie works over http.
3. Export short-lived credentials into the shell that runs Docker (compose forwards them; `~/.aws` is not mounted):
   ```bash
   eval "$(aws configure export-credentials --profile pp-personal --format env)"; export AWS_REGION=eu-west-2
   ```
4. Start the stack with the override (Docker Compose 2.24.4 or newer):
   `docker compose -f docker-compose.yml -f docker-compose.dev-aws.yml up --build`
   The override drops the moto settings from `api`, loads `backend/.env.dev-aws` after `backend/.env`, and forwards the AWS
   credentials. The moto container is not started and no `/etc/hosts` entry for it is needed.
5. First admin, in either mode: `docker compose [-f docker-compose.yml -f docker-compose.dev-aws.yml] run --rm migrate python -m app.cli seed-agency ...`
   (arguments as in step 6 above). The `migrate` service reads only `backend/.env`, so it uses the Cognito values there
   (the dev pool) and the exported AWS credentials; it creates a real dev-pool user and Cognito sends a real email.
   Or use no command: sign up at http://localhost:5173 and choose **Set up a letting agency** (see "Trying agency
   sign-up, People and the operator console locally").
6. `cd frontend && npm ci && npm run dev` and open http://localhost:5173. Sign in through the dev pool. Photos you upload go
   to the real dev bucket.

Notes:
- Credentials expire; export them again and restart `api` when uploads fail with access errors.
- Photo objects under `private/` and `public/` stay in the dev bucket after `docker compose down -v` wipes the local
  database rows, and the deployed purge job never sees them (only `uploads/` expires after a day). Delete them by hand if
  they matter.
- The local sign-in page uses Cognito's default styling; the hosted UI branding is attached to the deployed client only.
- Without the second `-f` file you are on moto for photos, but still on the dev pool.
