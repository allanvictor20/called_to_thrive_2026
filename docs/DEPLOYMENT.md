# Deploying Called to Thrive (Render + Neon, free plans)

This puts the app on the internet at an address like `https://called-to-thrive.onrender.com`.

- **Render** runs the Django app. It builds it from this GitHub repository every time `main` changes.
- **Neon** holds the PostgreSQL database.

Both have free plans that need no bank card. The free plans have limits, explained at the end. They are fine for showing the app to OneHope and for a small pilot.

The repository already contains what Render needs:

| File | What it does |
|---|---|
| `render.yaml` | A "Blueprint": tells Render how to build and start the app and which settings it needs |
| `scripts/render-build.sh` | Runs on every deploy: installs packages, prepares the CSS and images, updates the database tables, creates the cache table, imports the workbook lessons (only the first time) |

## 1. Create the database on Neon

1. Go to <https://neon.com> and sign up (signing in with GitHub is easiest).
2. Create a project:
   - **Name:** `called-to-thrive`
   - **PostgreSQL version:** 16 or newer
   - **Region:** **AWS Europe Central (Frankfurt)**. This matches the Render region below and is the closest to Uganda.
3. On the project dashboard, click **Connect**.
4. Turn **Connection pooling** off, so you get the direct connection.
5. Copy the connection string. It looks like:

   ```
   postgresql://neondb_owner:AbC123@ep-cool-name-123456.eu-central-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require
   ```

   Keep it private: it contains the database password.

## 2. Create the app on Render

1. Go to <https://render.com> and sign up with GitHub.
2. Allow Render to see the `called_to_thrive_2026` repository.
3. Click **New → Blueprint**, pick the repository, and keep the branch as `main`.
4. Render reads `render.yaml` and shows one web service called `called-to-thrive`. It asks for **DATABASE_URL**: paste the Neon connection string from step 1.
5. Click **Apply** (or **Deploy Blueprint**).

The first build takes about 3–5 minutes. Watch it under the service's **Logs**. It is finished when you see `Your service is live`. The address is at the top of the service page.

You don't need to set these yourself:
- Render generates `DJANGO_SECRET_KEY`.
- The app reads its own address from Render (`RENDER_EXTERNAL_HOSTNAME`), so you don't set `DJANGO_ALLOWED_HOSTS` either.

## 3. Create your administrator account

The free plan has no command line inside Render. So you run this one command **from your own computer**, pointed at the Neon database. Use Command Prompt, in the project folder, with the virtual environment active:

```cmd
set "DATABASE_URL=postgresql://neondb_owner:AbC123@ep-cool-name-123456.eu-central-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
set DJANGO_DEBUG=1
python manage.py create_admin --email your.email@example.com --name "Your Name"
```

- **Keep the quotes** around the whole `DATABASE_URL=...` part. Without them, Command Prompt treats the `&` in the address as "run another command".
- `DJANGO_DEBUG=1` here only affects the command on your computer, not the live site.
- It asks for a password. Typing shows nothing; that is normal.

Then open the site and sign in with that email and password.

**When you are done, close that Command Prompt window.** Otherwise, the next `python manage.py ...` you run in it changes the live database instead of your local one.

## 4. (Optional) Fill it with demo data

To show OneHope what a busy programme looks like, run this in the same window as step 3:

```cmd
python manage.py seed_showcase --force
```

This creates the fictional demo accounts (password `Thrive-demo-2026`) **on the live site**. That is fine for a demonstration. Before real participants use the app, start again with a clean database: in Neon, create a new branch or database, and put its connection string in Render's `DATABASE_URL`.

## 5. Updating the site later

Push to `main` and Render deploys again by itself. The build script updates the database tables each time, so there is nothing else to run.

To change a setting, open the service on Render, then **Environment**, then **Save**. Render redeploys after a save.

## Email (needed before real sign-ups)

New participants must confirm their email address before they can join a cohort, and "Forgot password" also sends an email. Until email is set up, these emails are only written to Render's **Logs** and never reach anyone. While testing, you can copy the confirmation link from the Logs.

**Render's free plan blocks the usual way of sending email.** The usual way is SMTP, on ports 25, 465 and 587, so Gmail's SMTP settings will not work there. The app therefore sends through **Brevo's web API** instead. It uses an ordinary HTTPS request, which is allowed. Brevo's free plan sends 300 emails a day.

1. Sign up at <https://www.brevo.com> (free, no bank card).
2. **Add a sender.** Go to **Senders, domains & dedicated IPs → Senders → Add a sender**. Enter the address the emails should come from (for example your Gmail or a OneHope address), then click the confirmation link Brevo emails you.
3. **Create an API key.** Go to **SMTP & API → API keys → Generate a new API key**. Copy it straight away, because it is shown only once.
4. On Render, open the service, then **Environment**, and add:

   | Key | Value |
   |---|---|
   | `DJANGO_EMAIL_BACKEND` | `apps.core.email_backends.BrevoEmailBackend` |
   | `BREVO_API_KEY` | the key from step 3 |
   | `DJANGO_DEFAULT_FROM_EMAIL` | `Called to Thrive <the.sender@you.verified>` (the address from step 2) |

5. Click **Save**. Render redeploys by itself.
6. Test it: sign up on the live site with a real email address of yours. The confirmation email should arrive within a minute. Check spam the first time. If nothing arrives, look in Render's **Logs** for `brevo_send_failed`. The line after it says why, for example a wrong key or an unconfirmed sender.

On a paid host, or a paid Render plan, ordinary SMTP works too: set `DJANGO_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend` with `EMAIL_HOST`, `EMAIL_PORT=587`, `EMAIL_USE_TLS=1`, `EMAIL_HOST_USER` and `EMAIL_HOST_PASSWORD`.

## Free plan limits to know about

- **Render: the app sleeps.** After 15 minutes with no visitors, the app sleeps. The next visitor waits about a minute while it wakes up. A paid Render plan removes this.
- **Neon: the database sleeps and has size limits.** The database pauses after 5 minutes idle and wakes in a second or two. The free plan allows 1 GB of storage, which is plenty for this app.
- **No command line inside Render on the free plan.** That is why step 3 runs from your computer.
- **No SMTP email on the free plan.** That is why email goes through Brevo (see above).
- **Backups.** Neon keeps a short history you can restore from. For a real launch, also follow `scripts/backup.sh` on a schedule, or move to a paid plan.

## If something goes wrong

| What you see | What to check |
|---|---|
| The build fails at `migrate` | `DATABASE_URL` on Render is wrong or has a typo. Paste it again from Neon's **Connect** button. |
| `Bad Request (400)` when opening the site | You opened it at an address other than the `onrender.com` one. Add that address to `DJANGO_ALLOWED_HOSTS` (and `https://` plus the address to `DJANGO_CSRF_TRUSTED_ORIGINS`). |
| "CSRF verification failed" when signing in | The same fix as the line above. |
| The page takes a minute to load | The free app was asleep. This is normal (see the limits above). |
| `create_admin` says it cannot connect | Check the quotes around `DATABASE_URL` in step 3, and that your internet is on. |
